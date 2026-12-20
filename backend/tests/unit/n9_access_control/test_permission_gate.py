"""Shared native permission seam on disposable, explicitly classified HTTP routes."""

from importlib import import_module
from secrets import token_urlsafe
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from sqlalchemy import delete, event, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from tests._pg import isolated_engine

from app import dependencies
from app.config import get_settings
from app.core import demo_read_only, permissions
from app.core.permissions import PermissionRegistry, Role
from app.modules.n9_access_control.models import (
    GroupMember,
    GroupProfile,
    PermissionProfile,
    PolicyRevision,
    ProfileModule,
    ProfilePermission,
    UserGroup,
    UserPolicy,
)
from app.modules.n9_access_control.policy_engine import Action, ResourceContext
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token

NS = UUID("39957aaf-555e-4575-91b3-7cf2835dfaf6")
OTHER = UUID("67a2a3f7-b141-4b16-8acd-af25dfeae673")
KEY = "projects.update"
READ = "projects.read"
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def case(monkeypatch):
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(NS))
    monkeypatch.setattr(get_settings(), "jwt_secret", token_urlsafe(48))
    registry = PermissionRegistry()
    registry.register_module_permissions("projects", {KEY: Role.EDITOR, READ: Role.VIEWER})
    monkeypatch.setattr(permissions, "permission_registry", registry)
    async with isolated_engine() as engine:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(dependencies, "async_session_factory", factory)
        async with factory.begin() as session:
            user = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
            session.add(user)
            await session.flush()
            project = Project(name="Fixture", owner_id=user.id)
            session.add(project)
        yield factory, user, project, registry, engine


async def policy(case, *, mode="MANAGED", namespace=NS, group=True, selected=KEY):
    from app.modules.n9_access_control.registry_checkpoint import native_marker, registry_fingerprint

    factory, user, _, _, _ = case
    async with factory.begin() as session:
        session.add(UserPolicy(user_id=user.id, tenant_id=namespace, mode=mode, revision=2))
        session.add(PolicyRevision(tenant_id=namespace, revision=3))
        if mode == "MANAGED":
            # Fixture baseline, explicit state rather than worker auto-approval.
            from app.modules.n9_access_control.models import registry_state

            marker = await native_marker(session)
            await session.execute(
                registry_state.insert().values(
                    slot=1,
                    marker=marker,
                    namespace=namespace,
                    approved_marker=marker,
                    fingerprint=registry_fingerprint(),
                    approved_revision=3,
                )
            )
        if group:
            await add_grant(session, user.id, namespace=namespace, selected=selected)


async def add_grant(session, user_id, *, namespace=NS, selected=KEY, scope="NATIVE_ACCESSIBLE"):
    group = UserGroup(name=str(uuid4()), tenant_id=namespace, scope_mode=scope)
    profile = PermissionProfile(
        name=str(uuid4()), tenant_id=namespace, base_role="editor", created_by=user_id, updated_by=user_id
    )
    session.add_all([group, profile])
    await session.flush()
    session.add_all(
        [
            GroupMember(tenant_id=namespace, group_id=group.id, user_id=user_id),
            GroupProfile(tenant_id=namespace, group_id=group.id, profile_id=profile.id),
            ProfilePermission(tenant_id=namespace, profile_id=profile.id, permission_key=selected),
            ProfileModule(tenant_id=namespace, profile_id=profile.id, module_key="projects", access_level="EDIT"),
        ]
    )


def app_fixture(*, key=KEY, both=False):
    app = FastAPI()
    calls = []
    checks = [Depends(dependencies.RequirePermission(key))]
    if both:
        checks.append(Depends(dependencies.RequirePermission(READ)))

    async def operation(project_id: UUID):
        calls.append(project_id)
        return "ok"

    for path, visible in [("/fixture/{project_id}", True), ("/alias/{project_id}", False)]:
        app.add_api_route(path, operation, methods=["POST"], dependencies=checks, include_in_schema=visible)
    return app, operation, calls


def bind(app, endpoint, key=KEY):
    gate = import_module("app.modules.n9_access_control.permission_gate")
    operation = Action.READ if key == READ else Action.WRITE

    async def resource(request, session, principal):
        project = (
            await session.execute(
                select(Project.id, Project.owner_id).where(Project.id == request.path_params["project_id"])
            )
        ).one_or_none()
        if project is None:
            return None
        context = ResourceContext(
            "projects", "project", str(project.id), str(project.id), principal.tenant_id, None, operation
        )
        return gate.NativeResource(context, str(project.owner_id) == principal.user_id)

    gate.bind_resource_adapter(app, endpoint, key, gate.ResourceAdapter("projects", "project", operation, resource))


async def request(case, app, *, alias=False, claims=None, target=None):
    _, user, project, _, _ = case
    token = create_access_token(user, get_settings(), extra_claims=claims)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        return await client.post(
            f"/{'alias' if alias else 'fixture'}/{target or project.id}", headers={"Authorization": f"Bearer {token}"}
        )


async def test_unclassified_managed_route_never_reaches_operation(case):
    await policy(case)
    app, _, calls = app_fixture()
    assert (await request(case, app)).status_code == 403
    assert calls == []


@pytest.mark.parametrize("alias", [False, True])
async def test_registered_endpoint_and_hidden_alias(case, alias):
    await policy(case)
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    sql = []
    event.listen(case[4].sync_engine, "before_cursor_execute", lambda *args: sql.append(args[2]))
    assert (await request(case, app, alias=alias)).status_code == 200
    assert calls == [case[2].id]
    print("Managed SQL statements per fixture request:", len(sql))
    assert 1 <= len(sql) <= 11


@pytest.mark.parametrize(
    "change",
    [
        "omitted",
        "no_group",
        "foreign_group",
        "member",
        "group",
        "assignment",
        "profile",
        "removed",
        "scope",
        "split",
        "cap",
        "demotion",
        "registry",
        "record",
    ],
)
async def test_complete_native_and_same_grant_bounds(case, change):
    factory, user, project, registry, _ = case
    await policy(
        case,
        group=change not in {"no_group", "foreign_group"},
        selected=READ if change in {"omitted", "split"} else KEY,
    )
    async with factory.begin() as session:
        disabled = {"member": GroupMember, "group": UserGroup, "assignment": GroupProfile, "profile": PermissionProfile}
        if change in disabled:
            await session.execute(update(disabled[change]).values(active=False))
        elif change == "foreign_group":
            await add_grant(session, user.id, namespace=OTHER)
        elif change == "split":
            await add_grant(session, user.id, scope="PROJECT_SET")
        elif change == "scope":
            await session.execute(update(UserGroup).values(scope_mode="PROJECT_SET"))
        elif change == "cap":
            await session.execute(update(ProfileModule).values(access_level="VIEW"))
        elif change == "removed":
            await session.execute(delete(GroupMember))
        elif change == "demotion":
            await session.execute(update(User).where(User.id == user.id).values(role="viewer"))
        elif change == "registry":
            registry.register(KEY, Role.MANAGER)
        elif change == "record":
            owner = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
            session.add(owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    assert (
        await request(
            case,
            app,
            claims={"auth_mode": "LEGACY", "tenant_id": str(OTHER), "permissions": [KEY], "policy_revision": 99},
        )
    ).status_code == 403
    assert calls == []


async def test_two_permission_dependencies_remain_conjunctive(case):
    await policy(case)
    app, endpoint, calls = app_fixture(both=True)
    bind(app, endpoint)
    bind(app, endpoint, READ)
    assert (await request(case, app)).status_code == 403
    assert calls == []


@pytest.mark.parametrize(
    "change",
    [
        "wrong_namespace",
        "multiple_namespaces",
        "missing_counter",
        "bad_revision",
        "missing_config",
        "provider_exception",
        "provider_absent",
        "lookup_failure",
    ],
)
async def test_managed_failure_cannot_become_legacy(case, monkeypatch, change):
    await policy(case, namespace=OTHER if change == "wrong_namespace" else NS)
    if change == "multiple_namespaces":
        await policy(case, mode="LEGACY", namespace=OTHER, group=False)
    async with case[0].begin() as session:
        if change == "missing_counter":
            await session.execute(delete(PolicyRevision))
        elif change == "bad_revision":
            await session.execute(update(UserPolicy).values(revision=99))
        elif change == "lookup_failure":
            await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    if change == "missing_config":
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    if change in {"provider_exception", "provider_absent"}:
        core = import_module("app.core.managed_permission")

        def unavailable():
            raise ImportError if change == "provider_absent" else RuntimeError

        monkeypatch.setattr(core, "_managed_provider", unavailable)
    assert (await request(case, app)).status_code == 503
    assert calls == []


@pytest.mark.parametrize(("mode", "status"), [(None, 200), ("LEGACY", 200), ("MANAGED", 403)])
async def test_demo_grant_and_optional_provider_outage(case, monkeypatch, mode, status):
    if mode:
        await policy(case, mode=mode)
    if mode is None:
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    if mode != "MANAGED":
        core = import_module("app.core.managed_permission")
        monkeypatch.setattr(core, "_managed_provider", lambda: pytest.fail("unexpected provider load"))
    monkeypatch.setattr(demo_read_only, "demo_read_only_enabled", lambda: True)
    app, _, calls = app_fixture(key="accounting_sync.read")
    assert (await request(case, app)).status_code == status
    assert len(calls) == int(status == 200)


@pytest.mark.parametrize("role", ["admin", "owner", "superuser"])
async def test_live_native_admin_alias_skips_policy(case, role, monkeypatch):
    async with case[0].begin() as session:
        await session.execute(update(User).where(User.id == case[1].id).values(role=role))
        await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    app, _, calls = app_fixture()
    assert (await request(case, app)).status_code == 200
    assert calls == [case[2].id]


async def test_http_plain_mapping_is_not_authenticated(case):
    app, _, calls = app_fixture()
    app.dependency_overrides[dependencies.get_current_user_payload] = lambda: {
        "sub": str(case[1].id),
        "role": "admin",
        "permissions": [KEY],
    }
    assert (await request(case, app)).status_code == 401
    assert calls == []


@pytest.mark.parametrize("value", ["", "invalid"])
async def test_native_subject_parser_rejects_invalid_identity(value):
    core = import_module("app.core.managed_permission")
    with pytest.raises(dependencies.HTTPException) as error:
        core.parse_subject(value)
    assert error.value.status_code == 401


@pytest.mark.parametrize("subject", ["", "invalid"])
async def test_mounted_auth_refuses_invalid_subject(case, subject):
    app, _, calls = app_fixture()
    assert (await request(case, app, claims={"sub": subject})).status_code == 401
    assert calls == []


async def test_managed_direct_verified_subject_needs_resource(case):
    from fastapi.security import HTTPAuthorizationCredentials

    await policy(case)
    token = create_access_token(case[1], get_settings())
    payload = await dependencies.get_current_user_payload(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), get_settings()
    )
    with pytest.raises(dependencies.HTTPException) as denied:
        await dependencies.RequirePermission(KEY)(payload)
    assert denied.value.status_code == 403


async def test_ordinary_legacy_live_registry_fallback_and_denial(case, monkeypatch):
    registry = case[3]
    monkeypatch.setattr(registry, "get_role_permissions", lambda role: [])
    app, _, calls = app_fixture()
    assert (await request(case, app)).status_code == 200
    registry.register(KEY, Role.MANAGER)
    denial = await request(case, app)
    assert denial.status_code == 403
    assert denial.json()["detail"] == f"Missing permission: {KEY}"
    assert calls == [case[2].id]


async def test_explicit_legacy_needs_known_namespace(case, monkeypatch):
    await policy(case, mode="LEGACY")
    monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    app, _, calls = app_fixture()
    assert (await request(case, app)).status_code == 503
    assert calls == []


async def test_provider_cannot_override_native_record_refusal(case, monkeypatch):
    await policy(case)
    gate = import_module("app.modules.n9_access_control.permission_gate")
    app, endpoint, calls = app_fixture()

    async def denied(request, session, principal):
        return gate.NativeResource(
            ResourceContext(
                "projects", "project", str(case[2].id), str(case[2].id), principal.tenant_id, None, Action.WRITE
            ),
            False,
        )

    async def always_allow(*args):
        return gate.Decision("ALLOW", 3)

    monkeypatch.setattr(gate.PolicyEngine, "decide", always_allow)
    gate.bind_resource_adapter(app, endpoint, KEY, gate.ResourceAdapter("projects", "project", Action.WRITE, denied))
    assert (await request(case, app)).status_code == 403
    assert calls == []


@pytest.mark.parametrize("binding", ["different_endpoint", "different_key", "different_contract", "missing_record"])
async def test_adapter_must_match_endpoint_key_and_resource(case, binding):
    await policy(case)
    app, endpoint, calls = app_fixture()
    if binding == "different_endpoint":

        async def other():
            pass

        bind(app, other)
    elif binding == "different_key":
        bind(app, endpoint, READ)
    elif binding == "different_contract":
        gate = import_module("app.modules.n9_access_control.permission_gate")

        async def wrong(request, session, principal):
            context = ResourceContext(
                "projects", "project", str(case[2].id), str(case[2].id), principal.tenant_id, None, Action.WRITE
            )
            return gate.NativeResource(context, True)

        gate.bind_resource_adapter(app, endpoint, KEY, gate.ResourceAdapter("projects", "project", Action.READ, wrong))
    else:
        bind(app, endpoint)
    target = uuid4() if binding == "missing_record" else case[2].id
    assert (await request(case, app, target=target)).status_code == 403
    assert calls == []


async def test_invalid_typed_provider_response_is_unavailable(case, monkeypatch):
    await policy(case)
    gate = import_module("app.modules.n9_access_control.permission_gate")

    async def invalid(*args):
        return True

    monkeypatch.setattr(gate.PolicyEngine, "decide", invalid)
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    assert (await request(case, app)).status_code == 503
    assert calls == []


async def test_managed_deny_before_live_registry_fallback(case, monkeypatch):
    await policy(case, selected=READ)
    monkeypatch.setattr(case[3], "get_role_permissions", lambda role: [])
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    assert (await request(case, app)).status_code == 403
    assert calls == []


async def test_signed_subject_ignores_stale_admin_role_and_permission_hints(case):
    await policy(case, selected=READ)
    app, endpoint, calls = app_fixture()
    bind(app, endpoint)
    assert (await request(case, app, claims={"role": "admin", "permissions": [KEY]})).status_code == 403
    assert calls == []


async def test_erased_native_account_is_unauthenticated(case):
    from datetime import UTC, datetime

    async with case[0].begin() as session:
        await session.execute(update(User).where(User.id == case[1].id).values(deleted_at=datetime.now(UTC)))
    app, _, calls = app_fixture()
    assert (await request(case, app)).status_code == 401
    assert calls == []


async def test_explicit_context_free_project_creation_has_no_existing_record(case):
    key = "projects.create"
    case[3].register_module_permissions("projects", {key: Role.EDITOR})
    await policy(case, selected=key)
    gate = import_module("app.modules.n9_access_control.permission_gate")
    app = FastAPI()
    calls = []

    @app.post("/fixture", dependencies=[Depends(dependencies.RequirePermission(key))])
    async def create_fixture():
        calls.append("created")

    async def resource(request, session, principal):
        # This fixture permits creation for its verified actor in the configured installation.
        context = ResourceContext("projects", "project_creation", None, None, principal.tenant_id, None, Action.WRITE)
        return gate.NativeResource(context, principal.user_id == str(case[1].id))

    gate.bind_resource_adapter(
        app, create_fixture, key, gate.ResourceAdapter("projects", "project_creation", Action.WRITE, resource)
    )
    token = create_access_token(case[1], get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        response = await client.post("/fixture", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert calls == ["created"]
