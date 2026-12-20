"""Admin-only dry-run uses complete project grants without enrollment."""

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.config import get_settings
from app.modules.n9_access_control.models import UserPolicy
from app.modules.n9_access_control.router import router
from app.modules.projects.models import Project
from app.modules.users.models import User
from app.modules.users.service import create_access_token


@pytest.mark.asyncio
async def test_project_preview_preserves_mode_and_reports_provenance(case):
    factory, user, project, *_ = case
    await shared.policy(case, selected=shared.READ)
    async with factory.begin() as session:
        admin = User(email="preview-admin@example.test", hashed_password="fixture", role="admin")
        other = Project(name="Foreign project")
        session.add(admin)
        await session.flush()
        other.owner_id = admin.id
        session.add(other)
        await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="LEGACY"))
    app = FastAPI()
    app.include_router(router)
    headers = {"Authorization": f"Bearer {create_access_token(admin, get_settings())}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for target, allowed in ((project, True), (other, False)):
            response = await client.get(f"/users/{user.id}/projects/{target.id}/access-preview/", headers=headers)
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["mode"] == "LEGACY" and data["preview_only"]
            read = next(row for row in data["decisions"] if row["permission"] == shared.READ)
            assert (read["code"] == "ALLOW") == allowed
            assert bool(read["group_id"] and read["profile_id"]) == allowed
        status = await client.get(f"/users/{user.id}/mode/", headers=headers)
        assert status.json()["mode"] == "LEGACY"
