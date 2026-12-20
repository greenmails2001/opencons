"""User-origin workers recheck the persisted actor before deferred work."""

from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core.job_run import JobRun
from app.core.permissions import Role
from app.modules.costs import pricelist_jobs
from app.modules.costs.models import CostCatalog
from app.modules.n9_access_control.models import UserPolicy
from app.modules.photos import jobs as photo_jobs


async def switch_mode(factory, actor_id):
    async with factory.begin() as session:
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor_id).values(mode="MANAGED"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [pricelist_jobs.PREVIEW_KIND, pricelist_jobs.IMPORT_KIND, photo_jobs.JOB_AI,
     photo_jobs.JOB_EXPORT, photo_jobs.JOB_BACKFILL],
)
async def test_workers_refuse_managed_before_opening_resources(case, monkeypatch, kind):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("costs", {"costs.create": Role.EDITOR})
    registry.register_module_permissions(
        "photos", {"photos.ai.run": Role.EDITOR, "photos.export": Role.VIEWER, "photos.admin.backfill": Role.ADMIN}
    )
    await shared.policy(case, mode="MANAGED", group=False)
    monkeypatch.setattr(database, "async_session_factory", factory)
    blocked = AsyncMock(side_effect=AssertionError("Deferred work called after refusal"))
    monkeypatch.setattr(pricelist_jobs, "_opened", blocked)
    monkeypatch.setattr(photo_jobs, "PhotosService", blocked)
    monkeypatch.setattr(photo_jobs, "update_progress", AsyncMock())
    handlers = {
        pricelist_jobs.PREVIEW_KIND: pricelist_jobs.run_preview_job,
        pricelist_jobs.IMPORT_KIND: pricelist_jobs.run_import_job,
        photo_jobs.JOB_AI: photo_jobs.ai_analyze_handler,
        photo_jobs.JOB_EXPORT: photo_jobs.export_zip_handler,
        photo_jobs.JOB_BACKFILL: photo_jobs.backfill_handler,
    }
    payload = {
        "owner_user_id": str(actor.id),
        "storage_key": f"{pricelist_jobs._owner_prefix(str(actor.id))}fixture.xml",
        "requested_by": str(actor.id),
        "user_id": str(actor.id),
        "project_id": str(project.id),
        "photo_id": str(uuid4()),
    }
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await handlers[kind](JobRun(id=uuid4(), kind=kind), payload)
    blocked.assert_not_called()


@pytest.mark.asyncio
async def test_pricelist_import_stops_after_upload_opens(case, monkeypatch):
    factory, actor, _, registry, _ = case
    registry.register_module_permissions("costs", {"costs.create": Role.EDITOR})
    await shared.policy(case, mode="LEGACY", group=False)
    monkeypatch.setattr(database, "async_session_factory", factory)

    @asynccontextmanager
    async def opened(_key):
        await switch_mode(factory, actor.id)
        yield object()

    monkeypatch.setattr(pricelist_jobs, "_opened", opened)
    monkeypatch.setattr(pricelist_jobs, "plan_upload", lambda *_: object())
    import_list = AsyncMock()
    monkeypatch.setattr(pricelist_jobs, "import_list", import_list)
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await pricelist_jobs.run_import_job(
            JobRun(id=uuid4(), kind=pricelist_jobs.IMPORT_KIND),
            {"owner_user_id": str(actor.id), "storage_key": f"{pricelist_jobs._owner_prefix(str(actor.id))}fixture.xml"},
        )
    import_list.assert_not_called()


@pytest.mark.asyncio
async def test_pricelist_revocation_discards_staged_catalogue(case, monkeypatch):
    factory, actor, _, registry, _ = case
    registry.register_module_permissions("costs", {"costs.create": Role.EDITOR})
    await shared.policy(case, mode="LEGACY", group=False)
    monkeypatch.setattr(database, "async_session_factory", factory)
    path = Path(__file__).resolve().parents[2] / "fixtures" / "pricelists" / "toscana_firenze_2025.xml"
    name = f"Fixture {uuid4()}"

    @asynccontextmanager
    async def opened(_key):
        with path.open("rb") as stream:
            yield stream

    async def report(_progress):
        await switch_mode(factory, actor.id)

    monkeypatch.setattr(pricelist_jobs, "_opened", opened)
    monkeypatch.setattr(pricelist_jobs._Progress, "report", report)
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await pricelist_jobs.run_import_job(
            JobRun(id=uuid4(), kind=pricelist_jobs.IMPORT_KIND),
            {
                "owner_user_id": str(actor.id),
                "storage_key": f"{pricelist_jobs._owner_prefix(str(actor.id))}fixture.xml",
                "file_name": path.name,
                "catalog_name": name,
            },
        )

    async with factory() as session:
        assert await session.scalar(select(CostCatalog.id).where(CostCatalog.name == name)) is None


@pytest.mark.asyncio
async def test_photo_export_stops_before_archive_publication(case, monkeypatch):
    from app.core import storage

    factory, actor, project, registry, _ = case
    registry.register_module_permissions("photos", {"photos.export": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(photo_jobs, "update_progress", AsyncMock())
    monkeypatch.setattr(photo_jobs.PhotosService, "export_photos", AsyncMock(return_value=[]))

    async def build_archive(*_args):
        await switch_mode(factory, actor.id)
        return {}

    monkeypatch.setattr(photo_jobs.PhotosService, "build_export_zip", build_archive)
    get_storage = AsyncMock()
    monkeypatch.setattr(storage, "get_storage_backend", get_storage)
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await photo_jobs.export_zip_handler(
            JobRun(id=uuid4(), kind=photo_jobs.JOB_EXPORT),
            {"requested_by": str(actor.id), "project_id": str(project.id)},
        )
    get_storage.assert_not_called()


@pytest.mark.asyncio
async def test_photo_ai_refuses_publication_after_provider_returns(case, monkeypatch, tmp_path):
    from PIL import Image

    from app.modules.documents.models import ProjectPhoto
    from app.modules.photos import service as photos
    from app.modules.photos.models import PhotoAISuggestion

    factory, actor, project, registry, _ = case
    registry.register_module_permissions("photos", {"photos.ai.run": Role.EDITOR})
    await shared.policy(case, mode="LEGACY", group=False)
    path = tmp_path / "fixture.jpg"
    Image.new("RGB", (8, 8)).save(path)
    async with factory.begin() as session:
        photo = ProjectPhoto(project_id=project.id, filename=path.name, file_path=str(path))
        session.add(photo)

    async def provider(*_):
        await switch_mode(factory, actor.id)
        return '{"suggestions":[{"kind":"category","payload":{"category":"site"},"confidence":0.9}]}', "fixture", "fixture"

    caller = AsyncMock(side_effect=provider)
    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(photo_jobs, "update_progress", AsyncMock())
    monkeypatch.setattr(photos, "resolve_photo_file", lambda _: path)
    monkeypatch.setattr(photos, "_default_ai_caller", caller)
    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await photo_jobs.ai_analyze_handler(
            JobRun(id=uuid4(), kind=photo_jobs.JOB_AI),
            {"photo_id": str(photo.id), "user_id": str(actor.id), "kinds": sorted(photos.AI_KINDS)},
        )
    caller.assert_awaited_once()
    async with factory() as session:
        assert await session.scalar(select(PhotoAISuggestion).where(PhotoAISuggestion.photo_id == photo.id)) is None
