"""Webhook automation reauthorizes the owner and project before each send."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core.permissions import Role
from app.modules.integrations import service
from app.modules.integrations.models import IntegrationConfig, WebhookDelivery, WebhookEndpoint
from app.modules.n9_access_control.models import UserPolicy
from app.modules.projects.models import Project
from app.modules.users.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["mode", "project"])
async def test_retry_stops_after_committed_revocation(case, monkeypatch, change):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("integrations", {"integrations.update": Role.MANAGER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == actor.id).values(role="manager"))
        hook = WebhookEndpoint(user_id=actor.id, project_id=None, name="Fixture",
                               url="https://fixture.example.test", events=["*"])
        session.add(hook)
    send = AsyncMock(return_value=service.SendResult("retry", status_code=503))
    monkeypatch.setattr(service, "send_signed", send)
    payload = {"event": "invoice.paid", "data": {"project_id": str(project.id)}}
    async with factory() as session:
        row = await WebhookService(session).deliver_to(await session.get(WebhookEndpoint, hook.id), "invoice.paid", payload)
        delivery_id = row.id
        assert row.status == "retrying"
    send.assert_awaited_once()
    async with factory.begin() as session:
        if change == "mode":
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        else:
            new_owner = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
            session.add(new_owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=new_owner.id))
    async with factory() as session:
        svc = WebhookService(session)
        assert await svc.run_due_retries(now=datetime.now(UTC) + timedelta(hours=1)) == 1
        row = await session.get(WebhookDelivery, delivery_id)
        assert row.status == "dead" and row.next_retry_at is None
    send.assert_awaited_once()


WebhookService = service.WebhookService


@pytest.mark.asyncio
async def test_chat_connector_rechecks_recipient(case, monkeypatch):
    from app.core.events import Event
    from app.modules.integrations import notification_bridge as bridge

    factory, actor, _, registry, _ = case
    registry.register_module_permissions("integrations", {"integrations.update": Role.MANAGER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == actor.id).values(role="manager"))
        session.add(IntegrationConfig(user_id=actor.id, integration_type="telegram", name="Fixture"))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(bridge, "async_session_factory", factory)
    monkeypatch.setattr(bridge, "_send_to_connector", send)
    event = Event(name="notifications.notification.created", data={"user_id": str(actor.id),
                  "notification_type": "fixture"})
    await bridge._on_notification_created(event)
    send.assert_awaited_once()
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
    await bridge._on_notification_created(event)
    send.assert_awaited_once()
