"""Mounted native BOQ author exception must never catch Managed refusal."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select, update
from tests.unit.n9_access_control.test_permission_gate import add_grant, case, policy  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.boq.models import BOQ
from app.modules.boq.router import delete_boq
from app.modules.n9_access_control.models import ProfileModule, registry_state
from app.modules.n9_access_control.permission_gate import NativeResource, ResourceAdapter, bind_resource_adapter
from app.modules.n9_access_control.policy_engine import Action, ResourceContext
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,role,grant,scenario,expected",
    [
        ("LEGACY", "viewer", False, "normal", 204),
        (None, "viewer", False, "normal", 204),
        (None, "admin", False, "foreign", 204),
        ("MANAGED", "viewer", True, "normal", 403),
        ("MANAGED", "editor", False, "normal", 403),
        ("MANAGED", "editor", True, "normal", 204),
        ("MANAGED", "editor", True, "alias", 204),
        ("MANAGED", "editor", True, "unbound", 403),
        ("MANAGED", "editor", True, "foreign", 404),
        ("MANAGED", "editor", True, "outage", 503),
    ],
)
async def test_actual_boq_delete(case, mode, role, grant, scenario, expected):
    factory, user, project, registry, _ = case
    registry.register_module_permissions("boq", {"boq.delete": Role.EDITOR})
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == user.id).values(role=role))
        user.role = role
        if scenario == "foreign":
            other = User(email="foreign-owner@example.test", role="editor", hashed_password="fixture")
            session.add(other)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=other.id))
        boq = BOQ(name="Fixture bill", project_id=project.id, created_by=user.id)
        session.add(boq)
    if mode:
        await policy(case, mode=mode, group=False)
    if grant:
        async with factory.begin() as session:
            await add_grant(session, user.id, selected="boq.delete")
            await session.execute(update(ProfileModule).values(module_key="boq", access_level="FULL"))
    if scenario == "outage":
        async with factory.begin() as session:
            await session.execute(delete(registry_state))

    app = FastAPI()
    app.add_api_route("/boqs/{boq_id}", delete_boq, methods=["DELETE"], status_code=204)
    app.add_api_route("/alias/{boq_id}", delete_boq, methods=["DELETE"], status_code=204, include_in_schema=False)

    async def resource(request, session, principal):
        row = (
            await session.execute(
                select(BOQ.id, BOQ.project_id, Project.owner_id)
                .join(Project)
                .where(BOQ.id == request.path_params["boq_id"])
            )
        ).one_or_none()
        if row is None:
            return None
        context = ResourceContext(
            "boq", "boq", str(row.id), str(row.project_id), principal.tenant_id, None, Action.RESTRICTED
        )
        return NativeResource(context, str(row.owner_id) == principal.user_id)

    if scenario != "unbound":
        bind_resource_adapter(app, delete_boq, "boq.delete", ResourceAdapter("boq", "boq", Action.RESTRICTED, resource))
    token = create_access_token(user, get_settings())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        path = "alias" if scenario == "alias" else "boqs"
        response = await client.delete(f"/{path}/{boq.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == expected, response.text
    async with factory() as session:
        exists = await session.get(BOQ, boq.id) is not None
    assert exists == (expected != 204)
