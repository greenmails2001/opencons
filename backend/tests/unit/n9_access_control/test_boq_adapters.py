"""Actual native BOQ endpoints with shared Managed resource contracts."""

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.core.module_loader import module_loader
from app.core.permissions import Role
from app.dependencies import managed_http_admission
from app.modules.boq import router as boq
from app.modules.boq.models import BOQ
from app.modules.n9_access_control.models import GroupScope, ProfileModule, UserGroup
from app.modules.n9_access_control.pilot import bind_managed_pilot
from app.modules.projects.models import Project
from app.modules.teams.models import Team, TeamMembership
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,operation,key,scenario,expected",
    [
        ("GET", "detail", "boq.read", "allow", 200),
        ("GET", "detail", "boq.read", "scope", 403),
        ("GET", "detail", "boq.read", "foreign", 404),
        ("GET", "detail", "boq.read", "member", 200),
        ("GET", "structured", "boq.read", "allow", 200),
        ("GET", "activity", "boq.read", "allow", 200),
        ("PATCH", "detail", "boq.update", "allow", 200),
        ("PATCH", "detail", "boq.update", "omitted", 403),
        ("PATCH", "detail", "boq.update", "split", 403),
        ("GET", "list", "boq.read", "allow", 200),
        ("GET", "list", "boq.read", "scope", 403),
        ("POST", "batch", "boq.read", "allow", 200),
        ("POST", "batch", "boq.read", "scope", 200),
        ("POST", "batch", "boq.read", "omitted", 403),
        ("POST", "batch", "boq.read", "missing_filter", 503),
        ("POST", "create", "boq.create", "allow", 201),
        ("POST", "create", "boq.create", "scope", 403),
        ("GET", "csv", "boq.export", "allow", 200),
        ("GET", "csv", "boq.export", "view", 403),
        ("GET", "csv_alias", "boq.export", "allow", 200),
        ("GET", "excel", "boq.export", "allow", 200),
        ("GET", "pdf", "boq.export", "allow", 200),
        ("GET", "gaeb", "boq.export", "allow", 200),
        ("GET", "bc3", "boq.export", "allow", 200),
        ("DELETE", "detail", "boq.delete", "allow", 204),
    ],
)
async def test_boq_operations(case, monkeypatch, method, operation, key, scenario, expected):
    factory, user, project, registry, _ = case
    registry.register_module_permissions(
        "boq",
        {
            "boq.read": Role.VIEWER,
            "boq.create": Role.VIEWER,
            "boq.update": Role.VIEWER,
            "boq.delete": Role.EDITOR,
            "boq.export": Role.VIEWER,
        },
    )
    async with factory.begin() as session:
        other = Project(name="Other project", owner_id=user.id)
        session.add(other)
        await session.flush()
        if scenario in {"foreign", "member"}:
            owner = shared.User(email="foreign@example.test", hashed_password="fixture", role="editor")
            session.add(owner)
            await session.flush()
            await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
            if scenario == "member":
                team = Team(project_id=project.id, name="Fixture team")
                session.add(team)
                await session.flush()
                session.add(TeamMembership(team_id=team.id, user_id=user.id))
        bill = BOQ(name="Original", project_id=project.id, created_by=user.id)
        session.add_all([bill, BOQ(name="Other bill", project_id=other.id, created_by=user.id)])
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(
            session, user.id, selected=shared.KEY if scenario == "omitted" else key, scope="PROJECT_SET"
        )
        group = (await session.scalars(select(UserGroup))).one()
        session.add(
            GroupScope(
                tenant_id=shared.NS,
                group_id=group.id,
                project_id=other.id if scenario in {"scope", "split"} else project.id,
            )
        )
        if scenario == "split":
            await shared.add_grant(session, user.id, selected="boq.read")
        await session.execute(
            update(ProfileModule).values(module_key="boq", access_level="VIEW" if scenario == "view" else "FULL")
        )
    monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_USER_IDS", str(user.id))
    monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_SCOPE", "projects-boq")
    monkeypatch.setattr(get_settings(), "app_env", "development")
    monkeypatch.setattr(module_loader, "get_module", lambda name: object())
    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(boq.router)
    bind_managed_pilot(app)
    if scenario == "missing_filter":
        from dataclasses import replace

        bindings = app.state.n9_permission_adapters
        original = bindings[boq.list_boqs_by_projects, "boq.read"]

        async def scalar_only(request, session, principal):
            result = await original.resolve(request, session, principal)
            return result.resources[0]

        bindings[boq.list_boqs_by_projects, "boq.read"] = replace(original, resolve=scalar_only)
    token = create_access_token(user, get_settings())
    paths = {
        "detail": f"/boqs/{bill.id}",
        "structured": f"/boqs/{bill.id}/structured/",
        "activity": f"/boqs/{bill.id}/activity/",
        "list": f"/boqs/?project_id={project.id}",
        "batch": "/boqs/by-projects/?limit=1",
        "create": "/boqs/",
        "csv": f"/boqs/{bill.id}/export/csv",
        "csv_alias": f"/boqs/{bill.id}/export/csv/",
        "excel": f"/boqs/{bill.id}/export/excel",
        "pdf": f"/boqs/{bill.id}/export/pdf",
        "gaeb": f"/boqs/{bill.id}/export/gaeb",
        "bc3": f"/boqs/{bill.id}/export/bc3",
    }
    data = (
        {"name": "Updated"}
        if method == "PATCH"
        else {"project_ids": [str(project.id), str(other.id)]}
        if operation == "batch"
        else {"name": "Created", "project_id": str(project.id)}
        if method == "POST"
        else None
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        response = await client.request(
            method, paths[operation], json=data, headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == expected, response.text[:500]
    async with factory() as session:
        loaded = await session.get(BOQ, bill.id)
        if method == "DELETE":
            assert loaded is None
        else:
            assert loaded.name == ("Updated" if method == "PATCH" and expected == 200 else "Original")
        if operation == "create":
            names = (await session.scalars(select(BOQ.name).where(BOQ.project_id == project.id))).all()
            assert ("Created" in names) == (expected == 201)
    if operation == "list" and expected == 200:
        assert {item["name"] for item in response.json()} == {"Original"}
    if operation == "batch" and expected == 200:
        selected = other.id if scenario == "scope" else project.id
        assert set(response.json()) == {str(selected)}
        assert {item["name"] for item in response.json()[str(selected)]} == (
            {"Other bill"} if scenario == "scope" else {"Original"}
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("restricted_kind", ["boq", "boq_section"])
async def test_managed_boq_visibility_applies_before_pagination(case, monkeypatch, restricted_kind):
    from app.modules.boq.models import Position
    from app.modules.teams.models import EntityVisibility

    factory, user, project, registry, _ = case
    registry.register_module_permissions("boq", {"boq.read": Role.VIEWER})
    async with factory.begin() as session:
        owner = shared.User(email="visibility-owner@example.test", hashed_password="fixture", role="editor")
        session.add(owner)
        await session.flush()
        await session.execute(update(Project).where(Project.id == project.id).values(owner_id=owner.id))
        member_team = Team(project_id=project.id, name="Member")
        private_team = Team(project_id=project.id, name="Private")
        visible = BOQ(name="Visible", project_id=project.id, created_by=user.id)
        hidden = BOQ(name="Hidden", project_id=project.id, created_by=owner.id)
        session.add_all([member_team, private_team, visible, hidden])
        await session.flush()
        restricted_id = hidden.id
        if restricted_kind == "boq_section":
            section = Position(boq_id=hidden.id, ordinal="1", description="Hidden section", unit="")
            session.add(section)
            await session.flush()
            restricted_id = section.id
        session.add_all([
            TeamMembership(team_id=member_team.id, user_id=user.id),
            EntityVisibility(team_id=private_team.id, entity_type=restricted_kind, entity_id=str(restricted_id)),
        ])
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id, selected="boq.read")
        await session.execute(update(ProfileModule).values(module_key="boq", access_level="VIEW"))
    monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_USER_IDS", str(user.id))
    monkeypatch.setenv("N9_ACCESS_MANAGED_PILOT_SCOPE", "projects-boq")
    monkeypatch.setattr(get_settings(), "app_env", "development")
    monkeypatch.setattr(module_loader, "get_module", lambda name: object())
    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(boq.router)
    bind_managed_pilot(app)
    headers = {"Authorization": f"Bearer {create_access_token(user, get_settings())}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        detail = await client.get(f"/boqs/{hidden.id}", headers=headers)
        assert detail.status_code == 404
        page = await client.get(f"/boqs/?project_id={project.id}&limit=1", headers=headers)
        assert page.status_code == 200, page.text
        assert [row["id"] for row in page.json()] == [str(visible.id)]
        batch = await client.post("/boqs/by-projects/?limit=1", headers=headers, json={"project_ids": [str(project.id)]})
        assert batch.status_code == 200, batch.text
        assert [row["id"] for row in batch.json()[str(project.id)]] == [str(visible.id)]
