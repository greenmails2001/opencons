# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Measured commissioning workflow, NCR links, and the real PostgreSQL guard."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.modules.closeout.dossier_service import DossierService
from app.modules.closeout.service import CloseoutService
from app.modules.commissioning.models import CxSystem
from app.modules.construction_control.critical_defects import critical_blockers
from app.modules.ncr.models import NCR
from app.modules.quality_concept.errors import QualityConceptError
from app.modules.quality_concept.models import CommissioningStageDef, StageProgress
from app.modules.quality_concept.service import QualityConceptService
from app.modules.quality_concept.stage_tests import StageTestService
from app.modules.quality_concept.test_report_ddl import install_test_report_guards
from tests.pg.governance_fixtures import add_project, add_user

pytestmark = pytest.mark.asyncio


async def _setup(session):
    author = await add_user(session, "editor")
    reviewer = await add_user(session, "manager")
    approver = await add_user(session, "manager")
    project_id = await add_project(session, reviewer, [author, approver])
    system = CxSystem(project_id=project_id, system_type="its", name="ITS")
    session.add(system)
    await session.flush()
    templates = {"its": [{"key": "resistance", "label": "Resistance", "unit": "ohm", "operator": "lt", "limit": "4"}]}
    session.add_all(
        [
            CommissioningStageDef(
                project_id=project_id,
                code=code,
                order=order,
                release_user_ids=[str(reviewer), str(approver)],
                measurement_schemas=templates,
            )
            for order, code in enumerate(("fat", "sat", "sit"))
        ]
    )
    stage = StageProgress(project_id=project_id, system_id=system.id, stage_code="fat", state="in_test")
    session.add(stage)
    await session.flush()
    connection = await session.connection()
    await connection.run_sync(install_test_report_guards)
    return StageTestService(QualityConceptService(session)), stage, author, reviewer, approver


async def test_approved_measurements_are_locked_and_revisions_supersede(pg_session):
    service, stage, author, reviewer, approver = await _setup(pg_session)
    row = await service.draft(stage, {"resistance": Decimal("3.999")}, author)
    await service.act(stage, SimpleNamespace(action="submit"), author)
    assert row.verdict == "passed"
    await service.act(stage, SimpleNamespace(action="review"), reviewer)
    with pytest.raises(QualityConceptError):
        await service.act(stage, SimpleNamespace(action="approve"), reviewer)
    await service.act(stage, SimpleNamespace(action="approve"), approver)
    assert row.state == "approved"
    assert stage.state == "passed"

    with pytest.raises(IntegrityError):
        async with pg_session.begin_nested():
            await pg_session.execute(
                text("UPDATE oe_qconcept_stage_test_report SET measurements = '{}' WHERE id = :id"),
                {"id": str(row.id)},
            )
    with pytest.raises(IntegrityError):
        async with pg_session.begin_nested():
            await pg_session.execute(
                text("DELETE FROM oe_qconcept_stage_test_report WHERE id = :id"),
                {"id": str(row.id)},
            )
    stage.state = "in_test"
    await pg_session.flush()
    successor = await service.act(stage, SimpleNamespace(action="revise"), author)
    assert successor.supersedes_id == row.id
    assert successor.revision_no == 2
    assert row.state == "superseded"
    assert row.measurements == {"resistance": "3.999"}


async def test_failed_measurement_creates_one_ncr_and_blocks_handover(pg_session):
    service, stage, author, reviewer, approver = await _setup(pg_session)
    row = await service.draft(stage, {"resistance": Decimal("4")}, author)
    await service.act(stage, SimpleNamespace(action="submit", severity="critical"), author)
    assert row.verdict == "failed"
    with pytest.raises(QualityConceptError):
        await service.act(stage, SimpleNamespace(action="submit", severity="critical"), author)
    ncrs = list((await pg_session.scalars(select(NCR).where(NCR.project_id == stage.project_id))).all())
    assert [ncr.id for ncr in ncrs] == [row.ncr_id]
    assert await critical_blockers(pg_session, stage.project_id) == [ncrs[0].ncr_number]
    om_package = await CloseoutService(pg_session).create_package(stage.project_id, "commercial")
    with pytest.raises(HTTPException) as blocked:
        await DossierService(pg_session).request(
            om_package,
            scope={"kind": "project", "value": None},
            deliveries=[{"channel": "download"}],
            allow_incomplete=True,
            requested_by=str(approver),
        )
    assert blocked.value.status_code == 409
    assert blocked.value.detail["code"] == "critical_defects_open"
    await service.act(stage, SimpleNamespace(action="review"), reviewer)
    with pytest.raises(QualityConceptError):
        await service.act(stage, SimpleNamespace(action="approve"), approver)


async def test_sit_waits_for_approved_and_released_sat(pg_session):
    service, fat, author, reviewer, approver = await _setup(pg_session)
    sat = StageProgress(project_id=fat.project_id, system_id=fat.system_id, stage_code="sat", state="released")
    sit = StageProgress(project_id=fat.project_id, system_id=fat.system_id, stage_code="sit", state="in_test")
    pg_session.add_all([sat, sit])
    await pg_session.flush()

    with pytest.raises(QualityConceptError, match="sat_release_required"):
        await service.assert_sat(sit)

    sat.state = "in_test"
    await pg_session.flush()
    await service.draft(sat, {"resistance": Decimal("3.999")}, author)
    await service.act(sat, SimpleNamespace(action="submit"), author)
    await service.act(sat, SimpleNamespace(action="review"), reviewer)
    await service.act(sat, SimpleNamespace(action="approve"), approver)
    with pytest.raises(QualityConceptError, match="sat_release_required"):
        await service.assert_sat(sit)
    sat.state = "released"
    await pg_session.flush()
    await service.assert_sat(sit)

    await service.draft(sit, {"resistance": Decimal("3.999")}, author)
    await service.act(sit, SimpleNamespace(action="submit"), author)
    await service.act(sit, SimpleNamespace(action="review"), reviewer)
    await service.act(sit, SimpleNamespace(action="approve"), approver)
    sit.state = "released"
    await pg_session.flush()
    await service.act(sat, SimpleNamespace(action="revise"), author)
    assert sit.state == "stale"
    with pytest.raises(QualityConceptError, match="sat_release_required"):
        await service.assert_sat(sit)


async def test_legacy_sit_can_follow_released_unmeasured_sat(pg_session):
    service, fat, _author, _reviewer, _approver = await _setup(pg_session)
    for code in ("sat", "sit"):
        [definition] = await service.quality.repo.list(CommissioningStageDef, fat.project_id, code=code)
        definition.measurement_schemas = {"other_system": definition.measurement_schemas["its"]}
    sat = StageProgress(project_id=fat.project_id, system_id=fat.system_id, stage_code="sat", state="released")
    sit = StageProgress(project_id=fat.project_id, system_id=fat.system_id, stage_code="sit", state="in_test")
    pg_session.add_all([sat, sit])
    await pg_session.flush()
    await service.assert_sat(sit)
