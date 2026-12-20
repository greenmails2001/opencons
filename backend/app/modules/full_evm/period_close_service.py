"""Full EVM period submission and independent review."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import publish_after_commit
from app.core.validation.engine import ValidationStatus
from app.modules.full_evm.models import EVMBaseline, EVMMeasure
from app.modules.full_evm.period_close_models import EVMPeriodClose

ACTIVE_STATES = ("submitted", "closed")


async def has_period_close(
    session: AsyncSession, *, measure_id: UUID | None = None, baseline_id: UUID | None = None, active: bool = False
) -> bool:
    statement = select(EVMPeriodClose.id)
    if measure_id is not None:
        statement = statement.where(EVMPeriodClose.measure_id == measure_id)
    if baseline_id is not None:
        statement = statement.where(EVMPeriodClose.baseline_id == baseline_id)
    if active:
        statement = statement.where(EVMPeriodClose.status.in_(ACTIVE_STATES))
    return await session.scalar(statement.limit(1)) is not None


class PeriodCloseService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_baseline(self, baseline_id: UUID, limit: int, offset: int) -> tuple[list[EVMPeriodClose], int]:
        where = EVMPeriodClose.baseline_id == baseline_id
        count = await self.session.scalar(select(func.count()).select_from(EVMPeriodClose).where(where))
        items = await self.session.scalars(
            select(EVMPeriodClose)
            .where(where)
            .order_by(EVMPeriodClose.data_date.desc(), EVMPeriodClose.requested_at.desc(), EVMPeriodClose.id)
            .limit(limit)
            .offset(offset)
        )
        return list(items), count or 0

    async def _baseline_for_update(self, baseline_id: UUID) -> EVMBaseline:
        baseline = await self.session.get(EVMBaseline, baseline_id, populate_existing=True, with_for_update=True)
        if baseline is None:
            raise HTTPException(404, "Baseline not found")
        return baseline

    async def submit(self, baseline_id: UUID, measure_id: UUID, actor: UUID, ac_reference: str) -> EVMPeriodClose:
        baseline = await self._baseline_for_update(baseline_id)
        if baseline.status != "approved":
            raise HTTPException(409, "Submitting a period requires an approved baseline.")
        measure = await self.session.scalar(
            select(EVMMeasure)
            .where(
                EVMMeasure.id == measure_id,
                EVMMeasure.baseline_id == baseline.id,
                EVMMeasure.project_id == baseline.project_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if measure is None:
            raise HTTPException(404, "Measurement not found for this baseline")
        now = datetime.now(UTC)
        if measure.data_date > now.date():
            raise HTTPException(409, "The reporting date has not arrived.")
        if measure.validation_status not in (ValidationStatus.PASSED, ValidationStatus.WARNINGS, ValidationStatus.INFO):
            raise HTTPException(409, "The measurement must pass validation before submission.")
        already_active = await self.session.scalar(
            select(EVMPeriodClose.id).where(
                EVMPeriodClose.project_id == baseline.project_id,
                EVMPeriodClose.data_date == measure.data_date,
                EVMPeriodClose.status.in_(ACTIVE_STATES),
            )
        )
        if already_active is not None:
            raise HTTPException(409, "The project already has a submitted or closed period for this date.")

        close = EVMPeriodClose(
            measure_id=measure.id,
            baseline_id=baseline.id,
            baseline_name=baseline.name,
            project_id=baseline.project_id,
            data_date=measure.data_date,
            currency=measure.currency,
            source=measure.source,
            ac_reference=ac_reference,
            requested_by=actor,
            requested_at=now,
            status="submitted",
            pv=measure.pv,
            ev=measure.ev,
            ac=measure.ac,
            bac=measure.bac,
            spi=measure.spi,
            cpi=measure.cpi,
        )
        self.session.add(close)
        await self.session.flush()
        self._publish(close)
        return close

    async def review(
        self, close_id: UUID, baseline_id: UUID, actor: UUID, *, rejection_reason: str | None = None
    ) -> EVMPeriodClose:
        baseline = await self._baseline_for_update(baseline_id)
        close = await self.session.get(EVMPeriodClose, close_id, populate_existing=True, with_for_update=True)
        if close is None:
            raise HTTPException(404, "Period close not found")
        if close.status != "submitted":
            raise HTTPException(409, "This period has already been reviewed.")
        if actor == close.requested_by:
            raise HTTPException(409, "A different user must review this period.")
        now = datetime.now(UTC)
        if rejection_reason is None:
            if baseline.status != "approved":
                raise HTTPException(
                    409, "The baseline was superseded. Reject the request and submit under the new one."
                )
            close.status = "closed"
            close.approved_by = actor
            close.approved_at = now
        else:
            close.status = "rejected"
            close.rejected_by = actor
            close.rejected_at = now
            close.rejection_reason = rejection_reason
        await self.session.flush()
        self._publish(close)
        return close

    def _publish(self, close: EVMPeriodClose) -> None:
        publish_after_commit(
            self.session,
            "evm.period_close_changed",
            {"project_id": str(close.project_id), "period_close_id": str(close.id), "status": close.status},
            source_module="oe_full_evm",
        )
