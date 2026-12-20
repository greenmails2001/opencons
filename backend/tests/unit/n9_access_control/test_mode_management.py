"""Native Admin mode mutations on disposable PostgreSQL."""

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core import audit as native_audit
from app.core.audit import AuditEntry
from app.dependencies import CurrentUserId, managed_http_admission
from app.modules.n9_access_control.models import PolicyRevision, UserPolicy
from app.modules.n9_access_control.router import router
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "status"),
    [
        ("legacy", 200),
        ("stale", 409),
        ("managed", 501),
        ("admin_target", 422),
        ("ordinary_actor", 403),
        ("audit_error", 503),
    ],
)
async def test_native_admin_mode_update(case, monkeypatch, scenario, status):
    factory, target, *_ = case
    await shared.policy(case)
    async with factory.begin() as session:
        actor = User(email="mode-admin@example.test", hashed_password="fixture", role="admin")
        session.add(actor)
        await session.flush()
        if scenario == "admin_target":
            await session.execute(update(User).where(User.id == target.id).values(role="admin"))

    if scenario == "audit_error":

        async def unavailable(*args, **kwargs):
            raise RuntimeError("Fixture audit failure")

        monkeypatch.setattr(native_audit, "audit_log", unavailable)

    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(router)

    @app.get("/native-fixture")
    async def native_fixture(user_id: CurrentUserId):
        return user_id

    subject = target if scenario == "ordinary_actor" else actor
    headers = {"Authorization": f"Bearer {create_access_token(subject, get_settings())}"}
    body = {
        "mode": "MANAGED" if scenario == "managed" else "LEGACY",
        "expected_revision": 1 if scenario == "stale" else 2,
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        target_headers = {"Authorization": f"Bearer {create_access_token(target, get_settings())}"}
        mode = await client.get(f"/users/{target.id}/mode/", headers=headers)
        if scenario != "ordinary_actor":
            assert mode.status_code == 200
            assert mode.json()["mode"] == ("NATIVE_ADMIN" if scenario == "admin_target" else "MANAGED")
            assert mode.headers["cache-control"] == "no-store"
        else:
            assert mode.status_code == 403
        if scenario == "legacy":
            assert (await client.get("/native-fixture", headers=target_headers)).status_code == 403
        result = await client.put(f"/users/{target.id}/mode/", json=body, headers=headers)
        assert result.status_code == status
        async with factory() as session:
            row = (await session.scalars(select(UserPolicy))).one()
            audit = (
                await session.scalars(select(AuditEntry).where(AuditEntry.entity_type == "n9_access_user_policy"))
            ).all()
            counter = (await session.scalars(select(PolicyRevision))).one()
        if status == 200:
            native_response = await client.get("/native-fixture", headers=target_headers)
            assert native_response.status_code == 200
            assert native_response.json() == str(target.id)
            assert (row.mode, row.revision, counter.revision) == ("LEGACY", 3, 4)
            assert result.headers["X-N9-Policy-Revision"] == "4"
            assert len(audit) == 1
            history = await client.get(f"/history/{audit[0].id}/", headers=headers)
            assert history.status_code == 200
            assert history.json()["before"]["mode"] == "MANAGED"
            assert history.json()["after"]["mode"] == "LEGACY"
        else:
            assert (row.mode, row.revision, counter.revision, audit) == ("MANAGED", 2, 3, [])
