"""Schedule EVM configuration through HTTP on a rollback-isolated PostgreSQL database."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.dependencies import get_current_user_payload, get_session
from app.modules.projects.models import Project
from app.modules.schedule import router as schedule_router
from app.modules.schedule import service as schedule_service
from app.modules.schedule.codes_models import CodeAssignment, CodeDictionary, CodeValue
from app.modules.schedule.evm_snapshot_models import ScheduleEvmSnapshot
from app.modules.schedule.models import ScheduleBaseline
from app.modules.schedule.permissions import register_schedule_permissions
from app.modules.schedule.progress_models import ProgressStep
from app.modules.schedule.router_4d import schedules_v2_router
from app.modules.schedule.schemas import ActivityCreate, ScheduleCreate
from app.modules.schedule.service import ScheduleService
from app.modules.users.models import User
from tests._pg import transactional_session


@pytest.fixture(autouse=True)
def _quiet_events(monkeypatch):
    register_schedule_permissions()
    monkeypatch.setattr(schedule_service, "_safe_publish", AsyncMock())
    monkeypatch.setattr(schedule_service, "publish_after_commit", lambda *_args, **_kwargs: None)


@asynccontextmanager
async def _api():
    async with transactional_session() as session:
        user = User(
            email=f"evm-{uuid.uuid4()}@example.test",
            full_name="Planner",
            hashed_password="x",
            role="editor",
            is_active=True,
        )
        session.add(user)
        await session.flush()
        project = Project(name="Riverside Clinic", owner_id=user.id)
        session.add(project)
        await session.flush()
        service = ScheduleService(session)
        schedule = await service.create_schedule(ScheduleCreate(project_id=project.id, name="Contract programme"))
        payload = {"sub": str(user.id), "role": "editor", "permissions": []}
        app = FastAPI()
        app.include_router(schedule_router.router, prefix="/api/v1/schedule")
        app.include_router(schedules_v2_router, prefix="/api/v2")

        async def current_session():
            yield session

        app.dependency_overrides[get_session] = current_session
        app.dependency_overrides[get_current_user_payload] = lambda: payload
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, session, service, schedule


def _base(schedule):
    return f"/api/v1/schedule/schedules/{schedule.id}"


def _date(day_offset=0):
    return (datetime.now(UTC).date() + timedelta(days=day_offset)).isoformat()


async def _activity(service, schedule, **overrides):
    fields = {
        "schedule_id": schedule.id,
        "name": "Procurement",
        "start_date": _date(-10),
        "end_date": _date(10),
    } | overrides
    return await service.create_activity(ActivityCreate(**fields))


async def _config(client, base):
    response = await client.get(f"{base}/evm-config")
    assert response.status_code == 200, response.text
    return response.json()


async def _post(client, base, action, token=None):
    body = {"action": action, "as_of_date": _date()}
    if token is not None:
        body["preview_token"] = token
    return await client.post(f"{base}/evm-config", json=body)


async def _preview(client, base, action):
    result = await _post(client, base, action)
    assert result.status_code == 200, result.text
    preview = result.json()
    assert preview["applied"] is False
    assert preview["preview_token"]
    return preview


async def _apply(client, base, action, preview=None):
    preview = preview or await _preview(client, base, action)
    result = await _post(client, base, action, preview["preview_token"])
    assert result.status_code == 200, result.text
    assert result.json()["applied"] is True
    return result.json()


async def _summary(client, base, as_of_date):
    result = await client.get(f"{base}/evm-summary/", params={"as_of_date": as_of_date})
    assert result.status_code == 200, result.text
    return result.json()


async def _curve(client, schedule, as_of_date):
    result = await client.get(f"/api/v2/schedules/{schedule.id}/dashboard", params={"as_of_date": as_of_date})
    assert result.status_code == 200, result.text
    return {point["date"]: point for point in result.json()["s_curve_data"]}


@pytest.mark.asyncio
async def test_bulk_previews_evm_and_preserves_historical_summary_and_approved_baseline():
    async with _api() as (client, session, service, schedule):
        activity = await _activity(service, schedule, cost_planned=600, cost_actual=220, percent_complete_type="units")
        activity.progress_pct = "50"
        await session.flush()
        base = _base(schedule)
        before = await _summary(client, base, _date())
        earlier = await _summary(client, base, _date(-2))
        earlier_curve = await _curve(client, schedule, _date(-2))
        baseline_response = await client.post(f"{base}/baselines/capture", json={"approve": True})
        assert baseline_response.status_code == 201, baseline_response.text
        baseline = baseline_response.json()
        frozen = ScheduleEvmSnapshot(
            schedule_id=schedule.id,
            project_id=schedule.project_id,
            data_date=_date(-2),
            pv=Decimal(earlier["planned_value"]),
            ev=Decimal(earlier["earned_value"]),
            bac=Decimal(earlier["budget_at_completion"]),
            spi=Decimal(str(earlier["spi"])),
        )
        session.add(frozen)
        await session.flush()

        action = {"kind": "bulk", "activity_ids": [str(activity.id)], "method": "zero_hundred"}
        preview = await _preview(client, base, action)
        assert preview["matched_count"] == preview["changed_count"] == 1
        assert Decimal(preview["before"]["planned_value"]) == Decimal(before["planned_value"])
        assert Decimal(preview["before"]["earned_value"]) == Decimal(before["earned_value"])
        assert Decimal(preview["after"]["planned_value"]) < Decimal(before["planned_value"])
        assert Decimal(preview["after"]["earned_value"]) < Decimal(before["earned_value"])
        assert preview["before"]["cpi"] != preview["after"]["cpi"]
        assert await _summary(client, base, _date()) == before

        await _apply(client, base, action, preview)
        result = await _summary(client, base, _date())
        for key in ("planned_value", "earned_value", "actual_cost"):
            assert Decimal(result[key]) == Decimal(preview["after"][key])
        assert result["spi"] == preview["after"]["spi"]
        assert result["cpi"] == preview["after"]["cpi"]
        assert await _summary(client, base, _date(-2)) == earlier
        assert await _curve(client, schedule, _date(-2)) == earlier_curve
        current_curve = await _curve(client, schedule, _date())
        assert current_curve[_date(-2)] == earlier_curve[_date(-2)]
        await session.refresh(frozen)
        assert frozen.pv == Decimal(earlier["planned_value"])
        assert frozen.ev == Decimal(earlier["earned_value"])
        db_baseline = await session.get(ScheduleBaseline, uuid.UUID(baseline["id"]))
        assert db_baseline.is_active is True
        assert db_baseline.snapshot_data == baseline["snapshot_data"]
        config = await _config(client, base)
        [item] = [row for row in config["activities"] if row["id"] == str(activity.id)]
        assert item["source"] == "override"
        assert item["percent_complete_type"] == "units"


@pytest.mark.asyncio
async def test_default_wbs_and_override_resolve_and_reset_in_order():
    async with _api() as (client, _session, service, schedule):
        base = _base(schedule)
        section = await _activity(service, schedule, name="Equipment", activity_type="summary")
        nested = await _activity(service, schedule, name="Installation", activity_type="summary", parent_id=section.id)
        child = await _activity(service, schedule, parent_id=nested.id)
        outsider = await _activity(service, schedule, name="Survey")
        overridden = await _activity(service, schedule, parent_id=nested.id, evm_method="linear")
        alternate = await service.create_schedule(
            ScheduleCreate(project_id=schedule.project_id, name="Tender alternatives")
        )
        alternate_item = await _activity(service, alternate)

        await _apply(client, base, {"kind": "project", "method": "milestone"})
        await _apply(client, base, {"kind": "wbs", "wbs_id": str(section.id), "method": "zero_hundred"})

        config = await _config(client, base)
        rows = {row["id"]: row for row in config["activities"]}
        assert config["project_method"] == "milestone"
        assert (rows[str(child.id)]["method"], rows[str(child.id)]["source"]) == ("zero_hundred", "wbs")
        assert (rows[str(outsider.id)]["method"], rows[str(outsider.id)]["source"]) == ("milestone", "project")
        assert (rows[str(overridden.id)]["method"], rows[str(overridden.id)]["source"]) == ("linear", "override")
        alternate_new_item = await _activity(service, alternate, name="Updated tender")
        alternate_rows = {row["id"]: row for row in (await _config(client, _base(alternate)))["activities"]}
        for item in (alternate_item, alternate_new_item):
            assert (alternate_rows[str(item.id)]["method"], alternate_rows[str(item.id)]["source"]) == (
                "milestone",
                "project",
            )

        action = {"kind": "bulk", "activity_ids": [str(overridden.id)], "method": None}
        await _apply(client, base, action)
        rows = {row["id"]: row for row in (await _config(client, base))["activities"]}
        assert (rows[str(overridden.id)]["method"], rows[str(overridden.id)]["source"]) == ("zero_hundred", "wbs")


async def _code_value(session, schedule, dictionary_name):
    dictionary = CodeDictionary(project_id=schedule.project_id, name=dictionary_name)
    session.add(dictionary)
    await session.flush()
    value = CodeValue(dictionary_id=dictionary.id, code=dictionary_name, label=dictionary_name)
    session.add(value)
    await session.flush()
    return value


@pytest.mark.asyncio
async def test_global_change_preview_rejects_stale_match_and_supports_audited_undo():
    async with _api() as (client, session, service, schedule):
        base = _base(schedule)
        section = await _activity(service, schedule, activity_type="summary")
        matched = await _activity(service, schedule, parent_id=section.id)
        excluded = await _activity(service, schedule, parent_id=section.id)
        discipline = await _code_value(session, schedule, "Discipline")
        package = await _code_value(session, schedule, "Work Package")
        package_assignment = CodeAssignment(
            activity_id=matched.id, dictionary_id=package.dictionary_id, value_id=package.id
        )
        session.add_all(
            [
                package_assignment,
                CodeAssignment(activity_id=matched.id, dictionary_id=discipline.dictionary_id, value_id=discipline.id),
                CodeAssignment(activity_id=excluded.id, dictionary_id=discipline.dictionary_id, value_id=discipline.id),
            ]
        )
        await session.flush()
        action = {
            "kind": "rule",
            "wbs_id": str(section.id),
            "activity_type": matched.activity_type,
            "activity_code": matched.activity_code,
            "code_value_id": str(discipline.id),
            "work_package_value_id": str(package.id),
            "method": "zero_hundred",
        }
        preview = await _preview(client, base, action)
        assert preview["matched_count"] == preview["changed_count"] == 1
        assert [row["id"] for row in preview["rows"]] == [str(matched.id)]

        await session.delete(package_assignment)
        await session.flush()
        rejected = await _post(client, base, action, preview["preview_token"])
        assert rejected.status_code == 409, rejected.text
        assert (await _config(client, base))["history"] == []

        session.add(CodeAssignment(activity_id=matched.id, dictionary_id=package.dictionary_id, value_id=package.id))
        await session.flush()
        await _apply(client, base, action)
        config = await _config(client, base)
        [change] = config["history"]
        assert change["kind"] == "rule" and change["changed_count"] == 1
        rows = {row["id"]: row for row in config["activities"]}
        assert rows[str(matched.id)]["method"] == "zero_hundred"
        assert rows[str(excluded.id)]["method"] == "linear"

        await _apply(client, base, {"kind": "undo", "change_id": change["id"]})
        config = await _config(client, base)
        assert next(row for row in config["activities"] if row["id"] == str(matched.id))["source"] == "project"
        history = {entry["id"]: entry for entry in config["history"]}
        assert history[change["id"]]["undone"] is True
        assert {entry["kind"] for entry in history.values()} == {"rule", "undo"}


@pytest.mark.asyncio
async def test_weighted_milestone_template_reuses_plan_without_changing_measured_progress():
    async with _api() as (client, session, service, schedule):
        base = _base(schedule)
        activity = await _activity(service, schedule, cost_planned=600, percent_complete_type="physical")
        activity.progress_pct = "45"
        await session.flush()
        action = {
            "kind": "template_save",
            "template_name": "Equipment supply",
            "steps": [
                {"name": "Factory acceptance", "weight": "30", "offset_days": 4},
                {"name": "Site acceptance", "weight": "70", "offset_days": 14},
            ],
        }
        await _apply(client, base, action)
        [template] = (await _config(client, base))["templates"]
        action = {"kind": "template_apply", "template_id": template["id"], "activity_ids": [str(activity.id)]}
        preview = await _preview(client, base, action)
        assert preview["matched_count"] == preview["changed_count"] == 1
        assert Decimal(preview["after"]["planned_value"]) == activity.cost_planned * Decimal("0.30")
        await _apply(client, base, action, preview)

        await session.refresh(activity)
        assert activity.percent_complete_type == "physical"
        assert activity.progress_pct == "45"
        steps = (await session.scalars(select(ProgressStep).where(ProgressStep.activity_id == activity.id))).all()
        assert len(steps) == 2
        assert all(step.is_milestone and step.completed_on is None for step in steps)
        assert Decimal((await _summary(client, base, _date()))["planned_value"]) == Decimal(
            preview["after"]["planned_value"]
        )


@pytest.mark.asyncio
@pytest.mark.tenant_isolation
async def test_bulk_rejects_activity_from_another_schedule():
    async with _api() as (client, _session, service, schedule):
        other = await service.create_schedule(
            ScheduleCreate(project_id=schedule.project_id, name="Tender alternatives")
        )
        foreign = await _activity(service, other)
        action = {"kind": "bulk", "activity_ids": [str(foreign.id)], "method": "milestone"}
        rejected = await _post(client, _base(schedule), action)
        assert rejected.status_code in {404, 422}, rejected.text


@pytest.mark.asyncio
async def test_legacy_activity_patch_creates_audited_change():
    async with _api() as (client, _session, service, schedule):
        base = _base(schedule)
        activity = await _activity(service, schedule, cost_planned=600)
        prior = await _summary(client, base, _date(-1))
        result = await client.patch(f"/api/v1/schedule/activities/{activity.id}", json={"evm_method": "zero_hundred"})
        assert result.status_code == 200, result.text
        assert result.json()["evm_method"] == "zero_hundred"
        config = await _config(client, base)
        [entry] = config["history"]
        assert entry["kind"] == "bulk" and entry["changed_count"] == 1
        assert await _summary(client, base, _date(-1)) == prior

        await _apply(client, base, {"kind": "undo", "change_id": entry["id"]})
        [row] = (await _config(client, base))["activities"]
        assert row["method"] == "linear" and row["source"] == "project"


@pytest.mark.asyncio
async def test_move_uses_new_wbs_method_and_preserves_historical_evm():
    async with _api() as (client, session, service, schedule):
        origin = await _activity(service, schedule, name="Installation", activity_type="summary")
        destination = await _activity(service, schedule, name="Commissioning", activity_type="summary")
        activity = await _activity(service, schedule, parent_id=origin.id, cost_planned=600, cost_actual=200)
        activity.progress_pct = "50"
        await session.flush()
        activity_id, destination_id = activity.id, destination.id
        base = _base(schedule)
        await _apply(client, base, {"kind": "wbs", "wbs_id": str(destination_id), "method": "zero_hundred"})
        prior = await _summary(client, base, _date(-1))
        before = await _summary(client, base, _date())
        moved = await client.post(
            f"/api/v1/schedule/activities/{activity_id}/move/", json={"parent_id": str(destination_id)}
        )
        assert moved.status_code == 200, moved.text
        assert Decimal((await _summary(client, base, _date()))["earned_value"]) < Decimal(before["earned_value"])
        assert await _summary(client, base, _date(-1)) == prior
        config = await _config(client, base)
        [row] = [item for item in config["activities"] if item["id"] == str(activity_id)]
        assert row["source"] == "wbs" and row["method"] == "zero_hundred"
        assert config["history"][0]["kind"] == "outline"
        assert config["history"][0]["can_undo"] is False
