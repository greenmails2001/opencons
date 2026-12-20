# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Measured commissioning reports and their revision workflow."""

from __future__ import annotations

import operator
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from app.modules.quality_concept.errors import QualityConceptError, conflict, forbidden
from app.modules.quality_concept.models import CommissioningStageDef, StageProgress, StageTestReport

if TYPE_CHECKING:
    from app.modules.quality_concept.service import QualityConceptService

_COMPARATORS = {"lt": operator.lt, "lte": operator.le, "gt": operator.gt, "gte": operator.ge, "eq": operator.eq}
_STAGE_TYPES = {
    "fat": "fat",
    "factory_test": "fat",
    "sat": "sat",
    "functional_test": "sat",
    "sit": "sit",
    "ist": "sit",
    "integrated_systems_test": "sit",
}


def test_phase(code: str) -> str | None:
    return _STAGE_TYPES.get(code.casefold())


def check_measurements(criteria: list[dict[str, Any]], measurements: dict[str, str], *, complete: bool) -> str | None:
    limits = {criterion["key"]: criterion for criterion in criteria}
    if set(measurements) - limits.keys() or (complete and limits.keys() - set(measurements)):
        raise QualityConceptError("measurement_fields_mismatch")
    if not complete:
        return None
    return (
        "passed"
        if all(
            _COMPARATORS[limits[key]["operator"]](Decimal(value), Decimal(limits[key]["limit"]))
            for key, value in measurements.items()
        )
        else "failed"
    )


class StageTestService:
    def __init__(self, quality: QualityConceptService) -> None:
        self.quality = quality
        self.session = quality.session

    async def stage(self, row: StageProgress) -> CommissioningStageDef:
        stages = await self.quality.repo.list(CommissioningStageDef, row.project_id, code=row.stage_code)
        if not stages:
            raise conflict("stage_definition_missing")
        return stages[0]

    async def criteria(self, row: StageProgress, stage: CommissioningStageDef) -> tuple[str, list[dict[str, Any]]]:
        system = await self.quality._require_system(row.project_id, row.system_id)
        equipment_type = system.system_type
        return equipment_type, (stage.measurement_schemas or {}).get(equipment_type, [])

    async def latest(self, progress_id: uuid.UUID) -> StageTestReport | None:
        stmt = (
            select(StageTestReport)
            .where(StageTestReport.stage_progress_id == progress_id)
            .order_by(StageTestReport.revision_no.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def history(self, progress_id: uuid.UUID) -> list[StageTestReport]:
        stmt = (
            select(StageTestReport)
            .where(StageTestReport.stage_progress_id == progress_id)
            .order_by(StageTestReport.revision_no.desc())
        )
        return list((await self.session.execute(stmt)).scalars())

    async def approval_required(self, row: StageProgress, stage: CommissioningStageDef) -> bool:
        if not stage.measurement_schemas:
            return await self.latest(row.id) is not None
        _, criteria = await self.criteria(row, stage)
        return bool(criteria) or await self.latest(row.id) is not None

    async def require_release(self, row: StageProgress, stage: CommissioningStageDef) -> None:
        report = await self.latest(row.id)
        if await self.approval_required(row, stage) and (report is None or report.state != "approved"):
            raise conflict("test_report_approval_required")

    async def assert_sat(self, row: StageProgress) -> None:
        if not await self.sat_released(row):
            raise conflict("sat_release_required")

    async def sat_released(self, row: StageProgress) -> bool:
        if test_phase(row.stage_code) != "sit":
            return True
        candidates = await self.quality.repo.list(StageProgress, row.project_id, system_id=row.system_id)
        sats = [candidate for candidate in candidates if test_phase(candidate.stage_code) == "sat"]
        if not sats or any(candidate.state != "released" for candidate in sats):
            return False
        measured_sit = await self.approval_required(row, await self.stage(row))
        for sat in sats:
            report = await self.latest(sat.id)
            if report is not None:
                if (report.state, report.verdict) != ("approved", "passed"):
                    return False
            elif measured_sit or await self.approval_required(sat, await self.stage(sat)):
                return False
        return True

    async def draft(self, row: StageProgress, measurements: dict[str, Decimal], actor: uuid.UUID) -> StageTestReport:
        stage = await self.stage(row)
        await self.assert_sat(row)
        if row.state != "in_test":
            raise conflict("invalid_transition")
        current = await self.latest(row.id)
        values = {key: str(value) for key, value in measurements.items()}
        if current:
            if current.state != "draft" or current.created_by != actor:
                raise conflict("test_report_not_editable")
            check_measurements(current.criteria, values, complete=False)
            current.measurements = values
            await self.session.flush()
            return current
        equipment_type, criteria = await self.criteria(row, stage)
        if not criteria:
            raise conflict("test_report_schema_missing")
        check_measurements(criteria, values, complete=False)
        return await self.quality.repo.add(
            StageTestReport(
                stage_progress_id=row.id,
                revision_no=1,
                equipment_type=equipment_type,
                criteria=criteria,
                measurements=values,
                created_by=actor,
            )
        )

    @staticmethod
    def can_review(stage: CommissioningStageDef, actor: uuid.UUID, author: uuid.UUID) -> bool:
        return str(actor) in (stage.release_user_ids or []) and actor != author

    async def act(self, row: StageProgress, data: Any, actor: uuid.UUID) -> StageTestReport:
        stage = await self.stage(row)
        current = await self.latest(row.id)
        if current is None:
            raise conflict("test_report_schema_missing")
        if data.action == "revise":
            return await self._revise(row, stage, current, actor)
        if data.action == "submit":
            if current.state != "draft" or current.created_by != actor or row.state != "in_test":
                raise conflict("invalid_transition")
            await self.assert_sat(row)
            verdict = check_measurements(current.criteria, current.measurements, complete=True)
            if verdict == "failed":
                current.ncr_id = await self.quality.register_stage_failure(row, data.severity, "", actor)
            current.verdict = verdict
            current.state = "submitted"
        else:
            if not self.can_review(stage, actor, current.created_by):
                raise forbidden("test_independent_qa_required")
            if data.action == "review":
                if current.state != "submitted":
                    raise conflict("invalid_transition")
                current.state = "reviewed"
                current.reviewed_by = actor
            else:
                if current.state != "reviewed" or current.verdict != "passed" or actor == current.reviewed_by:
                    raise conflict("test_report_approval_required")
                await self.assert_sat(row)
                current.state = "approved"
                current.approved_by = actor
                await self.session.flush()
                await self.quality.record_result(
                    row.project_id,
                    row.id,
                    SimpleNamespace(result="pass"),
                    actor,
                    report_approval=True,
                )
        await self.session.flush()
        await self.quality._audit(row.project_id, actor, "stage_test_report", current.id, data.action)
        return current

    async def _revise(
        self, row: StageProgress, stage: CommissioningStageDef, current: StageTestReport, actor: uuid.UUID
    ) -> StageTestReport:
        if current.state != "approved" and (current.state, current.verdict) != ("reviewed", "failed"):
            raise conflict("invalid_transition")
        if current.created_by != actor and not self.can_review(stage, actor, current.created_by):
            raise forbidden("test_independent_qa_required")
        await self.assert_sat(row)
        if row.state != "in_test":
            await self.quality.open_test(row.project_id, row.id, actor, report_revision=True)
        equipment_type, criteria = await self.criteria(row, stage)
        if not criteria:
            raise conflict("test_report_schema_missing")
        next_report = await self.quality.repo.add(
            StageTestReport(
                stage_progress_id=row.id,
                revision_no=current.revision_no + 1,
                supersedes_id=current.id,
                equipment_type=equipment_type,
                criteria=criteria,
                measurements={},
                created_by=actor,
            )
        )
        # PostgreSQL moves the old row to superseded in the same insert. Refresh
        # the identity map so it knows the old approval is no longer current.
        await self.session.refresh(current)
        await self.quality._audit(
            row.project_id, actor, "stage_test_report", next_report.id, "revise", prior=str(current.id)
        )
        return next_report
