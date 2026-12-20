"""Atomic Group membership preparation; no enrollment or native access writes."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.group_service import _group, _group_view, _member_links, _revision, _snapshot
from app.modules.n9_access_control.models import GroupMember, GroupProfile, PermissionProfile
from app.modules.n9_access_control.mutation import policy_mutation
from app.modules.n9_access_control.policy_audit import MemberSnapshot
from app.modules.n9_access_control.role_ceiling import RoleCeilingError, validate_assignment_eligibility
from app.modules.n9_access_control.schemas import GroupMembersReplace, GroupMembersView
from app.modules.users.models import User


async def _validate_members(session, row, selected):
    # Under the installation lock, lock Group then Profiles in UUID order.
    profiles = (
        await session.scalars(
            select(PermissionProfile)
            .join(
                GroupProfile,
                (GroupProfile.profile_id == PermissionProfile.id)
                & (GroupProfile.tenant_id == PermissionProfile.tenant_id),
            )
            .where(
                GroupProfile.tenant_id == row.tenant_id,
                GroupProfile.group_id == row.id,
                GroupProfile.active.is_(True),
                PermissionProfile.active.is_(True),
            )
            .order_by(PermissionProfile.id)
            .with_for_update(of=PermissionProfile)
            .execution_options(populate_existing=True)
        )
    ).all()
    users = (
        await session.scalars(select(User).where(User.id.in_(selected)).execution_options(populate_existing=True))
    ).all()
    if len(users) != len(selected):
        raise policy_error(422, "MEMBERS_UNAVAILABLE")
    # Even a preparatory empty-Profile Group cannot contain Admin/unsupported
    # roles. Membership itself grants nothing and never enrolls a UserPolicy.
    bases = [profile.base_role for profile in profiles] or [Role.VIEWER.value]
    for user in users:
        if not user.is_active or user.deleted_at is not None:
            raise policy_error(422, "MEMBERS_UNAVAILABLE")
        for base in bases:
            try:
                validate_assignment_eligibility(user.role, base)
            except RoleCeilingError:
                raise policy_error(422, "MEMBERS_UNAVAILABLE") from None


async def replace_group_members(
    session: AsyncSession, *, actor_id: UUID, group_id: UUID, data: GroupMembersReplace
) -> GroupMembersView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_group", "replace_members") as change:
        row = await _group(session, namespace, group_id, locked=True)
        _revision(row, data.expected_revision)
        selected = sorted(set(data.user_ids), key=str)
        # Validate the entire requested set before changing even one retained link.
        # Users omitted by removal need not remain active/eligible to be removed.
        await _validate_members(session, row, selected)
        existing = await _member_links(session, row)
        before = await _snapshot(session, row, existing)
        change.before = before
        by_user = {link.user_id: link for link in existing}
        requested = set(selected)
        for link in existing:
            link.active = link.user_id in requested
        session.add_all(
            [
                GroupMember(tenant_id=row.tenant_id, group_id=row.id, user_id=user_id)
                for user_id in selected
                if user_id not in by_user
            ]
        )
        row.revision += 1
        await session.flush()
        change.after = before.model_copy(
            update={
                "group": _group_view(row, before.group.profile_ids),
                "members": [
                    MemberSnapshot(user_id=user_id, active=user_id in requested)
                    for user_id in sorted(by_user.keys() | requested)
                ],
            }
        )
        return GroupMembersView(group_id=row.id, revision=row.revision, user_ids=selected)
