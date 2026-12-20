"""The query-token calendar route must respect the owner's current policy."""

import httpx
import pytest
from fastapi import FastAPI
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import issue_key
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core.permissions import Role
from app.modules.integrations import router
from app.modules.integrations.permissions import CALENDAR_FEED_PERMISSION


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["LEGACY", "MANAGED"])
async def test_calendar_key_requires_owner_admission(case, mode):
    _, _, project, registry, _ = case
    registry.register_module_permissions("integrations", {CALENDAR_FEED_PERMISSION: Role.VIEWER})
    headers, _ = await issue_key(case, scopes=(CALENDAR_FEED_PERMISSION,))
    await shared.policy(case, mode=mode, group=False)
    app = FastAPI()
    app.include_router(router.router, prefix="/integrations")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        result = await client.get(
            f"/integrations/calendar/{project.id}.ics/", params={"token": headers["X-API-Key"]}
        )
    if mode == "MANAGED":
        assert result.status_code == 403
        assert result.json()["detail"] == "Managed operation is not admitted"
    else:
        assert result.status_code == 200
        assert "BEGIN:VCALENDAR" in result.text
