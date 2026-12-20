"""Pure evaluation of request-scoped authority under bounded policy."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import overload
from uuid import UUID

from app.core.permissions import ROLE_HIERARCHY, PermissionRegistry, Role, _resolve_role, permission_registry
from app.dependencies import key_scopes_allow
from app.modules.n9_access_control.principal import NativeAdminPrincipal, Principal
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.n9_access_control.provider import Principal as ProviderPrincipal
from app.modules.n9_access_control.provider import ResourceContext as ProviderResourceContext
from app.modules.n9_access_control.role_ceiling import (
    PROTECTED_NATIVE_PERMISSIONS,
    RoleCeilingError,
    normalize_profile_base_role,
)


def _exact_strings(values: Collection[str]) -> frozenset[str]:
    if isinstance(values, (str, bytes, bytearray, Mapping)) or not isinstance(values, Collection):
        raise ValueError("Policy selectors require a collection of exact strings")
    if any(not isinstance(value, str) or not value or value != value.strip() or "*" in value for value in values):
        raise ValueError("Policy selectors require a collection of exact strings")
    return frozenset(values)


class Action(StrEnum):
    READ = "READ"
    WRITE = "WRITE"
    RESTRICTED = "RESTRICTED"
    EXPORT = "EXPORT"


class ResourceKind(StrEnum):
    PROJECT = "PROJECT"
    CONTEXT_FREE = "CONTEXT_FREE"


class ModuleCap(StrEnum):
    NONE = "NONE"
    VIEW = "VIEW"
    EDIT = "EDIT"
    FULL = "FULL"


class ScopeMode(StrEnum):
    NATIVE_ACCESSIBLE = "NATIVE_ACCESSIBLE"
    PROJECT_SET = "PROJECT_SET"


@dataclass(frozen=True)
class Scope:
    mode: ScopeMode
    project_ids: Collection[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_ids", _exact_strings(self.project_ids))


@dataclass(frozen=True)
class PermissionSemantics:
    """Trusted per-key classification of the action and supported resource types."""

    module: str
    operation: Action
    resource_types: Mapping[str, ResourceKind]

    def __post_init__(self) -> None:
        object.__setattr__(self, "resource_types", MappingProxyType(dict(self.resource_types)))


@dataclass(frozen=True)
class ResourceContext:
    """Authority resolved by a server adapter before Managed evaluation."""

    module: str
    entity_type: str
    resource_id: str | None
    project_id: str | None
    tenant_id: str
    workflow_required_role: str | None
    operation: Action


@dataclass(frozen=True)
class GroupCaps:
    module_caps: Mapping[str, ModuleCap] = field(default_factory=dict)
    denied_keys: Collection[str] = frozenset()

    def __post_init__(self) -> None:
        object.__setattr__(self, "module_caps", MappingProxyType(dict(self.module_caps)))
        object.__setattr__(self, "denied_keys", _exact_strings(self.denied_keys))


@dataclass(frozen=True, kw_only=True)
class Grant:
    """One membership's Group and Profile assignment, with both scopes."""

    group_id: str
    profile_id: str
    tenant_id: str
    base_role: str
    permission_keys: Collection[str]
    module_caps: Mapping[str, ModuleCap]
    group_scope: Scope
    assignment_scope: Scope
    group_revision: int = 1
    profile_revision: int = 1
    membership_active: bool = True
    group_active: bool = True
    assignment_active: bool = True
    profile_active: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "permission_keys", _exact_strings(self.permission_keys))
        object.__setattr__(self, "module_caps", MappingProxyType(dict(self.module_caps)))


def _consistent_grants(grants: tuple[Grant, ...], tenant_id: str, policy_revision: int) -> bool:
    """Verify that a shared object has a single state in the snapshot."""
    groups: dict[str, tuple[object, ...]] = {}
    profiles: dict[str, tuple[object, ...]] = {}
    assignments: dict[tuple[str, str], Grant] = {}
    for grant in grants:
        if (
            not isinstance(grant, Grant)
            or not isinstance(grant.group_id, str)
            or not grant.group_id
            or grant.group_id != grant.group_id.strip()
            or not isinstance(grant.profile_id, str)
            or not grant.profile_id
            or grant.profile_id != grant.profile_id.strip()
            or grant.tenant_id != tenant_id
            or type(grant.group_revision) is not int
            or not 1 <= grant.group_revision <= policy_revision
            or type(grant.profile_revision) is not int
            or not 1 <= grant.profile_revision <= policy_revision
        ):
            return False
        group = (grant.group_revision, grant.group_scope, grant.group_active is True, grant.membership_active is True)
        profile = (
            grant.profile_revision,
            grant.profile_active is True,
            grant.base_role,
            grant.permission_keys,
            grant.module_caps,
        )
        if (
            groups.setdefault(grant.group_id, group) != group
            or profiles.setdefault(grant.profile_id, profile) != profile
            or assignments.setdefault((grant.group_id, grant.profile_id), grant) != grant
        ):
            return False
    return True


@dataclass(frozen=True, kw_only=True)
class PolicySnapshot:
    """Complete request-scoped grants read for one authenticated subject."""

    user_id: str
    tenant_id: str
    policy_revision: int
    grants: Collection[Grant]
    group_caps: Mapping[str, GroupCaps] = field(default_factory=dict)
    _consistent: bool = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        grants = tuple(self.grants)
        object.__setattr__(self, "grants", grants)
        object.__setattr__(self, "group_caps", MappingProxyType(dict(self.group_caps)))
        object.__setattr__(
            self,
            "_consistent",
            type(self.policy_revision) is int and _consistent_grants(grants, self.tenant_id, self.policy_revision),
        )


@dataclass(frozen=True)
class NativeDecision:
    code: str

    @property
    def allowed(self) -> bool:
        return self.code == "ALLOW"


@dataclass(frozen=True)
class Decision(NativeDecision):
    policy_revision: int
    group_id: str | None = None
    profile_id: str | None = None


_CAP_ACTIONS = MappingProxyType(
    {
        ModuleCap.NONE: frozenset(),
        ModuleCap.VIEW: frozenset({Action.READ}),
        ModuleCap.EDIT: frozenset({Action.READ, Action.WRITE}),
        ModuleCap.FULL: frozenset(Action),
    }
)

# Pick the furthest matching denial independent of input grant order. The
# selected reason remains coarse, with no details from a denied grant.
_GRANT_DENIALS = (
    "DENY_MANAGED_NO_GRANT",
    "DENY_DISABLED",
    "DENY_PROFILE",
    "DENY_SCOPE",
    "DENY_CEILING",
    "DENY_MODULE",
    "DENY_GROUP",
)


def _canonical_id(value: str) -> bool:
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def _allows_scope(scope: Scope, context: ResourceContext, kind: ResourceKind) -> bool:
    if not isinstance(scope, Scope):
        return False
    if scope.mode is ScopeMode.NATIVE_ACCESSIBLE:
        return True
    return (
        scope.mode is ScopeMode.PROJECT_SET and kind is ResourceKind.PROJECT and context.project_id in scope.project_ids
    )


def _allows_cap(cap: ModuleCap | None, operation: Action) -> bool:
    return isinstance(cap, ModuleCap) and operation in _CAP_ACTIONS[cap]


def _grant_denial(
    snapshot: PolicySnapshot,
    grant: Grant,
    key: str,
    context: ResourceContext,
    kind: ResourceKind,
    native_rank: int,
    required_rank: int,
) -> str | None:
    if not all(
        active is True
        for active in (grant.membership_active, grant.group_active, grant.assignment_active, grant.profile_active)
    ):
        return "DENY_DISABLED"
    if key not in grant.permission_keys:
        return "DENY_PROFILE"
    if not (_allows_scope(grant.group_scope, context, kind) and _allows_scope(grant.assignment_scope, context, kind)):
        return "DENY_SCOPE"
    try:
        base = normalize_profile_base_role(grant.base_role)
    except RoleCeilingError:
        return "DENY_CEILING"
    if min(native_rank, ROLE_HIERARCHY[Role(base)]) < required_rank:
        return "DENY_CEILING"
    if not _allows_cap(grant.module_caps.get(context.module), context.operation):
        return "DENY_MODULE"
    if grant.group_id in snapshot.group_caps:
        cap = snapshot.group_caps[grant.group_id]
        if (
            not isinstance(cap, GroupCaps)
            or key in cap.denied_keys
            or not _allows_cap(cap.module_caps.get(context.module, ModuleCap.FULL), context.operation)
        ):
            return "DENY_GROUP"
    return None


@dataclass(frozen=True)
class PolicyEngine:
    """Evaluate a frozen snapshot against the current native registry."""

    snapshot: PolicySnapshot | None
    semantics: Mapping[str, PermissionSemantics]
    registry: PermissionRegistry = permission_registry

    def __post_init__(self) -> None:
        object.__setattr__(self, "semantics", MappingProxyType(dict(self.semantics)))

    @overload
    def evaluate(
        self,
        principal: Principal,
        permission_key: str,
        resource_context: ProviderResourceContext | ResourceContext | None,
        native_decision: bool,
        *,
        require_declared_key_scope: bool = False,
    ) -> Decision: ...

    @overload
    def evaluate(
        self,
        principal: NativeAdminPrincipal,
        permission_key: str,
        resource_context: ProviderResourceContext | ResourceContext | None,
        native_decision: bool,
        *,
        require_declared_key_scope: bool = False,
    ) -> NativeDecision: ...

    def evaluate(
        self,
        principal: Principal | NativeAdminPrincipal,
        permission_key: str,
        resource_context: ProviderResourceContext | ResourceContext | None,
        native_decision: bool,
        *,
        require_declared_key_scope: bool = False,
    ) -> NativeDecision:
        """Apply the complete native decision, verified key cap and policy bounds."""
        if not isinstance(principal, (Principal, NativeAdminPrincipal)):
            raise PolicyUnavailableError
        native_code = "ALLOW"
        if native_decision is not True:
            native_code = "DENY_NATIVE"
        elif principal.key_scopes is not None and not key_scopes_allow(
            principal.key_scopes, permission_key, require_declared=require_declared_key_scope
        ):
            native_code = "DENY_KEY"
        if isinstance(principal, NativeAdminPrincipal):
            return NativeDecision(native_code)

        revision = principal.policy_revision if type(principal.policy_revision) is int else -1
        actual = _resolve_role(principal.native_role) if isinstance(principal.native_role, str) else None
        if (
            actual not in ROLE_HIERARCHY
            or actual is Role.ADMIN
            or revision < 0
            or not _canonical_id(principal.tenant_id)
            or not _canonical_id(principal.user_id)
        ):
            return Decision("DENY_POLICY_UNAVAILABLE", revision)
        if principal.auth_mode == "LEGACY":
            return Decision(native_code, revision)
        snapshot = self.snapshot
        if (
            principal.auth_mode != "MANAGED"
            or not isinstance(snapshot, PolicySnapshot)
            or revision < 1
            or not snapshot._consistent
            or snapshot.policy_revision != revision
            or snapshot.user_id != principal.user_id
            or snapshot.tenant_id != principal.tenant_id
        ):
            return Decision("DENY_POLICY_UNAVAILABLE", revision)
        if native_code != "ALLOW":
            return Decision(native_code, revision)

        context = resource_context
        if not isinstance(context, ResourceContext) or not isinstance(permission_key, str):
            return Decision("DENY_UNCLASSIFIED", revision)
        semantics = self.semantics.get(permission_key)
        minimum = self.registry.get_min_role(permission_key)
        if (
            not isinstance(semantics, PermissionSemantics)
            or not semantics.module
            or context.module != semantics.module
            or not isinstance(context.operation, Action)
            or context.operation is not semantics.operation
            or not isinstance(context.entity_type, str)
            or not context.entity_type
            or minimum not in ROLE_HIERARCHY
        ):
            return Decision("DENY_UNCLASSIFIED", revision)
        kind = semantics.resource_types.get(context.entity_type)
        if not isinstance(kind, ResourceKind):
            return Decision("DENY_UNCLASSIFIED", revision)
        if context.tenant_id != principal.tenant_id:
            return Decision("DENY_SCOPE", revision)
        if kind is ResourceKind.PROJECT and (not isinstance(context.project_id, str) or not context.project_id.strip()):
            return Decision("DENY_SCOPE", revision)
        if kind is ResourceKind.CONTEXT_FREE and context.project_id is not None:
            return Decision("DENY_SCOPE", revision)
        if minimum is Role.ADMIN or permission_key in PROTECTED_NATIVE_PERMISSIONS:
            return Decision("DENY_CEILING", revision)
        required_rank = ROLE_HIERARCHY[minimum]
        if context.workflow_required_role is not None:
            workflow_role = (
                _resolve_role(context.workflow_required_role)
                if isinstance(context.workflow_required_role, str)
                else None
            )
            if workflow_role not in ROLE_HIERARCHY:
                return Decision("DENY_UNCLASSIFIED", revision)
            required_rank = max(required_rank, ROLE_HIERARCHY[workflow_role])

        failure = "DENY_MANAGED_NO_GRANT"
        native_rank = ROLE_HIERARCHY[actual]
        for grant in snapshot.grants:
            denial = _grant_denial(snapshot, grant, permission_key, context, kind, native_rank, required_rank)
            if denial is None:
                return Decision("ALLOW", revision, grant.group_id, grant.profile_id)
            if _GRANT_DENIALS.index(denial) > _GRANT_DENIALS.index(failure):
                failure = denial
        return Decision(failure, revision)

    async def decide(
        self,
        principal: ProviderPrincipal,
        permission_key: str,
        resource_context: ProviderResourceContext,
        native_decision: bool,
    ) -> Decision:
        """Implement T08 for installation-bound subjects with typed resource context."""
        if not isinstance(principal, Principal):
            raise PolicyUnavailableError
        return self.evaluate(principal, permission_key, resource_context, native_decision)
