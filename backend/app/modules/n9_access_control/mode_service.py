"""Explicit native-Admin policy mode changes."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, _resolve_role
from app.core.registry_guard import lock_registry
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import UserPolicy
from app.modules.n9_access_control.mutation import current_policy_revision, policy_mutation
from app.modules.n9_access_control.pilot import pilot_user_allowed
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.n9_access_control.registry_checkpoint import require_checkpoint
from app.modules.n9_access_control.role_ceiling import PROFILE_BASE_ROLES
from app.modules.n9_access_control.schemas import UserModeStatus, UserModeUpdate, UserModeView
from app.modules.users.models import User


def _view(policy: UserPolicy) -> UserModeView:
    return UserModeView(id=policy.id, user_id=policy.user_id, mode=policy.mode, revision=policy.revision)


async def get_user_mode(
    session: AsyncSession, *, actor_id: UUID | str, user_id: UUID, pilot_scope: str | None = None
) -> UserModeStatus:
    await require_native_admin(session, actor_id)
    target = await session.get(User, user_id, populate_existing=True)
    if target is None or target.deleted_at is not None:
        raise policy_error(404, "NOT_FOUND")
    if _resolve_role(target.role) is Role.ADMIN:
        return UserModeStatus(user_id=user_id, mode="NATIVE_ADMIN", revision=0)
    namespace = installation_namespace()
    if pilot_scope:
        if not target.is_active or _resolve_role(target.role) not in PROFILE_BASE_ROLES:
            pilot_scope = None
        else:
            try:
                await require_checkpoint(session, namespace)
            except PolicyUnavailableError:
                pilot_scope = None
    policies = (await session.scalars(select(UserPolicy).where(UserPolicy.user_id == user_id))).all()
    if not policies:
        return UserModeStatus(user_id=user_id, mode="LEGACY", revision=0, pilot_scope=pilot_scope)
    revision = await current_policy_revision(session, namespace)
    policy = policies[0]
    if len(policies) != 1 or policy.tenant_id != namespace or not 1 <= policy.revision <= revision:
        raise policy_error(503, "POLICY_UNAVAILABLE")
    return UserModeStatus(user_id=user_id, mode=policy.mode, revision=policy.revision, pilot_scope=pilot_scope)


async def update_user_mode(
    session: AsyncSession, *, actor_id: UUID | str, user_id: UUID, data: UserModeUpdate, pilot_ready: bool = False
) -> UserModeView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    if data.mode == "MANAGED" and pilot_ready:
        await lock_registry(session, shared=True)
    action = "create" if data.expected_revision == 0 else "update"
    async with policy_mutation(session, namespace, actor.id, "n9_access_user_policy", action) as change:
        await require_native_admin(session, actor.id)
        target = await session.scalar(
            select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
        )
        if target is None or target.deleted_at is not None or not target.is_active:
            raise policy_error(404, "NOT_FOUND")
        if _resolve_role(target.role) is Role.ADMIN:
            raise policy_error(422, "MEMBER_INELIGIBLE")

        policies = (
            await session.scalars(
                select(UserPolicy)
                .where(UserPolicy.user_id == user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        if len(policies) > 1 or (
            policies
            and (
                policies[0].tenant_id != namespace
                or not 1 <= policies[0].revision <= change.prior_revision
                or policies[0].mode not in {"MANAGED", "LEGACY"}
            )
        ):
            raise policy_error(503, "POLICY_UNAVAILABLE")
        policy = policies[0] if policies else None
        if data.expected_revision != (policy.revision if policy else 0):
            raise policy_error(409, "REVISION_CONFLICT")

        if data.mode == "MANAGED":
            if not pilot_ready or not pilot_user_allowed(user_id):
                raise policy_error(501, "CAPABILITY_UNSUPPORTED")
            if _resolve_role(target.role) not in PROFILE_BASE_ROLES:
                raise policy_error(422, "MEMBER_INELIGIBLE")
            try:
                await require_checkpoint(session, namespace)
            except PolicyUnavailableError:
                raise policy_error(503, "POLICY_UNAVAILABLE") from None

        if policy is None:
            policy = UserPolicy(tenant_id=namespace, user_id=user_id, mode=data.mode, revision=1)
            session.add(policy)
        else:
            change.before = _view(policy)
            policy.mode = data.mode
            policy.revision += 1
        await session.flush()
        change.after = _view(policy)
    return change.after
