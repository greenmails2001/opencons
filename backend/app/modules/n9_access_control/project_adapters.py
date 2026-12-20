"""Project resource contracts for the shared Managed policy evaluator."""

from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.dependencies import accessible_project_ids
from app.modules.n9_access_control.permission_gate import (
    NativeResource,
    NativeResourceBatch,
    ResourceAdapter,
    bind_resource_adapter,
)
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal
from app.modules.projects import router as projects
from app.modules.projects.models import ProjectMilestone, ProjectWBS
from app.modules.projects.service import ProjectService


def _uuid(value) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "Invalid resource identifier") from exc


def _resource(project_id: UUID, principal: Principal, operation: Action) -> NativeResource:
    return NativeResource(
        ResourceContext("projects", "project", str(project_id), str(project_id), principal.tenant_id, None, operation),
        True,
    )


def _project_adapter(
    operation: Action, *, owner_only: bool = False, nested=None, check_hierarchy: bool = False
) -> ResourceAdapter:
    async def resolve(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
        project_id = _uuid(request.path_params.get("project_id"))
        service = ProjectService(session, get_settings())
        if owner_only:
            await projects._verify_project_owner(service, project_id, principal.user_id)
        else:
            await projects._verify_project_access(service, project_id, principal.user_id, session)
        if nested is not None:
            model, parameter = nested
            nested_id = _uuid(request.path_params.get(parameter))
            actual_project = await session.scalar(select(model.project_id).where(model.id == nested_id))
            if actual_project != project_id:
                raise HTTPException(404, "Resource not found")
        if check_hierarchy and "parent_project_id" in await request.json():
            raise HTTPException(403, "Project hierarchy operation is not classified")
        return _resource(project_id, principal, operation)

    return ResourceAdapter("projects", "project", operation, resolve, ResourceKind.PROJECT)


async def _list_projects(request: Request, session: AsyncSession, principal: Principal) -> NativeResourceBatch:
    allowed = await accessible_project_ids(session, principal.user_id)
    if allowed is None:
        raise HTTPException(503, "Project authority changed")
    return NativeResourceBatch(tuple(_resource(project_id, principal, Action.READ) for project_id in sorted(allowed)))


async def _create_project(request: Request, session: AsyncSession, principal: Principal) -> NativeResource:
    if (await request.json()).get("parent_project_id") is not None:
        raise HTTPException(403, "Project hierarchy operation is not classified")
    return NativeResource(
        ResourceContext("projects", "project_creation", None, None, principal.tenant_id, None, Action.WRITE), True
    )


def bind_project_adapters(app: FastAPI) -> None:
    """Register reviewed project and nested operations on the supplied app."""
    bind_resource_adapter(
        app,
        projects.create_project,
        "projects.create",
        ResourceAdapter("projects", "project_creation", Action.WRITE, _create_project, ResourceKind.CONTEXT_FREE),
    )
    bind_resource_adapter(
        app,
        projects.list_projects,
        "projects.read",
        ResourceAdapter("projects", "project", Action.READ, _list_projects, ResourceKind.PROJECT),
    )
    for endpoint in (projects.get_project, projects.list_wbs_nodes):
        bind_resource_adapter(app, endpoint, "projects.read", _project_adapter(Action.READ))
    bind_resource_adapter(
        app, projects.list_milestones, "projects.read", _project_adapter(Action.READ, owner_only=True)
    )
    bind_resource_adapter(
        app,
        projects.update_project,
        "projects.update",
        _project_adapter(Action.WRITE, owner_only=True, check_hierarchy=True),
    )
    for endpoint in (projects.create_wbs_node, projects.create_milestone):
        bind_resource_adapter(app, endpoint, "projects.update", _project_adapter(Action.WRITE, owner_only=True))
    for endpoint, nested in (
        (projects.update_wbs_node, (ProjectWBS, "wbs_id")),
        (projects.delete_wbs_node, (ProjectWBS, "wbs_id")),
        (projects.update_milestone, (ProjectMilestone, "milestone_id")),
        (projects.delete_milestone, (ProjectMilestone, "milestone_id")),
    ):
        bind_resource_adapter(
            app, endpoint, "projects.update", _project_adapter(Action.WRITE, owner_only=True, nested=nested)
        )
    bind_resource_adapter(
        app, projects.delete_project, "projects.delete", _project_adapter(Action.RESTRICTED, owner_only=True)
    )
