"""Actual native branch merge requires both selected Managed actions."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.boq.branch_router import branch_router, merge_branch
from app.modules.boq.branch_service import BranchService
from app.modules.boq.models import BOQ, BOQBranch
from app.modules.n9_access_control.boq_adapters import bind_boq_adapters
from app.modules.n9_access_control.models import PermissionProfile, ProfileModule, ProfilePermission
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected", [("both", 200), ("missing_merge", 403), ("foreign_main", 404), ("other_project", 403)]
)
async def test_merge_has_both_scoped_permissions(case, scenario, expected):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("boq", {"boq.update": Role.VIEWER, "boq.branch_merge": Role.MANAGER})
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == user.id).values(role="manager"))
        user.role = "manager"
        main = BOQ(project_id=project.id, name="Main")
        session.add(main)
        await session.flush()
        branch = await BranchService(session).create_branch(main.id, name="Variant", actor_id=user.id)
        if scenario in {"foreign_main", "other_project"}:
            owner_id = user.id
            if scenario == "foreign_main":
                owner = User(email="foreign@example.test", hashed_password="fixture", role="manager")
                session.add(owner)
                await session.flush()
                owner_id = owner.id
            other = Project(name="Another project", owner_id=owner_id)
            session.add(other)
            await session.flush()
            await session.execute(update(BOQ).where(BOQ.id == main.id).values(project_id=other.id))
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id, selected="boq.update")
        profile = (await session.scalars(select(PermissionProfile))).one()
        profile.base_role = "manager"
        if scenario != "missing_merge":
            session.add(
                ProfilePermission(tenant_id=shared.NS, profile_id=profile.id, permission_key="boq.branch_merge")
            )
        await session.execute(update(ProfileModule).values(module_key="boq", access_level="FULL"))
    app = FastAPI()
    bind_boq_adapters(app)
    app.router.routes.extend(route for route in branch_router.routes if getattr(route, "endpoint", None) is merge_branch)
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.post(
            f"/boqs/{branch.id}/branch/merge/", json={"confirm": True}, headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == expected, response.text[:500]
    async with factory() as session:
        row = await session.scalar(select(BOQBranch).where(BOQBranch.boq_id == branch.id))
        assert row.status == ("merged" if expected == 200 else "open")
