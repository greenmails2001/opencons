"""Authorization for BIM geometry and project-scoped Design credentials."""

from datetime import timedelta
from io import BytesIO
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import func, select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_key_permission_gate import bearer
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core.permissions import Role
from app.modules.bim_hub import router as bim
from app.modules.bim_hub.models import BIMModel
from app.modules.design import auth, router as design
from app.modules.design.models import DesignLinkCode, DesignLinkToken, DesignRevision
from app.modules.users.models import User
from app.modules.projects.models import Project
from app.dependencies import managed_http_admission
from uuid import uuid4
from app.modules.n9_access_control.models import UserPolicy


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "HEAD"])
async def test_geometry_rechecks_query_token_before_storage(case, monkeypatch, method):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("bim", {"bim.read": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        model = BIMModel(project_id=project.id, name="Fixture model")
        session.add(model)
    find = AsyncMock(return_value=("fixture.glb", ".glb"))
    monkeypatch.setattr(bim.bim_file_storage, "find_geometry_key", find)
    monkeypatch.setattr(bim.bim_file_storage, "presigned_geometry_url", lambda _: "http://fixture/model.glb")
    app = FastAPI()
    app.include_router(bim.router, prefix="/bim")
    token = bearer(case)["Authorization"].split(" ", 1)[1]
    route = f"/bim/models/{model.id}/geometry/"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        assert (await client.request(method, route, params={"token": token})).status_code == 307
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        assert (await client.request(method, route, params={"token": token})).status_code == 403
    assert find.await_count == 1


@pytest.mark.asyncio
async def test_bim_exports_and_tiles_are_scoped(case, monkeypatch):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("bim", {"bim.read": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        outsider = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
        session.add(outsider)
        await session.flush()
        foreign_project = Project(name="Foreign fixture", owner_id=outsider.id)
        session.add(foreign_project)
        await session.flush()
        model = BIMModel(project_id=project.id, name="Fixture")
        foreign = BIMModel(project_id=foreign_project.id, name="Foreign")
        session.add_all([model, foreign])
    cobie = AsyncMock(return_value=(b"fixture workbook", "cobie.xlsx"))
    elements = AsyncMock(return_value=(BytesIO(b"fixture elements"), "text/csv", "elements.csv"))
    boq = AsyncMock(return_value=(b"fixture boq", "boq.xlsx"))
    tile = AsyncMock(return_value=b"fixture tile")
    monkeypatch.setattr(bim.BIMHubService, "export_cobie", cobie)
    monkeypatch.setattr(bim.BIMHubService, "export_elements", elements)
    monkeypatch.setattr(bim.BIMHubService, "export_boq", boq)
    monkeypatch.setattr(bim.bim_file_storage, "presigned_geometry_url", lambda _: None)
    monkeypatch.setattr(bim.bim_file_storage, "read_tile", tile)
    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(bim.router, prefix="/bim")
    headers = bearer(case)
    cases = [
        ("GET", "/export/cobie.xlsx", cobie),
        ("GET", "/export/elements.csv", elements),
        ("POST", "/export/boq.xlsx", boq),
        ("GET", f"/tiles/{'a' * 64}/", tile),
    ]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for method, path, operation in cases:
            result = await client.request(method, f"/bim/models/{model.id}{path}", headers=headers)
            assert result.status_code == 200, result.text
            assert result.headers["cache-control"] == "private, no-store"
            assert (await client.request(method, f"/bim/models/{foreign.id}{path}", headers=headers)).status_code == 404
            assert operation.await_count == 1
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        for method, path, operation in cases:
            result = await client.request(method, f"/bim/models/{model.id}{path}", headers=headers)
            assert result.status_code == 403
            assert operation.await_count == 1


@pytest.mark.asyncio
async def test_design_revision_download_checks_both_credentials(case, monkeypatch, tmp_path):
    from app.core import storage

    factory, actor, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    token = auth.new_secret(auth.TOKEN_PREFIX)
    async with factory.begin() as session:
        rev = DesignRevision(
            project_id=project.id, number=1, source_kind="generated", depth_level="",
            manifest={"files": [{"path": "fixture.txt"}]}, storage_prefix="fixture-revision",
            package_sha256="0" * 64, package_bytes=7, author_user_id=actor.id,
        )
        link = DesignLinkToken(token_hash=auth.digest(token), user_id=actor.id, project_id=project.id,
                               expires_at=auth.now_utc() + timedelta(minutes=5))
        session.add_all([rev, link])
    backend = storage.LocalStorageBackend(tmp_path)
    from app.modules.design.revisions import file_key

    await backend.put(file_key(rev.storage_prefix, "fixture.txt"), b"fixture")
    monkeypatch.setattr(storage, "get_storage_backend", lambda: backend)
    app = FastAPI()
    app.include_router(design.router, prefix="/design")
    path = f"/design/revisions/{rev.id}/files/fixture.txt"
    credentials = [bearer(case), {"Authorization": f"Bearer {token}"}]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for headers in credentials:
            response = await client.get(path, headers=headers)
            assert response.status_code == 200
            assert response.content == b"fixture"
            assert response.headers["cache-control"] == "private, no-store"
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        for headers in credentials:
            response = await client.get(path, headers=headers)
            assert response.status_code == 403


@pytest.mark.asyncio
async def test_design_revocation_blocks_exchange_and_existing_editor(case, monkeypatch):
    factory, actor, project, *_ = case
    await shared.policy(case, mode="LEGACY", group=False)
    codes = [auth.new_secret(), auth.new_secret()]
    async with factory.begin() as session:
        for code in codes:
            session.add(
                DesignLinkCode(
                    code_hash=auth.digest(code), project_id=project.id, user_id=actor.id,
                    action="join", expires_at=auth.now_utc() + timedelta(minutes=5),
                )
            )
    monkeypatch.setattr(design.exchange_limiter, "is_allowed", lambda *_: (True, 0))
    app = FastAPI()
    app.include_router(design.router, prefix="/design")

    @app.get("/editor")
    async def editor(principal: auth.Principal = Depends(auth.get_principal)):
        return {"project_id": str(principal.project_id)}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        result = await client.post("/design/link/exchange", json={"code": codes[0]})
        assert result.status_code == 200, result.text
        headers = {"Authorization": f"Bearer {result.json()['token']}"}
        assert (await client.get("/editor", headers=headers)).status_code == 200
        async with factory() as session:
            last_used = await session.scalar(select(DesignLinkToken.last_used_at))
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        assert (await client.post("/design/link/exchange", json={"code": codes[1]})).status_code == 403
        assert (await client.get("/editor", headers=headers)).status_code == 403

    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(DesignLinkToken)) == 1
        assert await session.scalar(select(DesignLinkToken.last_used_at)) == last_used
        assert await session.scalar(
            select(DesignLinkCode.used_at).where(DesignLinkCode.code_hash == auth.digest(codes[1]))
        ) is None


@pytest.mark.asyncio
async def test_bim_download_and_dataframe_revocation(case, monkeypatch, tmp_path):
    from app.core.storage import LocalStorageBackend
    from app.modules.bim_hub import dataframe_store

    factory, actor, project, registry, _ = case
    registry.register_module_permissions("bim", {"bim.read": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        outsider = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
        session.add(outsider)
        await session.flush()
        foreign_project = Project(name="Foreign fixture", owner_id=outsider.id)
        session.add(foreign_project)
        await session.flush()
        model = BIMModel(project_id=project.id, name="Fixture", model_format="ifc")
        foreign = BIMModel(project_id=foreign_project.id, name="Foreign", model_format="ifc")
        session.add_all([model, foreign])
    store = LocalStorageBackend(tmp_path)
    monkeypatch.setattr(bim.bim_file_storage, "_backend", lambda: store)
    monkeypatch.setattr(dataframe_store, "_data_root", lambda: tmp_path / "bim")
    for item, value in [(model, "own"), (foreign, "foreign")]:
        key = bim.bim_file_storage.original_cad_key(str(item.project_id), item.id, ".ifc")
        await store.put(key, value.encode())
        dataframe_store.write_dataframe(
            str(item.project_id), str(item.id), [{"category": value}, {"category": value}],
        )

    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(bim.router, prefix="/bim")
    headers = bearer(case)
    routes = [
        ("GET", "/download/", {}),
        ("GET", "/dataframe/schema/", {}),
        ("POST", "/dataframe/query/", {"json": {"columns": ["category"]}}),
        ("GET", "/dataframe/columns/category/values/", {}),
        ("GET", "/dataframe/values/?column=category", {}),
    ]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for method, path, kwargs in routes:
            result = await client.request(method, f"/bim/models/{model.id}{path}", headers=headers, **kwargs)
            assert result.status_code == 200, result.text
            if path == "/download/":
                assert result.content == b"own"
                assert result.headers["cache-control"] == "private, no-store"
            elif path != "/dataframe/schema/":
                assert "own" in result.text
                assert "foreign" not in result.text
            result = await client.request(method, f"/bim/models/{foreign.id}{path}", headers=headers, **kwargs)
            assert result.status_code == 404
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        for method, path, kwargs in routes:
            result = await client.request(method, f"/bim/models/{model.id}{path}", headers=headers, **kwargs)
            assert result.status_code == 403


@pytest.mark.asyncio
async def test_geo_export_and_artifact_revocation(case, monkeypatch, tmp_path):
    from app.core import storage
    from app.modules.geo_hub import router as geo
    from app.modules.geo_hub.models import Tileset

    factory, actor, project, registry, _ = case
    registry.register_module_permissions("geo_hub", {"geo_hub.read": Role.VIEWER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        outsider = User(email=f"{uuid4()}@example.test", hashed_password="fixture", role="editor")
        session.add(outsider)
        await session.flush()
        foreign_project = Project(name="Foreign fixture", owner_id=outsider.id)
        session.add(foreign_project)
        await session.flush()
        own = Tileset(project_id=project.id, source_id=uuid4(), tileset_json_uri="own/tileset.json")
        foreign = Tileset(project_id=foreign_project.id, source_id=uuid4(), tileset_json_uri="foreign/tileset.json")
        session.add_all([own, foreign])
    store = storage.LocalStorageBackend(tmp_path)
    await store.put("own/tileset.json", b'{"asset":{"version":"1.1"}}')
    await store.put("foreign/tileset.json", b'{"foreign":true}')
    monkeypatch.setattr(storage, "get_storage_backend", lambda: store)
    app = FastAPI(dependencies=[Depends(managed_http_admission)])
    app.include_router(geo.router, prefix="/geo")
    headers = bearer(case)
    paths = [
        (f"/geo/tilesets/{own.id}/artifact/tileset.json", f"/geo/tilesets/{foreign.id}/artifact/tileset.json"),
        (f"/geo/overlays/export-geojson/?project_id={project.id}&include=overlays",
         f"/geo/overlays/export-geojson/?project_id={foreign_project.id}&include=overlays"),
    ]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture") as client:
        for own_path, foreign_path in paths:
            result = await client.get(own_path, headers=headers)
            assert result.status_code == 200, result.text
            assert result.json() in ({"asset": {"version": "1.1"}}, {"type": "FeatureCollection", "features": []})
            if "/artifact/" in own_path:
                assert result.headers["cache-control"] == "private, no-store"
            assert (await client.get(foreign_path, headers=headers)).status_code == 404
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        for own_path, _ in paths:
            assert (await client.get(own_path, headers=headers)).status_code == 403
