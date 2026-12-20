"""Managed project and nested handlers preserve the native access boundary."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.permissions import Role
from app.modules.n9_access_control.models import GroupScope, PermissionProfile, ProfileModule, UserGroup
from app.modules.n9_access_control.project_adapters import bind_project_adapters
from app.modules.projects import router as projects
from app.modules.projects.models import Project, ProjectMilestone, ProjectWBS
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "operation,scenario,expected",
    [
        ("detail", "allow", 200),
        ("detail", "member", 200),
        ("detail", "foreign", 404),
        ("detail", "scope", 403),
        ("list", "allow", 200),
        ("list", "scope", 200),
        ("list", "omitted", 403),
        ("update", "allow", 200),
        ("update", "member", 403),
        ("update", "split", 403),
        ("update", "parent", 403),
        ("create", "allow", 201),
        ("create", "scope", 403),
        ("create", "parent", 403),
        ("create", "legacy_viewer", 201),
        ("wbs_list", "member", 200),
        ("wbs_update", "allow", 200),
        ("wbs_update", "foreign_nested", 404),
        ("wbs_create", "allow", 201),
        ("wbs_delete", "allow", 204),
        ("wbs_delete", "foreign_nested", 404),
        ("milestone_list", "allow", 200),
        ("milestone_list", "member", 403),
        ("milestone_create", "allow", 201),
        ("milestone_update", "allow", 200),
        ("milestone_update", "foreign_nested", 404),
        ("milestone_delete", "allow", 204),
        ("milestone_delete", "foreign_nested", 404),
        ("delete", "allow", 204),
        ("delete", "scope", 403),
    ],
)
async def test_project_operations(case, operation, scenario, expected):
    factory, user, project, registry, _ = case
    registry.register_module_permissions(
        "projects",
        {
            "projects.read": Role.VIEWER,
            "projects.create": Role.EDITOR,
            "projects.update": Role.EDITOR,
            "projects.delete": Role.MANAGER,
        },
    )
    key = (
        "projects.read"
        if operation in {"detail", "list", "wbs_list", "milestone_list"}
        else "projects.create"
        if operation == "create"
        else "projects.delete"
        if operation == "delete"
        else "projects.update"
    )
    async with factory.begin() as session:
        other = Project(name="Other project", owner_id=user.id)
        session.add(other)
        await session.flush()
        if scenario in {"foreign", "member"}:
            owner = User(email="foreign@example.test", hashed_password="fixture", role="editor")
            session.add(owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
            if scenario == "member":
                team = Team(project_id=project.id, name="Fixture team")
                session.add(team)
                await session.flush()
                session.add(TeamMembership(team_id=team.id, user_id=user.id))
        if operation == "delete" or scenario == "legacy_viewer":
            user.role = "viewer" if scenario == "legacy_viewer" else "manager"
            await session.execute(update(User).where(User.id == user.id).values(role=user.role))
        nested_project = other.id if scenario == "foreign_nested" else project.id
        wbs = ProjectWBS(project_id=nested_project, code="1", name="WBS")
        milestone = ProjectMilestone(project_id=nested_project, name="Milestone")
        session.add_all([wbs, milestone])
    if scenario != "legacy_viewer":
        await shared.policy(case, group=False)
        async with factory.begin() as session:
            await shared.add_grant(
                session,
                user.id,
                selected=shared.KEY if scenario == "omitted" else key,
                scope="NATIVE_ACCESSIBLE"
                if operation == "create" and scenario in {"allow", "parent"}
                else "PROJECT_SET",
            )
            group = (await session.scalars(select(UserGroup))).one()
            if operation != "create" or scenario not in {"allow", "parent"}:
                session.add(
                    GroupScope(
                        tenant_id=shared.NS,
                        group_id=group.id,
                        project_id=other.id if scenario in {"scope", "split"} else project.id,
                    )
                )
            if scenario == "split":
                await shared.add_grant(session, user.id, selected="projects.read")
            if operation == "delete":
                await session.execute(update(PermissionProfile).values(base_role="manager"))
            await session.execute(update(ProfileModule).values(access_level="FULL"))
    app = FastAPI()
    bind_project_adapters(app)
    endpoints = {endpoint for endpoint, _ in app.state.n9_permission_adapters}
    app.router.routes.extend(route for route in projects.router.routes if getattr(route, "endpoint", None) in endpoints)
    token = create_access_token(user, get_settings())
    args = {
        "detail": ("GET", f"/{project.id}", None),
        "list": ("GET", "/?limit=1", None),
        "update": ("PATCH", f"/{project.id}", {"name": "Updated"}),
        "create": ("POST", "/", {"name": "Created"}),
        "wbs_list": ("GET", f"/{project.id}/wbs/", None),
        "wbs_create": ("POST", f"/{project.id}/wbs/", {"code": "2", "name": "Created WBS"}),
        "wbs_update": ("PATCH", f"/{project.id}/wbs/{wbs.id}", {"name": "Updated WBS"}),
        "wbs_delete": ("DELETE", f"/{project.id}/wbs/{wbs.id}", None),
        "milestone_list": ("GET", f"/{project.id}/milestones/", None),
        "milestone_create": ("POST", f"/{project.id}/milestones/", {"name": "Created milestone"}),
        "milestone_update": ("PATCH", f"/{project.id}/milestones/{milestone.id}", {"name": "Updated milestone"}),
        "milestone_delete": ("DELETE", f"/{project.id}/milestones/{milestone.id}", None),
        "delete": ("DELETE", f"/{project.id}/", None),
    }
    method, path, data = args[operation]
    if scenario == "parent":
        data["parent_project_id"] = str(other.id)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        result = await client.request(method, path, json=data, headers={"Authorization": f"Bearer {token}"})
    assert result.status_code == expected, result.text[:500]
    if operation == "list" and expected == 200:
        assert [item["id"] for item in result.json()] == [str(other.id if scenario == "scope" else project.id)]
    async with factory() as session:
        loaded = await session.get(Project, project.id)
        assert loaded.name == ("Updated" if operation == "update" and expected == 200 else "Fixture")
        assert loaded.parent_project_id is None
        if operation == "delete":
            assert (loaded.status == "archived") == (expected == 204)
        if operation == "create":
            created = await session.scalar(select(Project.id).where(Project.name == "Created"))
            assert (created is not None) == (expected == 201)
        if operation == "wbs_update":
            assert (await session.get(ProjectWBS, wbs.id)).name == ("Updated WBS" if expected == 200 else "WBS")
        if operation == "milestone_update":
            assert (await session.get(ProjectMilestone, milestone.id)).name == (
                "Updated milestone" if expected == 200 else "Milestone"
            )
        if operation == "wbs_create":
            assert (
                await session.scalar(
                    select(ProjectWBS.id).where(ProjectWBS.project_id == project.id, ProjectWBS.name == "Created WBS")
                )
            ) is not None
        if operation == "milestone_create":
            assert (
                await session.scalar(
                    select(ProjectMilestone.id).where(
                        ProjectMilestone.project_id == project.id, ProjectMilestone.name == "Created milestone"
                    )
                )
            ) is not None
        if operation == "wbs_delete":
            assert (await session.get(ProjectWBS, wbs.id) is None) == (expected == 204)
        if operation == "milestone_delete":
            assert (await session.get(ProjectMilestone, milestone.id) is None) == (expected == 204)
