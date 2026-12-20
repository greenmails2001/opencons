"""Serving policy checks at native alternate credential doors."""

import pytest
from fastapi import FastAPI, Request
from sqlalchemy import select, text
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer, fetch, issue_key
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.dependencies import SessionDep
from app.modules.bi_feed.router import Caller
from app.modules.collaboration_locks import router as locks
from app.modules.global_presence import router as presence
from app.modules.mcp.auth import McpAuthError, resolve_principal
from app.modules.mcp.models import McpSettings
from app.modules.notifications import router as notifications
from app.modules.users.models import APIKey


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "status"), [("MANAGED", 403), ("LEGACY", 200), ("MISSING_SCHEMA", 503)])
async def test_bi_and_mcp_check_verified_owner_before_accounting(case, mode, status):
    factory, user, *_ = case
    headers, key_id = await issue_key(case, scopes=("bi:read", "mcp.access"))
    if mode != "MISSING_SCHEMA":
        await shared.policy(case, mode=mode, group=False)
    async with factory.begin() as session:
        session.add(McpSettings(user_id=user.id, enabled=True))
        if mode == "MISSING_SCHEMA":
            await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    app = FastAPI()

    @app.get("/bi")
    async def bi(caller: Caller):
        return {"user_id": str(caller.user_id)}

    @app.get("/mcp")
    async def mcp(request: Request, session: SessionDep):
        from fastapi import HTTPException

        try:
            principal = await resolve_principal(request, session)
        except McpAuthError as exc:
            raise HTTPException(exc.status_code, exc.code) from exc
        return {"user_id": str(principal.user_id)}

    for path in ("/bi", "/mcp"):
        response = await fetch(app, path, headers)
        assert response.status_code == status
        if status == 200:
            assert response.json() == {"user_id": str(user.id)}
    async with factory() as session:
        count = await session.scalar(select(APIKey.request_count).where(APIKey.id == key_id))
    assert count == (2 if status == 200 else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["MANAGED", "LEGACY", "MISSING_SCHEMA"])
async def test_alternate_socket_handshakes_preserve_refusal_and_outage(case, mode):
    if mode == "MISSING_SCHEMA":
        async with case[0].begin() as session:
            await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO fixture_missing"))
    else:
        await shared.policy(case, mode=mode, group=False)
    token = bearer(case)["Authorization"].split(" ", 1)[1]
    for channel in (locks, presence, notifications):
        if mode == "MISSING_SCHEMA":
            with pytest.raises(channel._AuthenticationUnavailableError):
                await channel._authenticate_ws(token)
        else:
            payload = await channel._authenticate_ws(token)
            if mode == "MANAGED":
                assert payload is None
            else:
                assert payload["sub"] == str(case[1].id)
