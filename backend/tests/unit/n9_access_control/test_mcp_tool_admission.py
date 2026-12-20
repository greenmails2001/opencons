"""MCP checks current policy for each tool message in an authenticated batch."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import issue_key
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.modules.mcp import router
from app.modules.mcp.models import McpSettings
from app.modules.mcp.service import McpServer
from app.modules.n9_access_control.models import UserPolicy
from app.modules.users.models import APIKey


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["mode", "key", "none"])
async def test_mcp_batch_revalidates_before_tool_dispatch(case, monkeypatch, change):
    factory, user, *_ = case
    headers, key_id = await issue_key(case, scopes=("mcp.access",))
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        session.add(McpSettings(user_id=user.id, enabled=True))

    calls = []

    async def first_tool(self, params):
        calls.append("list")
        async with factory.begin() as session:
            if change == "mode":
                await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED"))
            elif change == "key":
                await session.execute(update(APIKey).where(APIKey.id == key_id).values(is_active=False))
        return {"tools": []}

    async def next_tool(self, params):
        calls.append("call")
        return {"content": []}

    monkeypatch.setattr(McpServer, "tools_list", first_tool)
    monkeypatch.setattr(McpServer, "tools_call", next_tool)
    app = FastAPI()
    app.include_router(router.router, prefix="/mcp")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post(
            "/mcp/",
            headers=headers,
            json=[
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_projects"}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            ],
        )
    assert response.status_code == 200, response.text
    first, second, third = response.json()
    assert first["result"] == {"tools": []}
    if change == "none":
        assert calls == ["list", "call", "list"]
        assert second["result"] == {"content": []}
    else:
        assert calls == ["list"]
        code = "managed_operation_not_admitted" if change == "mode" else "invalid_token"
        assert second["error"]["data"]["code"] == third["error"]["data"]["code"] == code
    async with factory() as session:
        assert await session.scalar(select(APIKey.request_count).where(APIKey.id == key_id)) == 1
