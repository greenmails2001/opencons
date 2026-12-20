"""A plugin's registered key can use the generic grant engine without a per-key rule."""

from dataclasses import replace
from uuid import uuid4

import pytest
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.core.permissions import Role
from app.modules.n9_access_control.policy_engine import Action, ResourceKind
from app.modules.n9_access_control.role_ceiling import validate_profile_permissions


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario,expected", [("selected", 200), ("omitted", 403), ("undeclared", 403), ("duplicate_owner", 403)]
)
async def test_plugin_permission_without_static_mapping(case, scenario, expected):
    _, _, _, registry, _ = case
    key = f"projects.plugin_{uuid4().hex}"
    registry.register_module_permissions("projects", {**registry.snapshot(), key: Role.EDITOR})
    assert validate_profile_permissions("editor", [key], registry=registry) == {key}
    if scenario == "duplicate_owner":
        registry.register_module_permissions("other_plugin", {key: Role.EDITOR})
    await shared.policy(case, selected=shared.KEY if scenario == "omitted" else key)
    app, endpoint, calls = shared.app_fixture(key=key)
    shared.bind(app, endpoint, key)
    if scenario != "undeclared":
        binding = app.state.n9_permission_adapters[endpoint, key]
        app.state.n9_permission_adapters[endpoint, key] = replace(binding, resource_kind=ResourceKind.PROJECT)
    response = await shared.request(case, app)
    assert response.status_code == expected, response.text
    assert bool(calls) == (expected == 200)


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["action", "scope", "none"])
async def test_same_plugin_key_uses_consistent_declarations(case, conflict):
    _, _, _, registry, _ = case
    key = f"projects.plugin_{uuid4().hex}"
    registry.register_module_permissions("projects", {**registry.snapshot(), key: Role.EDITOR})
    await shared.policy(case, selected=key)
    app, endpoint, calls = shared.app_fixture(key=key)
    shared.bind(app, endpoint, key)
    bindings = app.state.n9_permission_adapters
    adapter = replace(bindings[endpoint, key], resource_kind=ResourceKind.PROJECT)
    bindings[endpoint, key] = adapter

    async def other_endpoint():
        pass

    bindings[other_endpoint, key] = replace(
        adapter,
        operation=Action.READ if conflict == "action" else adapter.operation,
        resource_kind=ResourceKind.CONTEXT_FREE if conflict == "scope" else adapter.resource_kind,
    )
    expected = 200 if conflict == "none" else 403
    response = await shared.request(case, app)
    assert response.status_code == expected, response.text
    assert bool(calls) == (expected == 200)
