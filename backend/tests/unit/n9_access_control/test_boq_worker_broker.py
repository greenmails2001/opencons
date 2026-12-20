"""Exercise the Compose worker entry point with disposable PostgreSQL and Redis."""

import asyncio
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from celery import Celery
from sqlalchemy import func, select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core.job_run import JobRun
from app.modules.boq.import_jobs import JOB_KIND
from app.modules.boq.models import BOQ, Position
from app.modules.closeout.models import CloseoutPackage
from app.modules.design.models import DesignJob
from app.modules.finance.connector_models import AccountingConnectorConfig, SyncLog
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.models import UserPolicy
from app.modules.onboarding.handlers import KIND_INSTALL_DEMO, KIND_LOAD_CWICR
from app.modules.pipelines.models import Pipeline, PipelineNodeState, PipelineRun
from app.modules.users.models import User


@pytest.mark.asyncio
async def test_broker_worker_rechecks_deferred_authority(case, tmp_path):
    broker = os.getenv("N9_TEST_WORKER_BROKER")
    if not broker:
        pytest.skip("N9_TEST_WORKER_BROKER must point to disposable Redis")
    factory, actor, project, _, engine = case
    await shared.policy(case, mode="LEGACY", group=False)
    data_dir = tmp_path / "data"
    upload_dir = data_dir / "uploads" / "boq_imports"
    upload_dir.mkdir(parents=True)
    queue = f"n9-fixture-{uuid4().hex}"
    env = {
        **os.environ,
        "DATABASE_URL": engine.url.render_as_string(hide_password=False),
        "DATABASE_SYNC_URL": "",
        "OE_CELERY_BROKER_URL": broker,
        "OE_CELERY_RESULT_BACKEND": broker,
        "OE_DATA_DIR": str(data_dir),
        "STORAGE_BACKEND": "local",
    }
    celery = Celery(broker=broker, backend=broker)
    jobs = {}
    async with factory.begin() as session:
        for mode in ("legacy", "demoted", "managed"):
            bill = BOQ(project_id=project.id, name=mode)
            session.add(bill)
            await session.flush()
            upload = upload_dir / f"{uuid4().hex}.upload"
            upload.write_bytes(b"Code,Description,Unit,Quantity,Unit Price\n01,Fixture concrete,m3,2,5\n")
            job = JobRun(
                kind=JOB_KIND,
                payload_jsonb={
                    "owner_user_id": str(actor.id),
                    "boq_id": str(bill.id),
                    "upload": upload.name,
                    "file_name": "fixture.csv",
                    "format_id": "excel",
                },
            )
            session.add(job)
            await session.flush()
            jobs[mode] = (job.id, bill.id, upload)
        connector_jobs = {}
        session.add(Invoice(
            project_id=project.id, invoice_direction="payable", invoice_number="Fixture-001",
            invoice_date="2026-01-02", currency_code="EUR",
        ))
        for mode in ("legacy", "managed"):
            config = AccountingConnectorConfig(
                project_id=project.id, name=mode, connector_type="file_csv", direction="push",
                is_active=True, auto_push=True, auto_push_events=["invoice.paid"], created_by=actor.id,
                settings_={"out_prefix": f"fixture-finance/{mode}"},
            )
            session.add(config)
            await session.flush()
            job = JobRun(
                kind="finance.connector_sync",
                payload_jsonb={
                    "config_id": str(config.id),
                    "event_project_id": str(project.id),
                    "triggered_by_event": "invoice.paid",
                },
            )
            session.add(job)
            await session.flush()
            connector_jobs[mode] = job.id

        graph = {"nodes": [{"id": "trigger", "type": "trigger.manual"}], "edges": []}
        pipeline = Pipeline(name="Fixture", project_id=project.id, created_by=actor.id, graph=graph)
        package = CloseoutPackage(project_id=project.id)
        session.add_all([pipeline, package])
        await session.flush()
        pipeline_jobs = {}
        for mode in ("legacy", "managed"):
            run = PipelineRun(
                pipeline_id=pipeline.id, project_id=project.id, created_by=actor.id,
                graph_snapshot=graph, trigger={"type": "manual"},
            )
            session.add(run)
            await session.flush()
            job = JobRun(kind="pipeline.run", payload_jsonb={"run_id": str(run.id)})
            session.add(job)
            await session.flush()
            run.job_run_id = job.id
            pipeline_jobs[mode] = (job.id, run.id)
        refused_jobs = [
            JobRun(kind=kind, payload_jsonb={field: "fixture", "owner_user_id": str(actor.id)})
            for kind, field in ((KIND_LOAD_CWICR, "db_id"), (KIND_INSTALL_DEMO, "demo_id"))
        ]
        refused_jobs.append(JobRun(
            kind="closeout.build", payload_jsonb={"package_id": str(package.id), "requested_by": str(actor.id)},
        ))
        session.add_all(refused_jobs)
        design_job = DesignJob(project_id=project.id, user_id=actor.id, brief_version=1)
        session.add(design_job)
        await session.flush()
        design_dispatch = JobRun(kind="design.generate", payload_jsonb={"design_job_id": str(design_job.id)})
        session.add(design_dispatch)
        await session.flush()
        refused_ids = [job.id for job in refused_jobs]

    logfile = tmp_path / "worker.log"
    with logfile.open("w") as log:
        worker = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "celery", "-A", "app.core.jobs", "worker", "--loglevel=info",
            "--pool=prefork", "--concurrency=1", "--queues", queue,
            stdout=log, stderr=subprocess.STDOUT, env=env,
        )

        async def dispatch(job_id):
            await asyncio.to_thread(celery.send_task, "oe.dispatch_job", args=[str(job_id)], queue=queue)
            async with asyncio.timeout(60):
                while True:
                    async with factory() as session:
                        row = await session.get(JobRun, job_id)
                        if row.status in ("success", "failed"):
                            return row
                    assert worker.returncode is None, logfile.read_text()
                    await asyncio.sleep(0.15)

        try:
            for mode, (job_id, bill_id, upload) in jobs.items():
                async with factory.begin() as session:
                    role = "viewer" if mode == "demoted" else "editor"
                    await session.execute(update(User).where(User.id == actor.id).values(role=role))
                    if mode == "managed":
                        await session.execute(
                            update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED")
                        )

                job = await dispatch(job_id)
                async with factory() as session:
                    count = await session.scalar(
                        select(func.count()).select_from(Position).where(Position.boq_id == bill_id)
                    )

                if mode == "legacy":
                    assert job.status == "success", job.error_jsonb
                    assert count == 1
                    report = job.result_jsonb["validation_report"]
                    assert report and report["status"] != "unsupported"
                else:
                    assert job.status == "failed"
                    expected = {
                        "demoted": "Missing permission: boq.import",
                        "managed": "Managed operation is not admitted",
                    }[mode]
                    assert expected in job.error_jsonb["message"]
                    assert count == 0
                assert not upload.exists()

            for mode, job_id in connector_jobs.items():
                async with factory.begin() as session:
                    await session.execute(update(User).where(User.id == actor.id).values(role="manager"))
                    await session.execute(
                        update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode=mode.upper())
                    )
                job = await dispatch(job_id)
                async with factory() as session:
                    sync = await session.scalar(select(SyncLog).where(SyncLog.job_run_id == job_id))
                exports = list((data_dir / "fixture-finance" / mode).rglob("*.csv"))
                if mode == "legacy":
                    assert job.status == "success", job.error_jsonb
                    assert sync is not None and sync.records_out == 1
                    assert len(exports) == 1 and "Fixture-001" in exports[0].read_text()
                else:
                    assert job.status == "failed"
                    assert "Managed operation is not admitted" in job.error_jsonb["message"]
                    assert sync is None
                    assert exports == []

            for mode, (job_id, run_id) in pipeline_jobs.items():
                async with factory.begin() as session:
                    await session.execute(
                        update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode=mode.upper())
                    )
                job = await dispatch(job_id)
                async with factory() as session:
                    node = await session.scalar(select(PipelineNodeState).where(PipelineNodeState.run_id == run_id))
                if mode == "legacy":
                    assert job.status == "success", job.error_jsonb
                    assert node is not None and node.status == "done"
                else:
                    assert job.status == "failed", job.error_jsonb
                    assert "Managed operation is not admitted" in job.error_jsonb["message"]
                    assert node is None

            for job_id in refused_ids:
                job = await dispatch(job_id)
                assert job.status == "failed", job.result_jsonb
                assert "Managed operation is not admitted" in job.error_jsonb["message"]
            design_result = await dispatch(design_dispatch.id)
            assert design_result.status == "success", design_result.error_jsonb
            async with factory() as session:
                persisted_package = await session.get(CloseoutPackage, package.id)
                assert persisted_package.package_key is None
                design_state = await session.get(DesignJob, design_job.id)
                assert design_state.status == "failed"
                assert design_state.error == "Managed operation is not admitted"
                assert design_state.slot is None and design_state.revision_id is None
        finally:
            if worker.returncode is None:
                worker.terminate()
                try:
                    await asyncio.wait_for(worker.wait(), timeout=8)
                except TimeoutError:
                    worker.kill()
                    await worker.wait()
            celery.close()
