"""Exercise the native app lifecycle and admission on the audit-owned database."""

import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import update
from sqlalchemy.engine import make_url


async def main():
    assert os.environ.get("N9_ACCESS_AUDIT_DISPOSABLE") == "1"
    assert make_url(os.environ["DATABASE_URL"]).database.startswith("n9_access_")
    assert os.environ.get("SEED_DEMO") == "false"
    namespace = uuid4()
    os.environ["N9_ACCESS_INSTALLATION_ID"] = str(namespace)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.config import get_settings
    from app.database import async_session_factory
    from app.main import create_app
    from app.modules.n9_access_control.models import PolicyRevision, UserPolicy
    from app.modules.projects.models import Project
    from app.modules.users.models import User
    from app.modules.users.service import create_access_token

    app = create_app()
    async with app.router.lifespan_context(app):
        async with async_session_factory.begin() as session:
            user = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
            admin = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="admin")
            session.add_all([user, admin])
            await session.flush()
            project = Project(name="N9 fixture", owner_id=user.id)
            session.add(project)
            session.add(PolicyRevision(tenant_id=namespace, revision=1))
            session.add(UserPolicy(tenant_id=namespace, user_id=user.id, mode="LEGACY", revision=1))
        auth = {"Authorization": f"Bearer {create_access_token(user, get_settings())}"}
        admin_auth = {"Authorization": f"Bearer {create_access_token(admin, get_settings())}"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            checks = []
            async def check(path, headers, expected):
                response = await client.get(path, headers=headers)
                checks.append({"path": path, "status": response.status_code})
                assert response.status_code == expected, (path, response.status_code, response.text[:250])
                return response
            await check("/api/v1/projects/", auth, 200)
            await check("/api/v1/projects/", admin_auth, 200)
            async with async_session_factory.begin() as session:
                await session.execute(update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED"))
            for path in ("/api/v1/projects/", f"/api/v1/projects/{project.id}"):
                await check(path, auth, 403)
            me = await check("/api/v1/users/me/", auth, 200)
            assert me.json()["authz_mode"] == "MANAGED" and me.json()["permissions"] == []
            await check("/api/v1/projects/", admin_auth, 200)
            print(json.dumps({"checks": checks, "native_admin_preserved": True, "fixture_only": True}))


if __name__ == "__main__":
    asyncio.run(main())
