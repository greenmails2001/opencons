"""Native JWT, HTTP and real PostgreSQL Profile control-plane fixtures."""

from importlib import import_module
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from tests._pg import isolated_engine

from app import dependencies
from app.config import get_settings
from app.core.i18n import SUPPORTED_LOCALES, set_locale
from app.core.permissions import permission_registry
from app.modules.boq.permissions import register_boq_permissions
from app.modules.n9_access_control.models import (
    GroupMember,
    GroupProfile,
    PermissionProfile,
    ProfileModule,
    ProfilePermission,
    UserGroup,
    UserPolicy,
)
from app.modules.users.models import User
from app.modules.users.service import create_access_token

PREFIX = "/api/v1/n9-access-control"
NAMESPACE = UUID("b92377f7-9585-43de-9102-bd852a744972")
OTHER_NAMESPACE = UUID("1fad82eb-f147-418c-ab1b-cf1e586fda67")


def module(name):
    return import_module(f"app.modules.n9_access_control.{name}")


@pytest_asyncio.fixture
async def api(monkeypatch):
    try:
        router = module("router").router
    except ModuleNotFoundError as exc:
        if exc.name != "app.modules.n9_access_control.router":
            raise
        # Before T11 exists, the real app has no new routes. Exercise the
        # missing HTTP behavior as RED instead of failing fixture collection.
        router = None
    before = permission_registry.snapshot()
    before_modules = {key: list(value) for key, value in permission_registry.list_modules().items()}
    register_boq_permissions()
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(NAMESPACE))
    # The cached settings object is shared by native JWT signing/verification;
    # monkeypatch restores it after this disposable fixture, without env edits.
    monkeypatch.setattr(get_settings(), "jwt_secret", token_urlsafe(48))
    async with isolated_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(dependencies, "async_session_factory", factory)
        users = {}
        async with factory() as session:
            for role in ["admin", "owner", "superuser", "manager", "editor", "viewer"]:
                users[role] = User(email=f"profile-{role}-{uuid4()}@example.test", hashed_password="fixture", role=role)
            inactive = User(
                email=f"inactive-{uuid4()}@example.test", hashed_password="fixture", role="admin", is_active=False
            )
            users["inactive"] = inactive
            session.add_all(users.values())
            await session.commit()
        app = FastAPI()
        if router is not None:
            app.include_router(router, prefix=PREFIX)
        tokens = {role: create_access_token(user, get_settings()) for role, user in users.items()}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, factory, users, tokens
    permission_registry.clear()
    for name, keys in before_modules.items():
        permission_registry.register_module_permissions(name, {key: before[key] for key in keys if key in before})
    for key, role in before.items():
        if not permission_registry.has(key):
            permission_registry.register(key, role)


def auth(tokens, role="admin"):
    return {"Authorization": f"Bearer {tokens[role]}"}


def body(**changes):
    result = {
        "name": f"QS {uuid4()}",
        "base_role": "editor",
        "permissions": ["boq.read", "boq.update"],
        "modules": {"boq": "EDIT"},
    }
    result.update(changes)
    return result


async def create_profile(api, **changes):
    client, _, _, tokens = api
    response = await client.post(f"{PREFIX}/profiles/", headers=auth(tokens), json=body(**changes))
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_real_jwt_admin_creates_lists_reads_and_updates_explicit_profile(api):
    client, factory, users, tokens = api
    created = await create_profile(api, modules={"boq": "view"})
    assert created["base_role"] == "editor"
    assert created["permissions"] == ["boq.read", "boq.update"]
    assert created["modules"] == {"boq": "VIEW"}
    assert created["revision"] == 1
    assert created["created_by"] == str(users["admin"].id)
    listed = await client.get(f"{PREFIX}/profiles/", headers=auth(tokens))
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == created["id"]
    detail = await client.get(f"{PREFIX}/profiles/{created['id']}/", headers=auth(tokens))
    assert detail.json() == created
    updated = await client.patch(
        f"{PREFIX}/profiles/{created['id']}/",
        headers=auth(tokens),
        json={"expected_revision": 1, "permissions": ["boq.read"], "modules": {"boq": "NONE"}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["permissions"] == ["boq.read"]
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(ProfilePermission)) == 1
        assert await session.scalar(select(ProfileModule.access_level)) == "NONE"
        assert await session.scalar(select(User.role).where(User.id == users["admin"].id)) == "admin"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "superuser"])
async def test_native_admin_alias_actors_remain_valid_administrators(api, role):
    client, _, _, tokens = api
    response = await client.post(f"{PREFIX}/profiles/", headers=auth(tokens, role), json=body())
    assert response.status_code == 201, response.text


@pytest.mark.asyncio
async def test_forged_admin_jwt_claim_is_overwritten_by_native_live_user_role(api):
    client, factory, users, _ = api
    forged = create_access_token(
        users["editor"], get_settings(), extra_claims={"role": "admin", "permissions": ["users.update"]}
    )
    response = await client.post(f"{PREFIX}/profiles/", headers={"Authorization": f"Bearer {forged}"}, json=body())
    assert response.status_code == 403
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(PermissionProfile)) == 0
        assert await session.scalar(select(User.role).where(User.id == users["editor"].id)) == "editor"


@pytest.mark.asyncio
@pytest.mark.parametrize("role,expected", [(None, 401), ("inactive", 401), ("manager", 403), ("viewer", 403)])
async def test_profile_surface_refuses_anonymous_inactive_and_nonadmin(api, role, expected):
    client, _, _, tokens = api
    response = await client.get(f"{PREFIX}/profiles/", headers=auth(tokens, role) if role else {})
    assert response.status_code == expected


@pytest.mark.asyncio
async def test_direct_service_rehydrates_actor_instead_of_accepting_claimed_admin(api):
    _, factory, users, _ = api
    service, schemas = module("profile_service"), module("schemas")
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await service.create_profile(session, actor_id=users["editor"].id, data=schemas.ProfileCreate(**body()))
        assert denied.value.status_code == 403
        assert await session.scalar(select(func.count()).select_from(PermissionProfile)) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"base_role": "admin"},
        {"base_role": "owner"},
        {"base_role": "superuser"},
        {"base_role": "editor", "permissions": ["boq.branch_merge"]},
        {"permissions": ["unknown.private.key"]},
        {"permissions": ["boq.*"]},
        {"modules": {"not-registered": "FULL"}},
        {"modules": {"boq": "WRITE"}},
        {"tenant_id": str(OTHER_NAMESPACE)},
        {"name": " "},
        {"name": "a" * 256},
        {"permissions": ["a" * 256]},
        {"modules": {"a" * 101: "VIEW"}},
    ],
)
async def test_handcrafted_invalid_or_excess_create_never_persists_partial_rows(api, changes):
    client, factory, _, tokens = api
    response = await client.post(f"{PREFIX}/profiles/", headers=auth(tokens), json=body(**changes))
    assert response.status_code == 422, response.text
    async with factory() as session:
        for cls in [PermissionProfile, ProfilePermission, ProfileModule]:
            assert await session.scalar(select(func.count()).select_from(cls)) == 0


@pytest.mark.asyncio
async def test_foreign_namespace_is_concealed_in_list_detail_and_mutation(api):
    client, factory, users, tokens = api
    async with factory() as session:
        foreign = PermissionProfile(
            tenant_id=OTHER_NAMESPACE,
            name="Other namespace",
            base_role="viewer",
            created_by=users["admin"].id,
            updated_by=users["admin"].id,
        )
        session.add(foreign)
        await session.commit()
    listed = await client.get(f"{PREFIX}/profiles/", headers=auth(tokens))
    assert listed.json() == {"items": [], "total": 0}
    for method, endpoint, payload in [
        ("GET", f"profiles/{foreign.id}/", None),
        ("PATCH", f"profiles/{foreign.id}/", {"expected_revision": 1, "name": "Forged"}),
        ("POST", f"profiles/{foreign.id}/deactivate/", {"expected_revision": 1}),
        ("POST", f"profiles/{foreign.id}/clone/", {"expected_revision": 1, "name": "Clone"}),
    ]:
        response = await client.request(method, f"{PREFIX}/{endpoint}", headers=auth(tokens), json=payload)
        assert response.status_code == 404, response.text


@pytest.mark.asyncio
async def test_stale_and_invalid_updates_preserve_selected_keys_modules_and_revision(api):
    client, factory, _, tokens = api
    created = await create_profile(api)
    for changes, expected in [
        ({"expected_revision": 99, "permissions": []}, 409),
        ({"expected_revision": 1, "permissions": ["boq.branch_merge"], "modules": {"boq": "NONE"}}, 422),
        ({"permissions": []}, 422),
    ]:
        response = await client.patch(f"{PREFIX}/profiles/{created['id']}/", headers=auth(tokens), json=changes)
        assert response.status_code == expected, response.text
    detail = await client.get(f"{PREFIX}/profiles/{created['id']}/", headers=auth(tokens))
    assert detail.json() == created
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(ProfilePermission)) == 2
        assert await session.scalar(select(ProfileModule.access_level)) == "EDIT"


@pytest.mark.asyncio
async def test_raise_or_reactivate_shared_profile_rechecks_existing_members_without_role_promotion(api):
    client, factory, users, tokens = api
    created = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    async with factory() as session:
        group = UserGroup(tenant_id=NAMESPACE, name="Shared", scope_mode="PROJECT_SET")
        session.add(group)
        await session.flush()
        session.add_all(
            [
                GroupProfile(tenant_id=NAMESPACE, group_id=group.id, profile_id=UUID(created["id"])),
                GroupMember(tenant_id=NAMESPACE, group_id=group.id, user_id=users["viewer"].id),
            ]
        )
        await session.commit()
    raised = await client.patch(
        f"{PREFIX}/profiles/{created['id']}/",
        headers=auth(tokens),
        json={"expected_revision": 1, "base_role": "manager"},
    )
    assert raised.status_code == 422, raised.text
    deactivated = await client.post(
        f"{PREFIX}/profiles/{created['id']}/deactivate/", headers=auth(tokens), json={"expected_revision": 1}
    )
    assert deactivated.status_code == 200
    async with factory() as session:
        profile = await session.get(PermissionProfile, UUID(created["id"]))
        profile.base_role = "manager"
        await session.commit()
    reactivated = await client.patch(
        f"{PREFIX}/profiles/{created['id']}/", headers=auth(tokens), json={"expected_revision": 2, "active": True}
    )
    assert reactivated.status_code == 422, reactivated.text
    async with factory() as session:
        assert await session.scalar(select(User.role).where(User.id == users["viewer"].id)) == "viewer"
        profile = await session.get(PermissionProfile, UUID(created["id"]))
        assert not profile.active and profile.revision == 2


@pytest.mark.asyncio
async def test_clone_copies_policy_only_and_deactivation_preserves_managed_membership(api):
    client, factory, users, tokens = api
    created = await create_profile(api)
    async with factory() as session:
        group = UserGroup(tenant_id=NAMESPACE, name="QS", scope_mode="PROJECT_SET")
        session.add(group)
        await session.flush()
        session.add_all(
            [
                GroupProfile(tenant_id=NAMESPACE, group_id=group.id, profile_id=UUID(created["id"])),
                GroupMember(tenant_id=NAMESPACE, group_id=group.id, user_id=users["editor"].id),
                UserPolicy(tenant_id=NAMESPACE, user_id=users["editor"].id, mode="MANAGED"),
            ]
        )
        await session.commit()
    cloned = await client.post(
        f"{PREFIX}/profiles/{created['id']}/clone/",
        headers=auth(tokens),
        json={"expected_revision": 1, "name": "Cloned QS"},
    )
    assert cloned.status_code == 201, cloned.text
    assert cloned.json()["permissions"] == created["permissions"]
    assert cloned.json()["modules"] == created["modules"]
    assert cloned.json()["id"] != created["id"]
    deactivated = await client.post(
        f"{PREFIX}/profiles/{created['id']}/deactivate/", headers=auth(tokens), json={"expected_revision": 1}
    )
    assert deactivated.status_code == 200
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 1
        assert await session.scalar(select(func.count()).select_from(GroupMember)) == 1
        assert await session.scalar(select(UserPolicy.mode)) == "MANAGED"
        assert await session.scalar(select(User.role).where(User.id == users["editor"].id)) == "editor"


@pytest.mark.asyncio
async def test_catalog_is_exact_registry_metadata_not_effective_grants(api):
    client, _, _, tokens = api
    response = await client.get(f"{PREFIX}/catalog/", headers=auth(tokens))
    assert response.status_code == 200, response.text
    catalog = response.json()
    keys = {row["key"]: row for row in catalog["permissions"]}
    assert keys["boq.branch_merge"]["minimum_role"] == "manager"
    assert keys["boq.update"]["minimum_role"] == "viewer"
    assert "boq" in catalog["modules"]
    assert "effective_permissions" not in catalog


def test_message_bundle_has_every_native_locale_and_vietnamese_safe_errors():
    messages = module("messages")
    assert set(messages.available_locales()) == set(SUPPORTED_LOCALES)
    assert (
        messages.translate("errors.admin_required", locale="vi")
        == "Chỉ quản trị viên native được quản lý chính sách truy cập."
    )
    assert messages.translate("errors.not_found", locale="en") == "Access policy object was not found."
    assert messages.translate("errors.not_found", locale="fr") == messages.translate("errors.not_found", locale="en")


@pytest.mark.asyncio
async def test_config_absence_and_localized_error_fail_closed(api, monkeypatch):
    client, factory, _, tokens = api
    monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID", raising=False)
    set_locale("vi")
    try:
        response = await client.post(f"{PREFIX}/profiles/", headers=auth(tokens), json=body())
    finally:
        set_locale("en")
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "POLICY_UNAVAILABLE"
    assert response.json()["detail"]["message_key"] == "n9_access_control.errors.policy_unavailable"
    assert "N9_ACCESS_INSTALLATION_ID" not in response.text
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(PermissionProfile)) == 0


@pytest.mark.asyncio
async def test_list_query_count_does_not_grow_with_profile_count(api):
    client, factory, _, tokens = api
    first = await create_profile(api)
    engine = factory.kw["bind"].sync_engine
    statements = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        one = await client.get(f"{PREFIX}/profiles/", headers=auth(tokens))
        assert one.status_code == 200
        one_count = len(statements)
        for index in range(6):
            await create_profile(api, name=f"Batch {index}", permissions=["boq.read"], modules={"boq": "NONE"})
        statements.clear()
        many = await client.get(f"{PREFIX}/profiles/", headers=auth(tokens))
        assert many.status_code == 200
        assert many.json()["total"] == 7
        by_id = {row["id"]: row for row in many.json()["items"]}
        assert by_id[first["id"]] == first
        assert all(row["permissions"] == ["boq.read"] for key, row in by_id.items() if key != first["id"])
        assert len(statements) == one_count, (one_count, len(statements))
        assert one_count <= 5  # Native JWT + service rehydration, profiles, keys, caps.
    finally:
        event.remove(engine, "before_cursor_execute", capture)


@pytest.mark.asyncio
async def test_explicit_null_update_validation_uses_vietnamese_module_message(api):
    client, _, _, tokens = api
    created = await create_profile(api)
    set_locale("vi")
    try:
        response = await client.patch(
            f"{PREFIX}/profiles/{created['id']}/", headers=auth(tokens), json={"expected_revision": 1, "name": None}
        )
    finally:
        set_locale("en")
    assert response.status_code == 422
    assert "Thay đổi Profile không được là null." in response.json()["detail"][0]["msg"]
