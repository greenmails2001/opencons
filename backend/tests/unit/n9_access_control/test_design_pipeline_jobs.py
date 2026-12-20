"""Verify the authorization boundaries of queued design and pipeline runs."""

import asyncio
import os
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core.pipeline.executor import _run_pipeline_job
from app.core.pipeline.registry import register_node
from app.modules.collaboration_locks.service import CollabLockService
from app.modules.design import jobs
from app.modules.design.brief_models import DesignBrief
from app.modules.design.models import DesignJob, DesignRevision
from app.modules.n9_access_control.models import UserPolicy
from app.modules.pipelines.models import Pipeline, PipelineNodeState, PipelineRun


@pytest.mark.asyncio
async def test_queued_design_stops_before_cli_on_mode_change(case, monkeypatch, tmp_path):
    factory, user, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        job = DesignJob(project_id=project.id, user_id=user.id, brief_version=1)
        session.add(job)
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED"))

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(jobs, "cli_state", lambda: (tmp_path / "fixture-ddc", ""))
    spawn = AsyncMock()
    monkeypatch.setattr(jobs, "spawn_process", spawn)
    await jobs.run_job(job.id)
    spawn.assert_not_called()
    async with factory() as session:
        row = await session.get(DesignJob, job.id)
        assert row.status == "failed"
        assert row.error == "Managed operation is not admitted"
        assert row.slot is None
        assert row.revision_id is None


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "posix", reason="Fixture executable uses a POSIX shell")
async def test_running_design_terminates_process_after_mode_change(case, monkeypatch, tmp_path):
    factory, user, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    monkeypatch.setattr(database, "async_session_factory", factory)
    async with factory.begin() as session:
        lock = await CollabLockService(session).acquire(
            entity_type="project", entity_id=project.id, user_id=user.id, ttl_seconds=60
        )
        session.add(DesignBrief(project_id=project.id, version=1, document={"version": 1}, updated_by=user.id))
        job = DesignJob(project_id=project.id, user_id=user.id, brief_version=1, lock_id=lock.id)
        session.add(job)

    executable = tmp_path / "fixture-ddc"
    executable.write_text("#!/bin/sh\nexec sleep 30\n")
    executable.chmod(0o700)
    monkeypatch.setattr(jobs, "cli_state", lambda: (executable, None))
    spawn = jobs.spawn_process
    started = asyncio.Event()
    children = []

    async def capture_spawn(*args, **kwargs):
        proc = await spawn(*args, **kwargs)
        children.append(proc)
        started.set()
        return proc

    monkeypatch.setattr(jobs, "spawn_process", capture_spawn)
    task = asyncio.create_task(jobs.run_job(job.id, tick=0.1))
    try:
        await asyncio.wait_for(started.wait(), timeout=10)
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED"))
        await asyncio.wait_for(task, timeout=10)
        assert len(children) == 1
        assert children[0].returncode is not None
        async with factory() as session:
            row = await session.get(DesignJob, job.id)
            assert row.status == "failed"
            assert row.error == "Managed operation is not admitted"
            assert row.slot is None and row.revision_id is None
            assert await session.scalar(select(DesignRevision.id).where(DesignRevision.project_id == project.id)) is None
            assert await CollabLockService(session).get_for_entity(entity_type="project", entity_id=project.id) is None
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        for child in children:
            if child.returncode is None:
                child.kill()
                await child.wait()


@pytest.mark.asyncio
async def test_pipeline_stops_dispatch_after_committed_mode_change(case):
    factory, user, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)

    async def switch_mode(_ctx):
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED"))
        return {"ok": True}

    next_runner = AsyncMock()
    for name, runner in (("test.n9_mode_change", switch_mode), ("test.n9_next_operation", next_runner)):
        register_node(type=name, module="oe_pipelines", category="transform", label=name, description=name, runner=runner)
    graph = {
        "nodes": [{"id": "first", "type": "test.n9_mode_change"},
                  {"id": "next", "type": "test.n9_next_operation"}],
        "edges": [{"id": "edge", "source": "first", "target": "next"}],
    }
    async with factory.begin() as session:
        pipeline = Pipeline(name="Fixture", project_id=project.id, created_by=user.id, graph=graph)
        session.add(pipeline)
        await session.flush()
        run = PipelineRun(
            pipeline_id=pipeline.id, project_id=project.id, created_by=user.id,
            graph_snapshot=graph, trigger={"type": "manual"},
        )
        session.add(run)

    result = await _run_pipeline_job(None, {"run_id": str(run.id)}, session_factory=factory)
    assert result["statuses"] == {"first": "done", "next": "error"}
    next_runner.assert_not_called()
    async with factory() as session:
        error = await session.scalar(
            select(PipelineNodeState.error).where(PipelineNodeState.run_id == run.id, PipelineNodeState.node_id == "next")
        )
        assert "Managed operation is not admitted" in error
