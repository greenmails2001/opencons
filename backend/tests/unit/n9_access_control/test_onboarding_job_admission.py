"""Queued onboarding rechecks the originating user's admission."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core import demo_projects
from app.core.job_run import JobRun
from app.modules.costs import router as costs
from app.modules.n9_access_control.models import UserPolicy
from app.modules.onboarding import handlers


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [handlers.KIND_LOAD_CWICR, handlers.KIND_INSTALL_DEMO])
async def test_onboarding_stops_after_mode_change(case, monkeypatch, kind):
    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    payload = {"owner_user_id": str(actor.id), "db_id": "fixture", "demo_id": "fixture"}
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))

    load = AsyncMock()
    install = AsyncMock()
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(handlers, "update_progress", AsyncMock())
    monkeypatch.setattr(costs, "load_cwicr_region", load)
    monkeypatch.setattr(demo_projects, "install_demo_project", install)
    handler = handlers.load_cwicr_handler if kind == handlers.KIND_LOAD_CWICR else handlers.install_demo_handler
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await handler(JobRun(id=uuid4(), kind=kind), payload)
    load.assert_not_called()
    install.assert_not_called()


@pytest.mark.asyncio
async def test_demo_revoked_before_commit(case, monkeypatch):
    from sqlalchemy import select
    from app.modules.projects.models import Project

    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)

    async def install(session, _demo_id):
        project = Project(name="Unpublished demo fixture", owner_id=actor.id)
        session.add(project)
        await session.flush()
        async with factory.begin() as other:
            await other.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        return {"project_id": str(project.id)}

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(handlers, "update_progress", AsyncMock())
    monkeypatch.setattr(demo_projects, "install_demo_project", install)
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await handlers.install_demo_handler(
            JobRun(id=uuid4(), kind=handlers.KIND_INSTALL_DEMO),
            {"owner_user_id": str(actor.id), "demo_id": "fixture"},
        )
    async with factory() as session:
        assert await session.scalar(select(Project).where(Project.name == "Unpublished demo fixture")) is None


@pytest.mark.asyncio
async def test_cost_base_revoked_during_download(case, monkeypatch, tmp_path):
    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)

    async def download(_db_id):
        async with factory.begin() as other:
            await other.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        return tmp_path / "fixture.parquet"

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(handlers, "update_progress", AsyncMock())
    monkeypatch.setattr(costs, "_find_cwicr_file", download)
    insert = AsyncMock()
    monkeypatch.setattr(costs, "_process_and_insert_cwicr", insert)
    with pytest.raises(handlers.ProvisioningError, match="Managed operation is not admitted"):
        await handlers.load_cwicr_handler(
            JobRun(id=uuid4(), kind=handlers.KIND_LOAD_CWICR),
            {"owner_user_id": str(actor.id), "db_id": "fixture"},
        )
    insert.assert_not_called()


@pytest.mark.asyncio
async def test_cost_base_revoked_between_import_batches(case, monkeypatch, tmp_path):
    import asyncio
    from tests.unit.test_cwicr_import_flush_bound import _write_parquet

    factory, actor, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    parquet = tmp_path / "fixture.parquet"
    _write_parquet(parquet, 4)
    loop = asyncio.get_running_loop()
    inserted = []

    async def revoke():
        async with factory.begin() as other:
            await other.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))

    def record(_url, rows):
        inserted.extend(rows)
        asyncio.run_coroutine_threadsafe(revoke(), loop).result()
        return len(rows)

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(handlers, "update_progress", AsyncMock())
    monkeypatch.setattr(costs, "_find_cwicr_file", AsyncMock(return_value=parquet))
    monkeypatch.setattr(costs, "_INSERT_FLUSH_ROWS", 2)
    monkeypatch.setattr(costs, "_pg_bulk_insert_cost_rows", record)
    with pytest.raises(handlers.ProvisioningError, match="Managed operation is not admitted"):
        await handlers.load_cwicr_handler(
            JobRun(id=uuid4(), kind=handlers.KIND_LOAD_CWICR),
            {"owner_user_id": str(actor.id), "db_id": "fixture"},
        )
    assert len(inserted) == 2
