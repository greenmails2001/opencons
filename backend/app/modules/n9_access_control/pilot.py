"""Explicit, bearer-only pilot for the native project read handlers."""

import os
from uuid import UUID

from fastapi import FastAPI

from app.config import get_settings
from app.core.module_loader import module_loader
from app.modules.n9_access_control.project_adapters import bind_project_adapters
from app.modules.projects.router import get_project, list_projects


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


def pilot_is_bound(app: FastAPI) -> bool:
    bindings = getattr(app.state, "n9_permission_adapters", {})
    return all((endpoint, "projects.read") in bindings for endpoint in (get_project, list_projects))


def admits_project_read(app: FastAPI, endpoint, method: str, user_id: UUID) -> bool:
    return (
        method == "GET"
        and endpoint in (get_project, list_projects)
        and pilot_user_allowed(user_id)
        and pilot_is_bound(app)
    )
