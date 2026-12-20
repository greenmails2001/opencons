"""Mounted enterprise workflow approval and rejection under complete grants."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.enterprise_workflows import router
from app.modules.enterprise_workflows.models import ApprovalRequest, ApprovalWorkflow
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.enterprise_workflow_adapters import bind_enterprise_workflow_adapters
from app.modules.n9_access_control.models import GroupScope, PermissionProfile, ProfileModule, UserGroup
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token

KEY = "enterprise_workflows.decide"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected,final_status",
    [
        ("approve", 200, "approved"),
        ("reject", 200, "rejected"),
        ("assignee", 200, "approved"),
        ("other_assignee", 403, "pending"),
        ("wrong_rank", 403, "pending"),
        ("split", 403, "pending"),
        ("foreign_target", 403, "pending"),
        ("foreign_project", 404, "pending"),
    ],
)
async def test_enterprise_decision(case, scenario, expected, final_status):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("enterprise_workflows", {KEY: Role.EDITOR})
    async with factory.begin() as session:
        user.role = "manager"
        await session.execute(update(User).where(User.id == user.id).values(role=user.role))
        other = Project(name="Other project", owner_id=user.id)
        session.add(other)
        await session.flush()
        step = {"name": "Manager review", "role": "manager"}
        if scenario == "assignee":
            step["assignee_id"] = str(user.id)
        if scenario in {"other_assignee", "foreign_project"}:
            outsider = User(email="outsider@example.test", hashed_password="fixture", role="manager")
            session.add(outsider)
            await session.flush()
            if scenario == "other_assignee":
                step["assignee_id"] = str(outsider.id)
            else:
                await session.execute(update(Project).where(Project.id == project.id).values(owner_id=outsider.id))
        workflow = ApprovalWorkflow(project_id=project.id, entity_type="invoice", name="Invoice approval", steps=[step])
        invoice = Invoice(
            project_id=other.id if scenario == "foreign_target" else project.id,
            invoice_number="TEST",
            invoice_date="2026-12-01",
            invoice_direction="receivable",
        )
        session.add_all([workflow, invoice])
        await session.flush()
        approval = ApprovalRequest(
            workflow_id=workflow.id, entity_type="invoice", entity_id=str(invoice.id), requested_by=user.id
        )
        session.add(approval)

    await shared.policy(case, group=False)
    async with factory.begin() as session:
        if scenario == "split":
            await shared.add_grant(session, user.id, selected=KEY, scope="PROJECT_SET")
            group = await session.scalar(select(UserGroup))
            session.add(GroupScope(tenant_id=shared.NS, group_id=group.id, project_id=other.id))
            await session.execute(update(PermissionProfile).values(base_role="manager"))
        await shared.add_grant(session, user.id, selected=KEY)
        if scenario not in {"split", "wrong_rank"}:
            await session.execute(update(PermissionProfile).values(base_role="manager"))
        await session.execute(update(ProfileModule).values(module_key="enterprise_workflows", access_level="FULL"))

    app = FastAPI()
    bind_enterprise_workflow_adapters(app)
    endpoints = {endpoint for endpoint, _ in app.state.n9_permission_adapters}
    app.router.routes.extend(route for route in router.router.routes if getattr(route, "endpoint", None) in endpoints)
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post(
            f"/requests/{approval.id}/{'reject' if scenario == 'reject' else 'approve'}/",
            headers={"Authorization": f"Bearer {token}"},
        )
    assert response.status_code == expected, response.text[:500]
    async with factory() as session:
        actual = await session.get(ApprovalRequest, approval.id)
        assert actual.status == final_status
