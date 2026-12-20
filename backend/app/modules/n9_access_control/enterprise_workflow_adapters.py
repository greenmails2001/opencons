"""Resource contract for project-scoped enterprise workflow decisions."""

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import verify_project_access
from app.modules.enterprise_workflows import router
from app.modules.enterprise_workflows.entities import resolve_entity_project_id
from app.modules.enterprise_workflows.models import ApprovalRequest, ApprovalWorkflow
from app.modules.finance.models import Invoice
from app.modules.n9_access_control.permission_gate import NativeResource, ResourceAdapter, bind_resource_adapter
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal
from app.modules.teams.access import team_visible_record


async def _resolve_decision(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
    try:
        request_id = UUID(str(request.path_params["request_id"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(422, "Invalid approval request") from exc

    approval = await session.get(ApprovalRequest, request_id, with_for_update=True)
    if approval is None:
        raise HTTPException(404, "Approval request not found")
    workflow = await session.get(ApprovalWorkflow, approval.workflow_id, with_for_update={"read": True})
    if workflow is None or workflow.project_id is None:
        raise HTTPException(404, "Approval request not found")
    try:
        await verify_project_access(workflow.project_id, principal.user_id, session)
    except HTTPException as exc:
        if exc.status_code not in {403, 404}:
            raise
        raise HTTPException(404, "Approval request not found") from exc

    if approval.entity_type != workflow.entity_type or workflow.entity_type != "invoice":
        raise HTTPException(403, "Access denied")
    target_project = await resolve_entity_project_id(session, approval.entity_type, approval.entity_id, lock=True)
    if target_project != workflow.project_id:
        raise HTTPException(403, "Access denied")
    if await session.scalar(
        select(Invoice.id).where(
            Invoice.id == approval.entity_id,
            team_visible_record(Invoice.project_id, "invoice", Invoice.id, UUID(principal.user_id)),
        )
    ) is None:
        raise HTTPException(404, "Approval request not found")
    if not isinstance(workflow.steps, list) or not 1 <= approval.current_step <= len(workflow.steps):
        raise HTTPException(403, "Access denied")
    step = workflow.steps[approval.current_step - 1]
    if not isinstance(step, dict) or not isinstance(role := step.get("role") or "", str):
        raise HTTPException(403, "Access denied")

    return NativeResource(
        ResourceContext(
            "enterprise_workflows",
            "project_approval_request",
            str(request_id),
            str(workflow.project_id),
            principal.tenant_id,
            role.strip() or None,
            Action.RESTRICTED,
        ),
        True,
    )


def bind_enterprise_workflow_adapters(app: FastAPI) -> None:
    adapter = ResourceAdapter(
        "enterprise_workflows", "project_approval_request", Action.RESTRICTED, _resolve_decision, ResourceKind.PROJECT
    )
    for endpoint in (router.approve_request, router.reject_request):
        bind_resource_adapter(app, endpoint, "enterprise_workflows.decide", adapter)
