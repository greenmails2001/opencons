"""Resolve Schedule EVM policy and apply previewed, audited changes."""

from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest, digest
from typing import Literal, cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.config import get_settings
from app.core.money import money_quantum
from app.modules.projects.models import Project
from app.modules.schedule.codes_models import CodeAssignment, CodeDictionary, CodeValue
from app.modules.schedule.evm_config_models import EvmConfigChange, EvmMilestoneTemplate, ProjectEvmConfig
from app.modules.schedule.evm_config_schemas import EvmConfigAction, EvmConfigRequest
from app.modules.schedule.evm_math import (
    EvmCostRow,
    EvmMethod,
    EvmMilestone,
    coerce_progress_decimal,
    compute_evm_summary,
)
from app.modules.schedule.models import Activity, Schedule
from app.modules.schedule.progress_models import ProgressStep

Source = Literal["override", "wbs", "project"]
DEFAULT_METHOD: EvmMethod = "linear"


def _canonical(data: object) -> bytes:
    from json import dumps

    return dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode()


def _activity_settings(activity: Activity) -> dict:
    return {
        "inherit": bool(getattr(activity, "evm_inherit", False)),
        "method": getattr(activity, "evm_method", None) or DEFAULT_METHOD,
        "wbs_method": getattr(activity, "evm_wbs_method", None),
    }


def _resolve_methods(
    activities: list[Activity], default: EvmMethod, overrides: dict[str, dict] | None = None
) -> dict[UUID, tuple[EvmMethod, Source]]:
    settings = {
        activity.id: (overrides or {}).get(str(activity.id), _activity_settings(activity)) for activity in activities
    }
    by_id = {activity.id: activity for activity in activities}
    ancestors: dict[UUID, EvmMethod | None] = {}

    def inherited(activity: Activity) -> EvmMethod | None:
        chain = []
        seen = {activity.id}
        parent_id = activity.parent_id
        method = None
        while parent_id in by_id and parent_id not in seen:
            if by_id[parent_id].schedule_id != activity.schedule_id:
                break
            method = settings[parent_id]["wbs_method"]
            if method or parent_id in ancestors:
                method = method or ancestors[parent_id]
                break
            chain.append(parent_id)
            seen.add(parent_id)
            parent_id = by_id[parent_id].parent_id
        for item in chain:
            ancestors[item] = method
        return method

    return {
        activity.id: (
            (cast(EvmMethod, settings[activity.id]["method"]), "override")
            if not settings[activity.id]["inherit"]
            else ((method, "wbs") if (method := inherited(activity)) else (default, "project"))
        )
        for activity in activities
    }


async def _project_method(session: AsyncSession, project_id: UUID) -> EvmMethod:
    method = await session.scalar(select(ProjectEvmConfig.method).where(ProjectEvmConfig.project_id == project_id))
    return cast(EvmMethod, method or DEFAULT_METHOD)


def _current_method_for_schedule(
    schedule: Schedule, default: EvmMethod, project_changes: list[EvmConfigChange]
) -> EvmMethod:
    if schedule.status != "archived" and schedule.schedule_type != "baseline":
        return default
    cutoff = schedule.updated_at
    archive = (schedule.metadata_ or {}).get("_schedule_archive")
    archived_at = archive.get("archived_at") if isinstance(archive, dict) else None
    if isinstance(archived_at, str):
        try:
            cutoff = datetime.fromisoformat(archived_at)
        except ValueError:
            pass
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=UTC)
    for change in project_changes:
        created = change.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if created > cutoff and "project_method" in change.before_state:
            return cast(EvmMethod, change.before_state["project_method"] or DEFAULT_METHOD)
    return default


async def _schedule(session: AsyncSession, schedule_id: UUID, *, lock: bool = False) -> Schedule:
    stmt = select(Schedule).where(Schedule.id == schedule_id).options(noload(Schedule.activities))
    if lock:
        stmt = stmt.with_for_update(key_share=True).execution_options(populate_existing=True)
    schedule = await session.scalar(stmt)
    if schedule is None:
        raise HTTPException(404, "Schedule not found")
    return schedule


async def _activities(session: AsyncSession, schedule_ids: list[UUID], *, lock: bool = False) -> list[Activity]:
    stmt = select(Activity).where(Activity.schedule_id.in_(schedule_ids)).order_by(Activity.id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list((await session.scalars(stmt)).all())


async def _changes(session: AsyncSession, project_id: UUID, schedule_id: UUID | None = None) -> list[EvmConfigChange]:
    stmt = select(EvmConfigChange).where(EvmConfigChange.project_id == project_id)
    if schedule_id:
        stmt = stmt.where((EvmConfigChange.schedule_id == schedule_id) | EvmConfigChange.schedule_id.is_(None))
    return list((await session.scalars(stmt.order_by(EvmConfigChange.effective_on, EvmConfigChange.created_at))).all())


async def effective_evm_methods(
    session: AsyncSession, schedule_id: UUID, activities: list[Activity]
) -> dict[UUID, EvmMethod]:
    if not activities:
        return {}
    if not any(getattr(activity, "evm_inherit", False) for activity in activities):
        return {activity.id: cast(EvmMethod, _activity_settings(activity)["method"]) for activity in activities}
    schedule = await _schedule(session, schedule_id)
    default = await _project_method(session, schedule.project_id)
    if schedule.status == "archived" or schedule.schedule_type == "baseline":
        default = _current_method_for_schedule(schedule, default, await _changes(session, schedule.project_id))
    all_activities = await _activities(session, [schedule_id])
    methods = _resolve_methods(all_activities, default)
    return {activity.id: methods[activity.id][0] for activity in activities}


async def effective_evm_method(session: AsyncSession, activity: Activity) -> EvmMethod:
    return (await effective_evm_methods(session, activity.schedule_id, [activity]))[activity.id]


async def _steps(
    session: AsyncSession, schedule_ids: list[UUID], *, lock: bool = False
) -> dict[UUID, list[ProgressStep]]:
    stmt = (
        select(ProgressStep)
        .join(Activity, Activity.id == ProgressStep.activity_id)
        .where(Activity.schedule_id.in_(schedule_ids), ProgressStep.is_milestone.is_(True))
        .order_by(ProgressStep.sort_order, ProgressStep.id)
    )
    if lock:
        stmt = stmt.with_for_update(of=ProgressStep).execution_options(populate_existing=True)
    grouped: dict[UUID, list[ProgressStep]] = defaultdict(list)
    for step in (await session.scalars(stmt)).all():
        grouped[step.activity_id].append(step)
    return grouped


def _date_value(value: str | None) -> date | None:
    if value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    return None


def _step_state(step: ProgressStep) -> dict:
    return {
        "id": str(step.id),
        "name": step.name,
        "weight": str(step.weight.normalize()),
        "planned_on": step.planned_on.isoformat() if step.planned_on else None,
        "completed_on": step.completed_on.isoformat() if step.completed_on else None,
        "percent_complete": str(step.percent_complete.normalize()),
        "sort_order": step.sort_order,
    }


def _milestones(raw_steps: list[dict]) -> tuple[EvmMilestone, ...]:
    return tuple(
        EvmMilestone(Decimal(step["weight"]), _date_value(step["planned_on"]), _date_value(step["completed_on"]))
        for step in raw_steps
        if Decimal(step["weight"]) > 0
    )


def _row(activity: Activity, method: EvmMethod, milestones: tuple[EvmMilestone, ...]) -> EvmCostRow:
    from app.modules.schedule.service_4d import activity_evm_row

    return replace(activity_evm_row(activity, milestones), method=method)


def _row_state(row: EvmCostRow) -> dict:
    return {
        "method": row.method,
        "completed_on": row.completed_on.isoformat() if row.completed_on else None,
        "milestones": [
            {
                "weight": str(milestone.weight),
                "planned_on": milestone.planned_on.isoformat() if milestone.planned_on else None,
                "completed_on": milestone.completed_on.isoformat() if milestone.completed_on else None,
            }
            for milestone in row.milestones
        ],
    }


def _with_row_state(row: EvmCostRow, raw: dict) -> EvmCostRow:
    return replace(
        row,
        method=raw["method"],
        completed_on=_date_value(raw["completed_on"]),
        milestones=_milestones(raw["milestones"]),
    )


@dataclass
class EvmConfigReader:
    current: dict[UUID, EvmCostRow]
    revisions: dict[UUID, list[tuple[date, dict]]]

    def row(self, activity_id: UUID, as_of_date: date | None = None) -> EvmCostRow:
        row = self.current[activity_id]
        if as_of_date is not None:
            for effective_on, before in self.revisions.get(activity_id, ()):
                if as_of_date < effective_on:
                    return _with_row_state(row, before)
        return row

    def rows(self, as_of_date: date | None = None) -> dict[UUID, EvmCostRow]:
        return {activity_id: self.row(activity_id, as_of_date) for activity_id in self.current}

    def historical_rows(self, as_of_date: date) -> tuple[EvmCostRow, ...]:
        rows = []
        for activity_id, revisions in self.revisions.items():
            for effective_on, raw in revisions:
                rows.append(_with_row_state(self.current[activity_id], raw))
                if effective_on > as_of_date:
                    break
        return tuple(rows)

    def effective_dates(self, as_of_date: date) -> tuple[date, ...]:
        return tuple(
            sorted(
                {
                    effective_on
                    for revisions in self.revisions.values()
                    for effective_on, _ in revisions
                    if effective_on <= as_of_date
                }
            )
        )


def _build_reader(rows: dict[UUID, EvmCostRow], changes: list[EvmConfigChange]) -> EvmConfigReader:
    revisions: dict[UUID, list[tuple[date, dict]]] = defaultdict(list)
    for change in changes:
        for key, raw in change.prior_rows.items():
            activity_id = UUID(key)
            if activity_id in rows:
                revisions[activity_id].append((change.effective_on, raw))
    return EvmConfigReader(rows, revisions)


def _active_steps(steps: list[ProgressStep]) -> list[dict]:
    selected = [step for step in steps if getattr(step, "evm_only", False)] or steps
    return [_step_state(step) for step in selected]


async def build_evm_config_reader(
    session: AsyncSession, schedule_id: UUID, activities: list[Activity]
) -> EvmConfigReader:
    if not activities:
        return EvmConfigReader({}, {})
    methods = await effective_evm_methods(session, schedule_id, activities)
    evidence = await _steps(session, [schedule_id])
    schedule = await _schedule(session, schedule_id)
    current = {
        activity.id: _row(activity, methods[activity.id], _milestones(_active_steps(evidence.get(activity.id, []))))
        for activity in activities
    }
    return _build_reader(current, await _changes(session, schedule.project_id, schedule_id))


async def evm_config_rows(
    session: AsyncSession, schedule_id: UUID, activities: list[Activity], as_of_date: date | None = None
) -> dict[UUID, EvmCostRow]:
    return (await build_evm_config_reader(session, schedule_id, activities)).rows(as_of_date)


def _next_change_time(changes: list[EvmConfigChange]) -> datetime:
    now = datetime.now(UTC)
    if not changes:
        return now
    latest = changes[-1].created_at
    latest = latest.replace(tzinfo=UTC) if latest.tzinfo is None else latest.astimezone(UTC)
    return max(now, latest + timedelta(microseconds=1))


@asynccontextmanager
async def track_evm_parent_change(
    session: AsyncSession,
    schedule_id: UUID,
    activity_id: UUID,
    new_parent_id: UUID | None,
    actor_id: UUID | str | None,
) -> AsyncIterator[None]:
    """Preserve method history when the outline changes inherited EVM policy."""
    if actor_id is None:
        yield
        return
    schedule = await _schedule(session, schedule_id)
    await session.execute(select(Project.id).where(Project.id == schedule.project_id).with_for_update())
    schedule = await _schedule(session, schedule_id, lock=True)
    project_id = schedule.project_id
    activities = await _activities(session, [schedule_id], lock=True)
    moved = next((activity for activity in activities if activity.id == activity_id), None)
    if moved is None or moved.parent_id == new_parent_id or not any(activity.evm_inherit for activity in activities):
        yield
        return
    old_parent_id = moved.parent_id
    changes = await _changes(session, project_id)
    effective_at = _next_change_time(changes)
    default = _current_method_for_schedule(schedule, await _project_method(session, project_id), changes)
    before = _resolve_methods(activities, default)
    evidence = await _steps(session, [schedule_id], lock=True)
    prior = {
        activity.id: _row_state(
            _row(activity, before[activity.id][0], _milestones(_active_steps(evidence.get(activity.id, []))))
        )
        for activity in activities
        if activity.evm_inherit
    }
    yield
    await session.flush()
    activities = await _activities(session, [schedule_id], lock=True)
    after = _resolve_methods(activities, default)
    historical = {
        str(activity_id): old_row
        for activity_id, old_row in prior.items()
        if activity_id in after and before[activity_id] != after[activity_id]
    }
    if not historical:
        return
    session.add(
        EvmConfigChange(
            project_id=project_id,
            schedule_id=schedule_id,
            actor_id=UUID(str(actor_id)),
            kind="outline",
            effective_on=effective_at.date(),
            created_at=effective_at,
            changed_count=len(historical),
            action={"kind": "outline", "activity_id": str(activity_id)},
            before_state={"parent_id": str(old_parent_id) if old_parent_id else None},
            after_state={"parent_id": str(new_parent_id) if new_parent_id else None},
            prior_rows=historical,
        )
    )
    await session.flush()


@dataclass
class ChangePlan:
    matched: int
    before: dict
    after: dict
    undo_of: EvmConfigChange | None = None


class EvmConfigService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def _templates(self, project_id: UUID) -> dict[str, EvmMilestoneTemplate]:
        templates = await self.session.scalars(
            select(EvmMilestoneTemplate)
            .where(EvmMilestoneTemplate.project_id == project_id)
            .order_by(EvmMilestoneTemplate.name)
        )
        return {str(template.id): template for template in templates}

    async def _codes(self, project_id: UUID) -> list[dict]:
        records = await self.session.execute(
            select(CodeValue, CodeDictionary.name)
            .join(CodeDictionary, CodeDictionary.id == CodeValue.dictionary_id)
            .where(CodeDictionary.project_id == project_id)
            .order_by(CodeDictionary.name, CodeValue.sort_order, CodeValue.code)
        )
        return [
            {
                "id": value.id,
                "label": value.label or value.code,
                "dictionary_id": value.dictionary_id,
                "dictionary_name": name,
            }
            for value, name in records
        ]

    async def read(self, schedule_id: UUID) -> dict:
        schedule = await _schedule(self.session, schedule_id)
        activities = await _activities(self.session, [schedule_id])
        changes = await _changes(self.session, schedule.project_id, schedule_id)
        default = _current_method_for_schedule(
            schedule, await _project_method(self.session, schedule.project_id), changes
        )
        methods = _resolve_methods(activities, default)
        undone = {change.undo_of_id for change in changes if change.undo_of_id}
        templates = await self._templates(schedule.project_id)
        return {
            "project_method": default,
            "activities": [
                {
                    "id": activity.id,
                    "name": activity.name,
                    "wbs_code": activity.wbs_code,
                    "activity_type": activity.activity_type,
                    "activity_code": activity.activity_code,
                    "parent_id": activity.parent_id,
                    "method": methods[activity.id][0],
                    "source": methods[activity.id][1],
                    "wbs_method": activity.evm_wbs_method,
                    "percent_complete_type": activity.percent_complete_type,
                }
                for activity in sorted(activities, key=lambda activity: (activity.sort_order, str(activity.id)))
            ],
            "templates": [
                {"id": template.id, "name": template.name, "steps": template.steps} for template in templates.values()
            ],
            "history": [
                {
                    "id": change.id,
                    "created_at": change.created_at,
                    "effective_on": change.effective_on,
                    "kind": change.kind,
                    "actor_id": change.actor_id,
                    "changed_count": change.changed_count,
                    "undone": change.id in undone or change.kind in {"undo", "outline"},
                    "can_undo": change.id not in undone and change.kind not in {"undo", "outline"},
                    "action": change.action,
                }
                for change in reversed(changes[-100:])
            ],
            "code_values": await self._codes(schedule.project_id),
        }

    async def _targets(self, action: EvmConfigAction, activities: list[Activity], project_id: UUID) -> list[Activity]:
        by_id = {activity.id: activity for activity in activities}
        if action.kind != "rule":
            selected = set(action.activity_ids)
            if selected - by_id.keys():
                raise HTTPException(404, "Selected activity is not in this schedule")
            return [activity for activity in activities if activity.id in selected]
        parents = {activity.id: activity.parent_id for activity in activities}
        if action.wbs_id:
            self._wbs(action.wbs_id, by_id)

        def within(activity: Activity) -> bool:
            if action.wbs_id is None:
                return True
            node = activity.parent_id
            seen = {activity.id}
            while node in parents and node not in seen:
                if node == action.wbs_id:
                    return True
                seen.add(node)
                node = parents[node]
            return False

        allowed_values = {action.code_value_id, action.work_package_value_id} - {None}
        assignments: dict[UUID, set[UUID]] = defaultdict(set)
        if allowed_values:
            if allowed_values - {code["id"] for code in await self._codes(project_id)}:
                raise HTTPException(404, "Code value is not in this project")
            rows = await self.session.execute(
                select(CodeAssignment.activity_id, CodeAssignment.value_id)
                .join(Activity, Activity.id == CodeAssignment.activity_id)
                .where(
                    Activity.schedule_id.in_({activity.schedule_id for activity in activities}),
                    CodeAssignment.value_id.in_(allowed_values),
                )
            )
            for activity_id, value_id in rows:
                assignments[activity_id].add(value_id)
        return [
            activity
            for activity in activities
            if within(activity)
            and (action.activity_type is None or activity.activity_type == action.activity_type)
            and (
                action.activity_code is None
                or (activity.activity_code or "").casefold() == action.activity_code.casefold()
            )
            and allowed_values <= assignments.get(activity.id, set())
        ]

    @staticmethod
    def _wbs(wbs_id: UUID, by_id: dict[UUID, Activity]) -> Activity:
        activity = by_id.get(wbs_id)
        if activity is None or activity.activity_type != "summary":
            raise HTTPException(404, "WBS summary not found in this schedule")
        return activity

    async def _plan(
        self,
        action: EvmConfigAction,
        schedule: Schedule,
        activities: list[Activity],
        evidence: dict[UUID, list[ProgressStep]],
        default: EvmMethod,
        changes: list[EvmConfigChange],
    ) -> ChangePlan:
        from uuid import uuid5

        by_id = {activity.id: activity for activity in activities}
        if action.kind == "project":
            return ChangePlan(len(activities), {"project_method": default}, {"project_method": action.method})
        if action.kind == "wbs":
            activity = self._wbs(action.wbs_id, by_id)
            state = _activity_settings(activity)
            self_ids = [str(activity.id)]
            for child in activities:
                parent_id = child.parent_id
                seen = {child.id}
                while parent_id in by_id and parent_id not in seen:
                    if parent_id == activity.id:
                        self_ids.append(str(child.id))
                        break
                    seen.add(parent_id)
                    parent_id = by_id[parent_id].parent_id
            return ChangePlan(
                len(self_ids),
                {"activities": {str(activity.id): state}},
                {"activities": {str(activity.id): {**state, "wbs_method": action.method}}},
            )
        if action.kind == "template_save":
            templates = await self._templates(schedule.project_id)
            if any(template.name.casefold() == action.template_name.casefold() for template in templates.values()):
                raise HTTPException(409, "A milestone template already uses that name")
            template_id = str(uuid5(schedule.project_id, action.template_name.casefold()))
            template = {
                "id": template_id,
                "name": action.template_name,
                "steps": [step.model_dump(mode="json") for step in action.steps],
            }
            return ChangePlan(0, {"templates": {template_id: None}}, {"templates": {template_id: template}})
        if action.kind == "undo":
            return await self._undo(action.change_id, schedule, by_id, evidence, default, changes)

        targets = await self._targets(action, activities, schedule.project_id)
        before_settings = {str(activity.id): _activity_settings(activity) for activity in targets}
        method = "milestone" if action.kind == "template_apply" else action.method
        after_settings = {
            key: {**state, "inherit": method is None, "method": method or state["method"]}
            for key, state in before_settings.items()
        }
        before = {"activities": before_settings}
        after = {"activities": after_settings}
        if action.kind == "template_apply":
            templates = await self._templates(schedule.project_id)
            template = templates.get(str(action.template_id))
            if template is None:
                raise HTTPException(404, "Milestone template not found in this project")
            current_steps: dict[str, list[dict]] = {}
            next_steps: dict[str, list[dict]] = {}
            for activity in targets:
                if activity.activity_type == "summary":
                    raise HTTPException(
                        422, "Select activities or milestones for the template, excluding WBS summaries"
                    )
                existing = evidence.get(activity.id, [])
                if any(step.completed_on or (step.evm_only and step.percent_complete > 0) for step in existing):
                    raise HTTPException(409, f"Activity {activity.name} already has recorded milestone progress")
                start = _date_value(activity.start_date)
                if start is None:
                    raise HTTPException(422, f"Activity {activity.name} needs a valid planned start date")
                current_steps[str(activity.id)] = self._evm_only_steps(existing)
                try:
                    next_steps[str(activity.id)] = [
                        {
                            "id": str(uuid5(activity.id, f"{template.id}:{index}")),
                            "name": step["name"],
                            "weight": str(Decimal(step["weight"]).normalize()),
                            "planned_on": (start + timedelta(days=step["offset_days"])).isoformat(),
                            "completed_on": None,
                            "percent_complete": "0",
                            "sort_order": index,
                        }
                        for index, step in enumerate(template.steps)
                    ]
                except OverflowError as exc:
                    raise HTTPException(422, f"A planned date is out of range for {activity.name}") from exc
            before["steps"] = current_steps
            after["steps"] = next_steps
        return ChangePlan(len(targets), before, after)

    @staticmethod
    def _evm_only_steps(evidence: list[ProgressStep]) -> list[dict]:
        return [_step_state(step) for step in evidence if getattr(step, "evm_only", False)]

    async def _undo(
        self,
        change_id: UUID,
        schedule: Schedule,
        activities: dict[UUID, Activity],
        evidence: dict[UUID, list[ProgressStep]],
        default: EvmMethod,
        changes: list[EvmConfigChange],
    ) -> ChangePlan:
        change = next((row for row in changes if row.id == change_id), None)
        if change is None or change.schedule_id not in (None, schedule.id):
            raise HTTPException(404, "EVM change not found in this schedule")
        if change.kind == "outline":
            raise HTTPException(409, "Reparent the activity in the outline to reverse this change")
        if change.kind == "undo" or any(row.undo_of_id == change_id for row in changes):
            raise HTTPException(409, "This EVM change is already reversed or is itself a reversal")
        expected = change.after_state
        changed_rows = set(change.prior_rows)
        for later in changes[changes.index(change) + 1 :]:
            if changed_rows.intersection(later.prior_rows) or (
                "project_method" in expected and "project_method" in later.after_state
            ):
                raise HTTPException(409, "Newer EVM configuration affects these activities")
        current = {}
        if "project_method" in expected:
            current["project_method"] = default
        if "activities" in expected:
            current["activities"] = {
                key: _activity_settings(activities[UUID(key)])
                for key in expected["activities"]
                if UUID(key) in activities
            }
        if "steps" in expected:
            current["steps"] = {key: self._evm_only_steps(evidence.get(UUID(key), [])) for key in expected["steps"]}
        if "templates" in expected:
            templates = await self._templates(schedule.project_id)
            current["templates"] = {
                key: {"id": key, "name": templates[key].name, "steps": templates[key].steps}
                if key in templates
                else None
                for key in expected["templates"]
            }
        if current != expected:
            raise HTTPException(409, "EVM configuration or milestone evidence changed after this operation")
        return ChangePlan(change.changed_count, expected, change.before_state, change)

    async def _persist(
        self,
        schedule: Schedule,
        actor_id: UUID,
        action: EvmConfigAction,
        plan: ChangePlan,
        changed_count: int,
        historical: dict,
        by_id: dict[UUID, Activity],
        evidence: dict[UUID, list[ProgressStep]],
        effective_at: datetime,
    ) -> None:
        state = plan.after
        if "project_method" in state:
            policy = await self.session.scalar(
                select(ProjectEvmConfig).where(ProjectEvmConfig.project_id == schedule.project_id)
            )
            if policy:
                policy.method = state["project_method"]
            else:
                self.session.add(ProjectEvmConfig(project_id=schedule.project_id, method=state["project_method"]))
        for key, value in state.get("activities", {}).items():
            activity = by_id[UUID(key)]
            activity.evm_inherit = value["inherit"]
            activity.evm_method = value["method"]
            activity.evm_wbs_method = value["wbs_method"]
        templates = await self._templates(schedule.project_id) if state.get("templates") else {}
        for key, template in state.get("templates", {}).items():
            if template:
                self.session.add(
                    EvmMilestoneTemplate(
                        id=UUID(key),
                        project_id=schedule.project_id,
                        **{field: template[field] for field in ("name", "steps")},
                    )
                )
            else:
                await self.session.delete(templates[key])
        for key, next_steps in state.get("steps", {}).items():
            if next_steps == plan.before.get("steps", {}).get(key):
                continue
            activity_id = UUID(key)
            for previous in evidence.get(activity_id, []):
                if previous.evm_only:
                    await self.session.delete(previous)
            await self.session.flush()
            self.session.add_all(
                ProgressStep(
                    id=UUID(step["id"]),
                    activity_id=activity_id,
                    name=step["name"],
                    weight=Decimal(step["weight"]),
                    planned_on=_date_value(step["planned_on"]),
                    completed_on=_date_value(step["completed_on"]),
                    percent_complete=Decimal(step["percent_complete"]),
                    sort_order=step["sort_order"],
                    is_milestone=True,
                    evm_only=True,
                )
                for step in next_steps
            )
        self.session.add(
            EvmConfigChange(
                project_id=schedule.project_id,
                schedule_id=None
                if (action.kind in {"project", "template_save"} or (plan.undo_of and plan.undo_of.schedule_id is None))
                else schedule.id,
                actor_id=actor_id,
                kind=action.kind,
                effective_on=effective_at.date(),
                created_at=effective_at,
                undo_of_id=plan.undo_of.id if plan.undo_of else None,
                changed_count=changed_count,
                action=action.model_dump(mode="json", exclude_unset=True),
                before_state=plan.before,
                after_state=plan.after,
                prior_rows=historical,
            )
        )
        await self.session.flush()

    async def execute(
        self,
        schedule_id: UUID,
        actor_id: UUID | str,
        request: EvmConfigRequest,
        *,
        trusted_legacy: bool = False,
    ) -> dict:
        action = request.action
        apply = request.preview_token is not None or trusted_legacy
        schedule = await _schedule(self.session, schedule_id)
        if apply:
            # A project lock serializes cross-schedule defaults, templates and undo.
            await self.session.execute(select(Project.id).where(Project.id == schedule.project_id).with_for_update())
            schedule = await _schedule(self.session, schedule_id, lock=True)
        if schedule.status == "archived" or schedule.schedule_type == "baseline":
            raise HTTPException(409, "EVM configuration can only change an editable schedule")
        changes = await _changes(self.session, schedule.project_id)
        effective_at = _next_change_time(changes)
        undo_row = next((change for change in changes if change.id == action.change_id), None)
        project_wide = action.kind == "project" or bool(undo_row and "project_method" in undo_row.after_state)
        ids = [schedule_id]
        if project_wide:
            schedules = (
                select(Schedule.id)
                .where(
                    Schedule.project_id == schedule.project_id,
                    Schedule.status != "archived",
                    Schedule.schedule_type != "baseline",
                )
                .order_by(Schedule.id)
            )
            if apply:
                schedules = schedules.with_for_update(key_share=True)
            ids = list((await self.session.scalars(schedules)).all())
        activities = await _activities(self.session, ids, lock=apply)
        by_id = {activity.id: activity for activity in activities}
        evidence = await _steps(self.session, ids, lock=apply)
        default = await _project_method(self.session, schedule.project_id)
        plan = await self._plan(action, schedule, activities, evidence, default, changes)
        before_methods = _resolve_methods(activities, default)
        after_methods = _resolve_methods(
            activities,
            cast(EvmMethod, plan.after.get("project_method", default)),
            plan.after.get("activities"),
        )
        before_rows = {}
        after_rows = {}
        updates = []
        historical = {}
        needs_steps = 0
        needs_completion = 0
        for activity in activities:
            key = str(activity.id)
            activity_steps = evidence.get(activity.id, [])
            before_steps = _active_steps(activity_steps)
            after_steps = plan.after.get("steps", {}).get(key, before_steps)
            if not after_steps and key in plan.after.get("steps", {}):
                after_steps = [_step_state(step) for step in activity_steps if not step.evm_only]
            old_row = _row(activity, before_methods[activity.id][0], _milestones(before_steps))
            new_row = _row(activity, after_methods[activity.id][0], _milestones(after_steps))
            before_rows[activity.id] = old_row
            after_rows[activity.id] = new_row
            if (
                old_row != new_row
                or before_methods[activity.id] != after_methods[activity.id]
                or plan.before.get("activities", {}).get(key) != plan.after.get("activities", {}).get(key)
                or plan.before.get("steps", {}).get(key) != plan.after.get("steps", {}).get(key)
            ):
                updates.append({"id": key, "name": activity.name, "before": old_row.method, "after": new_row.method})
                historical[key] = _row_state(old_row)
                needs_steps += new_row.method == "milestone" and not any(step.planned_on for step in new_row.milestones)
                needs_completion += (
                    new_row.method == "zero_hundred"
                    and new_row.completed_on is None
                    and coerce_progress_decimal(new_row.progress_pct) >= 100
                )
        quantum = money_quantum(
            (await self.session.scalar(select(Project.currency).where(Project.id == schedule.project_id)) or "")
            .strip()
            .upper()
        )

        def summary(rows: dict[UUID, EvmCostRow]) -> dict:
            totals = compute_evm_summary(
                [row for key, row in rows.items() if by_id[key].schedule_id == schedule_id],
                request.as_of_date,
                quantum=quantum,
            ).to_json()
            return {key: totals[key] for key in ("planned_value", "earned_value", "actual_cost", "spi", "cpi")}

        before, after = summary(before_rows), summary(after_rows)
        token_input = (
            "schedule-evm-preview",
            schedule_id,
            actor_id,
            request.as_of_date,
            effective_at.date(),
            action.model_dump(mode="json", exclude_unset=True),
            plan.before,
            plan.after,
            before,
            after,
            updates,
            historical,
        )
        token = digest(get_settings().jwt_secret.encode(), sha256(_canonical(token_input)).digest(), "sha256").hex()
        if apply and not trusted_legacy and not compare_digest(request.preview_token, token):
            raise HTTPException(409, "The EVM preview is stale. Run Preview again.")
        if apply and (plan.before != plan.after or updates):
            await self._persist(
                schedule, UUID(str(actor_id)), action, plan, len(updates), historical, by_id, evidence, effective_at
            )
        warnings = []
        if project_wide:
            warnings.append(
                "Impact metrics cover the viewed schedule. The project default covers every editable schedule."
            )
        if request.as_of_date < effective_at.date():
            warnings.append(
                "This comparison models the new policy at the selected date. Historical reports retain the policy previously in force."
            )
        if needs_steps:
            warnings.append(f"{needs_steps} changed activities have no dated weighted milestones.")
        if needs_completion:
            warnings.append(f"{needs_completion} completed activities need an EVM completion date.")
        return {
            "preview_token": token,
            "changed_count": len(updates),
            "matched_count": plan.matched,
            "rows": updates,
            "before": before,
            "after": after,
            "warnings": warnings,
            "applied": apply,
        }
