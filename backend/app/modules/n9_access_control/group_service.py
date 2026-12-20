"""Disabled Native Admin Group management; no enrollment or serving rollout."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import permissions
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import (
    GroupMember,
    GroupOverride,
    GroupProfile,
    GroupScope,
    PermissionProfile,
    UserGroup,
)
from app.modules.n9_access_control.mutation import policy_mutation
from app.modules.n9_access_control.policy_audit import GroupSnapshot, MemberSnapshot
from app.modules.n9_access_control.role_ceiling import RoleCeilingError, validate_assignment_eligibility
from app.modules.n9_access_control.schemas import (
    GroupCapSelection,
    GroupCapsReplace,
    GroupCapsView,
    GroupCreate,
    GroupList,
    GroupProfilesReplace,
    GroupScopeReplace,
    GroupScopeView,
    GroupUpdate,
    GroupView,
    ScopeSelection,
)
from app.modules.projects.models import Project
from app.modules.users.models import User


async def _group(session, namespace, group_id, *, locked=False):
    query = select(UserGroup).where(UserGroup.tenant_id == namespace, UserGroup.id == group_id)
    if locked:
        query = query.with_for_update()
    row = await session.scalar(query.execution_options(populate_existing=True))
    if row is None:
        raise policy_error(404, "NOT_FOUND")
    return row


def _revision(row, expected_revision):
    if row.revision != expected_revision:
        raise policy_error(409, "REVISION_CONFLICT")


async def _profile_ids(session, row):
    return (
        await session.scalars(
            select(GroupProfile.profile_id).where(
                GroupProfile.tenant_id == row.tenant_id, GroupProfile.group_id == row.id, GroupProfile.active.is_(True)
            )
        )
    ).all()


def _group_view(row, profile_ids):
    # Assignment state is reported independently of Profile active state. A
    # retained link to a deactivated Profile is not an authorization grant.
    return GroupView(
        id=row.id,
        name=row.name,
        scope_mode=row.scope_mode,
        active=row.active,
        revision=row.revision,
        profile_ids=sorted(profile_ids, key=str),
    )


async def _view(session, row):
    return _group_view(row, await _profile_ids(session, row))


async def _member_links(session, row):
    return (
        await session.scalars(
            select(GroupMember)
            .where(GroupMember.tenant_id == row.tenant_id, GroupMember.group_id == row.id)
            .order_by(GroupMember.user_id)
            .execution_options(populate_existing=True)
        )
    ).all()


async def _snapshot(session, row, member_links) -> GroupSnapshot:
    profiles = (
        await session.execute(
            select(GroupProfile.profile_id, GroupProfile.active, GroupProfile.scope_mode)
            .where(GroupProfile.tenant_id == row.tenant_id, GroupProfile.group_id == row.id)
            .order_by(GroupProfile.profile_id)
        )
    ).all()
    project_ids = {}
    for profile_id, project_id in await session.execute(
        select(GroupScope.assignment_profile_id, GroupScope.project_id)
        .where(GroupScope.tenant_id == row.tenant_id, GroupScope.group_id == row.id)
        .order_by(GroupScope.project_id)
    ):
        project_ids.setdefault(profile_id, []).append(project_id)
    modules, denied = {}, []
    for kind, key, cap in await session.execute(
        select(GroupOverride.kind, GroupOverride.key, GroupOverride.access_level)
        .where(GroupOverride.tenant_id == row.tenant_id, GroupOverride.group_id == row.id)
        .order_by(GroupOverride.key)
    ):
        if kind == "MODULE_CAP":
            modules[key] = cap
        else:
            denied.append(key)
    return GroupSnapshot(
        group=_group_view(row, [profile_id for profile_id, active, _ in profiles if active]),
        inactive_profile_ids=[profile_id for profile_id, active, _ in profiles if not active],
        members=[MemberSnapshot(user_id=link.user_id, active=link.active) for link in member_links],
        scopes=[
            ScopeSelection(scope_mode=row.scope_mode, project_ids=project_ids.get(None, [])),
            *[
                ScopeSelection(
                    assignment_profile_id=profile_id, scope_mode=mode, project_ids=project_ids.get(profile_id, [])
                )
                for profile_id, _, mode in profiles
            ],
        ],
        caps=GroupCapSelection(modules=modules, denied_keys=denied),
    )


async def _validate_profiles_and_members(session, row, profile_ids):
    selected = set(profile_ids)
    if not selected:
        return
    # Under the installation lock, lock Group then Profiles in UUID order.
    profiles = (
        await session.scalars(
            select(PermissionProfile)
            .where(PermissionProfile.tenant_id == row.tenant_id, PermissionProfile.id.in_(selected))
            .order_by(PermissionProfile.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if len(profiles) != len(selected) or any(not profile.active for profile in profiles):
        raise policy_error(422, "PROFILE_UNAVAILABLE")
    members = (
        await session.scalars(
            select(User)
            .join(GroupMember, GroupMember.user_id == User.id)
            .where(
                GroupMember.tenant_id == row.tenant_id,
                GroupMember.group_id == row.id,
                GroupMember.active.is_(True),
            )
            .execution_options(populate_existing=True)
        )
    ).all()
    for member in members:
        if not member.is_active or member.deleted_at is not None:
            raise policy_error(422, "MEMBER_INELIGIBLE")
        for profile in profiles:
            try:
                validate_assignment_eligibility(member.role, profile.base_role)
            except RoleCeilingError:
                raise policy_error(422, "MEMBER_INELIGIBLE") from None


async def create_group(session: AsyncSession, *, actor_id: UUID, data: GroupCreate) -> GroupView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    try:
        async with policy_mutation(session, namespace, actor.id, "n9_access_group", "create") as change:
            row = UserGroup(tenant_id=namespace, name=data.name, scope_mode=str(data.scope_mode))
            session.add(row)
            await session.flush()
            result = _group_view(row, [])
            change.after = GroupSnapshot(
                group=result, inactive_profile_ids=[], members=[], scopes=[ScopeSelection(scope_mode=row.scope_mode)]
            )
            return result
    except IntegrityError:
        raise policy_error(409, "NAME_CONFLICT") from None


async def list_groups(session: AsyncSession, *, actor_id: UUID) -> GroupList:
    await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    rows = (
        await session.scalars(
            select(UserGroup).where(UserGroup.tenant_id == namespace).order_by(UserGroup.name, UserGroup.id)
        )
    ).all()
    assignments = {row.id: [] for row in rows}
    if rows:
        for group_id, profile_id in await session.execute(
            select(GroupProfile.group_id, GroupProfile.profile_id).where(
                GroupProfile.tenant_id == namespace,
                GroupProfile.group_id.in_(assignments),
                GroupProfile.active.is_(True),
            )
        ):
            assignments[group_id].append(profile_id)
    return GroupList(items=[_group_view(row, assignments[row.id]) for row in rows], total=len(rows))


async def get_group(session: AsyncSession, *, actor_id: UUID, group_id: UUID) -> GroupView:
    await require_native_admin(session, actor_id)
    row = await _group(session, installation_namespace(), group_id)
    return await _view(session, row)


async def update_group(session: AsyncSession, *, actor_id: UUID, group_id: UUID, data: GroupUpdate) -> GroupView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    try:
        async with policy_mutation(session, namespace, actor.id, "n9_access_group", "update") as change:
            row = await _group(session, namespace, group_id, locked=True)
            _revision(row, data.expected_revision)
            before = await _snapshot(session, row, await _member_links(session, row))
            change.before = before
            active = data.active if data.active is not None else row.active
            if active:
                await _validate_profiles_and_members(session, row, before.group.profile_ids)
            if data.name is not None:
                row.name = data.name
            row.active = active
            row.revision += 1
            await session.flush()
            result = _group_view(row, before.group.profile_ids)
            change.after = before.model_copy(update={"group": result})
            return result
    except IntegrityError:
        raise policy_error(409, "NAME_CONFLICT") from None


async def deactivate_group(
    session: AsyncSession, *, actor_id: UUID, group_id: UUID, expected_revision: int
) -> GroupView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_group", "deactivate") as change:
        row = await _group(session, namespace, group_id, locked=True)
        _revision(row, expected_revision)
        before = await _snapshot(session, row, await _member_links(session, row))
        change.before = before
        row.active = False
        row.revision += 1
        await session.flush()
        result = _group_view(row, before.group.profile_ids)
        change.after = before.model_copy(update={"group": result})
        return result


async def replace_group_profiles(
    session: AsyncSession, *, actor_id: UUID, group_id: UUID, data: GroupProfilesReplace
) -> GroupView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_group", "replace_profiles") as change:
        row = await _group(session, namespace, group_id, locked=True)
        _revision(row, data.expected_revision)
        selected = sorted(set(data.profile_ids), key=str)
        await _validate_profiles_and_members(session, row, selected)
        before = await _snapshot(session, row, await _member_links(session, row))
        change.before = before
        existing = set(before.group.profile_ids) | set(before.inactive_profile_ids)
        removed = existing - set(selected)
        if removed:
            await session.execute(
                delete(GroupScope).where(
                    GroupScope.tenant_id == namespace,
                    GroupScope.group_id == row.id,
                    GroupScope.assignment_profile_id.in_(removed),
                )
            )
            await session.execute(
                delete(GroupProfile).where(
                    GroupProfile.tenant_id == namespace,
                    GroupProfile.group_id == row.id,
                    GroupProfile.profile_id.in_(removed),
                )
            )
        for link in (
            await session.scalars(
                select(GroupProfile).where(GroupProfile.tenant_id == namespace, GroupProfile.group_id == row.id)
            )
        ).all():
            link.active = True
        session.add_all(
            [
                GroupProfile(tenant_id=row.tenant_id, group_id=row.id, profile_id=profile_id)
                for profile_id in selected
                if profile_id not in existing
            ]
        )
        row.revision += 1
        await session.flush()
        result = _group_view(row, selected)
        change.after = await _snapshot(session, row, await _member_links(session, row))
        return result


async def replace_scope(session: AsyncSession, *, actor_id: UUID, group_id: UUID, data: GroupScopeReplace):
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_group", "update") as change:
        row = await _group(session, namespace, group_id, locked=True)
        _revision(row, data.expected_revision)
        if data.project_ids:
            projects = (await session.scalars(select(Project.id).where(Project.id.in_(data.project_ids)))).all()
            if set(projects) != set(data.project_ids):
                raise policy_error(422, "NOT_FOUND")
        change.before = await _snapshot(session, row, await _member_links(session, row))
        profile_id = data.assignment_profile_id
        if profile_id is None:
            row.scope_mode = data.scope_mode
        else:
            link = await session.scalar(
                select(GroupProfile).where(
                    GroupProfile.tenant_id == namespace,
                    GroupProfile.group_id == row.id,
                    GroupProfile.profile_id == profile_id,
                    GroupProfile.active.is_(True),
                )
            )
            if link is None:
                raise policy_error(422, "PROFILE_UNAVAILABLE")
            link.scope_mode = data.scope_mode
        await session.execute(
            delete(GroupScope).where(
                GroupScope.tenant_id == namespace,
                GroupScope.group_id == row.id,
                GroupScope.assignment_profile_id == profile_id,
            )
        )
        session.add_all(
            [
                GroupScope(
                    tenant_id=namespace, group_id=row.id, assignment_profile_id=profile_id, project_id=project_id
                )
                for project_id in data.project_ids
            ]
        )
        row.revision += 1
        await session.flush()
        change.after = await _snapshot(session, row, await _member_links(session, row))
        return GroupScopeView(group_id=row.id, revision=row.revision, scopes=change.after.scopes)


async def replace_caps(session: AsyncSession, *, actor_id: UUID, group_id: UUID, data: GroupCapsReplace):
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_group", "update") as change:
        row = await _group(session, namespace, group_id, locked=True)
        _revision(row, data.expected_revision)
        registry = permissions.permission_registry
        if any(module not in registry.list_modules() for module in data.modules):
            raise policy_error(422, "MODULE_UNKNOWN")
        if any(registry.get_min_role(key) is None for key in data.denied_keys):
            raise policy_error(422, "PERMISSION_UNKNOWN")
        change.before = await _snapshot(session, row, await _member_links(session, row))
        await session.execute(
            delete(GroupOverride).where(
                GroupOverride.tenant_id == namespace,
                GroupOverride.group_id == row.id,
            )
        )
        session.add_all(
            [
                GroupOverride(tenant_id=namespace, group_id=row.id, kind="MODULE_CAP", key=key, access_level=cap)
                for key, cap in data.modules.items()
            ]
            + [
                GroupOverride(tenant_id=namespace, group_id=row.id, kind="DENY_PERMISSION", key=key)
                for key in set(data.denied_keys)
            ]
        )
        row.revision += 1
        await session.flush()
        change.after = await _snapshot(session, row, await _member_links(session, row))
        return GroupCapsView(group_id=row.id, revision=row.revision, **change.after.caps.model_dump())


async def get_group_policy(session: AsyncSession, *, actor_id: UUID, group_id: UUID) -> GroupSnapshot:
    await require_native_admin(session, actor_id)
    row = await _group(session, installation_namespace(), group_id, locked=True)
    return await _snapshot(session, row, await _member_links(session, row))
