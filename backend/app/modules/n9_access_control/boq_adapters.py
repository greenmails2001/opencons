"""BOQ resource contracts for the shared Managed authorization engine."""

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.boq import branch_router as branches
from app.modules.boq import router as boq
from app.modules.boq.models import BOQ, BOQBranch
from app.modules.boq.repository import managed_boq_visibility
from app.modules.n9_access_control.permission_gate import (
    NativeResource,
    NativeResourceBatch,
    ResourceAdapter,
    bind_resource_adapter,
)
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal


def _uuid(value) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "Invalid resource identifier") from exc


def _record_adapter(operation: Action) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        boq_id = _uuid(request.path_params.get("boq_id"))
        await boq._verify_boq_owner(session, boq_id, principal.user_id)
        project_id = await session.scalar(
            select(BOQ.project_id).where(
                BOQ.id == boq_id,
                managed_boq_visibility(BOQ.project_id, UUID(principal.user_id)),
            )
        )
        if project_id is None:
            raise HTTPException(404, "BOQ not found")
        return NativeResource(
            ResourceContext("boq", "boq", str(boq_id), str(project_id), principal.tenant_id, None, operation), True
        )

    return ResourceAdapter("boq", "boq", operation, resolve, ResourceKind.PROJECT)


def _collection_adapter(operation: Action, *, body: bool = False) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        if body:
            try:
                data = await request.json()
            except ValueError as exc:
                raise HTTPException(422, "Invalid request body") from exc
            if not isinstance(data, dict):
                raise HTTPException(422, "Invalid request body")
            project_id = _uuid(data.get("project_id"))
        else:
            project_id = _uuid(request.query_params.get("project_id"))
        await boq._verify_project_owner_for_boq(session, project_id, principal.user_id)
        return NativeResource(
            ResourceContext(
                "boq", "boq_collection", str(project_id), str(project_id), principal.tenant_id, None, operation
            ),
            True,
        )

    return ResourceAdapter("boq", "boq_collection", operation, resolve, ResourceKind.PROJECT)


def _merge_adapter(operation: Action, entity_type: str) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        branch_id = _uuid(request.path_params.get("boq_id"))
        project_id = await branches._verify_boq_access(session, branch_id, principal.user_id)
        main_id = await session.scalar(
            select(BOQBranch.main_boq_id).where(BOQBranch.boq_id == branch_id).with_for_update()
        )
        if main_id is None:
            raise HTTPException(404, "Branch not found")
        main_project = await branches._verify_boq_access(session, main_id, principal.user_id)
        if main_project != project_id:
            raise HTTPException(403, "Branch project mismatch")
        visible = await session.scalars(
            select(BOQ.id).where(
                BOQ.id.in_((main_id, branch_id)),
                managed_boq_visibility(BOQ.project_id, UUID(principal.user_id)),
            )
        )
        if set(visible) != {main_id, branch_id}:
            raise HTTPException(404, "BOQ not found")
        return NativeResource(
            ResourceContext("boq", entity_type, str(branch_id), str(project_id), principal.tenant_id, None, operation),
            True,
        )

    return ResourceAdapter("boq", entity_type, operation, resolve, ResourceKind.PROJECT)


async def _resolve_collection_batch(
    request: Request, session: AsyncSession, principal: Principal
) -> NativeResourceBatch:
    try:
        body = boq.BOQListByProjectsRequest.model_validate(await request.json())
    except ValueError as exc:
        raise HTTPException(422, "Invalid project selection") from exc
    project_ids = await boq._readable_projects_for_boq(
        session, list(dict.fromkeys(body.project_ids)), principal.user_id
    )
    return NativeResourceBatch(
        tuple(
            NativeResource(
                ResourceContext(
                    "boq", "boq_collection", str(project_id), str(project_id), principal.tenant_id, None, Action.READ
                ),
                True,
            )
            for project_id in project_ids
        )
    )


def bind_boq_adapters(app: FastAPI) -> None:
    """Bind reviewed single-record and single-project BOQ entry points."""
    for key, operation, endpoints in (
        ("boq.read", Action.READ, (boq.get_boq, boq.get_boq_structured, boq.get_boq_activity)),
        ("boq.update", Action.WRITE, (boq.update_boq,)),
        ("boq.delete", Action.RESTRICTED, (boq.delete_boq,)),
        (
            "boq.export",
            Action.EXPORT,
            (boq.export_boq_csv, boq.export_boq_excel, boq.export_boq_pdf, boq.export_boq_gaeb, boq.export_boq_bc3),
        ),
    ):
        adapter = _record_adapter(operation)
        for endpoint in endpoints:
            bind_resource_adapter(app, endpoint, key, adapter)
    bind_resource_adapter(app, boq.create_boq, "boq.create", _collection_adapter(Action.WRITE, body=True))
    bind_resource_adapter(app, boq.list_boqs, "boq.read", _collection_adapter(Action.READ))
    bind_resource_adapter(
        app,
        boq.list_boqs_by_projects,
        "boq.read",
        ResourceAdapter("boq", "boq_collection", Action.READ, _resolve_collection_batch, ResourceKind.PROJECT),
    )
    bind_resource_adapter(app, branches.merge_branch, "boq.update", _merge_adapter(Action.WRITE, "boq"))
    bind_resource_adapter(
        app, branches.merge_branch, "boq.branch_merge", _merge_adapter(Action.RESTRICTED, "boq_branch_merge")
    )
