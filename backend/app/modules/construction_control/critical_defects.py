# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Non-overridable critical defect checks for acceptance and O&M handover."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.commissioning.models import CxIssue, CxSystem
from app.modules.ncr.models import NCR
from app.modules.punchlist.models import PunchItem


async def critical_blockers(session: AsyncSession, project_id: UUID) -> list[str]:
    """Collect actionable identifiers for critical defects on the project."""
    ncrs = await session.scalars(
        select(NCR.ncr_number).where(
            NCR.project_id == project_id,
            NCR.severity == "critical",
            or_(
                NCR.status != "closed",
                NCR.verified_at.is_(None),
                NCR.verified_by.is_(None),
                NCR.verified_by == NCR.created_by,
            ),
        )
    )
    commissioning = await session.scalars(
        select(CxIssue.id)
        .join(CxSystem, CxSystem.id == CxIssue.system_id)
        .where(
            CxSystem.project_id == project_id,
            CxIssue.severity == "critical",
            or_(
                CxIssue.status != "closed",
                CxIssue.closed_by.is_(None),
                CxIssue.closed_at.is_(None),
                CxIssue.closed_by == CxIssue.raised_by,
            ),
        )
    )
    punches = await session.execute(
        select(PunchItem.id, PunchItem.status, PunchItem.verified_by, PunchItem.verified_at, PunchItem.metadata_).where(
            PunchItem.project_id == project_id,
            PunchItem.priority == "critical",
        )
    )
    return [
        *ncrs,
        *(str(issue_id) for issue_id in commissioning),
        *(
            str(item.id)
            for item in punches
            if item.status not in ("verified", "closed")
            or not item.verified_by
            or not item.verified_at
            or not (item.metadata_ or {}).get("resolved_by")
            or (item.metadata_ or {}).get("resolved_by") == item.verified_by
        ),
    ]


async def require_critical_clear(session: AsyncSession, project_id: UUID) -> None:
    blockers = await critical_blockers(session, project_id)
    if blockers:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "critical_defects_open",
                "message": "Independent QA must verify and close all critical defects before handover.",
                "blockers": blockers,
            },
        )
