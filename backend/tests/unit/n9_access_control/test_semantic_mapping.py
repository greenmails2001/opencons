"""Exercise source-reviewed Managed semantics against real native registrations."""

import builtins
import io
import os
from dataclasses import FrozenInstanceError
from importlib import import_module

import pytest

from app.core.permissions import PermissionRegistry, Role
from app.modules.approval_routes import permissions as approval_route_permissions
from app.modules.boq import permissions as boq_permissions
from app.modules.enterprise_workflows import permissions as workflow_permissions
from app.modules.n9_access_control.policy_engine import (
    Action,
    Grant,
    GroupCaps,
    ModuleCap,
    PolicyEngine,
    PolicySnapshot,
    ResourceContext,
    Scope,
    ScopeMode,
)
from app.modules.n9_access_control.principal import Principal
from app.modules.n9_access_control.role_ceiling import PROTECTED_NATIVE_PERMISSIONS
from app.modules.projects import permissions as project_permissions

MAPPER = "app.modules.n9_access_control.semantic_mapping"
USER = "11111111-1111-4111-8111-111111111111"
TENANT = "33333333-3333-4333-8333-333333333333"
PROJECT = "project-a"
PROJECT_SCOPE = Scope(ScopeMode.PROJECT_SET, {PROJECT})
NATIVE_SCOPE = Scope(ScopeMode.NATIVE_ACCESSIBLE)
BOQ_READ = "boq.read"
BOQ_WRITE = "boq.update"
BOQ_MERGE = "boq.branch_merge"
BOQ_EXPORT = "boq.export"

# Expected action, authority and resource contexts come from the source
# callsites and the T18 cap ruling, independently of the mapper.
BOQ = (("boq", "PROJECT"),)
PROJECT_RECORD = (("project", "PROJECT"),)
ROUTE_DEFINITION = (("project_route_template", "PROJECT"), ("tenant_route_template", "CONTEXT_FREE"))
ROUTE_INSTANCE = (("project_approval_instance", "PROJECT"),)
WORKFLOW_DEFINITION = (("project_workflow_definition", "PROJECT"), ("global_workflow_definition", "CONTEXT_FREE"))
WORKFLOW_REQUEST = (("project_approval_request", "PROJECT"),)
CASES = (
    ("boq.create", "boq", "WRITE", Role.VIEWER, "EDIT", BOQ + (("boq_collection", "PROJECT"),)),
    ("boq.read", "boq", "READ", Role.VIEWER, "VIEW", BOQ + (("boq_collection", "PROJECT"),)),
    ("boq.update", "boq", "WRITE", Role.VIEWER, "EDIT", BOQ),
    ("boq.delete", "boq", "RESTRICTED", Role.EDITOR, "FULL", BOQ),
    ("boq.export", "boq", "EXPORT", Role.VIEWER, "FULL", BOQ),
    ("boq.import", "boq", "RESTRICTED", Role.EDITOR, "FULL", (("boq_import", "PROJECT"),)),
    ("boq.branch_merge", "boq", "RESTRICTED", Role.MANAGER, "FULL", (("boq_branch_merge", "PROJECT"),)),
    ("projects.create", "projects", "WRITE", Role.EDITOR, "EDIT", (("project_creation", "CONTEXT_FREE"),)),
    ("projects.read", "projects", "READ", Role.VIEWER, "VIEW", PROJECT_RECORD),
    ("projects.update", "projects", "WRITE", Role.EDITOR, "EDIT", PROJECT_RECORD),
    ("projects.delete", "projects", "RESTRICTED", Role.MANAGER, "FULL", PROJECT_RECORD),
    ("approval_routes.read", "approval_routes", "READ", Role.VIEWER, "VIEW", ROUTE_DEFINITION + ROUTE_INSTANCE),
    ("approval_routes.write", "approval_routes", "RESTRICTED", Role.EDITOR, "FULL", ROUTE_DEFINITION + ROUTE_INSTANCE),
    ("approval_routes.decide", "approval_routes", "RESTRICTED", Role.EDITOR, "FULL", ROUTE_INSTANCE),
    (
        "approval_routes.manage",
        "approval_routes",
        "RESTRICTED",
        Role.MANAGER,
        "FULL",
        ROUTE_DEFINITION + ROUTE_INSTANCE,
    ),
    (
        "enterprise_workflows.read",
        "enterprise_workflows",
        "READ",
        Role.VIEWER,
        "VIEW",
        WORKFLOW_DEFINITION + WORKFLOW_REQUEST,
    ),
    ("enterprise_workflows.manage", "enterprise_workflows", "RESTRICTED", Role.MANAGER, "FULL", WORKFLOW_DEFINITION),
    ("enterprise_workflows.submit", "enterprise_workflows", "WRITE", Role.EDITOR, "EDIT", WORKFLOW_REQUEST),
    ("enterprise_workflows.decide", "enterprise_workflows", "RESTRICTED", Role.EDITOR, "FULL", WORKFLOW_REQUEST),
    ("enterprise_workflows.cancel", "enterprise_workflows", "RESTRICTED", Role.EDITOR, "FULL", WORKFLOW_REQUEST),
)
CAPS = ("NONE", "VIEW", "EDIT", "FULL")


def mapper():
    try:
        return import_module(MAPPER)
    except ModuleNotFoundError as exc:
        if exc.name != MAPPER:
            raise
        pytest.fail("T18 explicit permission-semantics mapper is missing", pytrace=False)


@pytest.fixture
def registry(monkeypatch):
    live = PermissionRegistry()
    with monkeypatch.context() as patch:
        patch.setattr(boq_permissions, "permission_registry", live)
        patch.setattr(project_permissions, "permission_registry", live)
        patch.setattr(approval_route_permissions, "permission_registry", live)
        patch.setattr(workflow_permissions, "permission_registry", live)
        boq_permissions.register_boq_permissions()
        project_permissions.register_project_permissions()
        approval_route_permissions.register_approval_route_permissions()
        workflow_permissions.register_enterprise_workflows_permissions()
    return live


def grant(key, module="boq", cap=ModuleCap.FULL, **changes):
    options = {
        "group_id": "group-a",
        "profile_id": "profile-a",
        "tenant_id": TENANT,
        "base_role": "manager",
        "permission_keys": {key},
        "module_caps": {module: cap},
        "group_scope": NATIVE_SCOPE,
        "assignment_scope": NATIVE_SCOPE,
    }
    return Grant(**(options | changes))


def resource(action=Action.READ, **changes):
    fields = {
        "module": "boq",
        "entity_type": "boq",
        "resource_id": "record",
        "project_id": PROJECT,
        "tenant_id": TENANT,
        "workflow_required_role": None,
        "operation": action,
    }
    return ResourceContext(**(fields | changes))


def engine(registry, *grants, group_caps=None):
    snapshot = PolicySnapshot(
        user_id=USER,
        tenant_id=TENANT,
        policy_revision=20,
        grants=grants,
        group_caps=group_caps or {},
    )
    return PolicyEngine(snapshot, mapper().validated_permission_semantics(registry), registry)


def subject(role="manager"):
    return Principal(USER, role, TENANT, "MANAGED", None, 20)


def test_only_the_twenty_reviewed_registered_keys_are_available(registry):
    mapping = mapper().validated_permission_semantics(registry)
    assert set(mapping) == set(registry.snapshot()) == {case[0] for case in CASES}
    assert mapper().SEMANTIC_MAPPING_VERSION == 1


@pytest.mark.parametrize(("key", "module", "action", "minimum", "required", "resources"), CASES)
def test_reviewed_classification_matches_native_ownership_and_action(
    registry, key, module, action, minimum, required, resources
):
    mapped = mapper().validated_permission_semantics(registry)[key]
    assert mapped.module == module
    assert mapped.operation.value == action
    assert {entity: kind.value for entity, kind in mapped.resource_types.items()} == dict(resources)
    assert registry.get_min_role(key) is minimum


@pytest.mark.parametrize(("key", "module", "action", "minimum", "required", "resources"), CASES)
@pytest.mark.parametrize("cap", CAPS)
@pytest.mark.parametrize("cap_source", ["profile", "group"])
def test_caps_intersect_for_each_reviewed_resource(
    registry, key, module, action, minimum, required, resources, cap, cap_source
):
    profile = grant(key, module, ModuleCap(cap) if cap_source == "profile" else ModuleCap.FULL)
    group_caps = {"group-a": GroupCaps({module: ModuleCap(cap)})} if cap_source == "group" else {}
    policy = engine(registry, profile, group_caps=group_caps)
    expected = "ALLOW"
    if CAPS.index(cap) < CAPS.index(required):
        expected = "DENY_MODULE" if cap_source == "profile" else "DENY_GROUP"
    for entity, kind in resources:
        context = resource(
            Action(action), module=module, entity_type=entity, project_id=PROJECT if kind == "PROJECT" else None
        )
        assert policy.evaluate(subject(), key, context, True).code == expected


@pytest.mark.parametrize("key", ["boq.create", "boq.update"])
def test_native_viewer_can_only_use_managed_boq_write_with_edit_or_full(registry, key):
    assert registry.role_has_permission(Role.VIEWER, key)
    for cap, expected in ((ModuleCap.VIEW, "DENY_MODULE"), (ModuleCap.EDIT, "ALLOW"), (ModuleCap.FULL, "ALLOW")):
        policy = engine(registry, grant(key, cap=cap, base_role="viewer"))
        assert policy.evaluate(subject("viewer"), key, resource(Action.WRITE), True).code == expected


@pytest.mark.parametrize(
    ("actual", "base", "selected", "project", "native", "expected"),
    [
        ("manager", "manager", BOQ_MERGE, PROJECT, True, "ALLOW"),
        ("manager", "manager", BOQ_WRITE, PROJECT, True, "DENY_PROFILE"),
        ("editor", "manager", BOQ_MERGE, PROJECT, True, "DENY_CEILING"),
        ("manager", "editor", BOQ_MERGE, PROJECT, True, "DENY_CEILING"),
        ("manager", "manager", BOQ_MERGE, "other-project", True, "DENY_SCOPE"),
        ("manager", "manager", BOQ_MERGE, PROJECT, False, "DENY_NATIVE"),
    ],
)
def test_full_preserves_selection_native_allow_both_ceilings_and_project_scope(
    registry, actual, base, selected, project, native, expected
):
    policy = engine(registry, grant(selected, base_role=base, assignment_scope=PROJECT_SCOPE))
    context = resource(Action.RESTRICTED, entity_type="boq_branch_merge", project_id=project)
    assert policy.evaluate(subject(actual), BOQ_MERGE, context, native).code == expected


def test_full_read_grant_does_not_select_or_reclassify_export(registry):
    policy = engine(registry, grant(BOQ_READ))
    assert policy.evaluate(subject(), BOQ_READ, resource(), True).allowed
    assert policy.evaluate(subject(), BOQ_EXPORT, resource(Action.EXPORT), True).code == "DENY_PROFILE"
    assert policy.evaluate(subject(), BOQ_READ, resource(Action.EXPORT), True).code == "DENY_UNCLASSIFIED"
    assert policy.evaluate(subject(), BOQ_EXPORT, resource(), True).code == "DENY_UNCLASSIFIED"


@pytest.mark.parametrize(("key", "action"), [(BOQ_READ, Action.READ), (BOQ_WRITE, Action.WRITE)])
def test_absent_profile_cap_denies_but_absent_group_module_cap_is_neutral(registry, key, action):
    absent_profile = engine(registry, grant(key, module_caps={"projects": ModuleCap.FULL}))
    neutral_group = engine(registry, grant(key), group_caps={"group-a": GroupCaps({"projects": ModuleCap.NONE})})
    assert absent_profile.evaluate(subject(), key, resource(action), True).code == "DENY_MODULE"
    assert neutral_group.evaluate(subject(), key, resource(action), True).allowed


def test_group_cap_applies_to_all_its_profiles_and_another_group_can_grant(registry):
    first = grant(BOQ_WRITE, assignment_scope=PROJECT_SCOPE)
    second = grant(BOQ_WRITE, profile_id="profile-b", assignment_scope=PROJECT_SCOPE)
    alternative = grant(
        BOQ_WRITE, group_id="group-b", profile_id="profile-c", group_scope=PROJECT_SCOPE, assignment_scope=PROJECT_SCOPE
    )
    group_caps = {"group-a": GroupCaps({"boq": ModuleCap.VIEW})}
    context = resource(Action.WRITE)
    limited = engine(registry, first, second, group_caps=group_caps)
    assert limited.evaluate(subject(), BOQ_WRITE, context, True).code == "DENY_GROUP"
    outcome = engine(registry, first, second, alternative, group_caps=group_caps).evaluate(
        subject(), BOQ_WRITE, context, True
    )
    assert outcome.allowed
    assert (outcome.group_id, outcome.profile_id) == ("group-b", "profile-c")


@pytest.mark.parametrize(
    ("key", "module", "entity", "project", "action", "expected"),
    [
        (BOQ_READ, "projects", "boq", PROJECT, Action.READ, "DENY_UNCLASSIFIED"),
        (BOQ_WRITE, "boq", "boq_financial_commitment", PROJECT, Action.WRITE, "DENY_UNCLASSIFIED"),
        ("projects.update", "projects", "project_bundle_replace", PROJECT, Action.WRITE, "DENY_UNCLASSIFIED"),
        (
            "approval_routes.write",
            "approval_routes",
            "approval_delegation",
            PROJECT,
            Action.RESTRICTED,
            "DENY_UNCLASSIFIED",
        ),
        ("approval_routes.read", "approval_routes", "approval_route", None, Action.READ, "DENY_UNCLASSIFIED"),
        ("approval_routes.read", "approval_routes", "project_route_template", None, Action.READ, "DENY_SCOPE"),
        ("approval_routes.read", "approval_routes", "tenant_route_template", PROJECT, Action.READ, "DENY_SCOPE"),
        (
            "approval_routes.decide",
            "approval_routes",
            "tenant_approval_instance",
            None,
            Action.RESTRICTED,
            "DENY_UNCLASSIFIED",
        ),
        (
            "enterprise_workflows.read",
            "enterprise_workflows",
            "workflow_definition",
            None,
            Action.READ,
            "DENY_UNCLASSIFIED",
        ),
        (
            "enterprise_workflows.read",
            "enterprise_workflows",
            "project_approval_request",
            None,
            Action.READ,
            "DENY_SCOPE",
        ),
        (
            "enterprise_workflows.decide",
            "enterprise_workflows",
            "global_workflow_definition",
            None,
            Action.RESTRICTED,
            "DENY_UNCLASSIFIED",
        ),
    ],
)
def test_unreviewed_or_mismatched_contexts_cannot_use_classified_keys(
    registry, key, module, entity, project, action, expected
):
    policy = engine(registry, grant(key, module))
    context = resource(action, module=module, entity_type=entity, project_id=project)
    assert policy.evaluate(subject(), key, context, True).code == expected


@pytest.mark.parametrize(
    ("key", "module", "entity", "action"),
    [
        ("projects.create", "projects", "project_creation", Action.WRITE),
        ("approval_routes.read", "approval_routes", "tenant_route_template", Action.READ),
        ("enterprise_workflows.read", "enterprise_workflows", "global_workflow_definition", Action.READ),
    ],
)
def test_context_free_operations_require_native_accessible_scope(registry, key, module, entity, action):
    policy = engine(registry, grant(key, module, group_scope=PROJECT_SCOPE))
    context = resource(action, module=module, entity_type=entity, project_id=None)
    assert policy.evaluate(subject(), key, context, True).code == "DENY_SCOPE"


def test_registry_addition_and_unknown_keys_remain_unclassified(registry):
    registry.register_module_permissions("other", {"other.read": Role.VIEWER, "other.export": Role.VIEWER})
    for key in ("other.read", "other.export", "unknown.read"):
        policy = engine(registry, grant(key, "other"))
        assert key not in policy.semantics
        assert policy.evaluate(subject(), key, resource(module="other"), True).code == "DENY_UNCLASSIFIED"


@pytest.mark.parametrize(
    "change", ["new_key", "rename", "unregister", "owner_move", "owner_duplicate", "same_owner_repeat"]
)
def test_a_new_request_checks_registry_ownership_again(registry, change):
    profile = grant(BOQ_READ)
    original = engine(registry, profile)
    assert original.evaluate(subject(), BOQ_READ, resource(), True).allowed
    key_to_check = BOQ_READ
    if change == "new_key":
        key_to_check = "boq.preview"
        previous = {key: registry.get_min_role(key) for key in registry.list_modules()["boq"]}
        registry.register_module_permissions("boq", previous | {key_to_check: Role.VIEWER})
    elif change == "rename":
        registry.register_module_permissions("boq", {"boq.list": Role.VIEWER})
        assert registry.has(BOQ_READ)  # Native re-registration leaves the flat key behind.
    elif change == "unregister":
        registry.unregister_module_permissions("boq")
    elif change == "owner_move":
        registry.unregister_module_permissions("boq")
        registry.register_module_permissions("other", {BOQ_READ: Role.VIEWER})
    elif change == "owner_duplicate":
        registry.register_module_permissions("other", {BOQ_READ: Role.VIEWER})
    else:
        registry.list_modules()["boq"].append(BOQ_READ)  # Simulate a corrupt ownership list.
    fresh = engine(registry, grant(key_to_check))
    assert key_to_check not in fresh.semantics
    assert fresh.evaluate(subject(), key_to_check, resource(), True).code == "DENY_UNCLASSIFIED"
    assert "projects.read" in fresh.semantics
    if change == "rename":
        assert "boq.list" not in fresh.semantics


def test_flat_native_registration_without_module_ownership_is_denied():
    registry = PermissionRegistry()
    registry.register(BOQ_READ, Role.VIEWER)
    policy = engine(registry, grant(BOQ_READ))
    assert BOQ_READ not in policy.semantics
    assert policy.evaluate(subject(), BOQ_READ, resource(), True).code == "DENY_UNCLASSIFIED"


def test_live_ceiling_tightening_applies_even_to_existing_engine(registry):
    policy = engine(registry, grant(BOQ_WRITE, base_role="viewer"))
    assert policy.evaluate(subject("viewer"), BOQ_WRITE, resource(Action.WRITE), True).allowed
    registry.set_min_role(BOQ_WRITE, Role.EDITOR)
    assert policy.evaluate(subject("viewer"), BOQ_WRITE, resource(Action.WRITE), True).code == "DENY_CEILING"
    registry.set_min_role(BOQ_WRITE, Role.ADMIN)
    assert policy.evaluate(subject(), BOQ_WRITE, resource(Action.WRITE), True).code == "DENY_CEILING"


def test_baseline_protected_keys_stay_unclassified_after_native_matrix_lowering(registry):
    registry.register_module_permissions("protected", dict.fromkeys(PROTECTED_NATIVE_PERMISSIONS, Role.ADMIN))
    for key in PROTECTED_NATIVE_PERMISSIONS:
        registry.set_min_role(key, Role.VIEWER)
    policy = engine(registry, grant(BOQ_READ, permission_keys=PROTECTED_NATIVE_PERMISSIONS))
    assert PROTECTED_NATIVE_PERMISSIONS.isdisjoint(policy.semantics)
    for key in PROTECTED_NATIVE_PERMISSIONS:
        assert policy.evaluate(subject(), key, resource(), True).code == "DENY_UNCLASSIFIED"


def test_mapping_and_nested_semantics_are_immutable(registry):
    mapping = mapper().validated_permission_semantics(registry)
    with pytest.raises(TypeError):
        mapping[BOQ_READ] = mapping[BOQ_WRITE]
    with pytest.raises(FrozenInstanceError):
        mapping[BOQ_READ].operation = Action.WRITE
    with pytest.raises(TypeError):
        mapping[BOQ_READ].resource_types["unexpected"] = mapping[BOQ_READ].resource_types["boq"]
    assert mapper().validated_permission_semantics(registry) == mapping


def test_mapping_reads_no_files_and_performs_no_registry_writes(registry, monkeypatch):
    module = mapper()
    before = registry.snapshot()
    ownership = {owner: tuple(keys) for owner, keys in registry.list_modules().items()}

    def reject_file_access(*args, **kwargs):
        pytest.fail("Semantic lookup tried to open a runtime file")

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", reject_file_access)
        patch.setattr(io, "open", reject_file_access)
        patch.setattr(os, "open", reject_file_access)
        mapping = module.validated_permission_semantics(registry)
    assert BOQ_EXPORT in mapping
    assert registry.snapshot() == before
    assert {owner: tuple(keys) for owner, keys in registry.list_modules().items()} == ownership
