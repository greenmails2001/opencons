"""Exercise Full EVM period-close constraints on a disposable PostgreSQL database."""

from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from app.modules.full_evm.models import EVMBaseline, EVMMeasure
from app.modules.full_evm.period_close_models import EVMPeriodClose
from tests._pg import transactional_session


def _revision():
    path = Path(__file__).resolve().parents[2] / "alembic/versions/vits04_evm_period_close.py"
    spec = spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _run(connection, operation):
    with Operations.context(MigrationContext.configure(connection)):
        operation()


@pytest.mark.asyncio
@pytest.mark.parametrize("via_migration", [False, True], ids=["metadata", "alembic"])
async def test_close_guards_preserve_source_and_workflow(via_migration):
    async with transactional_session() as session:
        connection = await session.connection()
        if via_migration:
            revision = _revision()
            await connection.run_sync(_run, revision.downgrade)
            await connection.run_sync(_run, revision.upgrade)
            await connection.run_sync(_run, revision.upgrade)

        now = datetime.now(UTC)
        project_id, preparer, approver = uuid4(), uuid4(), uuid4()
        baseline = EVMBaseline(project_id=project_id, name="Approved curve", status="approved", bac=500, currency="USD")
        session.add(baseline)
        await session.flush()
        measure = EVMMeasure(
            baseline_id=baseline.id,
            project_id=project_id,
            data_date=(now - timedelta(days=1)).date(),
            currency=baseline.currency,
            source="manual",
            pv=200,
            ev=180,
            ac=175,
            bac=baseline.bac,
            spi="0.900000",
            cpi="1.028571",
            validation_status="passed",
        )
        session.add(measure)
        await session.flush()

        row = {
            field: getattr(measure, field)
            for field in (
                "project_id",
                "baseline_id",
                "data_date",
                "currency",
                "source",
                "pv",
                "ev",
                "ac",
                "bac",
                "spi",
                "cpi",
            )
        } | {
            "measure_id": measure.id,
            "baseline_name": baseline.name,
            "ac_reference": "Monthly cost ledger",
            "requested_by": preparer,
            "requested_at": now,
            "status": "submitted",
        }

        async def rejected(statement, match):
            with pytest.raises(IntegrityError, match=match):
                async with connection.begin_nested():
                    await connection.execute(statement)

        await rejected(insert(EVMPeriodClose).values(row | {"project_id": uuid4()}), "approved project baseline")
        await rejected(insert(EVMPeriodClose).values(row | {"ac": 550}), "match its source measurement")
        await rejected(insert(EVMPeriodClose).values(row | {"ac_reference": "\t\n"}), "source reference is required")
        await rejected(
            insert(EVMPeriodClose).values(row | {"data_date": (now + timedelta(days=1)).date()}),
            "future Full EVM data date",
        )
        await connection.execute(
            update(EVMMeasure).where(EVMMeasure.id == measure.id).values(validation_status="pending")
        )
        await rejected(insert(EVMPeriodClose).values(row), "match its source measurement")
        await connection.execute(
            update(EVMMeasure).where(EVMMeasure.id == measure.id).values(validation_status="passed")
        )
        await rejected(
            insert(EVMPeriodClose).values(row | {"status": "closed", "approved_at": now, "approved_by": approver}),
            "must start as submitted",
        )
        request_id = (
            await connection.execute(insert(EVMPeriodClose).values(row).returning(EVMPeriodClose.id))
        ).scalar_one()
        request = update(EVMPeriodClose).where(EVMPeriodClose.id == request_id)
        await rejected(insert(EVMPeriodClose).values(row), "uq_full_evm_period_close_active_date")
        await rejected(update(EVMMeasure).where(EVMMeasure.id == measure.id).values(ac=176), "Measurement is pinned")
        await rejected(delete(EVMMeasure).where(EVMMeasure.id == measure.id), "Measurement is pinned")
        await rejected(request.values(status="closed", approved_by=preparer, approved_at=now), "period_close_lifecycle")
        await rejected(
            request.values(status="closed", approved_by=approver, approved_at=now, ac=990),
            "evidence is immutable",
        )
        await connection.execute(update(EVMBaseline).where(EVMBaseline.id == baseline.id).values(status="superseded"))
        await rejected(request.values(status="closed", approved_by=approver, approved_at=now), "no longer approved")
        await rejected(
            request.values(status="rejected", rejected_by=approver, rejected_at=now, rejection_reason="\t"),
            "rejection reason is required",
        )
        await connection.execute(
            request.values(
                status="rejected", rejected_by=approver, rejected_at=now, rejection_reason="Needs reconciliation"
            )
        )
        await connection.execute(update(EVMMeasure).where(EVMMeasure.id == measure.id).values(ac=176))
        await connection.execute(update(EVMBaseline).where(EVMBaseline.id == baseline.id).values(status="approved"))
        current_id = (
            await connection.execute(insert(EVMPeriodClose).values(row | {"ac": 176}).returning(EVMPeriodClose.id))
        ).scalar_one()
        decided = update(EVMPeriodClose).where(EVMPeriodClose.id == current_id)
        await connection.execute(decided.values(status="closed", approved_by=approver, approved_at=now))
        await rejected(decided.values(status="submitted"), "Only a submitted")
        await rejected(delete(EVMPeriodClose).where(EVMPeriodClose.id == current_id), "cannot be deleted")
        await rejected(delete(EVMPeriodClose).where(EVMPeriodClose.id == request_id), "cannot be deleted")
        assert set((await connection.scalars(select(EVMPeriodClose.status))).all()) == {"closed", "rejected"}
