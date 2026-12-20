"""Closeout workers enforce current authority at archive and delivery boundaries."""

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app import database
from app.core.job_run import JobRun
from app.core.permissions import Role
from app.modules.closeout import job as worker
from app.modules.closeout.dossier_service import DossierService
from app.modules.closeout.models import CloseoutDossier, CloseoutPackage
from app.modules.documents.models import Document
from app.modules.documents.share_models import DocumentShareLink
from app.modules.n9_access_control.models import UserPolicy
from app.modules.users.models import User


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["package_write", "dossier_delivery"])
async def test_closeout_rechecks_before_side_effect(case, monkeypatch, boundary):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("closeout", {"closeout.build": Role.EDITOR, "closeout.verify": Role.MANAGER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == actor.id).values(role="manager"))
        package = CloseoutPackage(project_id=project.id)
        session.add(package)
        await session.flush()
        dossier = CloseoutDossier(
            package_id=package.id, project_id=project.id, requested_by=str(actor.id),
            delivery_request=[{"channel": "email", "recipient": "fixture@example.test"}],
        )
        session.add(dossier)

    async def revoke():
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(worker, "update_progress", AsyncMock())
    publish = AsyncMock()
    monkeypatch.setattr(worker, "get_storage_backend", publish)
    deliver = AsyncMock()
    monkeypatch.setattr(DossierService, "deliver", deliver)

    if boundary == "package_write":
        async def render(*_args):
            await revoke()
            return b"fixture archive", {}

        monkeypatch.setattr(worker.CloseoutService, "_build_zip_blob", render)
        with pytest.raises(HTTPException, match="Managed operation is not admitted"):
            await worker.closeout_build_handler(
                JobRun(id=uuid4(), kind="closeout.build"),
                {"requested_by": str(actor.id), "package_id": str(package.id)},
            )
    else:
        async def build(_service, row, *, check_authority):
            await check_authority()
            row.status = "built"
            await revoke()

        monkeypatch.setattr(DossierService, "build", build)
        with pytest.raises(HTTPException, match="Managed operation is not admitted"):
            await worker.closeout_dossier_handler(
                JobRun(id=uuid4(), kind="closeout.dossier"), {"dossier_id": str(dossier.id)}
            )
        async with factory() as session:
            assert (await session.get(CloseoutDossier, dossier.id)).status == "built"

    publish.assert_not_called()
    deliver.assert_not_called()


@pytest.mark.asyncio
async def test_closeout_delivery_rolls_back_unsent_share(case, monkeypatch):
    factory, actor, project, registry, _ = case
    registry.register_module_permissions("closeout", {"closeout.build": Role.EDITOR, "closeout.verify": Role.MANAGER})
    await shared.policy(case, mode="LEGACY", group=False)
    async with factory.begin() as session:
        await session.execute(update(User).where(User.id == actor.id).values(role="manager"))
        package = CloseoutPackage(project_id=project.id)
        doc = Document(project_id=project.id, name="fixture.zip", file_path="fixture.zip", uploaded_by=str(actor.id))
        session.add_all([package, doc])
        await session.flush()
        dossier = CloseoutDossier(
            package_id=package.id, project_id=project.id, document_id=doc.id, requested_by=str(actor.id),
            file_path="fixture.zip", delivery_request=[{"channel": "email", "recipient": "fixture@example.test"}],
        )
        session.add(dossier)

    async def build(_service, row, *, check_authority):
        await check_authority()
        row.status = "built"

    native_share = DossierService._share_link

    async def share_then_revoke(service, *args):
        result = await native_share(service, *args)
        async with factory.begin() as session:
            await session.execute(update(UserPolicy).where(UserPolicy.user_id == actor.id).values(mode="MANAGED"))
        return result

    monkeypatch.setattr(database, "async_session_factory", factory)
    monkeypatch.setattr(worker, "update_progress", AsyncMock())
    monkeypatch.setattr(DossierService, "build", build)
    monkeypatch.setattr(DossierService, "_share_link", share_then_revoke)
    send = AsyncMock()
    monkeypatch.setattr(DossierService, "_send", send)

    with pytest.raises(HTTPException, match="Managed operation is not admitted"):
        await worker.closeout_dossier_handler(
            JobRun(id=uuid4(), kind="closeout.dossier"), {"dossier_id": str(dossier.id)}
        )
    send.assert_not_called()
    async with factory() as session:
        assert (await session.get(CloseoutDossier, dossier.id)).status == "built"
        assert await session.scalar(select(DocumentShareLink.id).where(DocumentShareLink.document_id == doc.id)) is None
