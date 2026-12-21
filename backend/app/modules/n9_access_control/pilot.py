"""Explicit, bearer-only pilot for the reviewed native project and BOQ handlers."""

import os
from uuid import UUID

from fastapi import FastAPI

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
