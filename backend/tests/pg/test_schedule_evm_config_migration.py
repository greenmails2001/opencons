"""Exercise the EVM configuration revision against legacy rows on isolated PostgreSQL."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app.modules.projects.models import Project
from app.modules.schedule.models import Activity, Schedule
from app.modules.schedule.progress_models import ProgressStep
from app.modules.users.models import User
from tests._pg import transactional_session


def _load_migration():
    revision = "vits03_evm_config"
    path = Path(__file__).resolve().parents[2] / "alembic" / "versions" / f"{revision}.py"
    spec = importlib.util.spec_from_file_location(revision, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migrate(connection, direction):
    with Operations.context(MigrationContext.configure(connection)):
        direction()


@pytest.mark.asyncio
async def test_upgrade_preserves_legacy_methods_and_milestones_and_adds_constraints():
    revision = _load_migration()
    async with transactional_session() as session:
        user = User(email=f"migration-{uuid.uuid4()}@example.test", full_name="Planner", hashed_password="x")
        session.add(user)
        await session.flush()
        project = Project(name="Riverside Clinic", owner_id=user.id)
        session.add(project)
        await session.flush()
        schedule = Schedule(project_id=project.id, name="Contract programme")
        session.add(schedule)
        await session.flush()
        today = date.today()
        activities = {
            method: Activity(
                schedule_id=schedule.id,
                name=method,
                start_date=(today - timedelta(days=2)).isoformat(),
                end_date=today.isoformat(),
                evm_method=method,
                evm_completed_on=today if method == "zero_hundred" else None,
            )
            for method in ("linear", "milestone", "zero_hundred")
        }
        session.add_all(activities.values())
        await session.flush()
        session.add(ProgressStep(activity_id=activities["milestone"].id, name="Accepted", is_milestone=True))
        await session.flush()

        connection = await session.connection()
        await connection.run_sync(_migrate, revision.downgrade)
        await connection.run_sync(_migrate, revision.upgrade)
        await connection.run_sync(_migrate, revision.upgrade)

        rows = (
            await connection.execute(
                sa.select(Activity.evm_method, Activity.evm_inherit, Activity.evm_completed_on, Activity.evm_wbs_method)
            )
        ).all()
        expected = {(method, False, today if method == "zero_hundred" else None, None) for method in activities}
        assert set(rows) == expected
        steps = (await connection.execute(sa.select(ProgressStep.is_milestone, ProgressStep.evm_only))).all()
        assert steps == [(True, False)]

        with pytest.raises(IntegrityError, match="ck_schedule_activity_evm_wbs_method"):
            async with session.begin_nested():
                await session.execute(
                    sa.update(Activity).where(Activity.id == activities["linear"].id).values(evm_wbs_method="milestone")
                )
        with pytest.raises(IntegrityError, match="ck_sched_step_evm_only_milestone"):
            async with session.begin_nested():
                await session.execute(sa.update(ProgressStep).values(is_milestone=False, evm_only=True))
