"""Serving admission before an auth-only or public HTTP handler."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import delete, event, select, text, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer, fetch, issue_key
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.dependencies import ApiKeyUser, CurrentUserId, managed_http_admission, rls_request_context
from app.modules.n9_access_control.models import GroupMember, UserPolicy
from app.modules.users.models import APIKey, User, UserSession
from app.modules.users.router import router as users_router
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
async def test_mounted_user_edit_preserves_native_admin_alias_scope_and_managed_role(case):
    factory, account, _, registry, _ = case
    registry.register_module_permissions("users", {"users.update": Role.EDITOR})
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        admin = User(email="alias-actor@example.test", hashed_password="fixture", role="owner")
        target = User(email="alias-target@example.test", hashed_password="fixture", role="superuser")
        legacy = User(email="ordinary-editor@example.test", hashed_password="fixture", role="editor")
        session.add_all([admin, target, legacy])
    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(users_router, prefix="/api/v1/users")

    def headers(user):
        return {"Authorization": f"Bearer {create_access_token(user, get_settings())}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        path = f"/api/v1/users/{target.id}"
        assert (await client.patch(path, headers=headers(legacy), json={"full_name": "Denied"})).status_code == 403
        assert (await client.patch(path, headers=headers(admin), json={"full_name": "Approved"})).status_code == 200
        assert (
            await client.patch("/api/v1/users/me/", headers=headers(account), json={"full_name": "Denied"})
        ).status_code == 403
        assert (
            await client.patch(f"/api/v1/users/{account.id}", headers=headers(admin), json={"role": "admin"})
        ).status_code == 409
    async with factory() as session:
        assert await session.scalar(select(User.role).where(User.id == account.id)) == "editor"
        assert await session.scalar(select(UserPolicy.mode).where(UserPolicy.user_id == account.id)) == "MANAGED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "suffix", "status"),
    [
        ("MANAGED", "", 403),
        ("MANAGED", "/", 403),
        ("LEGACY", "/", 200),
        ("NATIVE", "", 200),
        ("ADMIN", "/", 200),
        ("MISSING_SCHEMA", "/", 503),
    ],
)
async def test_unclassified_auth_only_handler(case, mode, suffix, status):
    factory, user, *_ = case
    if mode in {"MANAGED", "LEGACY"}:
        await shared.policy(case, mode=mode, group=False)
    elif mode in {"ADMIN", "MISSING_SCHEMA"}:
        async with factory.begin() as session:
            if mode == "ADMIN":
                await session.execute(update(User).where(User.id == user.id).values(role="admin"))
            await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    app = FastAPI(
        redirect_slashes=False,
        dependencies=[Depends(rls_request_context), Depends(managed_http_admission)],
    )
    calls = []

    @app.get("/own")
    @app.get("/own/", include_in_schema=False)
    async def own(user_id: CurrentUserId):
        calls.append(user_id)
        return {"user_id": user_id}

    response = await fetch(app, f"/own{suffix}", bearer(case))
    assert response.status_code == status
    assert calls == ([str(user.id)] if status == 200 else [])


@pytest.mark.asyncio
async def test_managed_bearer_cannot_enter_public_branch(case):
    await shared.policy(case, group=False)
    app = FastAPI(dependencies=[Depends(rls_request_context), Depends(managed_http_admission)])
    calls = []

    @app.get("/public")
    async def public():
        calls.append(True)
        return {"ok": True}

    assert (await fetch(app, "/public", bearer(case))).status_code == 403
    assert calls == []
    assert (await fetch(app, "/public", {})).status_code == 200
    assert calls == [True]


@pytest.mark.asyncio
async def test_removing_last_membership_does_not_open_serving_admission(case):
    factory, _, _, _, engine = case
    await shared.policy(case)
    app = FastAPI(dependencies=[Depends(rls_request_context), Depends(managed_http_admission)])

    @app.get("/protected")
    async def protected(owner: CurrentUserId):
        pytest.fail(f"Managed caller {owner} reached an unadmitted handler")

    async with factory.begin() as session:
        await session.execute(delete(GroupMember))
        assert await session.scalar(select(UserPolicy.mode)) == "MANAGED"

    statements = []
    event.listen(engine.sync_engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    assert (await fetch(app, "/protected", bearer(case))).status_code == 403
    assert len(statements) == 2  # Native live user and persisted policy mode.


@pytest.mark.asyncio
async def test_managed_session_list_is_self_only_on_native_aliases(case):
    factory, user, *_ = case
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        other = User(email="other-session@example.test", hashed_password="fixture", role="editor")
        session.add(other)
        await session.flush()
        expires = datetime.now(UTC) + timedelta(days=1)
        session.add_all(
            [
                UserSession(user_id=user.id, sid="own-session", expires_at=expires),
                UserSession(user_id=other.id, sid="other-session", expires_at=expires),
            ]
        )
    headers = bearer(case, sid="own-session")
    app = FastAPI(
        redirect_slashes=False,
        dependencies=[Depends(rls_request_context), Depends(managed_http_admission)],
    )
    app.include_router(users_router, prefix="/api/v1/users")
    for path in ("/api/v1/users/me/sessions/", "/api/v1/users/me/sessions"):
        response = await fetch(app, path, headers)
        assert response.status_code == 200
        assert [(item["sid"], item["current"]) for item in response.json()["items"]] == [("own-session", True)]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        assert (await client.delete("/api/v1/users/me/sessions/other-session/", headers=headers)).status_code == 404
        assert (await client.delete("/api/v1/users/me/sessions/own-session/", headers=headers)).status_code == 204
        assert (await client.get("/api/v1/users/me/", headers=headers)).status_code == 401

    app_without_native_endpoint = FastAPI(dependencies=[Depends(managed_http_admission)])

    @app_without_native_endpoint.get("/api/v1/users/me/sessions/")
    async def unrelated():
        pytest.fail("An unclassified endpoint reused the self-service URL")

    assert (await fetch(app_without_native_endpoint, "/api/v1/users/me/sessions/", bearer(case))).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "status"), [("MANAGED", 403), ("LEGACY", 200), ("MISSING_SCHEMA", 503)])
async def test_serving_admission_checks_native_api_key_owner(case, mode, status):
    factory, user, *_ = case
    headers, key_id = await issue_key(case)
    if mode == "MISSING_SCHEMA":
        async with factory.begin() as session:
            await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    else:
        await shared.policy(case, mode=mode, group=False)

    app = FastAPI(dependencies=[Depends(rls_request_context), Depends(managed_http_admission)])
    calls = []

    @app.get("/key")
    async def key_identity(owner: ApiKeyUser):
        calls.append(owner.id)
        return {"user_id": str(owner.id)}

    response = await fetch(app, "/key", headers)
    assert response.status_code == status
    assert calls == ([user.id] if status == 200 else [])
    async with factory() as session:
        count = await session.scalar(select(APIKey.request_count).where(APIKey.id == key_id))
    assert (count or 0) == int(status == 200)


@pytest.mark.asyncio
async def test_managed_me_keeps_native_role_and_omits_unscoped_grants(case):
    _, user, *_ = case
    await shared.policy(case, group=False)
    app = FastAPI(redirect_slashes=False, dependencies=[Depends(managed_http_admission)])
    app.include_router(users_router, prefix="/api/v1/users")
    headers = bearer(case)
    for path in ("/api/v1/users/me", "/api/v1/users/me/"):
        response = await fetch(app, path, headers)
        assert response.status_code == 200
        assert response.json()["role"] == user.role
        assert response.json()["authz_mode"] == "MANAGED"
        assert response.json()["policy_revision"] > 0
        assert response.json()["permissions"] == []
        assert response.headers["cache-control"] == "no-store"
