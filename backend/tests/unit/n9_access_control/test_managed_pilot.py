"""Opt-in pilot: exercise native mounted handlers through the global HTTP gate."""

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.module_loader import module_loader
from app.dependencies import CurrentUserId, managed_http_admission
from app.modules.n9_access_control.models import GroupMember, GroupScope, UserGroup, UserPolicy
from app.modules.n9_access_control.pilot import bind_managed_pilot
from app.modules.n9_access_control.router import router
from app.modules.projects import router as projects
from app.modules.projects.models import Project
from app.modules.users import router as users
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
async def test_managed_pilot_native_http(case, monkeypatch):
    factory, user, project, *_ = case
    monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_USER_IDS", str(user.id))
    monkeypatch.delenv("N9_ACCESS_MANAGED_PILOT_SCOPE", raising=False)
    monkeypatch.setattr(get_settings(), "app_env", "development")
    monkeypatch.setattr(module_loader, "get_module", lambda name: object())
    # Prepare a known registry checkpoint and a bounded grant, then start Legacy.
    await shared.policy(case, selected=shared.READ)
    async with factory.begin() as session:
        policy = (await session.scalars(select(UserPolicy))).one()
        policy.mode = "LEGACY"
        group = (await session.scalars(select(UserGroup))).one()
        group.scope_mode = "PROJECT_SET"
        session.add(GroupScope(tenant_id=shared.NS, group_id=group.id, project_id=project.id))
        other = Project(name="Other owned project", owner_id=user.id)
        admin = User(email="admin-pilot@example.test", hashed_password="fixture", role="admin")
        session.add_all([other, admin])
        await session.flush()
        other_id = other.id

    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(router, prefix="/admin")
    app.include_router(projects.router, prefix="/projects")
    app.include_router(users.router, prefix="/users")
    bind_managed_pilot(app)

    @app.get("/unknown")
    async def unknown(subject: CurrentUserId):
        pytest.fail("Managed subject reached an unclassified operation")

    def headers(subject):
        return {"Authorization": f"Bearer {create_access_token(subject, get_settings())}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
        actor = headers(admin)
        member = headers(user)
        mode = f"/admin/users/{user.id}/mode/"
        status = await client.get(mode, headers=actor)
        assert status.json()["pilot_scope"] == "project-read"
        response = await client.put(mode, headers=actor, json={"mode": "MANAGED", "expected_revision": 2})
        assert response.status_code == 200, response.text
        assert response.json()["mode"] == "MANAGED"
        me = await client.get("/users/me/", headers=member)
        assert me.status_code == 200, me.text
        assert me.json()["managed_pilot_scope"] == "project-read"
        assert me.json()["permissions"] == []
        cap = "/users/me/managed-pilot/capabilities/"
        response = await client.get(cap, params={"project_id": str(project.id)}, headers=member)
        assert response.status_code == 200, response.text
        assert response.json() == {"permissions": ["projects.read"]}
        assert (await client.get(cap, params={"project_id": str(other_id)}, headers=member)).json() == {"permissions": []}
        assert (await client.get(cap, params={"project_id": str(project.id)}, headers=actor)).status_code == 403
        assert (await client.get(cap, headers=member)).status_code == 422
        result = await client.get("/projects/", headers=member)
        assert result.status_code == 200, result.text
        assert [p["id"] for p in result.json()] == [str(project.id)]
        assert (await client.get(f"/projects/{project.id}", headers=member)).status_code == 200
        assert (await client.get(f"/projects/{other_id}", headers=member)).status_code == 403
        assert (await client.patch(f"/projects/{project.id}", headers=member, json={"name": "denied"})).status_code == 403
        assert (await client.get("/unknown", headers=member)).status_code == 403
        monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_SCOPE", "unknown")
        assert (await client.get("/users/me/", headers=member)).json()["managed_pilot_scope"] is None
        assert (await client.get("/projects/", headers=member)).status_code == 403
        monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_SCOPE", "projects-boq")
        assert (await client.patch(f"/projects/{project.id}", headers=member, json={"name": "denied"})).status_code == 403
        assert (await client.get("/unknown", headers=member)).status_code == 403
        monkeypatch.delenv("N9_ACCESS_MANAGED_PILOT_SCOPE")
        async with factory.begin() as session:
            membership = (await session.scalars(select(GroupMember))).one()
            membership.active = False
        assert (await client.get(f"/projects/{project.id}", headers=member)).status_code == 403
        assert (await client.get(cap, params={"project_id": str(project.id)}, headers=member)).json() == {"permissions": []}
        async with factory.begin() as session:
            membership = (await session.scalars(select(GroupMember))).one()
            membership.active = True
        monkeypatch.setattr(get_settings(), "app_env", "production")
        assert (await client.get("/projects/", headers=member)).status_code == 403
        monkeypatch.setattr(get_settings(), "app_env", "development")
        monkeypatch.setattr(module_loader, "get_module", lambda name: None)
        assert (await client.get("/projects/", headers=member)).status_code == 403
        monkeypatch.setattr(module_loader, "get_module", lambda name: object())
        monkeypatch.delenv("N9_ACCESS_MANAGED_PILOT_USER_IDS")
        assert (await client.get("/projects/", headers=member)).status_code == 403
    async with factory() as session:
        assert (await session.get(Project, project.id)).name == "Fixture"
        assert (await session.scalars(select(UserPolicy))).one().mode == "MANAGED"
