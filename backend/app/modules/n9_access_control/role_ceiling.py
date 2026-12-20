"""Read-only Profile/enrollment validation against unchanged native authority.

These helpers do not hydrate principals, authorize requests or change roles.
Execution-time demotion, scoped grants, module caps and registry revision checks
remain the responsibility of the resolver and integration tasks.
"""

from collections.abc import Iterable, Mapping

from app.core.permissions import ROLE_HIERARCHY, PermissionRegistry, Role, _resolve_role, permission_registry

# Native-Admin-only keys from the actual v20.6.1 + custom T03 runtime inventory,
# SHA256 a1d133a108c1493e9aa908d6c56d4d8e7ef69662f5213488891c0902abee8f09.
# This deny-only classification is deliberately not recomputed from a mutable
# live matrix: lowering a native key cannot delegate it to a bounded Profile.
# T41 must review this exact set on upgrades; no evidence files are read here.
PROTECTED_NATIVE_PERMISSIONS = frozenset(
    {
        "accounting_sync.admin",
        "architecture.read",
        "audit.delete",
        "audit.redact",
        "backup.admin",
        "bi.admin",
        "commitment.catalogue",
        "crm.forget",
        "design.web_editor.remove",
        "doc_templates.edit",
        "doc_templates.publish",
        "file_favorites.aggregate_read",
        "i18n_foundation.exchange_rates.create",
        "i18n_foundation.exchange_rates.delete",
        "i18n_foundation.exchange_rates.fetch",
        "i18n_foundation.exchange_rates.update",
        "i18n_foundation.reference_data.apply",
        "i18n_foundation.reference_data.preview",
        "i18n_foundation.tax_configs.confirm",
        "i18n_foundation.tax_configs.create",
        "i18n_foundation.tax_configs.update",
        "i18n_foundation.work_calendars.create",
        "i18n_foundation.work_calendars.update",
        "legal_entities.manage",
        "match_elements.qdrant.install",
        "module_builder.install",
        "module_builder.uninstall",
        "notifications.admin.webhooks",
        "permits.catalogue",
        "photos.admin.backfill",
        "schedule.baselines.delete",
        "schedule.purge",
        "staffing.personnel.assign",
        "staffing.personnel.erase",
        "stakeholders.catalogue",
        "system.hooks.list",
        "system.modules.disable",
        "system.modules.enable",
        "system.modules.install",
        "system.modules.uninstall",
        "system.settings.write",
        "users.create",
        "users.delete",
        "users.update",
        "variations.approve_high_value",
    }
)

PROFILE_BASE_ROLES = (Role.VIEWER, Role.EDITOR, Role.MANAGER)
_MESSAGES = {
    "PROFILE_BASE_ADMIN": "Native Admin cannot be a Profile Base Role",
    "PROFILE_BASE_INVALID": "Profile Base Role is unsupported",
    "NATIVE_ROLE_INVALID": "Native Role is unknown",
    "PERMISSION_SELECTION_INVALID": "Permission selection is invalid",
    "PERMISSION_UNKNOWN": "Selected permission is not registered",
    "PERMISSION_PROTECTED": "Native administrative permission cannot be delegated",
    "PERMISSION_ABOVE_CEILING": "Selected permission exceeds the Profile Base Role",
    "SUBJECT_NATIVE_ADMIN": "Native Admin cannot be a Managed subject",
    "SUBJECT_ROLE_UNSUPPORTED": "Native Role is unsupported for Managed enrollment",
    "SUBJECT_ROLE_INELIGIBLE": "Profile Base Role exceeds the subject's Native Role",
}


class RoleCeilingError(ValueError):
    """Stable validation refusal containing no caller-supplied role/key value."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(_MESSAGES[code])


def _native_role(value: object) -> Role | None:
    return _resolve_role(value) if isinstance(value, str) else None


def normalize_profile_base_role(value: object) -> str:
    """Normalize native ordinary aliases; reject Admin and unsupported roles."""
    role = _native_role(value)
    if role == Role.ADMIN:
        raise RoleCeilingError("PROFILE_BASE_ADMIN")
    if role not in PROFILE_BASE_ROLES:
        raise RoleCeilingError("PROFILE_BASE_INVALID")
    return role.value


def native_role_rank(value: object) -> int:
    """Return the native rank without treating unknown input as a lower role."""
    role = _native_role(value)
    if role is None or role not in ROLE_HIERARCHY:
        raise RoleCeilingError("NATIVE_ROLE_INVALID")
    return ROLE_HIERARCHY[role]


def validate_profile_permissions(
    base_role: object,
    selected_keys: Iterable[str],
    *,
    registry: PermissionRegistry | None = None,
) -> frozenset[str]:
    """Validate an explicit key set against current native and protected ceilings.

    This returns only the supplied keys; it never expands selection to all
    rights of the Base Role or mutates the native registry.
    """
    base = normalize_profile_base_role(base_role)
    if isinstance(selected_keys, (str, bytes, bytearray, Mapping)) or not isinstance(selected_keys, Iterable):
        raise RoleCeilingError("PERMISSION_SELECTION_INVALID")
    try:
        selected = tuple(selected_keys)
    except Exception:
        # Materialize an untrusted iterable before any validation. A producer
        # failure must not leak its internals or return a partially valid set.
        raise RoleCeilingError("PERMISSION_SELECTION_INVALID") from None
    for key in selected:
        if not isinstance(key, str) or not key or key != key.strip() or "*" in key or len(key) > 255:
            raise RoleCeilingError("PERMISSION_SELECTION_INVALID")
    live = permission_registry if registry is None else registry
    for key in selected:
        minimum = live.get_min_role(key)
        if minimum is None:
            raise RoleCeilingError("PERMISSION_UNKNOWN")
        if key in PROTECTED_NATIVE_PERMISSIONS or minimum == Role.ADMIN:
            raise RoleCeilingError("PERMISSION_PROTECTED")
        if not live.role_has_permission(base, key):
            raise RoleCeilingError("PERMISSION_ABOVE_CEILING")
    return frozenset(selected)


def validate_assignment_eligibility(actual_native_role: object, profile_base: object) -> str:
    """Check initial assignment only, without promoting or mutating a subject."""
    base = normalize_profile_base_role(profile_base)
    actual = _native_role(actual_native_role)
    if actual == Role.ADMIN:
        raise RoleCeilingError("SUBJECT_NATIVE_ADMIN")
    if actual not in PROFILE_BASE_ROLES:
        raise RoleCeilingError("SUBJECT_ROLE_UNSUPPORTED")
    if native_role_rank(actual) < native_role_rank(base):
        raise RoleCeilingError("SUBJECT_ROLE_INELIGIBLE")
    return actual.value
