"""Queued BOQ jobs recheck persisted actor authority before invoking import."""

from uuid import uuid4

import pytest
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core.job_run import JobRun
from app.core.permissions import Role
from app.modules.boq import import_jobs, router
from app.modules.boq.importers import REGISTERED_IMPORTERS
from app.modules.boq.models import BOQ
from app.modules.users.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["LEGACY", "MANAGED", "demoted"])
async def test_worker_checks_live_authority_before_import(case, mode, monkeypatch, tmp_path):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("boq", {"boq.import": Role.EDITOR})
    async with factory.begin() as session:
        bill = BOQ(project_id=project.id, name="Fixture")
        session.add(bill)
    await shared.policy(case, mode="MANAGED" if mode == "MANAGED" else "LEGACY", group=False)
    if mode == "demoted":
        async with factory.begin() as session:
            await session.execute(update(User).where(User.id == actor.id).values(role="viewer"))

    calls = []

    async def capture_import(*args, **kwargs):
        calls.append(kwargs["actor_id"])
        return {}

    async def no_progress(*args):
        return None

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(router, "_run_native_import", capture_import)
    monkeypatch.setattr(import_jobs, "_report_phase", no_progress)
    monkeypatch.setattr(import_jobs, "_upload_dir", lambda: tmp_path)
    upload = import_jobs._write_upload(b"fixture")
    payload = {
        "boq_id": str(bill.id),
        "owner_user_id": str(actor.id),
        "upload": upload,
        "format_id": REGISTERED_IMPORTERS[0].format_id,
    }
    job = JobRun(id=uuid4(), kind=import_jobs.JOB_KIND)
    if mode == "LEGACY":
        await import_jobs.run_boq_import_job(job, payload)
        assert calls == [actor.id]
    else:
        with pytest.raises(import_jobs.ImportRejectedError):
            await import_jobs.run_boq_import_job(job, payload)
        assert calls == []
    assert not (tmp_path / upload).exists()
