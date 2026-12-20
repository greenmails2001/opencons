"""BI REST requires live admission on both credential paths."""

from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer, issue_key
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.modules.bi_feed.router import router
from app.modules.n9_access_control.models import UserPolicy
from app.modules.projects.models import Project
from app.modules.users.models import User


@pytest.mark.asyncio
async def test_bi_feed_blocks_both_credentials_after_mode_change(case):
    factory, actor, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    headers = bearer(case)
    key, _ = await issue_key(case, scopes=("bi:read",))
    async with factory.begin() as session:
        other = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
        session.add(other)
        await session.flush()
        foreign = Project(name="Foreign fixture", owner_id=other.id)
        session.add(foreign)
    app = FastAPI()
    app.include_router(router, prefix="/bi")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for credential in (headers, key):
            response = await client.get("/bi/feeds/projects.json", headers=credential, params={"limit": 1})
            assert response.status_code == 200, response.text
            assert response.json()["total"] == 1
            assert [row["id"] for row in response.json()["rows"]] == [str(project.id)]
            response = await client.get("/bi/feeds/projects.csv", headers=credential,
                                        params={"project_id": str(foreign.id)})
            assert response.status_code == 404
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        for credential in (headers, key, {**headers, **key}):
            for path in ("feeds", "feeds/projects.csv", "feeds/projects.json", "feeds/projects.parquet", "sql-status"):
                response = await client.get(f"/bi/{path}", headers=credential)
                assert response.status_code == 403, (path, response.text)
                assert response.json()["detail"] == "Managed operation is not admitted"
