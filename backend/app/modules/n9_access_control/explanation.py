"""Read-only Admin inspection of a proposed user's project-scoped grants."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import permissions
from app.modules.n9_access_control.admin import installation_namespace
from app.modules.n9_access_control.mode_service import get_user_mode
from app.modules.n9_access_control.mutation import current_policy_revision
from app.modules.n9_access_control.permission_gate import hydrate_engine
from app.modules.n9_access_control.policy_engine import Action, ResourceContext, ResourceKind
from app.modules.n9_access_control.principal import Principal
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.n9_access_control.registry_checkpoint import require_checkpoint
from app.modules.projects.access import project_access
from app.modules.users.models import User


async def explain_project(
    session: AsyncSession, *, actor_id: UUID, user_id: UUID, project_id: UUID
) -> dict:
    mode = await get_user_mode(session, actor_id=actor_id, user_id=user_id)
    if mode.mode == "NATIVE_ADMIN":
        raise HTTPException(422, "Native Admin is outside Managed authorization")
    user = await session.get(User, user_id, populate_existing=True)
    if user is None or not user.is_active:
        raise HTTPException(404, "User not found")
    namespace = installation_namespace()
    revision = await current_policy_revision(session, namespace)
    try:
        await require_checkpoint(session, namespace)
        principal = Principal(str(user_id), user.role, str(namespace), "MANAGED", None, revision)
        engine = await hydrate_engine(session, principal, preview=True)
    except PolicyUnavailableError:
        raise HTTPException(503, "Access policy is unavailable") from None

    access = (await project_access(session, [project_id], str(user_id))).get(project_id)
    native_reach = bool(access and not access.is_archived and (
        access.is_owned_by(str(user_id)) or access.is_member
    ))
    decisions = []
    for key, semantic in sorted(engine.semantics.items()):
        if semantic.resource_types.get("project") != ResourceKind.PROJECT:
            continue
        native_allowed = native_reach and permissions.permission_registry.role_has_permission(user.role, key)
        if semantic.operation is not Action.READ:
            native_allowed = native_allowed and access.is_owned_by(str(user_id))
        decision = engine.evaluate(
            principal, key,
            ResourceContext(semantic.module, "project", str(project_id), str(project_id),
                            str(namespace), None, semantic.operation),
            native_allowed,
        )
        decisions.append({
            "permission": key, "resource_type": "project", "action": semantic.operation,
            "code": decision.code, "group_id": decision.group_id, "profile_id": decision.profile_id,
        })
    return {
        "user_id": user_id, "project_id": project_id, "native_role": user.role, "mode": mode.mode,
        "policy_revision": revision, "native_project_reach": native_reach,
        "decisions": decisions,
        "preview_only": True,
    }
