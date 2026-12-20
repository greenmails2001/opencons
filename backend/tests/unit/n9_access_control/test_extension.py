"""N9 extension discovery and fail-closed provider boundary, without enrollment."""

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.module_loader import MODULES_DIR, ModuleLoader, served_paths, served_routes
from app.core.permissions import permission_registry
from app.dependencies import RequireRole


def test_native_discovery_keeps_extension_disabled_without_registry_changes():
    before = permission_registry.snapshot()
    loader = ModuleLoader()
    discovered = loader.discover(MODULES_DIR)
    manifests = [m for m in discovered if m.name == "oe_n9_access_control"]

    assert len(manifests) == 1
    manifest = manifests[0]
    assert manifest.enabled is False
    assert manifest.auto_install is False
    assert manifest.depends == ["oe_users", "oe_projects"]
    assert "oe_n9_access_control" not in loader.resolve_order()
    assert permission_registry.snapshot() == before


@pytest.mark.asyncio
async def test_explicit_native_load_registers_only_the_extension_package():
    # A fresh app/loader avoids touching the running application or enrollment.
    manifest = import_module("app.modules.n9_access_control.manifest").manifest
    loader = ModuleLoader()
    app = FastAPI()
    before = permission_registry.snapshot()
    native_paths = list(served_paths(app))
    # Native discovery provides the package/import-root association. Explicit
    # loading does not persist enabled state or mutate the manifest singleton.
    loader.discover(MODULES_DIR)
    await loader._load_module(manifest.name, app)

    loaded = loader.get_module("oe_n9_access_control")
    assert loaded is not None
    assert loaded.package.__name__ == "app.modules.n9_access_control"
    assert Path(loaded.package.__file__).parent.name == "n9_access_control"
    assert loaded.router is import_module("app.modules.n9_access_control.router").router
    assert len(loaded.models) == 1
    assert loaded.models[0].__name__ == "app.modules.n9_access_control.models"
    suffixes = [
        "/catalog/",
        "/registry-checkpoint/",
        "/history/{event_id}/",
        "/profiles/",
        "/profiles/{profile_id}/",
        "/profiles/{profile_id}/clone/",
        "/profiles/{profile_id}/deactivate/",
        "/groups/",
        "/groups/{group_id}/",
        "/groups/{group_id}/deactivate/",
        "/groups/{group_id}/profiles/",
        "/groups/{group_id}/members/",
        "/groups/{group_id}/scope/",
        "/groups/{group_id}/caps/",
        "/groups/{group_id}/policy/",
        "/users/{user_id}/mode/",
        "/users/{user_id}/projects/{project_id}/access-preview/",
    ]
    canonical = "/api/v1/n9-access-control"
    legacy = "/api/v1/n9_access_control"
    assert set(served_paths(app)) - set(native_paths) == {
        prefix + suffix for prefix in [canonical, legacy] for suffix in suffixes
    }
    for path, route in served_routes(app):
        if path.startswith((canonical, legacy)):
            assert any(
                isinstance(dep.call, RequireRole) and dep.call.required == "admin"
                for dep in route.dependant.dependencies
            )
    schema_paths = app.openapi()["paths"]
    assert all(canonical + suffix in schema_paths for suffix in suffixes)
    assert not any(path.startswith(legacy) for path in schema_paths)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for prefix in [canonical, legacy]:
            response = await client.get(prefix + "/profiles/")
            assert response.status_code == 401
            response = await client.get(prefix + "/history/00000000-0000-0000-0000-000000000001/")
            assert response.status_code == 401
    assert permission_registry.snapshot() == before
    assert manifest.enabled is False


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    user_id: str = "fixture-user"
    native_role: str = "manager"
    tenant_id: str = "fixture-installation"
    auth_mode: str = "managed"
    key_scopes: tuple[str, ...] | None = None
    policy_revision: int = 1


@dataclass(frozen=True)
class AuthoritativeResource:
    module: str = "boq"
    entity_type: str = "boq"
    resource_id: str | None = "fixture-boq"
    project_id: str | None = "fixture-project"
    tenant_id: str = "fixture-installation"
    workflow_required_role: str | None = None
    operation: str = "update"


@pytest.mark.asyncio
@pytest.mark.parametrize("native_decision", [False, True])
async def test_unavailable_provider_cannot_allow_even_if_native_would_allow(native_decision):
    boundary = import_module("app.modules.n9_access_control.provider")
    provider = boundary.UnavailableAuthorizationProvider()
    principal = AuthenticatedPrincipal()
    resource = AuthoritativeResource()
    assert isinstance(provider, boundary.AuthorizationProvider)
    assert isinstance(principal, boundary.Principal)
    assert isinstance(resource, boundary.ResourceContext)

    with pytest.raises(boundary.PolicyUnavailableError) as denied:
        await provider.decide(principal, "boq.update", resource, native_decision)

    assert denied.value.code == "DENY_POLICY_UNAVAILABLE"
    assert str(denied.value) == "Managed authorization policy is unavailable"
    assert principal.user_id not in str(denied.value)
    assert resource.resource_id not in str(denied.value)
