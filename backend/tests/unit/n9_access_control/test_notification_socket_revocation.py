"""The authenticated notifications socket rechecks a committed policy change."""

import asyncio

import pytest
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.modules.n9_access_control.models import UserPolicy
from app.modules.notifications import router
from app.modules.notifications.ws_hub import NotificationsWsHub


@pytest.mark.asyncio
async def test_open_notifications_socket_stops_push_after_revocation(case, monkeypatch):
    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    hub = NotificationsWsHub()
    monkeypatch.setattr(router, "notifications_ws_hub", hub)
    hello = asyncio.Event()
    closed = asyncio.Event()
    frames = []
    codes = []

    class Socket:
        async def accept(self):
            pass

        async def send_json(self, frame):
            frames.append(frame)
            hello.set()

        async def receive(self):
            await closed.wait()
            return {"type": "websocket.disconnect"}

        async def close(self, *, code, reason):
            codes.append(code)
            closed.set()

    token = bearer(case)["Authorization"].split(" ", 1)[1]
    task = asyncio.create_task(router.notifications_ws(Socket(), token=token))
    try:
        await asyncio.wait_for(hello.wait(), timeout=5)
        assert await hub.push_to_user(actor.id, {"event": "fixture.allowed"}) == 1
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        assert await hub.push_to_user(actor.id, {"event": "fixture.denied"}) == 0
        assert [frame["event"] for frame in frames] == ["notifications.hello", "fixture.allowed"]
        assert codes == [1008]
        assert hub.subscriber_count(actor.id) == 0
    finally:
        closed.set()
        await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_email_dispatch_rechecks_recipient(case, monkeypatch):
    from app.core.email import EmailService, MemoryEmailBackend
    from app.core.events import Event
    from app.modules.notifications import dispatcher

    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    mailbox = MemoryEmailBackend()
    monkeypatch.setattr(dispatcher, "async_session_factory", factory)
    monkeypatch.setattr("app.core.email.get_email_service", lambda: EmailService(mailbox))
    event = Event(
        name="notifications.dispatch.email",
        data={
            "user_id": str(actor.id),
            "event_type": "deadlines.punchlist.overdue",
            "payload": {"title_key": "notifications.deadline.overdue.title"},
        },
    )
    await dispatcher._on_dispatch_email(event)
    assert [message.to for message in mailbox.sent] == [actor.email]
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
    await dispatcher._on_dispatch_email(event)
    assert [message.to for message in mailbox.sent] == [actor.email]
