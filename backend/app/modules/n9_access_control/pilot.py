"""Explicit, bearer-only pilot for the reviewed native project and BOQ handlers."""

import json
import os
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.managed_permission import JwtFacts, restrict_verified_permission

from app.config import get_settings
from app.core.module_loader import module_loader
from app.modules.boq import router as boq
from app.modules.n9_access_control.boq_adapters import bind_boq_adapters
from app.modules.n9_access_control.project_adapters import bind_project_adapters
from app.modules.projects import router as projects


PROJECT_READ = {
    (projects.get_project, "GET"): "projects.read",
    (projects.list_projects, "GET"): "projects.read",
}
PROJECT_BOQ = {
    **PROJECT_READ,
    (projects.update_project, "PATCH"): "projects.update",
    (boq.get_boq, "GET"): "boq.read",
    (boq.get_boq_structured, "GET"): "boq.read",
    (boq.get_boq_activity, "GET"): "boq.read",
    (boq.list_boqs, "GET"): "boq.read",
    (boq.list_boqs_by_projects, "POST"): "boq.read",
    (boq.create_boq, "POST"): "boq.create",
    (boq.update_boq, "PATCH"): "boq.update",
    (boq.delete_boq, "DELETE"): "boq.delete",
    (boq.export_boq_csv, "GET"): "boq.export",
    (boq.export_boq_excel, "GET"): "boq.export",
    (boq.export_boq_pdf, "GET"): "boq.export",
    (boq.export_boq_gaeb, "GET"): "boq.export",
    (boq.export_boq_bc3, "GET"): "boq.export",
}


PILOT_CONTRACTS = {"project-read": PROJECT_READ, "projects-boq": PROJECT_BOQ}


def _configured_scope() -> str:
    return os.environ.get("N9_ACCESS_MANAGED_PILOT_SCOPE", "project-read")


def _contracts():
    return PILOT_CONTRACTS.get(_configured_scope(), {})


def pilot_user_allowed(user_id: UUID) -> bool:
    configured = os.environ.get("N9_ACCESS_MANAGED_PILOT_USER_IDS", "")
    if not configured or get_settings().app_env == "production":
        return False
    if module_loader.get_module("oe_n9_access_control") is None:
        return False
    try:
        allowed = {UUID(value.strip()) for value in configured.split(",")}
    except ValueError:
        return False
    return user_id in allowed


def bind_managed_pilot(app: FastAPI) -> None:
    bind_project_adapters(app)
    bind_boq_adapters(app)


def pilot_is_bound(app: FastAPI) -> bool:
    bindings = getattr(app.state, "n9_permission_adapters", {})
    contracts = _contracts()
    return bool(contracts) and all((endpoint, key) in bindings for (endpoint, _), key in contracts.items())


def admits_pilot_operation(app: FastAPI, endpoint, method: str, user_id: UUID) -> bool:
    return (
        (endpoint, method) in _contracts()
        and pilot_user_allowed(user_id)
        and pilot_is_bound(app)
    )


def available_pilot_scope(app: FastAPI, user_id: UUID) -> str | None:
    if pilot_user_allowed(user_id) and pilot_is_bound(app):
        return _configured_scope()
    return None


# The selectors identify resource types, while the reviewed contracts supply
# the permission keys. Clients cannot select an arbitrary handler or key.
_PROJECT_CAPABILITIES = (
    (projects.get_project, "GET"),
    (projects.update_project, "PATCH"),
    (boq.create_boq, "POST"),
    (boq.list_boqs, "GET"),
)
_BOQ_CAPABILITIES = (
    (boq.get_boq, "GET"),
    (boq.update_boq, "PATCH"),
    (boq.delete_boq, "DELETE"),
    (boq.export_boq_csv, "GET"),
)


async def pilot_capabilities(
    request: Request, session: AsyncSession, facts: JwtFacts,
    project_id: UUID | None, boq_id: UUID | None,
) -> list[str]:
    """Evaluate reviewed resource adapters without executing business handlers."""
    if not available_pilot_scope(request.app, facts.user_id):
        raise HTTPException(403, "Managed pilot unavailable")
    if (project_id is None) == (boq_id is None):
        raise HTTPException(422, "Select one resource")
    contracts = _contracts()
    operations = _PROJECT_CAPABILITIES if project_id is not None else _BOQ_CAPABILITIES
    path = {"project_id": str(project_id)} if project_id is not None else {"boq_id": str(boq_id)}
    body = json.dumps({"project_id": str(project_id)} if project_id is not None else {}).encode()

    allowed = []
    for endpoint, method in operations:
        key = contracts.get((endpoint, method))
        if key is None:
            continue
        # Use only server-constructed, non-mutating probe inputs. The same
        # native resource resolver and policy gate run at the actual handler.
        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        probe = Request({
            **request.scope, "endpoint": endpoint, "method": method,
            "path_params": path, "query_string": f"project_id={project_id}".encode(),
            "state": {},
        }, receive)
        try:
            managed = await restrict_verified_permission(session, facts, probe, key)
            if not managed:
                raise HTTPException(403, "Managed pilot unavailable")
        except HTTPException as exc:
            if exc.status_code in (403, 404):
                continue
            raise
        allowed.append(key)
    return sorted(set(allowed))
