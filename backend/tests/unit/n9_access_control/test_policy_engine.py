"""Exercise complete-grant authorization against independent expectations."""

from dataclasses import replace
from importlib import import_module, util
from itertools import product
from types import SimpleNamespace

import pytest

from app.core.permissions import ROLE_HIERARCHY, PermissionRegistry, Role, permission_registry
from app.modules.boq import permissions as boq_permissions
from app.modules.n9_access_control.principal import NativeAdminPrincipal, Principal
from app.modules.n9_access_control.provider import AuthorizationProvider, PolicyUnavailableError
from app.modules.n9_access_control.role_ceiling import PROTECTED_NATIVE_PERMISSIONS

USER = "11111111-1111-4111-8111-111111111111"
OTHER_USER = "22222222-2222-4222-8222-222222222222"
TENANT = "33333333-3333-4333-8333-333333333333"
OTHER_TENANT = "44444444-4444-4444-8444-444444444444"
READ, UPDATE, MERGE, EXPORT = "boq.read", "boq.update", "boq.branch_merge", "boq.export"
GLOBAL_READ = "fixture.global_read"


@pytest.fixture
def policy():
    module_name = "app.modules.n9_access_control.policy_engine"
    assert util.find_spec(module_name) is not None, "T17 bounded policy evaluator is missing"
    return import_module(module_name)


@pytest.fixture
def registry(monkeypatch):
    live = PermissionRegistry()
    for key, minimum in permission_registry.snapshot().items():
        live.register(key, minimum)
    with monkeypatch.context() as patch:
        patch.setattr(boq_permissions, "permission_registry", live)
        boq_permissions.register_boq_permissions()
    return live


@pytest.fixture
def subject():
    return Principal(USER, "manager", TENANT, "MANAGED", None, 20)


@pytest.fixture
def semantics(policy):
    return {
        READ: policy.PermissionSemantics("boq", policy.Action.READ, {"boq": policy.ResourceKind.PROJECT}),
        UPDATE: policy.PermissionSemantics("boq", policy.Action.WRITE, {"boq": policy.ResourceKind.PROJECT}),
        MERGE: policy.PermissionSemantics("boq", policy.Action.RESTRICTED, {"boq": policy.ResourceKind.PROJECT}),
        EXPORT: policy.PermissionSemantics("boq", policy.Action.EXPORT, {"boq": policy.ResourceKind.PROJECT}),
        GLOBAL_READ: policy.PermissionSemantics(
            "boq", policy.Action.READ, {"catalogue": policy.ResourceKind.CONTEXT_FREE}
        ),
    }


@pytest.fixture
def grant(policy):
    return policy.Grant(
        group_id="group-a",
        profile_id="profile-a",
        tenant_id=TENANT,
        base_role="manager",
        permission_keys={READ, UPDATE, MERGE, EXPORT},
        module_caps={"boq": policy.ModuleCap.FULL},
        group_scope=policy.Scope(policy.ScopeMode.NATIVE_ACCESSIBLE),
        assignment_scope=policy.Scope(policy.ScopeMode.NATIVE_ACCESSIBLE),
        group_revision=1,
        profile_revision=1,
    )


@pytest.fixture
def snapshot(policy, grant):
    return policy.PolicySnapshot(user_id=USER, tenant_id=TENANT, policy_revision=20, grants=[grant])


def resource(policy, operation, **changes):
    fields = {
        "module": "boq",
        "entity_type": "boq",
        "resource_id": "record",
        "project_id": "project-a",
        "tenant_id": TENANT,
        "workflow_required_role": None,
        "operation": operation,
    }
    return policy.ResourceContext(**(fields | changes))


def project_set(policy, *projects):
    return policy.Scope(policy.ScopeMode.PROJECT_SET, set(projects))


def test_a_complete_managed_grant_allows_native_project_read(registry, subject):
    module_name = "app.modules.n9_access_control.policy_engine"
    assert util.find_spec(module_name) is not None, "T17 bounded policy evaluator is missing"
    policy = import_module(module_name)
    scope = policy.Scope(policy.ScopeMode.NATIVE_ACCESSIBLE)
    grant = policy.Grant(
        group_id="group-a",
        profile_id="profile-a",
        tenant_id=TENANT,
        base_role="viewer",
        permission_keys={READ},
        module_caps={"boq": policy.ModuleCap.VIEW},
        group_scope=scope,
        assignment_scope=scope,
    )
    snapshot = policy.PolicySnapshot(user_id=USER, tenant_id=TENANT, policy_revision=20, grants=[grant])
    semantics = {READ: policy.PermissionSemantics("boq", policy.Action.READ, {"boq": policy.ResourceKind.PROJECT})}
    assert (
        policy.PolicyEngine(snapshot, semantics, registry=registry)
        .evaluate(subject, READ, resource(policy, policy.Action.READ), True)
        .allowed
    )


@pytest.mark.parametrize(
    ("key", "action", "allowed_in_a", "allowed_in_b"),
    [
        (READ, "READ", True, False),
        (MERGE, "RESTRICTED", False, True),
    ],
)
def test_each_project_uses_its_matching_permission_and_ceiling(
    policy, registry, semantics, subject, snapshot, grant, key, action, allowed_in_a, allowed_in_b
):
    editor_a = replace(
        grant,
        base_role="editor",
        permission_keys={READ},
        group_scope=project_set(policy, "project-a"),
    )
    manager_b = replace(
        grant,
        group_id="group-b",
        profile_id="profile-b",
        permission_keys={MERGE},
        group_scope=project_set(policy, "project-b"),
    )
    engine = policy.PolicyEngine(replace(snapshot, grants=[editor_a, manager_b]), semantics, registry=registry)
    operation = policy.Action[action]
    assert engine.evaluate(subject, key, resource(policy, operation), True).allowed is allowed_in_a
    assert (
        engine.evaluate(subject, key, resource(policy, operation, project_id="project-b"), True).allowed is allowed_in_b
    )


def test_same_group_unions_only_complete_grants(policy, registry, semantics, subject, snapshot, grant):
    reader = replace(grant, permission_keys={READ})
    editor = replace(grant, profile_id="profile-b", base_role="editor", permission_keys={UPDATE})
    engine = policy.PolicyEngine(replace(snapshot, grants=[reader, editor]), semantics, registry=registry)
    read = engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True)
    write = engine.evaluate(subject, UPDATE, resource(policy, policy.Action.WRITE), True)
    assert (read.code, read.group_id, read.profile_id) == ("ALLOW", "group-a", "profile-a")
    assert (write.code, write.group_id, write.profile_id) == ("ALLOW", "group-a", "profile-b")
    assert write.policy_revision == 20


def test_group_cap_narrows_every_profile_and_other_group_can_grant_in_its_scope(
    policy, registry, semantics, subject, snapshot, grant
):
    second = replace(grant, profile_id="profile-b", permission_keys={UPDATE})
    independent = replace(grant, group_id="group-b", group_scope=project_set(policy, "project-b"))
    capped = replace(
        snapshot,
        grants=[grant, second, independent],
        group_caps={"group-a": policy.GroupCaps({"boq": policy.ModuleCap.VIEW})},
    )
    engine = policy.PolicyEngine(capped, semantics, registry=registry)
    assert engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True).allowed
    denied = engine.evaluate(subject, UPDATE, resource(policy, policy.Action.WRITE), True)
    assert (denied.code, denied.group_id, denied.profile_id) == ("DENY_GROUP", None, None)
    allowed = engine.evaluate(subject, UPDATE, resource(policy, policy.Action.WRITE, project_id="project-b"), True)
    assert (allowed.allowed, allowed.group_id) == (True, "group-b")


def test_group_exact_key_deny_applies_to_every_profile_but_other_keys_survive(
    policy, registry, semantics, subject, snapshot, grant
):
    second = replace(grant, profile_id="profile-b")
    snapshot = replace(snapshot, grants=[grant, second], group_caps={"group-a": policy.GroupCaps(denied_keys={UPDATE})})
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    assert engine.evaluate(subject, UPDATE, resource(policy, policy.Action.WRITE), True).code == "DENY_GROUP"
    assert engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True).allowed


@pytest.mark.parametrize(
    ("cap", "key", "allowed"),
    [
        ("NONE", READ, False),
        ("NONE", UPDATE, False),
        ("VIEW", READ, True),
        ("VIEW", UPDATE, False),
        ("VIEW", EXPORT, False),
        ("EDIT", READ, True),
        ("EDIT", UPDATE, True),
        ("EDIT", EXPORT, False),
        ("EDIT", MERGE, False),
        ("FULL", EXPORT, True),
        ("FULL", MERGE, True),
    ],
)
def test_semantic_caps_take_precedence_over_native_viewer_boq_write(
    policy, registry, semantics, subject, snapshot, grant, cap, key, allowed
):
    assert registry.get_min_role(UPDATE) is Role.VIEWER
    base = "manager" if key == MERGE else "viewer"
    snapshot = replace(snapshot, grants=[replace(grant, base_role=base, module_caps={"boq": policy.ModuleCap[cap]})])
    operation = semantics[key].operation
    actual = replace(subject, native_role=base)
    result = policy.PolicyEngine(snapshot, semantics, registry=registry).evaluate(
        actual, key, resource(policy, operation), True
    )
    assert result.code == ("ALLOW" if allowed else "DENY_MODULE")


def test_missing_profile_cap_denies_but_missing_group_cap_adds_no_restriction(
    policy, registry, semantics, subject, snapshot, grant
):
    request = resource(policy, policy.Action.READ)
    assert policy.PolicyEngine(snapshot, semantics, registry=registry).evaluate(subject, READ, request, True).allowed
    empty = replace(snapshot, grants=[replace(grant, module_caps={})])
    assert (
        policy.PolicyEngine(empty, semantics, registry=registry).evaluate(subject, READ, request, True).code
        == "DENY_MODULE"
    )


def test_export_requires_explicit_key_selection(policy, registry, semantics, subject, snapshot, grant):
    snapshot = replace(snapshot, grants=[replace(grant, permission_keys={READ})])
    result = policy.PolicyEngine(snapshot, semantics, registry=registry).evaluate(
        subject, EXPORT, resource(policy, policy.Action.EXPORT), True
    )
    assert result.code == "DENY_PROFILE"


def test_demotion_and_registry_tightening_recheck_current_authority(
    policy, registry, semantics, subject, snapshot, grant
):
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    read = resource(policy, policy.Action.READ)
    merge = resource(policy, policy.Action.RESTRICTED)
    assert engine.evaluate(subject, MERGE, merge, True).allowed
    viewer = replace(subject, native_role="viewer")
    assert engine.evaluate(viewer, MERGE, merge, True).code == "DENY_CEILING"
    assert engine.evaluate(viewer, READ, read, True).allowed
    inspector = replace(subject, native_role="site_inspector")
    assert engine.evaluate(inspector, READ, read, True).allowed
    worker = replace(subject, native_role="field_worker")
    assert engine.evaluate(worker, READ, read, True).code == "DENY_CEILING"
    registry.set_min_role(READ, Role.EDITOR)
    assert engine.evaluate(viewer, READ, read, True).code == "DENY_CEILING"
    assert engine.evaluate(subject, READ, read, True).allowed
    assert grant.base_role == "manager"
    assert grant.permission_keys == {READ, UPDATE, MERGE, EXPORT}


def test_added_registry_key_does_not_inherit_explicit_grant(policy, registry, semantics, subject, snapshot):
    new_key = "fixture.added"
    semantics[new_key] = semantics[READ]
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    read = resource(policy, policy.Action.READ)
    assert engine.evaluate(subject, new_key, read, True).code == "DENY_UNCLASSIFIED"
    registry.register(new_key, Role.VIEWER)
    assert engine.evaluate(subject, new_key, read, True).code == "DENY_PROFILE"


def test_workflow_rank_must_come_from_matching_permission_and_resource_grant(
    policy, registry, semantics, subject, snapshot, grant
):
    editor_a = replace(grant, base_role="editor", group_scope=project_set(policy, "project-a"))
    manager_b = replace(grant, group_id="group-b", profile_id="profile-b", group_scope=project_set(policy, "project-b"))
    unrelated_manager_a = replace(grant, group_id="group-c", profile_id="profile-c", permission_keys={READ})
    engine = policy.PolicyEngine(
        replace(snapshot, grants=[editor_a, manager_b, unrelated_manager_a]), semantics, registry=registry
    )
    a = resource(policy, policy.Action.WRITE, workflow_required_role="manager")
    b = replace(a, project_id="project-b")
    assert engine.evaluate(subject, UPDATE, a, True).code == "DENY_CEILING"
    assert engine.evaluate(subject, UPDATE, b, True).allowed
    assert engine.evaluate(replace(subject, native_role="editor"), UPDATE, b, True).code == "DENY_CEILING"


@pytest.mark.parametrize("inactive_flag", ["membership_active", "group_active", "assignment_active", "profile_active"])
def test_inactive_state_denies_grant(policy, registry, semantics, subject, snapshot, grant, inactive_flag):
    inactive = replace(grant, **{inactive_flag: False})
    result = policy.PolicyEngine(replace(snapshot, grants=[inactive]), semantics, registry=registry).evaluate(
        subject, READ, resource(policy, policy.Action.READ), True
    )
    assert result.code == "DENY_DISABLED"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"grants": ()}, "DENY_MANAGED_NO_GRANT"),
        ({"tenant_id": OTHER_TENANT}, "DENY_POLICY_UNAVAILABLE"),
        ({"user_id": OTHER_USER}, "DENY_POLICY_UNAVAILABLE"),
        ({"policy_revision": 19}, "DENY_POLICY_UNAVAILABLE"),
        ({"policy_revision": 21}, "DENY_POLICY_UNAVAILABLE"),
    ],
)
def test_snapshot_is_bound_to_user_namespace_and_global_revision(
    policy, registry, semantics, subject, snapshot, changes, code
):
    engine = policy.PolicyEngine(replace(snapshot, **changes), semantics, registry=registry)
    assert engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True).code == code


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"tenant_id": ""}, "DENY_POLICY_UNAVAILABLE"),
        ({"tenant_id": OTHER_TENANT}, "DENY_POLICY_UNAVAILABLE"),
        ({"auth_mode": "UNKNOWN"}, "DENY_POLICY_UNAVAILABLE"),
        ({"policy_revision": 0}, "DENY_POLICY_UNAVAILABLE"),
        ({"policy_revision": True}, "DENY_POLICY_UNAVAILABLE"),
        ({"native_role": "someone"}, "DENY_POLICY_UNAVAILABLE"),
        ({"native_role": "superuser"}, "DENY_POLICY_UNAVAILABLE"),
        ({"key_scopes": (UPDATE,)}, "DENY_KEY"),
    ],
)
def test_managed_principal_refuses_invalid_policy_state_and_native_key_denials(
    policy, registry, semantics, subject, snapshot, changes, code
):
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    result = engine.evaluate(replace(subject, **changes), READ, resource(policy, policy.Action.READ), True)
    assert result.code == code


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tenant_id", OTHER_TENANT),
        ("group_revision", 21),
        ("profile_revision", 0),
        ("profile_revision", True),
    ],
)
def test_grant_with_inconsistent_namespace_or_object_revision_cannot_allow(
    policy, registry, semantics, subject, snapshot, grant, field, value
):
    invalid = replace(grant, **{field: value})
    engine = policy.PolicyEngine(replace(snapshot, grants=[invalid]), semantics, registry=registry)
    assert engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True).code == "DENY_POLICY_UNAVAILABLE"


@pytest.mark.parametrize(
    "conflict", ["group_scope", "group_active", "membership_active", "profile_base", "profile_caps"]
)
def test_inconsistent_shared_group_or_profile_state_refuses_snapshot(
    policy, registry, semantics, subject, snapshot, grant, conflict
):
    other_profile = replace(grant, profile_id="profile-b")
    other_group = replace(grant, group_id="group-b")
    conflicting_grant = {
        "group_scope": replace(other_profile, group_scope=project_set(policy, "project-b")),
        "group_active": replace(other_profile, group_active=False),
        "membership_active": replace(other_profile, membership_active=False),
        "profile_base": replace(other_group, base_role="viewer"),
        "profile_caps": replace(other_group, module_caps={"boq": policy.ModuleCap.NONE}),
    }[conflict]
    engine = policy.PolicyEngine(replace(snapshot, grants=[grant, conflicting_grant]), semantics, registry=registry)
    assert engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True).code == "DENY_POLICY_UNAVAILABLE"


def test_malformed_legacy_revision_cannot_allow_native_fallback(policy, subject):
    legacy = replace(subject, auth_mode="LEGACY", policy_revision=True)
    result = policy.PolicyEngine(None, {}).evaluate(legacy, READ, None, True)
    assert result.code == "DENY_POLICY_UNAVAILABLE"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"tenant_id": OTHER_TENANT}, "DENY_SCOPE"),
        ({"project_id": None}, "DENY_SCOPE"),
        ({"project_id": ""}, "DENY_SCOPE"),
        ({"entity_type": "unclassified"}, "DENY_UNCLASSIFIED"),
        ({"module": "projects"}, "DENY_UNCLASSIFIED"),
        ({"operation": "get"}, "DENY_UNCLASSIFIED"),
        ({"operation": "READ"}, "DENY_UNCLASSIFIED"),
        ({"workflow_required_role": "unclassified"}, "DENY_UNCLASSIFIED"),
    ],
)
def test_invalid_resource_inputs_are_denied(policy, registry, semantics, subject, snapshot, changes, code):
    request_fields = {"operation": policy.Action.READ}
    request = resource(policy, **(request_fields | changes))
    result = policy.PolicyEngine(snapshot, semantics, registry=registry).evaluate(subject, READ, request, True)
    assert result.code == code


def test_managed_missing_context_key_semantics_and_policy_fail_closed(policy, registry, semantics, subject, snapshot):
    request = resource(policy, policy.Action.READ)
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    assert engine.evaluate(subject, READ, None, True).code == "DENY_UNCLASSIFIED"
    assert engine.evaluate(subject, "fixture.unknown", request, True).code == "DENY_UNCLASSIFIED"
    assert (
        policy.PolicyEngine(snapshot, {}, registry=registry).evaluate(subject, READ, request, True).code
        == "DENY_UNCLASSIFIED"
    )
    assert (
        policy.PolicyEngine(None, semantics, registry=registry).evaluate(subject, READ, request, True).code
        == "DENY_POLICY_UNAVAILABLE"
    )


def test_scope_intersection_and_empty_or_unknown_scope_denial(policy, registry, semantics, subject, snapshot, grant):
    group_a = project_set(policy, "project-a")
    group_ab = project_set(policy, "project-a", "project-b")
    group_b = project_set(policy, "project-b")
    empty = project_set(policy)
    unknown = policy.Scope("UNKNOWN")
    request = resource(policy, policy.Action.READ)
    for group, assignment, allowed in [
        (group_ab, group_a, True),
        (group_a, group_ab, True),
        (group_a, group_b, False),
        (group_b, group_a, False),
        (empty, group_a, False),
        (group_a, empty, False),
        (unknown, group_a, False),
        (group_a, None, False),
    ]:
        snapshot = replace(snapshot, grants=[replace(grant, group_scope=group, assignment_scope=assignment)])
        engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
        assert engine.evaluate(subject, READ, request, True).code == ("ALLOW" if allowed else "DENY_SCOPE")


def test_context_free_permission_and_native_decision_must_be_explicit(
    policy, registry, semantics, subject, snapshot, grant
):
    registry.register(GLOBAL_READ, Role.VIEWER)
    grant = replace(grant, permission_keys={GLOBAL_READ})
    engine = policy.PolicyEngine(replace(snapshot, grants=[grant]), semantics, registry=registry)
    context_free = resource(policy, policy.Action.READ, project_id=None, entity_type="catalogue")
    assert engine.evaluate(subject, GLOBAL_READ, context_free, True).allowed
    assert engine.evaluate(subject, GLOBAL_READ, context_free, False).code == "DENY_NATIVE"
    assert (
        engine.evaluate(subject, GLOBAL_READ, replace(context_free, project_id="project-a"), True).code == "DENY_SCOPE"
    )
    restricted = replace(grant, group_scope=project_set(policy, "project-a"))
    engine = policy.PolicyEngine(replace(snapshot, grants=[restricted]), semantics, registry=registry)
    assert engine.evaluate(subject, GLOBAL_READ, context_free, True).code == "DENY_SCOPE"


@pytest.mark.parametrize(
    ("scopes", "require_declared", "native", "code"),
    [
        (None, True, True, "ALLOW"),
        ((), False, True, "ALLOW"),
        ((), True, True, "DENY_KEY"),
        ((READ,), True, True, "ALLOW"),
        ((UPDATE,), False, True, "DENY_KEY"),
        ((READ,), False, False, "DENY_NATIVE"),
    ],
)
@pytest.mark.parametrize("mode", ["LEGACY", "NATIVE_ADMIN"])
def test_native_legacy_and_admin_keep_native_decision_and_key_restrictions(
    policy, subject, scopes, require_declared, native, code, mode
):
    principal = (
        NativeAdminPrincipal(USER, scopes)
        if mode == "NATIVE_ADMIN"
        else replace(subject, auth_mode="LEGACY", key_scopes=scopes, policy_revision=0)
    )
    result = policy.PolicyEngine(None, {}).evaluate(
        principal, READ, None, native, require_declared_key_scope=require_declared
    )
    assert result.code == code
    if mode == "NATIVE_ADMIN":
        assert not hasattr(result, "policy_revision")
    else:
        assert result.policy_revision == 0


def test_managed_requires_native_decision_and_applies_declared_scope_rules(
    policy, registry, semantics, subject, snapshot
):
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    request = resource(policy, policy.Action.READ)
    key = replace(subject, key_scopes=())
    assert engine.evaluate(subject, READ, request, False).code == "DENY_NATIVE"
    assert engine.evaluate(subject, READ, request, "yes").code == "DENY_NATIVE"
    assert engine.evaluate(key, READ, request, True).allowed
    assert engine.evaluate(key, READ, request, True, require_declared_key_scope=True).code == "DENY_KEY"


def test_registry_admin_and_known_protected_key_cannot_be_delegated(
    policy, registry, semantics, subject, snapshot, grant
):
    introduced_admin = "fixture.admin_action"
    protected = "users.update"
    registry.register(introduced_admin, Role.ADMIN)
    registry.register(protected, Role.VIEWER)
    for key in (introduced_admin, protected):
        semantics[key] = semantics[READ]
    snapshot = replace(snapshot, grants=[replace(grant, permission_keys={introduced_admin, protected})])
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    for key in (introduced_admin, protected):
        assert engine.evaluate(subject, key, resource(policy, policy.Action.READ), True).code == "DENY_CEILING"


@pytest.mark.parametrize("base_role", ["admin", "superuser", "site_inspector", "unknown"])
def test_invalid_profile_base_never_grants(policy, registry, semantics, subject, snapshot, grant, base_role):
    snapshot = replace(snapshot, grants=[replace(grant, base_role=base_role)])
    result = policy.PolicyEngine(snapshot, semantics, registry=registry).evaluate(
        subject, READ, resource(policy, policy.Action.READ), True
    )
    assert result.code == "DENY_CEILING"


def test_roles_and_registered_keys_obey_native_and_explicit_selection_bounds(
    policy, registry, subject, snapshot, grant
):
    registered = registry.snapshot()
    semantics = {
        key: policy.PermissionSemantics("fixture", policy.Action.READ, {"item": policy.ResourceKind.PROJECT})
        for key in registered
    }
    keys = sorted(registered)
    selected = frozenset(keys[::2])
    request = resource(policy, policy.Action.READ, module="fixture", entity_type="item")
    actual_roles = [role for role in Role if role is not Role.ADMIN]
    for base in (Role.VIEWER, Role.EDITOR, Role.MANAGER):
        configured = replace(
            grant, base_role=base, permission_keys=selected, module_caps={"fixture": policy.ModuleCap.FULL}
        )
        engine = policy.PolicyEngine(replace(snapshot, grants=[configured]), semantics, registry=registry)
        for actual, key in product(actual_roles, keys):
            minimum = registered[key]
            expected = (
                key in selected
                and key not in PROTECTED_NATIVE_PERMISSIONS
                and minimum is not Role.ADMIN
                and ROLE_HIERARCHY[actual] >= ROLE_HIERARCHY[minimum]
                and ROLE_HIERARCHY[base] >= ROLE_HIERARCHY[minimum]
            )
            actual_subject = replace(subject, native_role=actual)
            assert engine.evaluate(actual_subject, key, request, True).allowed is expected, (actual, base, key)
    assert registry.snapshot() == registered


def test_request_inputs_copy_nested_authority_before_reuse(policy, registry, subject, grant):
    keys = {UPDATE}
    profile_caps = {"boq": policy.ModuleCap.EDIT}
    project_ids = {"project-a"}
    allowed_types = {"boq": policy.ResourceKind.PROJECT}
    denied_keys = {READ}
    cap_levels = {"boq": policy.ModuleCap.EDIT}
    groups = {"group-a": policy.GroupCaps(cap_levels, denied_keys)}
    grants = [
        replace(
            grant,
            permission_keys=keys,
            module_caps=profile_caps,
            group_scope=policy.Scope(policy.ScopeMode.PROJECT_SET, project_ids),
        )
    ]
    snapshot = policy.PolicySnapshot(
        user_id=USER, tenant_id=TENANT, policy_revision=20, grants=grants, group_caps=groups
    )
    semantics = {UPDATE: policy.PermissionSemantics("boq", policy.Action.WRITE, allowed_types)}
    engine = policy.PolicyEngine(snapshot, semantics, registry=registry)
    keys.clear()
    project_ids.add("project-b")
    allowed_types.clear()
    profile_caps.clear()
    cap_levels.clear()
    denied_keys.add(UPDATE)
    grants.clear()
    groups.clear()
    semantics.clear()
    request = resource(policy, policy.Action.WRITE)
    assert engine.evaluate(subject, UPDATE, request, True).allowed
    assert engine.evaluate(subject, UPDATE, replace(request, project_id="project-b"), True).code == "DENY_SCOPE"
    with pytest.raises(TypeError):
        snapshot.group_caps["group-a"].module_caps["boq"] = policy.ModuleCap.FULL


@pytest.mark.parametrize("selector", ["scope", "permission", "group_deny"])
@pytest.mark.parametrize("shape", ["scalar", "bytes", "mapping", "null_item", "blank_item"])
def test_exact_selector_collections_reject_malformed_inputs(policy, grant, selector, shape):
    key = "project-a" if selector == "scope" else UPDATE
    value = {
        "scalar": key,
        "bytes": key.encode(),
        "mapping": {key: True},
        "null_item": [key, None],
        "blank_item": [key, " "],
    }[shape]
    constructor = {
        "scope": lambda: policy.Scope(policy.ScopeMode.PROJECT_SET, value),
        "permission": lambda: replace(grant, permission_keys=value),
        "group_deny": lambda: policy.GroupCaps(denied_keys=value),
    }[selector]
    with pytest.raises(ValueError):
        constructor()


@pytest.mark.parametrize("field", ["group_id", "profile_id"])
@pytest.mark.parametrize("value", ["", " ", " padded ", None, 0])
def test_missing_grant_identity_never_qualifies(policy, registry, semantics, subject, snapshot, grant, field, value):
    malformed = replace(grant, **{field: value})
    engine = policy.PolicyEngine(replace(snapshot, grants=[malformed]), semantics, registry=registry)
    result = engine.evaluate(subject, READ, resource(policy, policy.Action.READ), True)
    assert result.code == "DENY_POLICY_UNAVAILABLE"
    assert not result.allowed


@pytest.mark.parametrize("shape", ["namespace", "dict", "object"])
def test_public_evaluator_requires_the_reviewed_principal_union(policy, subject, shape):
    facts = {**vars(subject), "auth_mode": "LEGACY"}
    outsider = {"namespace": SimpleNamespace(**facts), "dict": facts, "object": object()}[shape]
    with pytest.raises(PolicyUnavailableError):
        policy.PolicyEngine(None, {}).evaluate(outsider, READ, None, True)


async def test_async_provider_delegates_to_the_same_bounded_evaluator(policy, registry, semantics, subject, snapshot):
    provider = policy.PolicyEngine(snapshot, semantics, registry=registry)
    assert isinstance(provider, AuthorizationProvider)
    request = resource(policy, policy.Action.READ)
    assert await provider.decide(subject, READ, request, True) == provider.evaluate(subject, READ, request, True)
    assert (await provider.decide(subject, READ, request, False)).code == "DENY_NATIVE"
    with pytest.raises(PolicyUnavailableError):
        await provider.decide(NativeAdminPrincipal(USER, None), READ, request, True)
