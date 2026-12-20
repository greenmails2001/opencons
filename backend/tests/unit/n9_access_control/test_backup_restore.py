"""Verify the actual PostgreSQL dump carries policy state and denies after restore."""

from pathlib import Path

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests._pg import isolated_database_url
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import dependencies
from app.core.embedded_pg import _safe_pgexec
from app.modules.n9_access_control.models import GroupMember, PolicyRevision, UserPolicy
from app.modules.users.router import router as users_router
from app.modules.users.service import create_access_token
from app.config import get_settings


@pytest.mark.asyncio
async def test_restored_policy_does_not_reopen_managed_native_access(case, monkeypatch, tmp_path: Path):
    factory, user, _, _, engine = case
    await shared.policy(case, selected=shared.READ)
    source = engine.url.set(drivername="postgresql")
    assert source.database.startswith("oe_test_")
    archive = tmp_path / "fixture.dump"
    _safe_pgexec("pg_dump", [
        "--format=custom", "--no-owner", "--file", str(archive),
        "--dbname", source.render_as_string(hide_password=False),
    ])
    assert archive.stat().st_size > 0

    with isolated_database_url() as url:
        target = make_url(url)
        assert target.database.startswith("oe_test_") and target.database != source.database
        target_engine = create_async_engine(target)
        try:
            async with target_engine.begin() as connection:
                await connection.execute(text("DROP SCHEMA public CASCADE"))
                await connection.execute(text("CREATE SCHEMA public"))
            _safe_pgexec("pg_restore", [
                "--exit-on-error", "--no-owner",
                "--dbname", target.set(drivername="postgresql").render_as_string(hide_password=False),
                str(archive),
            ])
            restored = async_sessionmaker(target_engine, expire_on_commit=False)
            async with restored() as session:
                policy = (await session.scalars(select(UserPolicy))).one()
                assert policy.mode == "MANAGED" and policy.user_id == user.id
                assert (await session.scalars(select(PolicyRevision))).one().revision == 3
                assert (await session.scalars(select(GroupMember))).one().user_id == user.id
            monkeypatch.setattr(dependencies, "async_session_factory", restored)
            app = FastAPI(dependencies=[Depends(dependencies.managed_http_admission)])
            app.include_router(users_router, prefix="/users")

            @app.get("/protected")
            async def protected(user_id: dependencies.CurrentUserId):
                return user_id

            headers = {"Authorization": f"Bearer {create_access_token(user, get_settings())}"}
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
                me = await client.get("/users/me/", headers=headers)
                assert me.status_code == 200 and me.json()["authz_mode"] == "MANAGED"
                assert (await client.get("/protected", headers=headers)).status_code == 403
        finally:
            await target_engine.dispose()
