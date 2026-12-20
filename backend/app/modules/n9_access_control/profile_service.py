"""Native-Admin Profile management only; serving remains gated by T15/G2."""

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, permission_registry
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import (
    GroupMember,
    GroupProfile,
    PermissionProfile,
    ProfileModule,
    ProfilePermission,
    UserGroup,
)
from app.modules.n9_access_control.mutation import current_policy_revision, policy_mutation
from app.modules.n9_access_control.role_ceiling import (
    PROFILE_BASE_ROLES,
    PROTECTED_NATIVE_PERMISSIONS,
    RoleCeilingError,
    normalize_profile_base_role,
    validate_assignment_eligibility,
    validate_profile_permissions,
)
from app.modules.n9_access_control.schemas import ProfileClone, ProfileCreate, ProfileList, ProfileUpdate, ProfileView
from app.modules.users.models import User


def _validated(base_role, permissions, modules):
    try:
        base = normalize_profile_base_role(base_role)
        selected = validate_profile_permissions(base, permissions)
    except RoleCeilingError as exc:
        raise policy_error(422, exc.code) from None
    registered = permission_registry.list_modules()
    if any(key not in registered for key in modules):
        raise policy_error(422, "MODULE_UNKNOWN")
    return base, selected, {key: str(value) for key, value in modules.items()}


async def _profile(session, namespace, profile_id, *, locked=False):
    query = select(PermissionProfile).where(
        PermissionProfile.tenant_id == namespace, PermissionProfile.id == profile_id
    )
    if locked:
        query = query.with_for_update()
    row = await session.scalar(query.execution_options(populate_existing=True))
    if row is None:
        raise policy_error(404, "NOT_FOUND")
    return row


def _revision(row, expected_revision):
    if row.revision != expected_revision:
        raise policy_error(409, "REVISION_CONFLICT")


async def _selected(session, row):
    keys = (
        await session.scalars(
            select(ProfilePermission.permission_key).where(
                ProfilePermission.tenant_id == row.tenant_id, ProfilePermission.profile_id == row.id
            )
        )
    ).all()
    caps = (
        await session.execute(
            select(ProfileModule.module_key, ProfileModule.access_level).where(
                ProfileModule.tenant_id == row.tenant_id, ProfileModule.profile_id == row.id
            )
        )
    ).all()
    return keys, dict(caps)


async def _view(session, row):
    keys, caps = await _selected(session, row)
    return _profile_view(row, keys, caps)


def _profile_view(row, keys, caps):
    return ProfileView(
        id=row.id,
        name=row.name,
        base_role=row.base_role,
        active=row.active,
        revision=row.revision,
        created_by=row.created_by,
        updated_by=row.updated_by,
        permissions=sorted(keys),
        modules=caps,
    )


async def _members_eligible(session, row, base):
    users = (
        (
            await session.scalars(
                select(User)
                .join(GroupMember, GroupMember.user_id == User.id)
                .join(
                    UserGroup, (UserGroup.id == GroupMember.group_id) & (UserGroup.tenant_id == GroupMember.tenant_id)
                )
                .join(
                    GroupProfile,
                    (GroupProfile.group_id == UserGroup.id) & (GroupProfile.tenant_id == UserGroup.tenant_id),
                )
                .where(
                    GroupProfile.profile_id == row.id,
                    GroupProfile.tenant_id == row.tenant_id,
                    GroupProfile.active.is_(True),
                    GroupMember.active.is_(True),
                    UserGroup.active.is_(True),
                )
                .execution_options(populate_existing=True)
            )
        )
        .unique()
        .all()
    )
    for user in users:
        try:
            if not user.is_active or user.deleted_at is not None:
                raise policy_error(422, "MEMBER_INELIGIBLE")
            validate_assignment_eligibility(user.role, base)
        except RoleCeilingError:
            raise policy_error(422, "MEMBER_INELIGIBLE") from None


async def _replace_policy(session, row, selected, caps):
    await session.execute(
        delete(ProfilePermission).where(
            ProfilePermission.tenant_id == row.tenant_id, ProfilePermission.profile_id == row.id
        )
    )
    await session.execute(
        delete(ProfileModule).where(ProfileModule.tenant_id == row.tenant_id, ProfileModule.profile_id == row.id)
    )
    session.add_all(
        [ProfilePermission(tenant_id=row.tenant_id, profile_id=row.id, permission_key=key) for key in sorted(selected)]
    )
    session.add_all(
        [
            ProfileModule(tenant_id=row.tenant_id, profile_id=row.id, module_key=key, access_level=value)
            for key, value in caps.items()
        ]
    )


async def create_profile(session: AsyncSession, *, actor_id: UUID, data: ProfileCreate) -> ProfileView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    base, selected, caps = _validated(data.base_role, data.permissions, data.modules)
    try:
        async with policy_mutation(session, namespace, actor.id, "n9_access_profile", "create") as change:
            row = PermissionProfile(
                tenant_id=namespace, name=data.name, base_role=base, created_by=actor.id, updated_by=actor.id
            )
            session.add(row)
            await session.flush()
            await _replace_policy(session, row, selected, caps)
            await session.flush()
            change.after = await _view(session, row)
            return change.after
    except IntegrityError:
        raise policy_error(409, "NAME_CONFLICT") from None


async def list_profiles(session: AsyncSession, *, actor_id: UUID) -> ProfileList:
    await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    rows = (
        await session.scalars(
            select(PermissionProfile)
            .where(PermissionProfile.tenant_id == namespace)
            .order_by(PermissionProfile.name, PermissionProfile.id)
        )
    ).all()
    keys = {row.id: [] for row in rows}
    caps = {row.id: {} for row in rows}
    if rows:
        for profile_id, permission_key in await session.execute(
            select(ProfilePermission.profile_id, ProfilePermission.permission_key).where(
                ProfilePermission.tenant_id == namespace, ProfilePermission.profile_id.in_(keys)
            )
        ):
            keys[profile_id].append(permission_key)
        for profile_id, module_key, access_level in await session.execute(
            select(ProfileModule.profile_id, ProfileModule.module_key, ProfileModule.access_level).where(
                ProfileModule.tenant_id == namespace, ProfileModule.profile_id.in_(caps)
            )
        ):
            caps[profile_id][module_key] = access_level
    items = [_profile_view(row, keys[row.id], caps[row.id]) for row in rows]
    return ProfileList(items=items, total=len(items))


async def get_profile(session: AsyncSession, *, actor_id: UUID, profile_id: UUID) -> ProfileView:
    await require_native_admin(session, actor_id)
    row = await _profile(session, installation_namespace(), profile_id)
    return await _view(session, row)


async def update_profile(
    session: AsyncSession, *, actor_id: UUID, profile_id: UUID, data: ProfileUpdate
) -> ProfileView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    try:
        async with policy_mutation(session, namespace, actor.id, "n9_access_profile", "update") as change:
            row = await _profile(session, namespace, profile_id, locked=True)
            _revision(row, data.expected_revision)
            current_keys, current_caps = await _selected(session, row)
            change.before = _profile_view(row, current_keys, current_caps)
            base, selected, caps = _validated(
                data.base_role if data.base_role is not None else row.base_role,
                data.permissions if data.permissions is not None else current_keys,
                data.modules if data.modules is not None else current_caps,
            )
            active = data.active if data.active is not None else row.active
            if active:
                await _members_eligible(session, row, base)
            if data.name is not None:
                row.name = data.name
            row.base_role, row.active = base, active
            row.updated_by = actor.id
            row.revision += 1
            await _replace_policy(session, row, selected, caps)
            await session.flush()
            change.after = await _view(session, row)
            return change.after
    except IntegrityError:
        raise policy_error(409, "NAME_CONFLICT") from None


async def clone_profile(session: AsyncSession, *, actor_id: UUID, profile_id: UUID, data: ProfileClone) -> ProfileView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    try:
        async with policy_mutation(session, namespace, actor.id, "n9_access_profile", "clone") as change:
            row = await _profile(session, namespace, profile_id, locked=True)
            _revision(row, data.expected_revision)
            keys, caps = await _selected(session, row)
            base, selected, caps = _validated(row.base_role, keys, caps)
            clone = PermissionProfile(
                tenant_id=row.tenant_id,
                name=data.name,
                base_role=base,
                active=row.active,
                created_by=actor.id,
                updated_by=actor.id,
            )
            session.add(clone)
            await session.flush()
            await _replace_policy(session, clone, selected, caps)
            await session.flush()
            change.after = await _view(session, clone)
            return change.after
    except IntegrityError:
        raise policy_error(409, "NAME_CONFLICT") from None


async def deactivate_profile(
    session: AsyncSession, *, actor_id: UUID, profile_id: UUID, expected_revision: int
) -> ProfileView:
    actor = await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with policy_mutation(session, namespace, actor.id, "n9_access_profile", "deactivate") as change:
        row = await _profile(session, namespace, profile_id, locked=True)
        _revision(row, expected_revision)
        keys, caps = await _selected(session, row)
        change.before = _profile_view(row, keys, caps)
        row.active = False
        row.revision += 1
        row.updated_by = actor.id
        await session.flush()
        change.after = _profile_view(row, keys, caps)
        return change.after


async def catalog(session: AsyncSession, *, actor_id: UUID) -> dict:
    await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    return {
        "policy_revision": await current_policy_revision(session, namespace),
        "base_roles": [role.value for role in PROFILE_BASE_ROLES],
        "role_permissions": {
            role.value: sorted(
                key for key in permission_registry.get_role_permissions(role)
                if key not in PROTECTED_NATIVE_PERMISSIONS
                and permission_registry.get_min_role(key) != Role.ADMIN
            )
            for role in PROFILE_BASE_ROLES
        },
        "permissions": [
            {
                "key": key,
                "minimum_role": minimum,
                "protected": key in PROTECTED_NATIVE_PERMISSIONS or minimum == Role.ADMIN,
            }
            for key, minimum in permission_registry.list_all().items()
        ],
        "modules": permission_registry.list_modules(),
    }
