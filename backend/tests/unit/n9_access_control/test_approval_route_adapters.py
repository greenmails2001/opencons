"""Mounted approval decisions exercise both bounded grants and native workflow rules."""

from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.approval_routes import router
from app.modules.approval_routes.models import Instance, Route, Step, StepState
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.approval_route_adapters import bind_approval_route_adapters
from app.modules.n9_access_control.models import GroupScope, PermissionProfile, ProfileModule, UserGroup
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token

KEY = "approval_routes.decide"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected,final_status",
    [
        ("role", 200, "approved"),
        ("reject", 200, "rejected"),
        ("named", 200, "approved"),
        ("different_approver", 403, "pending"),
        ("quorum", 200, "pending"),
        ("split", 403, "pending"),
        ("foreign_target", 403, "pending"),
        ("wrong_step", 403, "pending"),
        ("omitted", 403, "pending"),
        ("wrong_rank", 403, "pending"),
        ("projectless", 404, "pending"),
        ("missing", 404, "pending"),
        ("foreign_project", 404, "pending"),
    ],
)
async def test_scoped_decision(case, scenario, expected, final_status):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("approval_routes", {KEY: Role.EDITOR})
    async with factory.begin() as session:
        user.role = "manager"
        await session.execute(update(User).where(User.id == user.id).values(role=user.role))
        other = Project(name="Other project", owner_id=user.id)
        session.add(other)
        await session.flush()
        route = Route(name="Review invoice", target_kind="invoice", project_id=project.id)
        if scenario == "projectless":
            route.project_id = None
        if scenario == "foreign_project":
            owner = User(email="foreign@example.test", role="manager", hashed_password="fixture")
            session.add(owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
        invoice = Invoice(
            invoice_number="FIXTURE-1",
            invoice_date="2026-12-01",
            invoice_direction="receivable",
            project_id=other.id if scenario == "foreign_target" else project.id,
        )
        session.add_all([route, invoice])
        await session.flush()
        step = Step(route_id=route.id, ordinal=1, approver_role="manager", mode="any")
        if scenario in {"named", "different_approver"}:
            step.approver_role = None
            step.approver_user_id = user.id
            if scenario == "different_approver":
                approver = User(email="named@example.test", role="editor", hashed_password="fixture")
                session.add(approver)
                await session.flush()
                step.approver_user_id = approver.id
        if scenario == "quorum":
            step.mode = "all"
            step.required_approver_count = 2
        instance = Instance(
            route_id=route.id, target_kind="invoice", target_id=invoice.id, started_at=datetime.now(UTC)
        )
        session.add_all([step, instance])
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        if scenario == "split":
            await shared.add_grant(session, user.id, selected=KEY, scope="PROJECT_SET")
            group = await session.scalar(select(UserGroup))
            session.add(GroupScope(tenant_id=shared.NS, group_id=group.id, project_id=other.id))
            await session.execute(update(PermissionProfile).values(base_role="manager"))
        await shared.add_grant(session, user.id, selected=shared.KEY if scenario == "omitted" else KEY)
        if scenario not in {"split", "wrong_rank"}:
            await session.execute(update(PermissionProfile).values(base_role="manager"))
        await session.execute(update(ProfileModule).values(module_key="approval_routes", access_level="FULL"))

    app = FastAPI()
    bind_approval_route_adapters(app)
    app.router.routes.extend(
        route for route in router.router.routes if getattr(route, "endpoint", None) is router.submit_decision
    )
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post(
            f"/instances/{step.id if scenario == 'missing' else instance.id}/decide",
            json={
                "step_id": str(instance.id if scenario == "wrong_step" else step.id),
                "decision": "rejected" if scenario == "reject" else "approved",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == expected, response.text[:500]
    if scenario in {"foreign_target", "wrong_step", "omitted", "wrong_rank"}:
        assert response.json() == {"detail": "Access denied"}
    if scenario in {"projectless", "missing", "foreign_project"}:
        assert response.json() == {"detail": "Approval instance not found"}
    async with factory() as session:
        assert (await session.get(Instance, instance.id)).status == final_status
        count = await session.scalar(
            select(func.count()).select_from(StepState).where(StepState.instance_id == instance.id)
        )
        assert count == (1 if expected == 200 else 0)
