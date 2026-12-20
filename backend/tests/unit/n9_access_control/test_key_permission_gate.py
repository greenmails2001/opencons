"""Combined native permission gate on owned PostgreSQL and in-process HTTP."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import delete, event, update
from tests.unit.n9_access_control import test_permission_gate as shared

from app import dependencies
from app.config import get_settings
from app.core import managed_permission
from app.modules.n9_access_control import permission_gate
from app.modules.users.models import APIKey, User
from app.modules.users.service import create_access_token, generate_api_key

case = shared.case
pytestmark = pytest.mark.asyncio


async def issue_key(case, *, owner=None, scopes=(), **fields):
    credential, digest, prefix = generate_api_key()
    async with case[0].begin() as session:
        row = APIKey(
            user_id=owner or case[1].id,
            name="fixture",
            key_hash=digest,
            key_prefix=prefix,
            permissions=list(scopes),
            **fields,
        )
        session.add(row)
    return {"X-API-Key": credential}, row.id


def combined_fixture():
    app = FastAPI()
    calls = []

    @app.get("/fixture/{project_id}")
    async def operation(project_id: UUID, user_id: str = Depends(dependencies.RequirePermissionOrApiKey(shared.KEY))):
        calls.append((project_id, user_id))
        return user_id

    shared.bind(app, operation)
    return app, operation, calls


async def fetch(app, path, headers):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        return await client.get(path, headers=headers)


@pytest.mark.parametrize("scopes", [(), (shared.KEY,)])
async def test_authorized_key_preserves_owner_and_scopes_at_resource(case, scopes):
    await shared.policy(case)
    headers, _ = await issue_key(case, scopes=scopes, rate_limit_per_min=5)
    app, endpoint, calls = combined_fixture()
    binding = app.state.n9_permission_adapters[endpoint, shared.KEY]
    observed = []

    async def observe(request, session, principal):
        observed.append((principal.user_id, principal.key_scopes))
        return await binding.resolve(request, session, principal)

    app.state.n9_permission_adapters[endpoint, shared.KEY] = permission_gate.ResourceAdapter(
        binding.module, binding.entity_type, binding.operation, observe
    )
    sql = []
    event.listen(case[4].sync_engine, "before_cursor_execute", lambda *args: sql.append(args[2]))
    response = await fetch(app, f"/fixture/{case[2].id}", headers)
    assert response.status_code == 200
    assert observed == [(str(case[1].id), scopes)]
    assert calls == [(case[2].id, str(case[1].id))]
    assert response.headers["X-RateLimit-Limit"] == "5"
    assert response.headers["X-RateLimit-Remaining"] == "4"
    print("Authorized Managed API-key SQL statements:", len(sql))


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ("omitted", 403),
        ("no_group", 403),
        ("disabled", 403),
        ("removed", 403),
        ("foreign_group", 403),
        ("split", 403),
        ("other_record", 403),
        ("narrow", 403),
        ("wildcard", 403),
        ("demotion", 403),
        ("deactivated", 401),
        ("erased", 401),
        ("expired", 401),
        ("revoked", 401),
        ("cidr", 403),
        ("missing_provider", 503),
        ("unavailable_provider", 503),
        ("revision", 503),
        ("namespace", 503),
    ],
)
async def test_key_authority_changes_block_operation(case, monkeypatch, change, status):
    await shared.policy(
        case,
        namespace=shared.OTHER if change == "namespace" else shared.NS,
        group=change not in {"no_group", "foreign_group"},
        selected=shared.READ if change in {"omitted", "split"} else shared.KEY,
    )
    scopes = {"narrow": [shared.READ], "wildcard": ["*"]}.get(change, [shared.KEY])
    headers, key_id = await issue_key(case, scopes=scopes)
    async with case[0].begin() as session:
        if change == "disabled":
            await session.execute(update(shared.GroupProfile).values(active=False))
        elif change == "removed":
            await session.execute(delete(shared.GroupMember))
        elif change == "foreign_group":
            await shared.add_grant(session, case[1].id, namespace=shared.OTHER)
        elif change == "split":
            await shared.add_grant(session, case[1].id, scope="PROJECT_SET")
        elif change in {"demotion", "deactivated", "erased"}:
            fields = {
                "demotion": {"role": "viewer"},
                "deactivated": {"is_active": False},
                "erased": {"deleted_at": datetime.now(UTC)},
            }[change]
            await session.execute(update(User).where(User.id == case[1].id).values(**fields))
        elif change in {"expired", "revoked", "cidr"}:
            fields = {
                "expired": {"expires_at": datetime.now(UTC) - timedelta(minutes=1)},
                "revoked": {"is_active": False},
                "cidr": {"allowed_cidrs": ["192.0.2.1/32"]},
            }[change]
            await session.execute(update(APIKey).where(APIKey.id == key_id).values(**fields))
        elif change == "revision":
            await session.execute(update(shared.UserPolicy).values(revision=50))
    if change == "missing_provider":

        def missing():
            raise ImportError

        monkeypatch.setattr(managed_permission, "_managed_provider", missing)
    elif change == "unavailable_provider":

        async def unavailable(*args):
            raise RuntimeError("fixture outage")

        monkeypatch.setattr(managed_permission, "_managed_provider", lambda: unavailable)
    app, _, calls = combined_fixture()
    target = uuid4() if change == "other_record" else case[2].id
    assert (await fetch(app, f"/fixture/{target}", headers)).status_code == status
    assert calls == []


def bearer(case, **claims):
    value = create_access_token(case[1], get_settings(), extra_claims=claims)
    return {"Authorization": f"Bearer {value}"}


@pytest.mark.parametrize(
    ("change", "status", "key_uses"),
    [
        ("absent", 200, 1),
        ("invalid", 200, 1),
        ("invalid_narrow", 403, 1),
        ("bearer", 200, 0),
        ("omitted", 403, 0),
        ("demotion", 403, 0),
        ("provider", 503, 0),
        ("native_outage", 503, 0),
    ],
)
async def test_bearer_precedence_and_live_authority(case, monkeypatch, change, status, key_uses):
    await shared.policy(case, selected=shared.READ if change == "omitted" else shared.KEY)
    async with case[0].begin() as session:
        admin = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="admin")
        session.add(admin)
        if change == "demotion":
            await session.execute(update(User).where(User.id == case[1].id).values(role="viewer"))
    headers, key_id = await issue_key(case, owner=admin.id, scopes=[shared.READ] if change == "invalid_narrow" else [])
    if change.startswith("invalid"):
        headers.update({"Authorization": "Bearer invalid-fixture"})
    elif change != "absent":
        headers.update(
            bearer(
                case,
                role="admin",
                permissions=[shared.KEY],
                auth_mode="LEGACY",
                tenant_id=str(shared.OTHER),
                policy_revision=99,
            )
        )
    if change == "provider":
        monkeypatch.setattr(managed_permission, "_managed_provider", lambda: None)
    elif change == "native_outage":

        async def unavailable(*args):
            raise dependencies.HTTPException(503, "Authentication service temporarily unavailable")

        monkeypatch.setattr(dependencies, "get_current_user_payload", unavailable)
    app, _, calls = combined_fixture()
    response = await fetch(app, f"/fixture/{case[2].id}", headers)
    assert response.status_code == status
    expected_id = admin.id if key_uses else case[1].id
    assert calls == ([(case[2].id, str(expected_id))] if status == 200 else [])
    async with case[0]() as session:
        assert (await session.get(APIKey, key_id)).request_count == key_uses


async def test_key_rate_limit_and_cost_scope(case):
    from app.core import cost_scope

    headers, _ = await issue_key(case, rate_limit_per_min=1)
    app = FastAPI()
    app.add_middleware(cost_scope.RequestScopeMiddleware)
    reached = []

    @app.get("/cost-owner")
    async def operation(user_id: str = Depends(dependencies.RequirePermissionOrApiKey(shared.KEY))):
        reached.append((user_id, cost_scope.current_caller()))

    assert (await fetch(app, "/cost-owner", headers)).status_code == 200
    denied = await fetch(app, "/cost-owner", headers)
    assert denied.status_code == 429
    assert denied.headers["X-RateLimit-Remaining"] == "0"
    assert int(denied.headers["Retry-After"]) > 0
    assert reached == [(str(case[1].id), case[1].id)]


@pytest.mark.parametrize("credential", ["dict", "jwt_dto", "key_dto"])
async def test_mounted_gate_requires_request_bound_facts(case, monkeypatch, credential):
    app, _, calls = combined_fixture()
    if credential == "key_dto":

        async def unbound(request):
            facts = managed_permission.ApiKeyFacts(case[1].id, "admin", ())
            return dependencies.ApiKeyPrincipal(case[1], [], facts=facts)

        monkeypatch.setattr(dependencies, "resolve_api_key_principal", unbound)
    else:
        payload = {"sub": str(case[1].id), "role": "admin"}
        if credential == "jwt_dto":
            facts = managed_permission.JwtFacts(case[1].id, "admin", None, None, ())
            payload = managed_permission.VerifiedJwtPayload(payload, facts)
        app.dependency_overrides[dependencies.get_permission_bearer_payload] = lambda: payload
    assert (await fetch(app, f"/fixture/{case[2].id}", {})).status_code == 401
    assert calls == []


@pytest.mark.parametrize("mode", ["MANAGED", "LEGACY", "admin"])
@pytest.mark.parametrize("credential", ["key", "bearer"])
async def test_native_gis_endpoints_and_mounts(case, monkeypatch, mode, credential):
    from app.modules.geo_hub import ogc_router as gis

    perm = "geo_hub.read"
    case[3].register_module_permissions("geo_hub", {perm: shared.Role.VIEWER})
    if mode == "admin":
        async with case[0].begin() as session:
            await session.execute(update(User).where(User.id == case[1].id).values(role="admin"))
    else:
        await shared.policy(case, mode=mode, selected=perm)
    headers = bearer(case) if credential == "bearer" else (await issue_key(case, scopes=[perm]))[0]
    app = FastAPI()
    for name, visible in [("geo-hub", True), ("geo_hub", False)]:
        app.include_router(gis.ogc_router, prefix=f"/api/v1/{name}/ogc", include_in_schema=visible)
    observed_endpoints = []
    restrict = dependencies.restrict_verified_permission

    async def trace(session, facts, request, key):
        observed_endpoints.append((request.scope["endpoint"], key))
        return await restrict(session, facts, request, key)

    monkeypatch.setattr(dependencies, "restrict_verified_permission", trace)
    lookups = []
    original = gis.OgcFeaturesService._resolve_project_scope

    async def trace_project_scope(service, project_id, payload):
        lookups.append((payload["sub"], payload["role"]))
        return await original(service, project_id, payload)

    monkeypatch.setattr(gis.OgcFeaturesService, "_resolve_project_scope", trace_project_scope)
    for name in ["geo-hub", "geo_hub"]:
        root = f"/api/v1/{name}/ogc"
        for suffix, handler in [
            ("", gis.ogc_landing_page),
            ("/", gis.ogc_landing_page),
            ("/collections/project-anchors/items", gis.ogc_items),
        ]:
            response = await fetch(app, root + suffix, headers)
            assert response.status_code == (403 if mode == "MANAGED" else 200)
            assert observed_endpoints[-1] == (handler, perm)
    assert lookups == ([] if mode == "MANAGED" else [(str(case[1].id), "admin" if mode == "admin" else "editor")] * 2)


@pytest.mark.parametrize("combined_first", [False, True])
async def test_combined_gate_preserves_other_request_bound_bearer_checks(case, combined_first):
    """FastAPI caches T19's bearer result across both independent permission checks."""
    app = FastAPI()
    reached = []

    checks = [
        Depends(dependencies.RequirePermission(shared.READ)),
        Depends(dependencies.RequirePermissionOrApiKey(shared.KEY)),
    ]
    if combined_first:
        checks.reverse()
    checks.append(Depends(dependencies.RequirePermission(shared.KEY)))

    @app.get("/combined", dependencies=checks)
    async def operation(payload: dependencies.CurrentUserPayload):
        reached.append(payload["sub"])

    response = await fetch(app, "/combined", bearer(case))
    assert response.status_code == 200
    assert reached == [str(case[1].id)]
