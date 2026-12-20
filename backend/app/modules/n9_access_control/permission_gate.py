"""Classified native permission contracts and installation-scoped P0 grant hydration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import permissions
from app.core.managed_permission import ApiKeyFacts, JwtFacts
from app.modules.n9_access_control.models import (
    GroupMember,
    GroupOverride,
    GroupProfile,
    GroupScope,
    PermissionProfile,
    PolicyRevision,
    ProfileModule,
    ProfilePermission,
    UserGroup,
    UserPolicy,
)
from app.modules.n9_access_control.policy_engine import (
    Action,
    Decision,
    Grant,
    GroupCaps,
    ModuleCap,
    PermissionSemantics,
    PolicyEngine,
    PolicySnapshot,
    ResourceContext,
    ResourceKind,
    Scope,
    ScopeMode,
)
from app.modules.n9_access_control.principal import (
    NativeAdminPrincipal,
    Principal,
    VerifiedJwtSubject,
    resolve_principal,
)
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.n9_access_control.registry_checkpoint import registry_fingerprint, require_checkpoint
from app.modules.n9_access_control.semantic_mapping import validated_permission_semantics


@dataclass(frozen=True)
class NativeResource:
    context: ResourceContext
    native_allowed: bool


@dataclass(frozen=True)
class NativeResourceBatch:
    """A native-readable candidate set for a filtered collection."""

    resources: tuple[NativeResource, ...]


@dataclass(frozen=True)
class ResourceAdapter:
    module: str
    entity_type: str
    operation: Action
    resolve: Callable[[Request, AsyncSession, Principal], Awaitable[NativeResource | NativeResourceBatch | None]]
    resource_kind: ResourceKind | None = None


def bind_resource_adapter(app: FastAPI, endpoint: Callable, key: str, adapter: ResourceAdapter) -> None:
    """Register a specific server endpoint and native permission before serving."""
    if not hasattr(app.state, "n9_permission_adapters"):
        app.state.n9_permission_adapters = {}
    bindings = app.state.n9_permission_adapters
    if (endpoint, key) in bindings:
        raise ValueError("Duplicate permission adapter")
    bindings[endpoint, key] = adapter


def declared_semantics(bindings, key: str, adapter: ResourceAdapter) -> dict[str, PermissionSemantics] | None:
    """Require consistent semantics across all declarations of a permission."""
    resource_types = {}
    for (_, bound_key), bound in bindings.items():
        if bound_key != key or not isinstance(bound, ResourceAdapter) or bound.resource_kind is None:
            continue
        if (
            not isinstance(bound.resource_kind, ResourceKind)
            or bound.module != adapter.module
            or bound.operation != adapter.operation
            or resource_types.get(bound.entity_type, bound.resource_kind) != bound.resource_kind
        ):
            raise HTTPException(403, "Conflicting permission declarations")
        resource_types[bound.entity_type] = bound.resource_kind
    if adapter.resource_kind is None:
        return None
    return {key: PermissionSemantics(adapter.module, adapter.operation, resource_types)}


async def hydrate_engine(
    session: AsyncSession, principal: Principal, declarations: dict[str, PermissionSemantics] | None = None,
    *, preview: bool = False,
) -> PolicyEngine:
    """Read complete active assignments and revision in one PostgreSQL statement."""
    namespace = UUID(principal.tenant_id)
    keys = (
        select(func.array_agg(ProfilePermission.permission_key))
        .where(ProfilePermission.tenant_id == namespace, ProfilePermission.profile_id == PermissionProfile.id)
        .correlate(PermissionProfile)
        .scalar_subquery()
    )
    caps = (
        select(func.jsonb_object_agg(ProfileModule.module_key, ProfileModule.access_level))
        .where(ProfileModule.tenant_id == namespace, ProfileModule.profile_id == PermissionProfile.id)
        .correlate(PermissionProfile)
        .scalar_subquery()
    )
    scope_projects = select(func.array_agg(GroupScope.project_id)).where(
        GroupScope.tenant_id == namespace, GroupScope.group_id == UserGroup.id
    )
    group_projects = scope_projects.where(GroupScope.assignment_profile_id.is_(None)).correlate(UserGroup)
    assignment_projects = scope_projects.where(GroupScope.assignment_profile_id == GroupProfile.profile_id).correlate(
        UserGroup, GroupProfile
    )
    group_overrides = (
        select(func.jsonb_object_agg(GroupOverride.key, GroupOverride.access_level))
        .where(
            GroupOverride.tenant_id == namespace,
            GroupOverride.group_id == UserGroup.id,
            GroupOverride.kind == "MODULE_CAP",
        )
        .correlate(UserGroup)
    )
    denied_keys = (
        select(func.array_agg(GroupOverride.key))
        .where(
            GroupOverride.tenant_id == namespace,
            GroupOverride.group_id == UserGroup.id,
            GroupOverride.kind == "DENY_PERMISSION",
        )
        .correlate(UserGroup)
    )
    assignments = (
        select(
            UserGroup.id.label("group_id"),
            UserGroup.revision.label("group_revision"),
            UserGroup.scope_mode,
            GroupProfile.scope_mode.label("assignment_scope_mode"),
            group_projects.scalar_subquery().label("group_projects"),
            assignment_projects.scalar_subquery().label("assignment_projects"),
            group_overrides.scalar_subquery().label("group_overrides"),
            denied_keys.scalar_subquery().label("denied_keys"),
            PermissionProfile.id.label("profile_id"),
            PermissionProfile.revision.label("profile_revision"),
            PermissionProfile.base_role,
            keys.label("keys"),
            caps.label("caps"),
            GroupMember.tenant_id,
        )
        .select_from(GroupMember)
        .join(UserGroup, UserGroup.id == GroupMember.group_id)
        .join(GroupProfile, GroupProfile.group_id == UserGroup.id)
        .join(PermissionProfile, PermissionProfile.id == GroupProfile.profile_id)
        .where(
            GroupMember.user_id == UUID(principal.user_id),
            *(model.tenant_id == namespace for model in (GroupMember, UserGroup, GroupProfile, PermissionProfile)),
            *(model.active.is_(True) for model in (GroupMember, UserGroup, GroupProfile, PermissionProfile)),
        )
        .subquery()
    )
    statement = (
        select(PolicyRevision.revision, assignments)
        .outerjoin(assignments, assignments.c.tenant_id == PolicyRevision.tenant_id)
        .where(PolicyRevision.tenant_id == namespace)
    )
    if not preview:
        statement = statement.join(UserPolicy, UserPolicy.tenant_id == PolicyRevision.tenant_id).where(
            UserPolicy.user_id == UUID(principal.user_id),
            UserPolicy.mode == "MANAGED",
            UserPolicy.revision.between(1, PolicyRevision.revision),
        )
    with session.no_autoflush:
        rows = (await session.execute(statement)).mappings().all()
    if not rows or rows[0]["revision"] != principal.policy_revision:
        raise PolicyUnavailableError
    for row in rows:
        if row["group_id"] is None:
            continue
        if (row["scope_mode"] == ScopeMode.NATIVE_ACCESSIBLE and row["group_projects"]) or (
            row["assignment_scope_mode"] == ScopeMode.NATIVE_ACCESSIBLE and row["assignment_projects"]
        ):
            raise PolicyUnavailableError
    grants = [
        Grant(
            group_id=str(row["group_id"]),
            profile_id=str(row["profile_id"]),
            tenant_id=principal.tenant_id,
            group_revision=row["group_revision"],
            profile_revision=row["profile_revision"],
            base_role=row["base_role"],
            permission_keys=row["keys"] or (),
            module_caps={k: ModuleCap(v) for k, v in (row["caps"] or {}).items()},
            group_scope=Scope(ScopeMode(row["scope_mode"]), [str(p) for p in row["group_projects"] or ()]),
            assignment_scope=Scope(
                ScopeMode(row["assignment_scope_mode"]), [str(p) for p in row["assignment_projects"] or ()]
            ),
        )
        for row in rows
        if row["group_id"] is not None
    ]
    snapshot = PolicySnapshot(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        policy_revision=principal.policy_revision,
        grants=grants,
        group_caps={
            str(row["group_id"]): GroupCaps(
                module_caps={k: ModuleCap(v) for k, v in (row["group_overrides"] or {}).items()},
                denied_keys=row["denied_keys"] or (),
            )
            for row in rows
            if row["group_id"] is not None
        },
    )
    registry = permissions.permission_registry
    return PolicyEngine(snapshot, validated_permission_semantics(registry, declarations), registry)


async def authorize_managed(
    session: AsyncSession, facts: JwtFacts | ApiKeyFacts, request: Request | None, key: str
) -> bool:
    subject = (
        VerifiedJwtSubject(user_id=facts.user_id, issued_at=facts.issued_at, session_id=facts.session_id)
        if isinstance(facts, JwtFacts)
        else facts
    )
    principal = await resolve_principal(session, subject)
    if isinstance(principal, NativeAdminPrincipal):
        # A simultaneous native promotion changes the admission path. Reauthenticate.
        raise PolicyUnavailableError
    if principal.auth_mode != "MANAGED" or principal.native_role != permissions._resolve_role(facts.native_role):
        raise PolicyUnavailableError
    bindings = getattr(request.app.state, "n9_permission_adapters", {}) if request is not None else {}
    adapter = bindings.get((request.scope.get("endpoint"), key)) if request is not None else None
    if not isinstance(adapter, ResourceAdapter):
        raise HTTPException(403, "Unclassified permission")
    approved_fingerprint = await require_checkpoint(session, UUID(principal.tenant_id))
    resource = await adapter.resolve(request, session, principal)
    batch = isinstance(resource, NativeResourceBatch)
    if batch and adapter.operation is not Action.READ:
        raise HTTPException(403, "Unclassified resource batch")
    resources = resource.resources if batch else (resource,)
    declarations = declared_semantics(bindings, key, adapter)
    engine = await hydrate_engine(session, principal, declarations)
    semantics = engine.semantics.get(key)
    if semantics is None:
        raise HTTPException(403, "Unclassified permission")
    allowed_ids = []
    for candidate in resources:
        if not isinstance(candidate, NativeResource) or candidate.native_allowed is not True:
            raise HTTPException(403, "Access denied")
        context = candidate.context
        if not isinstance(context, ResourceContext) or (context.module, context.entity_type, context.operation) != (
            adapter.module,
            adapter.entity_type,
            adapter.operation,
        ):
            raise HTTPException(403, "Unclassified resource")
        if (batch or semantics.resource_types.get(context.entity_type) is ResourceKind.PROJECT) and (
            not isinstance(context.resource_id, str) or not context.resource_id.strip()
        ):
            raise HTTPException(403, "Unclassified resource")
        decision = await engine.decide(principal, key, context, True)
        if (
            not isinstance(decision, Decision)
            or decision.policy_revision != principal.policy_revision
            or decision.code == "DENY_POLICY_UNAVAILABLE"
        ):
            raise PolicyUnavailableError
        if decision.allowed:
            allowed_ids.append(context.resource_id)
        elif not batch:
            raise HTTPException(403, "Access denied")
    if not allowed_ids:
        raise HTTPException(403, "Access denied")
    if registry_fingerprint() != approved_fingerprint:
        raise PolicyUnavailableError
    if batch:
        if not hasattr(request.state, "n9_resource_filters"):
            request.state.n9_resource_filters = {}
        request.state.n9_resource_filters[request.scope["endpoint"], key] = frozenset(allowed_ids)
    return True
