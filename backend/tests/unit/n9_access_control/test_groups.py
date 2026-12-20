"""Real native JWT/HTTP and isolated PostgreSQL Group control-plane tests."""

import asyncio
import json
from datetime import UTC
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select
from tests.unit.n9_access_control.test_profiles import (
    NAMESPACE,
    OTHER_NAMESPACE,
    PREFIX,
    auth,
    create_profile,
    module,
)
from tests.unit.n9_access_control.test_profiles import (
    api as api,
)

from app.config import get_settings
from app.core.i18n import SUPPORTED_LOCALES, set_locale
from app.modules.n9_access_control.models import GroupMember, GroupProfile, PermissionProfile, UserGroup, UserPolicy
from app.modules.users.models import User
from app.modules.users.service import create_access_token


def body(**changes):
    value = {"name": f"Group {uuid4()}", "scope_mode": "PROJECT_SET"}
    value.update(changes)
    return value


async def create_group(api, **changes):
    client, _, _, tokens = api
    response = await client.post(f"{PREFIX}/groups/", headers=auth(tokens), json=body(**changes))
    assert response.status_code == 201, response.text
    return response.json()


async def replace_profiles(api, group, profile_ids, revision=None):
    client, _, _, tokens = api
    return await client.put(
        f"{PREFIX}/groups/{group['id']}/profiles/",
        headers=auth(tokens),
        json={"profile_ids": profile_ids, "expected_revision": revision or group["revision"]},
    )


@pytest.mark.asyncio
async def test_group_create_list_detail_update_has_explicit_scope_and_no_enrollment(api):
    client, factory, _, tokens = api
    created = await create_group(api, scope_mode="NATIVE_ACCESSIBLE")
    assert created["scope_mode"] == "NATIVE_ACCESSIBLE"
    assert created["profile_ids"] == [] and created["revision"] == 1 and created["active"] is True
    detail = await client.get(f"{PREFIX}/groups/{created['id']}/", headers=auth(tokens))
    assert detail.status_code == 200 and detail.json() == created
    policy = await client.get(f"{PREFIX}/groups/{created['id']}/policy/", headers=auth(tokens))
    assert policy.status_code == 200 and policy.json()["group"] == created
    assert policy.json()["members"] == []
    assert policy.json()["scopes"] == [
        {"scope_mode": "NATIVE_ACCESSIBLE", "project_ids": [], "assignment_profile_id": None}
    ]
    assert policy.headers["cache-control"] == "no-store"
    listed = await client.get(f"{PREFIX}/groups/", headers=auth(tokens))
    assert listed.json() == {"items": [created], "total": 1}
    updated = await client.patch(
        f"{PREFIX}/groups/{created['id']}/", headers=auth(tokens), json={"expected_revision": 1, "name": "Renamed"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Renamed" and updated.json()["revision"] == 2
    assert updated.json()["scope_mode"] == "NATIVE_ACCESSIBLE"
    async with factory() as session:
        for cls in [PermissionProfile, GroupProfile, GroupMember, UserPolicy]:
            assert await session.scalar(select(func.count()).select_from(cls)) == 0


@pytest.mark.asyncio
async def test_multiple_profiles_reuse_duplicate_ids_and_empty_replacement(api):
    _, factory, _, _ = api
    one, two = await create_profile(api), await create_profile(api)
    first, second = await create_group(api), await create_group(api)
    assigned = await replace_profiles(api, first, [one["id"], two["id"], one["id"]])
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["profile_ids"] == sorted([one["id"], two["id"]])
    reused = await replace_profiles(api, second, [one["id"]])
    assert reused.status_code == 200, reused.text
    repeated = await replace_profiles(api, assigned.json(), [two["id"], one["id"], two["id"]])
    assert repeated.status_code == 200
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 3
    cleared = await replace_profiles(api, repeated.json(), [])
    assert cleared.status_code == 200 and cleared.json()["profile_ids"] == []
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 1
        assert await session.scalar(select(func.count()).select_from(PermissionProfile)) == 2
        assert await session.scalar(select(func.count()).select_from(UserPolicy)) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["missing", "foreign", "inactive"])
async def test_bad_profile_rejects_whole_assignment_preserving_previous_revision(api, kind):
    client, factory, users, tokens = api
    good = await create_profile(api)
    created = await create_group(api)
    old = (await replace_profiles(api, created, [good["id"]])).json()
    bad_id = uuid4()
    if kind != "missing":
        async with factory() as session:
            session.add(
                PermissionProfile(
                    id=bad_id,
                    tenant_id=OTHER_NAMESPACE if kind == "foreign" else NAMESPACE,
                    name="Invalid profile",
                    base_role="viewer",
                    active=kind != "inactive",
                    created_by=users["admin"].id,
                    updated_by=users["admin"].id,
                )
            )
            await session.commit()
    invalid = await replace_profiles(api, old, [good["id"], str(bad_id)])
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["detail"]["code"] == "PROFILE_UNAVAILABLE"
    current = await client.get(f"{PREFIX}/groups/{old['id']}/", headers=auth(tokens))
    assert current.json() == old
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("member_role", ["viewer", "owner", "superuser", "inactive", "field_worker"])
async def test_actual_member_eligibility_precedes_all_assignment_mutation(api, member_role):
    client, factory, users, tokens = api
    low = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    high = await create_profile(api, base_role="manager")
    group = await create_group(api)
    old = (await replace_profiles(api, group, [low["id"]])).json()
    async with factory() as session:
        if member_role == "field_worker":
            member = User(email=f"field-{uuid4()}@example.test", hashed_password="fixture", role="field_worker")
            session.add(member)
            await session.flush()
        else:
            member = users[member_role]
        session.add(GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=member.id))
        await session.commit()
    replacement = await replace_profiles(api, old, [low["id"], high["id"]])
    assert replacement.status_code == 422, replacement.text
    assert replacement.json()["detail"]["code"] == "MEMBER_INELIGIBLE"
    current = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert current.json() == old
    async with factory() as session:
        assert await session.scalar(select(User.role).where(User.id == member.id)) == member.role
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 1


@pytest.mark.asyncio
async def test_empty_assignment_and_deactivation_preserve_managed_mode_membership_and_role(api):
    client, factory, users, tokens = api
    profile = await create_profile(api)
    group = await create_group(api)
    assigned = (await replace_profiles(api, group, [profile["id"]])).json()
    async with factory() as session:
        session.add_all(
            [
                GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["editor"].id),
                UserPolicy(tenant_id=NAMESPACE, user_id=users["editor"].id, mode="MANAGED"),
            ]
        )
        await session.commit()
    deactivated = await client.post(
        f"{PREFIX}/groups/{group['id']}/deactivate/", headers=auth(tokens), json={"expected_revision": 2}
    )
    assert deactivated.status_code == 200, deactivated.text
    assert deactivated.json()["profile_ids"] == assigned["profile_ids"]
    assert deactivated.json()["active"] is False
    empty = await replace_profiles(api, deactivated.json(), [])
    assert empty.status_code == 200 and empty.json()["profile_ids"] == []
    async with factory() as session:
        assert await session.scalar(select(UserPolicy.mode)) == "MANAGED"
        assert await session.scalar(select(func.count()).select_from(GroupMember)) == 1
        assert await session.scalar(select(User.role).where(User.id == users["editor"].id)) == "editor"


@pytest.mark.asyncio
async def test_reactivation_checks_retained_profiles_and_live_members(api):
    client, factory, users, tokens = api
    profile = await create_profile(api, base_role="manager")
    group = await create_group(api)
    assigned = (await replace_profiles(api, group, [profile["id"]])).json()
    deactivated = await client.post(
        f"{PREFIX}/groups/{group['id']}/deactivate/",
        headers=auth(tokens),
        json={"expected_revision": assigned["revision"]},
    )
    old = deactivated.json()
    async with factory() as session:
        session.add(GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["viewer"].id))
        await session.commit()
    response = await client.patch(
        f"{PREFIX}/groups/{group['id']}/",
        headers=auth(tokens),
        json={"expected_revision": old["revision"], "active": True},
    )
    assert response.status_code == 422, response.text
    current = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert current.json() == old


@pytest.mark.asyncio
async def test_inactive_assignment_is_not_an_active_grant_but_put_reactivates_explicit_selection(api):
    client, factory, _, tokens = api
    profile = await create_profile(api)
    group = await create_group(api)
    async with factory() as session:
        session.add(
            GroupProfile(tenant_id=NAMESPACE, group_id=UUID(group["id"]), profile_id=UUID(profile["id"]), active=False)
        )
        await session.commit()
    detail = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert detail.json()["profile_ids"] == []
    selected = await replace_profiles(api, group, [profile["id"]])
    assert selected.status_code == 200 and selected.json()["profile_ids"] == [profile["id"]]
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 1
        assert await session.scalar(select(GroupProfile.active)) is True


@pytest.mark.asyncio
async def test_foreign_group_is_hidden_for_all_operations(api):
    client, factory, _, tokens = api
    async with factory() as session:
        foreign = UserGroup(tenant_id=OTHER_NAMESPACE, name="Foreign", scope_mode="PROJECT_SET")
        session.add(foreign)
        await session.commit()
    listed = await client.get(f"{PREFIX}/groups/", headers=auth(tokens))
    assert listed.status_code == 200 and listed.json() == {"items": [], "total": 0}
    for method, suffix, payload in [
        ("GET", "", None),
        ("PATCH", "", {"name": "Forged", "expected_revision": 1}),
        ("POST", "deactivate/", {"expected_revision": 1}),
        ("PUT", "profiles/", {"expected_revision": 1, "profile_ids": []}),
        ("PUT", "scope/", {"expected_revision": 1, "scope_mode": "PROJECT_SET"}),
        ("GET", "scope/", None),
        ("GET", "caps/", None),
        ("PUT", "caps/", {"expected_revision": 1}),
    ]:
        response = await client.request(
            method, f"{PREFIX}/groups/{foreign.id}/{suffix}", headers=auth(tokens), json=payload
        )
        assert response.status_code == 404, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "role, expected", [(None, 401), ("inactive", 401), ("viewer", 403), ("editor", 403), ("manager", 403)]
)
async def test_group_surface_denies_nonadmin_without_rows(api, role, expected):
    client, factory, _, tokens = api
    response = await client.post(f"{PREFIX}/groups/", headers=auth(tokens, role) if role else {}, json=body())
    assert response.status_code == expected, response.text
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UserGroup)) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["owner", "superuser"])
async def test_native_admin_alias_can_manage_groups(api, role):
    client, _, _, tokens = api
    response = await client.post(f"{PREFIX}/groups/", headers=auth(tokens, role), json=body())
    assert response.status_code == 201, response.text


@pytest.mark.asyncio
async def test_forged_admin_claim_does_not_authorize_group_mutation(api):
    client, factory, users, _ = api
    forged = create_access_token(users["editor"], get_settings(), extra_claims={"role": "admin"})
    response = await client.post(f"{PREFIX}/groups/", headers={"Authorization": f"Bearer {forged}"}, json=body())
    assert response.status_code == 403, response.text
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UserGroup)) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "changes",
    [
        {"scope_mode": None},
        {"scope_mode": "ALL"},
        {"name": " "},
        {"name": "a" * 256},
        {"tenant_id": str(OTHER_NAMESPACE)},
        {"profile_ids": []},
        {"caps": {}},
        {"active": False},
    ],
)
async def test_group_create_rejects_unpersisted_or_invalid_policy(api, changes):
    client, factory, _, tokens = api
    response = await client.post(f"{PREFIX}/groups/", headers=auth(tokens), json=body(**changes))
    assert response.status_code == 422, response.text
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(UserGroup)) == 0


@pytest.mark.asyncio
async def test_scope_mode_is_required_and_scope_caps_require_revision(api):
    client, _, _, tokens = api
    missing = await client.post(f"{PREFIX}/groups/", headers=auth(tokens), json={"name": "Missing scope"})
    assert missing.status_code == 422, missing.text
    group = await create_group(api)
    for suffix, data in [("scope", {"scope_mode": "NATIVE_ACCESSIBLE"}), ("caps", {"permissions": ["boq.read"]})]:
        set_locale("vi")
        try:
            response = await client.put(f"{PREFIX}/groups/{group['id']}/{suffix}/", headers=auth(tokens), json=data)
        finally:
            set_locale("en")
        assert response.status_code == 422, response.text
    patch = await client.patch(
        f"{PREFIX}/groups/{group['id']}/",
        headers=auth(tokens),
        json={"expected_revision": 1, "scope_mode": "NATIVE_ACCESSIBLE"},
    )
    assert patch.status_code == 422
    detail = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert detail.json() == group


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "suffix, payload",
    [
        ("", {"name": None, "expected_revision": 1}),
        ("", {"active": "true", "expected_revision": 1}),
        ("", {"name": "Changed"}),
        ("profiles/", {"profile_ids": ["invalid"], "expected_revision": 1}),
        ("profiles/", {"profile_ids": [], "expected_revision": True}),
        ("profiles/", {"profile_ids": [], "expected_revision": 0}),
        ("profiles/", {"profile_ids": []}),
        ("profiles/", {"profile_ids": [str(uuid4())] * 4097, "expected_revision": 1}),
    ],
)
async def test_group_update_and_profile_selection_are_strict_without_mutation(api, suffix, payload):
    client, _, _, tokens = api
    group = await create_group(api)
    response = await client.request(
        "PUT" if suffix else "PATCH", f"{PREFIX}/groups/{group['id']}/{suffix}", headers=auth(tokens), json=payload
    )
    assert response.status_code == 422, response.text
    detail = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert detail.json() == group


@pytest.mark.asyncio
async def test_all_group_mutations_reject_stale_revision_and_name_conflicts_are_atomic(api):
    client, _, _, tokens = api
    group = await create_group(api)
    await create_group(api, name="Existing")
    for method, suffix, payload in [
        ("PATCH", "", {"expected_revision": 99, "name": "Changed"}),
        ("POST", "deactivate/", {"expected_revision": 99}),
        ("PUT", "profiles/", {"expected_revision": 99, "profile_ids": []}),
        ("PATCH", "", {"expected_revision": 1, "name": "Existing"}),
    ]:
        response = await client.request(
            method, f"{PREFIX}/groups/{group['id']}/{suffix}", headers=auth(tokens), json=payload
        )
        assert response.status_code == 409, response.text
    duplicate = await client.post(f"{PREFIX}/groups/", headers=auth(tokens), json=body(name="Existing"))
    assert duplicate.status_code == 409, duplicate.text
    detail = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert detail.json() == group


@pytest.mark.asyncio
async def test_group_list_batches_profiles_in_constant_queries(api):
    client, factory, _, tokens = api
    profile = await create_profile(api)
    first = await create_group(api)
    first = (await replace_profiles(api, first, [profile["id"]])).json()
    statements = []
    engine = factory.kw["bind"].sync_engine

    def capture(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        one = await client.get(f"{PREFIX}/groups/", headers=auth(tokens))
        assert one.status_code == 200
        one_count = len(statements)
        for index in range(6):
            group = await create_group(api, name=f"Batch {index}")
            assert (await replace_profiles(api, group, [profile["id"]])).status_code == 200
        statements.clear()
        many = await client.get(f"{PREFIX}/groups/", headers=auth(tokens))
        assert many.status_code == 200 and many.json()["total"] == 7
        assert all(item["profile_ids"] == [profile["id"]] for item in many.json()["items"])
        assert len(statements) == one_count and one_count <= 4, (one_count, len(statements))
        assert next(item for item in many.json()["items"] if item["id"] == first["id"]) == first
    finally:
        event.remove(engine, "before_cursor_execute", capture)


@pytest.mark.asyncio
async def test_group_service_requires_actual_admin_and_configuration(api, monkeypatch):
    _, factory, users, _ = api
    service, schemas = module("group_service"), module("schemas")
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await service.create_group(session, actor_id=users["editor"].id, data=schemas.GroupCreate(**body()))
        assert denied.value.status_code == 403
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
        with pytest.raises(HTTPException) as unavailable:
            await service.create_group(session, actor_id=users["admin"].id, data=schemas.GroupCreate(**body()))
        assert unavailable.value.status_code == 503
        assert await session.scalar(select(func.count()).select_from(UserGroup)) == 0


def test_all_group_message_keys_have_native_locale_coverage():
    messages = module("messages")
    for locale in SUPPORTED_LOCALES:
        for code in ["profile_unavailable", "capability_unsupported", "group_change_null"]:
            bundle = json.loads((Path(messages.__file__).parent / f"{locale}.json").read_text())
            assert code in bundle["errors"]
            translated = messages.translate(f"errors.{code}", locale=locale)
            assert translated
            if locale not in ["vi", "en"]:
                assert translated == messages.translate(f"errors.{code}", locale="en")


@pytest.mark.asyncio
async def test_concurrent_group_replacements_have_one_winner_and_stale_identity_is_refreshed(api):
    _, factory, users, _ = api
    profile = await create_profile(api)
    group = await create_group(api)
    service, schemas = module("group_service"), module("schemas")

    async def replace():
        async with factory() as session:
            try:
                result = await service.replace_group_profiles(
                    session,
                    actor_id=users["admin"].id,
                    group_id=UUID(group["id"]),
                    data=schemas.GroupProfilesReplace(expected_revision=1, profile_ids=[profile["id"]]),
                )
                await session.commit()
                return result.revision
            except HTTPException as exc:
                await session.rollback()
                return exc.status_code

    assert sorted(await asyncio.gather(replace(), replace())) == [2, 409]
    async with factory() as stale, factory() as writer:
        old = await stale.get(UserGroup, UUID(group["id"]))
        assert old.revision == 2
        await service.update_group(
            writer,
            actor_id=users["admin"].id,
            group_id=old.id,
            data=schemas.GroupUpdate(expected_revision=2, name="Concurrent"),
        )
        await writer.commit()
        with pytest.raises(HTTPException) as conflict:
            await service.deactivate_group(stale, actor_id=users["admin"].id, group_id=old.id, expected_revision=2)
        assert conflict.value.status_code == 409
        await stale.commit()
    async with factory() as session:
        row = await session.get(UserGroup, UUID(group["id"]))
        assert row.revision == 3 and row.active and row.name == "Concurrent"


@pytest.mark.asyncio
async def test_profile_lock_wait_refreshes_actual_base_before_atomic_replacement(api):
    _, factory, users, _ = api
    profile = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    group = await create_group(api)
    service, schemas = module("group_service"), module("schemas")
    async with factory() as session:
        session.add(GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["viewer"].id))
        await session.commit()
    async with factory() as blocker, factory() as replacing:
        # Cache old viewer Base Role in the same identity map used by replacement.
        stale_profile = await replacing.get(PermissionProfile, UUID(profile["id"]))
        assert stale_profile.base_role == "viewer"
        current = await blocker.scalar(
            select(PermissionProfile).where(PermissionProfile.id == stale_profile.id).with_for_update()
        )
        current.base_role = "manager"
        await blocker.flush()
        waiting = asyncio.Event()
        engine = factory.kw["bind"].sync_engine

        def capture(connection, cursor, statement, parameters, context, executemany):
            if "oe_n9_access_profile" in statement and "FOR UPDATE" in statement:
                waiting.set()

        event.listen(engine, "before_cursor_execute", capture)
        pending = asyncio.create_task(
            service.replace_group_profiles(
                replacing,
                actor_id=users["admin"].id,
                group_id=UUID(group["id"]),
                data=schemas.GroupProfilesReplace(expected_revision=1, profile_ids=[profile["id"]]),
            )
        )
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
            assert not pending.done()
            await blocker.commit()
            with pytest.raises(HTTPException) as denied:
                await asyncio.wait_for(pending, timeout=5)
            assert denied.value.status_code == 422
            await replacing.commit()  # Failure must be atomic even if caller catches it.
        finally:
            event.remove(engine, "before_cursor_execute", capture)
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupProfile)) == 0
        row = await session.get(UserGroup, UUID(group["id"]))
        assert row.revision == 1
        assert await session.scalar(select(User.role).where(User.id == users["viewer"].id)) == "viewer"


@pytest.mark.asyncio
async def test_group_null_error_uses_native_vietnamese_locale(api):
    client, _, _, tokens = api
    group = await create_group(api)
    set_locale("vi")
    try:
        invalid = await client.patch(
            f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens), json={"expected_revision": 1, "name": None}
        )
    finally:
        set_locale("en")
    assert invalid.status_code == 422
    assert "Thay đổi Group không được là null." in invalid.json()["detail"][0]["msg"]


@pytest.mark.asyncio
async def test_native_member_state_is_refreshed_and_inactive_members_are_excluded(api):
    _, factory, users, _ = api
    profile = await create_profile(api, base_role="manager")
    group = await create_group(api)
    service, schemas = module("group_service"), module("schemas")
    async with factory() as session:
        session.add_all(
            [
                GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["manager"].id),
                GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["viewer"].id, active=False),
            ]
        )
        await session.commit()
    async with factory() as stale, factory() as writer:
        cached = await stale.get(User, users["manager"].id)
        actual = await writer.get(User, cached.id)
        actual.role = "viewer"
        await writer.commit()
        with pytest.raises(HTTPException) as denied:
            await service.replace_group_profiles(
                stale,
                actor_id=users["admin"].id,
                group_id=UUID(group["id"]),
                data=schemas.GroupProfilesReplace(expected_revision=1, profile_ids=[profile["id"]]),
            )
        assert denied.value.status_code == 422
        await stale.rollback()
        actual.role = "manager"
        await writer.commit()
        result = await service.replace_group_profiles(
            stale,
            actor_id=users["admin"].id,
            group_id=UUID(group["id"]),
            data=schemas.GroupProfilesReplace(expected_revision=1, profile_ids=[profile["id"]]),
        )
        assert result.profile_ids == [UUID(profile["id"])]
        await stale.commit()


@pytest.mark.asyncio
async def test_soft_deleted_native_admin_cannot_mutate_through_shared_service_guard(api):
    from datetime import datetime

    _, factory, users, _ = api
    schemas = module("schemas")
    async with factory() as session:
        admin = await session.get(User, users["admin"].id)
        admin.deleted_at = datetime.now(UTC)
        await session.commit()
        for service_name, dto, function in [
            ("group_service", schemas.GroupCreate(**body()), "create_group"),
            ("profile_service", schemas.ProfileCreate(name="Deleted actor", base_role="viewer"), "create_profile"),
        ]:
            with pytest.raises(HTTPException) as denied:
                await getattr(module(service_name), function)(session, actor_id=admin.id, data=dto)
            assert denied.value.status_code == 403
        for cls in [UserGroup, PermissionProfile]:
            assert await session.scalar(select(func.count()).select_from(cls)) == 0


@pytest.mark.asyncio
async def test_soft_deleted_member_with_active_flag_rejects_entire_replacement(api):
    from datetime import datetime

    client, factory, users, tokens = api
    profile = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    group = await create_group(api)
    async with factory() as session:
        member = await session.get(User, users["viewer"].id)
        member.deleted_at = datetime.now(UTC)
        session.add(GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=member.id))
        await session.commit()
    rejected = await replace_profiles(api, group, [profile["id"]])
    assert rejected.status_code == 422, rejected.text
    detail = await client.get(f"{PREFIX}/groups/{group['id']}/", headers=auth(tokens))
    assert detail.json() == group


@pytest.mark.asyncio
async def test_shared_profile_raise_refuses_soft_deleted_active_member(api):
    from datetime import UTC, datetime

    client, factory, users, tokens = api
    profile = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    group = await create_group(api)
    assigned = await replace_profiles(api, group, [profile["id"]])
    assert assigned.status_code == 200
    async with factory() as session:
        member = await session.get(User, users["manager"].id)
        member.deleted_at = datetime.now(UTC)
        session.add(GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=member.id))
        await session.commit()
    raised = await client.patch(
        f"{PREFIX}/profiles/{profile['id']}/",
        headers=auth(tokens),
        json={"expected_revision": 1, "base_role": "manager"},
    )
    assert raised.status_code == 422, raised.text
    current = await client.get(f"{PREFIX}/profiles/{profile['id']}/", headers=auth(tokens))
    assert current.json() == profile


@pytest.mark.asyncio
async def test_scope_caps_update_and_retained_assignment(api):
    from app.modules.projects.models import Project

    client, factory, users, tokens = api
    async with factory.begin() as session:
        project = Project(name="Scope fixture", owner_id=users["editor"].id)
        session.add(project)
        await session.flush()
        project_id = str(project.id)

    profile = await create_profile(api)
    group = await create_group(api)
    assigned = await replace_profiles(api, group, [profile["id"]])
    assert assigned.status_code == 200, assigned.text
    root = f"{PREFIX}/groups/{group['id']}"
    scope = await client.put(
        f"{root}/scope/",
        headers=auth(tokens),
        json={
            "expected_revision": 2,
            "scope_mode": "PROJECT_SET",
            "project_ids": [project_id],
            "assignment_profile_id": profile["id"],
        },
    )
    assert scope.status_code == 200, scope.text
    assert scope.headers["X-N9-Policy-Revision"]
    caps = await client.put(
        f"{root}/caps/",
        headers=auth(tokens),
        json={"expected_revision": 3, "modules": {"boq": "VIEW"}, "denied_keys": ["boq.update"]},
    )
    assert caps.status_code == 200, caps.text
    assert caps.json()["modules"] == {"boq": "VIEW"}
    assert (
        await client.put(
            f"{root}/caps/",
            headers=auth(tokens),
            json={"expected_revision": 3, "modules": {}},
        )
    ).status_code == 409
    replaced = await replace_profiles(api, group, [profile["id"]], revision=4)
    assert replaced.status_code == 200, replaced.text
    actual = (await client.get(f"{root}/scope/", headers=auth(tokens))).json()
    assert actual["revision"] == 5
    assert actual["scopes"][1]["project_ids"] == [project_id]
    removed = await replace_profiles(api, group, [], revision=5)
    assert removed.status_code == 200, removed.text
    assert len((await client.get(f"{root}/scope/", headers=auth(tokens))).json()["scopes"]) == 1
