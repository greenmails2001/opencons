"""Native matrix mutations invalidate approval across independent workers."""

import asyncio
import importlib.util
import math
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core import audit, permissions
from app.core.registry_guard import lock_registry, record_registry_mutation
from app.modules.admin import permissions_router as matrix
from app.modules.n9_access_control import registry_checkpoint
from app.modules.n9_access_control import router as control
from app.modules.n9_access_control.models import UserGroup, registry_state
from app.modules.n9_access_control.registry_checkpoint import require_checkpoint
from app.modules.users.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["patch", "preset"])
async def test_native_matrix_commit_requires_new_checkpoint_on_other_worker(case, monkeypatch, mutation):
    factory, user, _, worker_a, _ = case
    worker_b = permissions.PermissionRegistry()
    worker_b.register_module_permissions("projects", worker_a.snapshot())
    monkeypatch.setattr(matrix, "permission_registry", worker_a)
    await shared.policy(case)
    async with factory.begin() as session:
        actor = User(email="registry-admin@example.test", hashed_password="fixture", role="admin")
        session.add(actor)
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    app.include_router(matrix.router)
    app.include_router(control.router, prefix="/policy")
    from app.config import get_settings
    from app.modules.users.service import create_access_token

    headers = {"Authorization": f"Bearer {create_access_token(actor, get_settings())}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        assert (await shared.request(case, app)).status_code == 200
        monkeypatch.setattr(permissions, "permission_registry", worker_b)
        assert (await shared.request(case, app)).status_code == 200
        monkeypatch.setattr(permissions, "permission_registry", worker_a)
        stale = (await client.get("/policy/registry-checkpoint/", headers=headers)).json()
        if mutation == "patch":
            edit = await client.patch(f"/permissions/{shared.READ}", headers=headers, json={"min_role": "editor"})
        else:
            edit = await client.post("/permissions/preset/viewer-default", headers=headers)
        assert edit.status_code == 200, edit.text
        monkeypatch.setattr(permissions, "permission_registry", worker_b)
        assert (await shared.request(case, app)).status_code == 503
        async with factory.begin() as session:
            await session.execute(delete(audit.AuditEntry))
        assert (await shared.request(case, app)).status_code == 503
        assert len(calls) == 2
        monkeypatch.setattr(permissions, "permission_registry", worker_a)
        conflict = await client.put(
            "/policy/registry-checkpoint/",
            headers=headers,
            json={
                "expected_revision": stale["policy_revision"],
                "fingerprint": stale["fingerprint"],
                "native_marker": stale["native_marker"],
            },
        )
        assert conflict.status_code == 409
        state = (await client.get("/policy/registry-checkpoint/", headers=headers)).json()
        approval = await client.put(
            "/policy/registry-checkpoint/",
            headers=headers,
            json={
                "expected_revision": state["policy_revision"],
                "fingerprint": state["fingerprint"],
                "native_marker": state["native_marker"],
            },
        )
        assert approval.status_code == 200, approval.text
        if mutation == "patch":
            assert (await shared.request(case, app)).status_code == 200
        denied_app, denied_endpoint, denied_calls = shared.app_fixture(key=shared.READ)
        shared.bind(denied_app, denied_endpoint, key=shared.READ)
        assert (await shared.request(case, denied_app)).status_code == 403
        assert denied_calls == []


@pytest.mark.asyncio
async def test_native_patch_failed_audit_does_not_publish_marker(case, monkeypatch):
    from app.config import get_settings
    from app.modules.users.service import create_access_token

    factory, _, _, worker_a, _ = case
    long_key = "projects." + "x" * 40
    worker_a.register_module_permissions("projects", {**worker_a.snapshot(), long_key: permissions.Role.EDITOR})
    worker_b = permissions.PermissionRegistry()
    worker_b.register_module_permissions("projects", worker_a.snapshot())
    await shared.policy(case)
    monkeypatch.setattr(matrix, "permission_registry", worker_a)
    async with factory.begin() as session:
        actor = User(email="audit-failure@example.test", hashed_password="fixture", role="admin")
        session.add(actor)
    app, endpoint, _ = shared.app_fixture()
    shared.bind(app, endpoint)
    app.include_router(matrix.router)
    headers = {"Authorization": f"Bearer {create_access_token(actor, get_settings())}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://fixture"
    ) as client:
        failed = await client.patch(f"/permissions/{long_key}", headers=headers, json={"min_role": "manager"})
        assert failed.status_code >= 500
    # Native mutation happened in memory, but its audit transaction failed.
    assert worker_a.snapshot()[long_key] == permissions.Role.MANAGER
    assert (await shared.request(case, app)).status_code == 503
    monkeypatch.setattr(permissions, "permission_registry", worker_b)
    assert (await shared.request(case, app)).status_code == 200


@pytest.mark.asyncio
async def test_missing_checkpoint_refuses_and_cannot_autoapprove(case):
    factory, _, _, _, _ = case
    await shared.policy(case)
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    async with factory.begin() as session:
        await session.execute(delete(registry_state))
    assert (await shared.request(case, app)).status_code == 503
    assert calls == []


@pytest.mark.asyncio
async def test_native_mutation_waits_for_in_flight_protected_transaction(case):
    factory, _, _, _, _ = case
    await shared.policy(case)
    entered = asyncio.Event()
    acquired = asyncio.Event()

    async def writer():
        async with factory.begin() as session:
            entered.set()
            await lock_registry(session)
            acquired.set()
            await record_registry_mutation(session)

    async with factory.begin() as session:
        await require_checkpoint(session, shared.NS)
        task = asyncio.create_task(writer())
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(acquired.wait(), 0.15)
    await asyncio.wait_for(task, 5)
    assert acquired.is_set()
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    assert (await shared.request(case, app)).status_code == 503
    assert calls == []


@pytest.mark.asyncio
async def test_demotion_during_checkpoint_lock_wait_is_refused(case, monkeypatch):
    factory, _, _, _, _ = case
    await shared.policy(case)
    async with factory.begin() as session:
        actor = User(email="demoted-approver@example.test", hashed_password="fixture", role="admin")
        session.add(actor)
    async with factory.begin() as session:
        status = await registry_checkpoint.checkpoint_status(session, actor.id)

    waiting = asyncio.Event()

    async def observed_lock(session, *, shared=False):
        waiting.set()
        await lock_registry(session, shared=shared)

    monkeypatch.setattr(registry_checkpoint, "lock_registry", observed_lock)

    async def approve():
        async with factory.begin() as session:
            await registry_checkpoint.approve_checkpoint(
                session,
                actor_id=actor.id,
                expected_revision=status["policy_revision"],
                fingerprint=status["fingerprint"],
                marker=status["native_marker"],
            )

    async with factory.begin() as blocker:
        await lock_registry(blocker)
        task = asyncio.create_task(approve())
        await asyncio.wait_for(waiting.wait(), 5)
        await blocker.execute(update(User).where(User.id == actor.id).values(role="editor"))
    with pytest.raises(HTTPException) as denied:
        await asyncio.wait_for(task, 5)
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_policy_revoke_waits_for_protected_transaction(case):
    from app.modules.n9_access_control.membership_service import replace_group_members
    from app.modules.n9_access_control.schemas import GroupMembersReplace

    factory, _, _, _, _ = case
    await shared.policy(case)
    async with factory.begin() as session:
        actor = User(email="revocation-admin@example.test", hashed_password="fixture", role="admin")
        session.add(actor)
        group = await session.scalar(select(UserGroup))

    entered = asyncio.Event()
    finished = asyncio.Event()

    async def revoke():
        async with factory.begin() as session:
            entered.set()
            await replace_group_members(
                session,
                actor_id=actor.id,
                group_id=group.id,
                data=GroupMembersReplace(expected_revision=group.revision, user_ids=[]),
            )
        finished.set()

    async with factory.begin() as session:
        await require_checkpoint(session, shared.NS)
        task = asyncio.create_task(revoke())
        await asyncio.wait_for(entered.wait(), 5)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(finished.wait(), 0.15)
    await asyncio.wait_for(task, 5)
    assert finished.is_set()
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    assert (await shared.request(case, app)).status_code == 403
    assert calls == []


@pytest.mark.asyncio
async def test_checkpoint_request_latency_against_t23(case, monkeypatch, capsys):
    from app.modules.n9_access_control import permission_gate as current

    baseline_path = (
        Path(__file__).resolve().parents[4]
        / "n9-access-control-bundle/evidence/T23/review-package/new-source"
        / "backend/app/modules/n9_access_control/permission_gate.py"
    )
    spec = importlib.util.spec_from_file_location("n9_t23_benchmark", baseline_path)
    baseline = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, baseline)
    spec.loader.exec_module(baseline)

    factory, user, _, _, engine = case
    await shared.policy(case)
    async with factory.begin() as session:
        for _ in range(11):
            await shared.add_grant(session, user.id)
    app, endpoint, _ = shared.app_fixture()
    shared.bind(app, endpoint)
    adapter = app.state.n9_permission_adapters[endpoint, shared.KEY]
    live_authorize = current.authorize_managed

    async def baseline_resource(request, session, principal):
        resource = await adapter.resolve(request, session, principal)
        return baseline.NativeResource(resource.context, resource.native_allowed)

    baseline_adapter = baseline.ResourceAdapter(
        adapter.module, adapter.entity_type, adapter.operation, baseline_resource
    )
    sql = []
    event.listen(engine.sync_engine, "before_cursor_execute", lambda *args: sql.append(args[2]))
    measurements = {}
    for name, authorize, binding in [
        ("T23", baseline.authorize_managed, baseline_adapter),
        ("T24", live_authorize, adapter),
    ]:
        monkeypatch.setattr(current, "authorize_managed", authorize)
        app.state.n9_permission_adapters[endpoint, shared.KEY] = binding
        durations = []
        counts = []
        for index in range(55):
            sql.clear()
            started = time.perf_counter()
            response = await shared.request(case, app)
            elapsed = (time.perf_counter() - started) * 1000
            assert response.status_code == 200
            if index >= 5:
                durations.append(elapsed)
                counts.append(len(sql))
        p95 = sorted(durations)[math.ceil(0.95 * len(durations)) - 1]
        measurements[name] = p95
        with capsys.disabled():
            print(f"{name}: p95={p95:.3f} ms; SQL counts={sorted(set(counts))}", flush=True)
    with capsys.disabled():
        print(f"p95 change={(measurements['T24'] / measurements['T23'] - 1) * 100:.2f}%", flush=True)
