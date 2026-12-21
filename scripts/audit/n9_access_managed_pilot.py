"""Verify the Managed read pilot through the full mounted app and a disposable database."""
import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from sqlalchemy.engine import make_url


async def main():
    assert os.environ.get("N9_ACCESS_AUDIT_DISPOSABLE") == "1"
    assert make_url(os.environ["DATABASE_URL"]).database == "n9_access_audit"
    assert os.environ.get("SEED_DEMO") == "false"
    os.environ["N9_ACCESS_INSTALLATION_ID"] = str(uuid4())
    expanded = os.environ.get("N9_ACCESS_MANAGED_PILOT_SCOPE") == "projects-boq"
    pilot_id = uuid4()
    os.environ["N9_ACCESS_MANAGED_PILOT_USER_IDS"] = str(pilot_id)
    sys.path.insert(0, str(Path.cwd()))
    from app.config import get_settings
    from app.core.module_loader import module_loader
    from app.database import async_session_factory
    from app.main import create_app
    from app.modules.boq.models import BOQ
    from app.modules.projects.models import Project
    from app.modules.users.models import User
    from app.modules.users.service import create_access_token

    app = create_app()
    async with app.router.lifespan_context(app):
        await module_loader._load_module("oe_n9_access_control", app)
        async with async_session_factory.begin() as session:
            admin = User(email="admin-pilot@example.test", hashed_password="fixture", role="admin")
            member = User(id=pilot_id, email="member-pilot@example.test", hashed_password="fixture", role="editor")
            session.add_all([admin, member])
            await session.flush()
            project = Project(name="Pilot project", owner_id=member.id)
            foreign = Project(name="Other project", owner_id=admin.id)
            other = Project(name="Other owned project", owner_id=member.id)
            session.add_all([project, foreign, other])
            await session.flush()
            bill = BOQ(name="Pilot bill", project_id=project.id, created_by=member.id)
            other_bill = BOQ(name="Other bill", project_id=other.id, created_by=member.id)
            session.add_all([bill, other_bill])
            await session.flush()
        admin_headers = {"Authorization": f"Bearer {create_access_token(admin, get_settings())}"}
        member_headers = {"Authorization": f"Bearer {create_access_token(member, get_settings())}"}
        checks = []
        prefix = "/api/v1/n9-access-control"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
            async def call(method, path, expected, *, body=None, headers=admin_headers):
                response = await client.request(method, path, headers=headers, json=body)
                checks.append({"method": method, "path": path, "status": response.status_code})
                assert response.status_code in expected, (method, path, response.status_code, response.text[:500])
                return response.json()

            # Exercise and restore the native matrix before approving the checkpoint.
            matrix_path = "/api/v1/admin/permissions/matrix"
            permission_path = "/api/v1/admin/permissions/projects.read"
            matrix = await call("GET", matrix_path, {200})
            native_role = next(p["min_role"] for mod in matrix["modules"] for p in mod["permissions"] if p["key"] == "projects.read")
            await call("PATCH", permission_path, {403}, body={"min_role": "manager"}, headers=member_headers)
            changed = await call("PATCH", permission_path, {200}, body={"min_role": "manager"})
            assert changed["previous_min_role"] == native_role and changed["new_min_role"] == "manager"
            restricted_catalog = await call("GET", prefix + "/catalog/", {200})
            assert "projects.read" not in restricted_catalog["role_permissions"]["viewer"]
            await call("PATCH", permission_path, {200}, body={"min_role": native_role})
            catalog = await call("GET", prefix + "/catalog/", {200})
            assert "admin" not in catalog["base_roles"]
            assert "projects.read" in catalog["role_permissions"]["viewer"]
            assert "projects.update" not in catalog["role_permissions"]["viewer"]
            await call("GET", "/api/v1/n9_access_control/catalog/", {200})
            await call("GET", prefix + "/catalog/", {403}, headers=member_headers)
            await call("POST", prefix + "/profiles/", {400, 422}, body={
                "name": "Ceiling violation", "base_role": "viewer", "permissions": ["projects.update"],
            })
            profiles = []
            for name, role, key, cap in (("Read projects", "viewer", "projects.read", "VIEW"), ("Update projects", "editor", "projects.update", "EDIT")):
                result = await call("POST", prefix + "/profiles/", {201}, body={
                    "name": name, "base_role": role, "permissions": [key], "modules": {"projects": cap},
                })
                profiles.append(result["id"])
            if expanded:
                result = await call("POST", prefix + "/profiles/", {201}, body={
                    "name": "BOQ work", "base_role": "editor",
                    "permissions": ["boq.read", "boq.create", "boq.update", "boq.export"],
                    "modules": {"boq": "FULL"},
                })
                profiles.append(result["id"])
            group = await call("POST", prefix + "/groups/", {201}, body={
                "name": "Pilot group", "scope_mode": "PROJECT_SET",
            })
            group_path = prefix + "/groups/" + group["id"]
            group = await call("PUT", group_path + "/profiles/", {200}, body={
                "expected_revision": group["revision"], "profile_ids": profiles,
            })
            assert set(group["profile_ids"]) == set(profiles)
            scope = await call("PUT", group_path + "/scope/", {200}, body={
                "expected_revision": group["revision"], "scope_mode": "PROJECT_SET", "project_ids": [str(project.id)],
            })
            await call("PUT", group_path + "/members/", {200}, body={
                "expected_revision": scope["revision"], "user_ids": [str(member.id)],
            })
            user_path = prefix + "/users/" + str(member.id)
            status = await call("GET", user_path + "/mode/", {200})
            assert status["mode"] == "LEGACY"
            checkpoint = await call("GET", prefix + "/registry-checkpoint/", {200})
            await call("PUT", prefix + "/registry-checkpoint/", {200}, body={
                "expected_revision": checkpoint["policy_revision"],
                "fingerprint": checkpoint["fingerprint"],
                "native_marker": checkpoint["native_marker"],
            })
            for target, expected in ((project, "ALLOW"), (foreign, None)):
                preview = await call("GET", user_path + "/projects/" + str(target.id) + "/access-preview/", {200})
                assert preview["preview_only"] and preview["mode"] == "LEGACY"
                read = next(row for row in preview["decisions"] if row["permission"] == "projects.read")
                assert (read["code"] == "ALLOW") == (expected == "ALLOW"), read
                assert bool(read["group_id"] and read["profile_id"]) == (expected == "ALLOW"), read
            await call("PUT", user_path + "/mode/", {200}, body={
                "expected_revision": 0, "mode": "MANAGED",
            })
            active = await call("GET", user_path + "/mode/", {200})
            assert active["mode"] == "MANAGED"
            visible = await call("GET", "/api/v1/projects/", {200}, headers=member_headers)
            assert [item["id"] for item in visible] == [str(project.id)]
            await call("GET", "/api/v1/projects/" + str(project.id), {200}, headers=member_headers)
            await call("GET", "/api/v1/projects/" + str(foreign.id), {404}, headers=member_headers)
            await call("GET", "/api/v1/projects/" + str(other.id), {403}, headers=member_headers)
            project_path = "/api/v1/projects/" + str(project.id)
            if expanded:
                updated = await call("PATCH", project_path, {200}, body={"name": "Renamed project"}, headers=member_headers)
                assert updated["name"] == "Renamed project"
                await call("PATCH", "/api/v1/projects/" + str(other.id), {403}, body={"name": "Denied"}, headers=member_headers)
                boq_path = "/api/v1/boq/boqs/" + str(bill.id)
                await call("GET", boq_path, {200}, headers=member_headers)
                await call("GET", "/api/v1/boq/boqs/" + str(other_bill.id), {403}, headers=member_headers)
                created = await call("POST", "/api/v1/boq/boqs/", {201}, body={
                    "project_id": str(project.id), "name": "New bill",
                }, headers=member_headers)
                updated_bill = await call("PATCH", boq_path, {200}, body={"name": "Updated bill"}, headers=member_headers)
                assert updated_bill["name"] == "Updated bill"
                await call("DELETE", "/api/v1/boq/boqs/" + created["id"], {403}, headers=member_headers)
                await call("POST", boq_path + "/duplicate/", {403}, headers=member_headers)
                async with async_session_factory() as session:
                    assert (await session.get(BOQ, bill.id)).name == "Updated bill"
                    assert (await session.get(BOQ, other_bill.id)).name == "Other bill"
                    assert await session.get(BOQ, UUID(created["id"]))
            else:
                await call("PATCH", project_path, {403}, body={"name": "Denied"}, headers=member_headers)
            await call("GET", prefix + "/catalog/", {403}, headers=member_headers)
            await call("GET", "/api/v1/projects/", {200})
            os.environ.pop("N9_ACCESS_MANAGED_PILOT_USER_IDS")
            await call("GET", "/api/v1/projects/", {403}, headers=member_headers)
            await call("PUT", user_path + "/mode/", {200}, body={"expected_revision": active["revision"], "mode": "LEGACY"})
            await call("GET", "/api/v1/projects/", {200}, headers=member_headers)
        print(json.dumps({"fixture_only": True, "checks": checks, "managed_read_pilot_verified": True, "projects_boq_pilot_verified": expanded}, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
