"""Bounded Profile validation reuses native roles and live registry decisions."""

from importlib import import_module

import pytest

from app.core.permissions import ROLE_ALIASES, ROLE_HIERARCHY, PermissionRegistry, Role, permission_registry
from app.modules.boq.permissions import register_boq_permissions
from app.modules.users.models import User


def boundary():
    return import_module("app.modules.n9_access_control.role_ceiling")


@pytest.fixture
def boq_registry():
    # Use the actual native BOQ registration without retaining global changes.
    before = permission_registry.snapshot()
    modules = {key: list(values) for key, values in permission_registry.list_modules().items()}
    register_boq_permissions()
    registry = PermissionRegistry()
    for key, role in permission_registry.snapshot().items():
        registry.register(key, role)
    yield registry
    permission_registry.clear()
    for module, keys in modules.items():
        permission_registry.register_module_permissions(module, {key: before[key] for key in keys if key in before})
    for key, role in before.items():
        if not permission_registry.has(key):
            permission_registry.register(key, role)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("viewer", "viewer"),
        (" Guest ", "viewer"),
        ("readonly", "viewer"),
        ("QS", "editor"),
        ("estimator", "editor"),
        ("surveyor", "editor"),
        (" Editor ", "editor"),
        (Role.MANAGER, "manager"),
    ],
)
def test_profile_base_uses_native_alias_normalization(value, expected):
    assert boundary().normalize_profile_base_role(value) == expected


@pytest.mark.parametrize("value", ["admin", "owner", "superuser", " ADMIN ", Role.ADMIN])
def test_admin_and_aliases_cannot_be_profile_base(value):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.normalize_profile_base_role(value)
    assert denied.value.code == "PROFILE_BASE_ADMIN"


@pytest.mark.parametrize(
    "value", [None, "", "unknown-role", 3, True, [], {}, "field_worker", "site_foreman", "site_inspector"]
)
def test_unknown_invalid_and_field_bases_fail_closed_with_safe_error(value):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.normalize_profile_base_role(value)
    assert denied.value.code == "PROFILE_BASE_INVALID"
    assert str(denied.value) == "Profile Base Role is unsupported"


@pytest.mark.parametrize("role", list(Role))
def test_native_rank_helper_preserves_all_native_role_ranks(role):
    assert boundary().native_role_rank(role) == ROLE_HIERARCHY[role]


@pytest.mark.parametrize("alias,canonical", list(ROLE_ALIASES.items()))
def test_native_rank_helper_keeps_native_aliases(alias, canonical):
    assert boundary().native_role_rank(alias) == ROLE_HIERARCHY[canonical]


@pytest.mark.parametrize("invalid", [None, "unknown-secret-role", {}, 1])
def test_native_rank_unknown_never_defaults_to_viewer(invalid):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.native_role_rank(invalid)
    assert denied.value.code == "NATIVE_ROLE_INVALID"
    assert str(denied.value) == "Native Role is unknown"


def test_editor_profile_cannot_select_actual_manager_only_boq_merge(boq_registry):
    policy = boundary()
    assert boq_registry.get_min_role("boq.branch_merge") is Role.MANAGER
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("editor", ["boq.branch_merge"], registry=boq_registry)
    assert denied.value.code == "PERMISSION_ABOVE_CEILING"


def test_explicit_selection_is_returned_without_inheriting_other_native_rights(boq_registry):
    policy = boundary()
    assert policy.validate_profile_permissions("manager", ["boq.read", "boq.read"], registry=boq_registry) == frozenset(
        {"boq.read"}
    )
    assert policy.validate_profile_permissions("manager", [], registry=boq_registry) == frozenset()
    assert policy.validate_profile_permissions(
        "editor", iter(["boq.read", "boq.import"]), registry=boq_registry
    ) == frozenset({"boq.read", "boq.import"})


def test_native_viewer_boq_write_is_not_misrepresented_as_module_view(boq_registry):
    assert boq_registry.role_has_permission("viewer", "boq.update")
    # T18 is responsible for module VIEW cap; this helper only validates role ceiling.
    assert boundary().validate_profile_permissions("viewer", ["boq.update"], registry=boq_registry) == frozenset(
        {"boq.update"}
    )


@pytest.mark.parametrize(
    "keys",
    [
        None,
        "boq.read",
        b"boq.read",
        7,
        True,
        {"boq.read": False},
        [None],
        [1],
        [True],
        [[]],
        [""],
        [" boq.read"],
        ["boq.read "],
        ["boq.*"],
        ["*"],
    ],
)
def test_malformed_or_wildcard_selection_is_not_coerced_or_granted(boq_registry, keys):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("manager", keys, registry=boq_registry)
    assert denied.value.code == "PERMISSION_SELECTION_INVALID"
    assert str(denied.value) == "Permission selection is invalid"


def test_unknown_exact_key_has_stable_safe_rejection(boq_registry):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("manager", ["private.unknown.key"], registry=boq_registry)
    assert denied.value.code == "PERMISSION_UNKNOWN"
    assert "private.unknown.key" not in str(denied.value)


def test_selection_iterator_failure_is_safe_and_never_partially_validated(boq_registry):
    policy = boundary()
    before = boq_registry.snapshot()

    def interrupted_selection():
        yield "boq.read"
        raise RuntimeError("private-selection-source-detail")

    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("manager", interrupted_selection(), registry=boq_registry)
    assert denied.value.code == "PERMISSION_SELECTION_INVALID"
    assert str(denied.value) == "Permission selection is invalid"
    assert boq_registry.snapshot() == before


@pytest.mark.parametrize("length", [255, 256])
def test_selected_permission_key_obeys_the_persisted_key_length_bound(boq_registry, length):
    policy = boundary()
    key = "test." + "a" * (length - 5)
    boq_registry.register(key, Role.VIEWER)
    if length == 255:
        assert policy.validate_profile_permissions("viewer", [key], registry=boq_registry) == frozenset({key})
    else:
        with pytest.raises(policy.RoleCeilingError) as denied:
            policy.validate_profile_permissions("viewer", [key], registry=boq_registry)
        assert denied.value.code == "PERMISSION_SELECTION_INVALID"


def test_live_registry_tightening_invalidates_formerly_valid_selection(boq_registry):
    policy = boundary()
    selected = ["boq.update"]
    assert policy.validate_profile_permissions("editor", selected, registry=boq_registry) == frozenset(selected)
    boq_registry.set_min_role("boq.update", Role.MANAGER)
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("editor", selected, registry=boq_registry)
    assert denied.value.code == "PERMISSION_ABOVE_CEILING"


def test_new_live_admin_key_is_protected_even_at_manager_ceiling(boq_registry):
    policy = boundary()
    boq_registry.register("test.new_native_admin", Role.ADMIN)
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("manager", ["test.new_native_admin"], registry=boq_registry)
    assert denied.value.code == "PERMISSION_PROTECTED"


@pytest.mark.parametrize(
    "key", ["users.update", "architecture.read", "variations.approve_high_value", "system.settings.write"]
)
def test_classified_native_admin_key_stays_protected_after_native_matrix_lowering(boq_registry, key):
    policy = boundary()
    boq_registry.register(key, Role.VIEWER)
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_profile_permissions("manager", [key], registry=boq_registry)
    assert denied.value.code == "PERMISSION_PROTECTED"


def test_new_ordinary_key_does_not_appear_without_explicit_selection(boq_registry):
    policy = boundary()
    selected = frozenset({"boq.read"})
    boq_registry.register("test.new_registered_read", Role.VIEWER)
    assert policy.validate_profile_permissions("manager", selected, registry=boq_registry) == selected
    assert policy.validate_profile_permissions(
        "viewer", ["test.new_registered_read"], registry=boq_registry
    ) == frozenset({"test.new_registered_read"})


def test_default_registry_is_read_live_without_mutation(boq_registry):
    policy = boundary()
    before = permission_registry.snapshot()
    assert policy.validate_profile_permissions("manager", ["boq.read"]) == frozenset({"boq.read"})
    assert permission_registry.snapshot() == before


@pytest.mark.parametrize(
    "actual,base,expected",
    [("manager", "editor", "manager"), ("estimator", "viewer", "editor"), ("guest", "viewer", "viewer")],
)
def test_initial_assignment_reports_native_actual_role_without_promotion(actual, base, expected):
    assert boundary().validate_assignment_eligibility(actual, base) == expected


@pytest.mark.parametrize("actual,base", [("viewer", "editor"), ("editor", "manager"), ("guest", "manager")])
def test_initial_assignment_cannot_raise_actual_native_role(actual, base):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_assignment_eligibility(actual, base)
    assert denied.value.code == "SUBJECT_ROLE_INELIGIBLE"


@pytest.mark.parametrize("role", ["admin", "owner", "superuser", " ADMIN "])
def test_native_admin_is_not_eligible_as_managed_subject(role):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_assignment_eligibility(role, "viewer")
    assert denied.value.code == "SUBJECT_NATIVE_ADMIN"


@pytest.mark.parametrize("role", ["field_worker", "site_foreman", "site_inspector", "unknown-role", None, 3])
def test_initial_field_or_unknown_subject_is_explicitly_unsupported(role):
    policy = boundary()
    with pytest.raises(policy.RoleCeilingError) as denied:
        policy.validate_assignment_eligibility(role, "viewer")
    assert denied.value.code == "SUBJECT_ROLE_UNSUPPORTED"


def test_helper_validation_does_not_mutate_native_user_or_registry(boq_registry):
    policy = boundary()
    user = User(email="role-ceiling@example.test", hashed_password="fixture", role="manager")
    before = boq_registry.snapshot()
    assert policy.validate_assignment_eligibility(user.role, "editor") == "manager"
    assert policy.validate_profile_permissions("editor", ["boq.read"], registry=boq_registry) == frozenset({"boq.read"})
    assert user.role == "manager"
    assert boq_registry.snapshot() == before
