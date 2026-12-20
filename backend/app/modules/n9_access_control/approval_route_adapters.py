"""Project-scoped approval decision contract for reviewed target types."""

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import verify_project_access
from app.modules.approval_routes import router
from app.modules.approval_routes.models import Route, Step
from app.modules.approval_routes.schemas import DecisionSubmit
from app.modules.approval_routes.service import ApprovalRouteService
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.permission_gate import NativeResource, ResourceAdapter, bind_resource_adapter
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal
from app.modules.teams.access import team_visible_record


async def _resolve_decision(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
    try:
        instance_id = UUID(str(request.path_params["instance_id"]))
        decision = DecisionSubmit.model_validate(await request.json())
    except (KeyError, ValueError) as exc:
        raise HTTPException(422, "Invalid approval decision") from exc

    service = ApprovalRouteService(session)
    instance = await service._lock_instance(instance_id)
    route = await session.get(Route, instance.route_id, with_for_update={"read": True})
    if route is None or route.project_id is None:
        raise HTTPException(404, "Approval instance not found")
    try:
        await verify_project_access(route.project_id, principal.user_id, session)
    except HTTPException as exc:
        if exc.status_code not in {403, 404}:
            raise
        raise HTTPException(404, "Approval instance not found") from exc

    if route.target_kind != instance.target_kind or instance.target_kind != "invoice":
        raise HTTPException(403, "Access denied")
    target_project = await session.scalar(
        select(Invoice.project_id).where(
            Invoice.id == instance.target_id,
            team_visible_record(Invoice.project_id, "invoice", Invoice.id, UUID(principal.user_id)),
        ).with_for_update(read=True)
    )
    if target_project != route.project_id:
        raise HTTPException(403, "Access denied")

    step = await session.get(Step, decision.step_id, with_for_update={"read": True})
    if step is None or step.route_id != route.id or step.ordinal != instance.current_step_ordinal:
        raise HTTPException(403, "Access denied")
    role = None
    if instance.current_assignee_user_id is None and step.approver_user_id is None:
        role = step.approver_role
        if not role:
            raise HTTPException(403, "Access denied")

    return NativeResource(
        ResourceContext(
            "approval_routes",
            "project_approval_instance",
            str(instance_id),
            str(route.project_id),
            principal.tenant_id,
            role,
            Action.RESTRICTED,
        ),
        True,
    )


def bind_approval_route_adapters(app: FastAPI) -> None:
    bind_resource_adapter(
        app,
        router.submit_decision,
        "approval_routes.decide",
        ResourceAdapter(
            "approval_routes", "project_approval_instance", Action.RESTRICTED, _resolve_decision, ResourceKind.PROJECT
        ),
    )
