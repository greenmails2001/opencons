"""Open presence sockets recheck account admission and project reach."""

import asyncio
import json
from uuid import uuid4

import pytest
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.modules.collaboration_locks import router as locks
from app.modules.collaboration_locks.presence_hub import PresenceHub
from app.modules.global_presence import router as presence
from app.modules.global_presence.hub import GlobalPresenceHub
from app.modules.n9_access_control.models import UserPolicy
from app.modules.projects.models import Project
from app.modules.users.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["presence", "locks"])
@pytest.mark.parametrize("change", ["mode", "project"])
async def test_presence_stops_next_push(case, monkeypatch, channel, change):
    factory, actor, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    ready = asyncio.Event()
    closed = asyncio.Event()
    frames = []
    codes = []

    class Socket:
        async def accept(self):
            pass

        async def send_json(self, frame):
            frames.append(frame)
            if frame["event"] == "presence_snapshot" and (channel == "locks" or len(frames) == 2):
                ready.set()

        async def receive(self):
            if channel == "presence" and len(frames) == 1:
                return {
                    "type": "websocket.receive",
                    "text": json.dumps({"type": "route_update", "route": "/fixture", "project_id": str(project.id)}),
                }
            await closed.wait()
            return {"type": "websocket.disconnect"}

        async def close(self, *, code, reason):
            codes.append(code)
            closed.set()

    token = bearer(case)["Authorization"].split(" ", 1)[1]
    if channel == "presence":
        hub = GlobalPresenceHub()
        key = project.id
        monkeypatch.setattr(presence, "global_presence_hub", hub)
        monkeypatch.setattr(presence, "async_session_factory", factory)
        operation = presence.global_presence_ws(Socket(), token=token)
    else:
        hub = PresenceHub()
        key = ("project", project.id)
        monkeypatch.setattr(locks, "presence_hub", hub)
        monkeypatch.setattr(locks, "async_session_factory", factory)
        operation = locks.presence_ws(Socket(), entity_type="project", entity_id=str(project.id), token=token)

    task = asyncio.create_task(operation)
    try:
        await asyncio.wait_for(ready.wait(), timeout=8)
        assert await hub.broadcast(key, {"event": "fixture.allowed"}) == 1
        async with factory.begin() as session:
            if change == "mode":
                await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
            else:
                new_owner = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
                session.add(new_owner)
                await session.flush()
                await session.execute(update(Project).where(Project.id == project.id).values(owner_id=new_owner.id))
        assert await hub.broadcast(key, {"event": "fixture.refused"}) == 0
        assert frames[-1] == {"event": "fixture.allowed"}
        assert codes == [1008]
    finally:
        closed.set()
        await asyncio.wait_for(task, timeout=8)
