"""Queued connector pushes honor live automation authority."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core import job_runner
from app.core.job_run import JobRun
from app.core.permissions import Role
from app.modules.finance import connector_events, connector_service
from app.modules.finance.connector_models import AccountingConnectorConfig
from app.modules.finance.connectors.base import PushPayload, SyncResult
from app.modules.n9_access_control.models import UserPolicy


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["none", "mode", "destination"])
async def test_connector_rechecks_before_push(case, monkeypatch, change):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("finance", {"finance.connector.sync": Role.EDITOR})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        config = AccountingConnectorConfig(
            project_id=project.id, name="Fixture", connector_type="file",
            is_active=True, auto_push=True, auto_push_events=["invoice.paid"], created_by=actor.id,
        )
        session.add(config)

    async def gather(*_args):
        async with factory.begin() as session:
            if change == "mode":
                await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
            elif change == "destination":
                await session.execute(
                    update(AccountingConnectorConfig)
                    .where(AccountingConnectorConfig.id == config.id)
                    .values(settings_={"out_prefix": "updated"})
                )
        return PushPayload()

    push = AsyncMock(return_value=SyncResult(direction="push", records_out=1))
    connector = SimpleNamespace(push=push, validate_config=AsyncMock(return_value=[]))
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(job_runner, "update_progress", AsyncMock())
    monkeypatch.setattr(connector_service, "get_storage_backend", lambda: None)
    monkeypatch.setattr(connector_service.connector_registry, "create", lambda *args, **kwargs: connector)
    monkeypatch.setattr(connector_service.ConnectorService, "_gather_push_payload", gather)
    run = JobRun(id=uuid4(), kind="finance.connector_sync")
    payload = {"config_id": str(config.id), "event_project_id": str(project.id), "triggered_by_event": "invoice.paid"}
    if change == "none":
        outcome = await connector_events._run_connector_sync_job(run, payload)
        assert outcome["records_out"] == 1
        push.assert_awaited_once()
    else:
        detail = "Managed operation is not admitted" if change == "mode" else "Connector automation authority unavailable"
        with pytest.raises(HTTPException, match=detail):
            await connector_events._run_connector_sync_job(run, payload)
        push.assert_not_called()
