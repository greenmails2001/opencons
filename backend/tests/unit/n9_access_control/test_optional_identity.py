"""Verify the shared optional identity dependency with live fixture users."""

import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI, WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import event, text, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer, fetch
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import dependencies
from app.modules.users.models import User, UserSession


def fixture_app():
    app = FastAPI()

    @app.get("/identity")
    async def identity(payload: dependencies.OptionalUserPayload):
        if payload is None:
            return None
        return {"role": payload["role"], "permissions": payload["permissions"]}

    return app


@pytest.mark.asyncio
async def test_optional_identity_reflects_native_demotion(case):  # noqa: F811
    headers = bearer(case)
    async with case[0].begin() as session:
        await session.execute(update(User).where(User.id == case[1].id).values(role="viewer"))

    response = await fetch(fixture_app(), "/identity", headers)

    assert response.status_code == 200
    assert response.json() == {"role": "viewer", "permissions": ["projects.read"]}


@pytest.mark.asyncio
async def test_optional_identity_service_failure_propagates(case, monkeypatch):  # noqa: F811
    @asynccontextmanager
    async def unavailable():
        async with case[0]() as session:
            await session.execute(text("SELECT 1 / 0"))
            yield session

    monkeypatch.setattr(dependencies, "async_session_factory", unavailable)
    response = await fetch(fixture_app(), "/identity", bearer(case))

    assert response.status_code == 503


@pytest.mark.asyncio
async def test_optional_identity_missing_credentials_is_anonymous(case):  # noqa: F811
    response = await fetch(fixture_app(), "/identity", {})

    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scenario", "expected", "branches"),
    [
        ("anonymous", 200, ["anonymous"]),
        ("invalid", 401, []),
        ("empty_header", 401, []),
        ("whitespace_header", 401, []),
        ("inactive", 401, []),
        ("erased", 401, []),
        ("watermark", 401, []),
        ("revoked", 401, []),
        ("managed", 200, ["authenticated"]),
        ("no_group", 403, []),
        ("provider_error", 503, []),
    ],
)
async def test_optional_operation_keeps_refusals_out_of_both_branches(case, monkeypatch, scenario, expected, branches):
    from app.core import managed_permission

    app = FastAPI()
    reached = []
    gate = dependencies.RequireOptionalPermission(shared.KEY)

    @app.get("/operation/{project_id}")
    async def operation(payload=Depends(gate)):
        reached.append("anonymous" if payload is None else "authenticated")
        return {"accepted": True}

    shared.bind(app, operation)
    headers = bearer(case, auth_mode="LEGACY")
    if scenario == "anonymous":
        headers = {}
    elif scenario == "invalid":
        headers = {"Authorization": "Bearer invalid"}
    elif scenario in {"empty_header", "whitespace_header"}:
        headers = {"Authorization": "" if scenario == "empty_header" else " "}
    elif scenario in {"inactive", "erased", "watermark", "revoked"}:
        now = datetime.now(UTC)
        async with case[0].begin() as session:
            if scenario == "revoked":
                sid = uuid4().hex
                headers = bearer(case, sid=sid)
                session.add(
                    UserSession(sid=sid, user_id=case[1].id, expires_at=now + timedelta(days=1), revoked_at=now)
                )
            else:
                fields = {
                    "inactive": {"is_active": False},
                    "erased": {"deleted_at": now},
                    "watermark": {"password_changed_at": now + timedelta(seconds=2)},
                }
                await session.execute(update(User).where(User.id == case[1].id).values(**fields[scenario]))
    else:
        await shared.policy(case, group=scenario != "no_group")
    if scenario == "provider_error":

        def unavailable():
            raise RuntimeError("Fixture policy unavailable")

        monkeypatch.setattr(managed_permission, "_managed_provider", unavailable)

    statements = []
    event.listen(case[4].sync_engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    response = await fetch(app, f"/operation/{case[2].id}", headers)
    if scenario in {"anonymous", "managed"}:
        print(f"{scenario}: {len(statements)} SQL statements")
    if scenario == "anonymous":
        assert not statements
    assert response.status_code == expected
    assert reached == branches


def test_optional_identity_accepts_websocket_connection():
    app = FastAPI()

    @app.websocket("/socket")
    async def socket(websocket: WebSocket, payload: dependencies.OptionalUserPayload):
        await websocket.accept()
        await websocket.send_json(payload)
        await websocket.close()

    with TestClient(app) as client, client.websocket_connect("/socket") as websocket:
        assert websocket.receive_json() is None


@pytest.mark.asyncio
async def test_optional_websocket_identity_reflects_native_demotion(case):
    headers = bearer(case)
    async with case[0].begin() as session:
        await session.execute(update(User).where(User.id == case[1].id).values(role="viewer"))

    app = FastAPI()

    @app.websocket("/socket")
    async def socket(websocket: WebSocket, payload: dependencies.OptionalUserPayload):
        await websocket.accept()
        await websocket.send_json(
            {"sub": payload["sub"], "role": payload["role"], "permissions": payload["permissions"]}
        )
        await websocket.close()

    messages = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        messages.append(message)

    await app(
        {
            "type": "websocket",
            "path": "/socket",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
            "query_string": b"",
        },
        receive,
        send,
    )
    assert [message["type"] for message in messages] == ["websocket.accept", "websocket.send", "websocket.close"]
    assert json.loads(messages[1]["text"]) == {
        "sub": str(case[1].id),
        "role": "viewer",
        "permissions": [shared.READ],
    }
