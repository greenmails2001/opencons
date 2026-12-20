"""Real PostgreSQL constraints for bounded policy data; no Managed activation."""

from contextlib import asynccontextmanager
from importlib import import_module
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import IntegrityError
from tests._pg import transactional_session

from app.modules.users.models import User

INSTALLATION = UUID("b92377f7-9585-43de-9102-bd852a744972")
FOREIGN_INSTALLATION = UUID("1fad82eb-f147-418c-ab1b-cf1e586fda67")


@asynccontextmanager
async def rejected(session):
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            yield


def models():
    return import_module("app.modules.n9_access_control.models")


async def parents(session, model):
    user = User(email=f"n9-{uuid4()}@example.test", hashed_password="not-a-real-password", role="manager")
    session.add(user)
    await session.flush()
    profile = model.PermissionProfile(
        tenant_id=INSTALLATION,
        name=f"QS {uuid4()}",
        base_role="editor",
        created_by=user.id,
        updated_by=user.id,
    )
    group = model.UserGroup(tenant_id=INSTALLATION, name=f"QS {uuid4()}", scope_mode="PROJECT_SET")
    session.add_all([profile, group])
    await session.flush()
    return user, profile, group


@pytest.mark.asyncio
async def test_group_profiles_are_many_to_many_and_preserve_native_role():
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        other_profile = model.PermissionProfile(
            tenant_id=INSTALLATION, name="QS reader", base_role="viewer", created_by=user.id, updated_by=user.id
        )
        other_group = model.UserGroup(tenant_id=INSTALLATION, name="QS other", scope_mode="NATIVE_ACCESSIBLE")
        session.add_all([other_profile, other_group])
        await session.flush()
        session.add_all(
            [
                model.GroupProfile(tenant_id=INSTALLATION, group_id=group.id, profile_id=profile.id),
                model.GroupProfile(tenant_id=INSTALLATION, group_id=group.id, profile_id=other_profile.id),
                model.GroupProfile(tenant_id=INSTALLATION, group_id=other_group.id, profile_id=profile.id),
                model.GroupMember(tenant_id=INSTALLATION, group_id=group.id, user_id=user.id),
            ]
        )
        await session.flush()
        rows = (
            await session.scalars(select(model.GroupProfile).where(model.GroupProfile.tenant_id == INSTALLATION))
        ).all()
        assert len(rows) == 3
        assert sum(row.group_id == group.id for row in rows) == 2
        assert sum(row.profile_id == profile.id for row in rows) == 2
        await session.refresh(user)
        assert user.role == "manager"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["permission", "module", "assignment", "membership", "user_policy", "revision"])
async def test_duplicate_policy_relations_are_rejected(kind):
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        entries = {
            "permission": (
                model.ProfilePermission,
                dict(tenant_id=INSTALLATION, profile_id=profile.id, permission_key="boq.read"),
            ),
            "module": (
                model.ProfileModule,
                dict(tenant_id=INSTALLATION, profile_id=profile.id, module_key="boq", access_level="VIEW"),
            ),
            "assignment": (model.GroupProfile, dict(tenant_id=INSTALLATION, group_id=group.id, profile_id=profile.id)),
            "membership": (model.GroupMember, dict(tenant_id=INSTALLATION, group_id=group.id, user_id=user.id)),
            "user_policy": (model.UserPolicy, dict(tenant_id=INSTALLATION, user_id=user.id, mode="MANAGED")),
            "revision": (model.PolicyRevision, dict(tenant_id=INSTALLATION)),
        }
        cls, values = entries[kind]
        session.add(cls(**values))
        await session.flush()
        async with rejected(session):
            session.add(cls(**values))
            await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["permission", "module", "assignment", "membership"])
async def test_cross_namespace_parent_reference_is_rejected_by_postgres(kind):
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        entries = {
            "permission": model.ProfilePermission(
                tenant_id=FOREIGN_INSTALLATION, profile_id=profile.id, permission_key="boq.read"
            ),
            "module": model.ProfileModule(
                tenant_id=FOREIGN_INSTALLATION, profile_id=profile.id, module_key="boq", access_level="VIEW"
            ),
            "assignment": model.GroupProfile(tenant_id=FOREIGN_INSTALLATION, group_id=group.id, profile_id=profile.id),
            "membership": model.GroupMember(tenant_id=FOREIGN_INSTALLATION, group_id=group.id, user_id=user.id),
        }
        async with rejected(session):
            session.add(entries[kind])
            await session.flush()


@pytest.mark.asyncio
async def test_same_namespace_assignment_cannot_reference_foreign_profile():
    model = models()
    async with transactional_session() as session:
        user, _, group = await parents(session, model)
        foreign = model.PermissionProfile(
            tenant_id=FOREIGN_INSTALLATION, name="Foreign", base_role="manager", created_by=user.id, updated_by=user.id
        )
        session.add(foreign)
        await session.flush()
        async with rejected(session):
            session.add(model.GroupProfile(tenant_id=INSTALLATION, group_id=group.id, profile_id=foreign.id))
            await session.flush()


@pytest.mark.asyncio
async def test_same_namespace_assignment_cannot_reference_foreign_group():
    model = models()
    async with transactional_session() as session:
        _, profile, _ = await parents(session, model)
        foreign = model.UserGroup(tenant_id=FOREIGN_INSTALLATION, name="Foreign", scope_mode="PROJECT_SET")
        session.add(foreign)
        await session.flush()
        async with rejected(session):
            session.add(model.GroupProfile(tenant_id=INSTALLATION, group_id=foreign.id, profile_id=profile.id))
            await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["profile", "group"])
async def test_names_are_unique_within_namespace_but_reusable_in_other_namespace(kind):
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        cls, values = (
            (
                model.PermissionProfile,
                dict(name=profile.name, base_role="viewer", created_by=user.id, updated_by=user.id),
            )
            if kind == "profile"
            else (model.UserGroup, dict(name=group.name, scope_mode="PROJECT_SET"))
        )
        async with rejected(session):
            session.add(cls(tenant_id=INSTALLATION, **values))
            await session.flush()
        other = cls(tenant_id=FOREIGN_INSTALLATION, **values)
        session.add(other)
        await session.flush()
        assert other.id is not None
        assert other.tenant_id == FOREIGN_INSTALLATION


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["profile", "user_policy", "policy_revision"])
@pytest.mark.parametrize("revision", [0, -1])
async def test_each_policy_revision_counter_rejects_nonpositive_values(kind, revision):
    model = models()
    async with transactional_session() as session:
        user, profile, _ = await parents(session, model)
        if kind == "profile":
            async with rejected(session):
                await session.execute(
                    update(model.PermissionProfile)
                    .where(model.PermissionProfile.id == profile.id)
                    .values(revision=revision)
                )
            await session.refresh(profile)
            assert profile.revision == 1
        else:
            cls, values = (
                (model.UserPolicy, dict(user_id=user.id, mode="MANAGED"))
                if kind == "user_policy"
                else (model.PolicyRevision, {})
            )
            async with rejected(session):
                session.add(cls(tenant_id=INSTALLATION, revision=revision, **values))
                await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "relation", ["profile_permission", "profile_module", "profile_assignment", "group_assignment", "group_member"]
)
async def test_referenced_policy_parents_cannot_be_deleted(relation):
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        if relation == "profile_permission":
            child = model.ProfilePermission(tenant_id=INSTALLATION, profile_id=profile.id, permission_key="boq.read")
        elif relation == "profile_module":
            child = model.ProfileModule(
                tenant_id=INSTALLATION, profile_id=profile.id, module_key="boq", access_level="VIEW"
            )
        elif relation == "group_member":
            child = model.GroupMember(tenant_id=INSTALLATION, group_id=group.id, user_id=user.id)
        else:
            child = model.GroupProfile(tenant_id=INSTALLATION, group_id=group.id, profile_id=profile.id)
        session.add(child)
        await session.flush()
        parent = group if relation.startswith("group_") else profile
        parent_type = type(parent)
        async with rejected(session):
            await session.execute(delete(parent_type).where(parent_type.id == parent.id))
        assert await session.scalar(select(parent_type.id).where(parent_type.id == parent.id)) == parent.id
        assert await session.scalar(select(type(child).id).where(type(child).id == child.id)) == child.id


@pytest.mark.asyncio
@pytest.mark.parametrize("base_role", ["admin", "owner", "superuser", "editor ", "unknown", "site_foreman", ""])
async def test_profile_base_rejects_admin_aliases_unknown_and_noncanonical_roles_raw_sql(base_role):
    model = models()
    async with transactional_session() as session:
        user, _, _ = await parents(session, model)
        async with rejected(session):
            await session.execute(
                text(
                    "INSERT INTO oe_n9_access_profile (id, tenant_id, name, base_role, created_by, updated_by) VALUES (:id,:tenant,:name,:role,:actor,:actor)"
                ),
                dict(id=str(uuid4()), tenant=str(INSTALLATION), name="invalid", role=base_role, actor=str(user.id)),
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [("scope_mode", ""), ("scope_mode", "ALL"), ("revision", 0), ("revision", -1), ("tenant_id", None), ("name", " ")],
)
async def test_group_invalid_mode_revision_namespace_and_name_rejected(field, value):
    model = models()
    async with transactional_session() as session:
        values = dict(tenant_id=INSTALLATION, name="invalid", scope_mode="PROJECT_SET")
        values[field] = value
        async with rejected(session):
            session.add(model.UserGroup(**values))
            await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["all", "WRITE", "", "view"])
async def test_module_cap_invalid_values_rejected(invalid):
    model = models()
    async with transactional_session() as session:
        _, profile, _ = await parents(session, model)
        async with rejected(session):
            session.add(
                model.ProfileModule(
                    tenant_id=INSTALLATION, profile_id=profile.id, module_key="boq", access_level=invalid
                )
            )
            await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["", "AUTO", "managed"])
async def test_user_policy_mode_is_explicit_and_uppercase(mode):
    model = models()
    async with transactional_session() as session:
        user, _, _ = await parents(session, model)
        async with rejected(session):
            session.add(model.UserPolicy(tenant_id=INSTALLATION, user_id=user.id, mode=mode))
            await session.flush()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "namespace", ["garbage", "", "00000000-0000-0000-0000-000000000000", "B92377F7-9585-43DE-9102-BD852A744972"]
)
async def test_raw_sql_cannot_bypass_installation_uuid_requirement(namespace):
    models()
    async with transactional_session() as session:
        async with rejected(session):
            await session.execute(
                text(
                    "INSERT INTO oe_n9_access_group (id, tenant_id, name, scope_mode) VALUES (:id,:namespace,'invalid','PROJECT_SET')"
                ),
                dict(id=str(uuid4()), namespace=namespace),
            )


@pytest.mark.asyncio
async def test_membership_removal_and_parent_deactivation_preserve_managed_mode():
    model = models()
    async with transactional_session() as session:
        user, profile, group = await parents(session, model)
        policy = model.UserPolicy(tenant_id=INSTALLATION, user_id=user.id, mode="MANAGED")
        session.add_all([policy, model.GroupMember(tenant_id=INSTALLATION, group_id=group.id, user_id=user.id)])
        await session.flush()
        await session.execute(delete(model.GroupMember).where(model.GroupMember.user_id == user.id))
        await session.execute(
            update(model.PermissionProfile).where(model.PermissionProfile.id == profile.id).values(active=False)
        )
        await session.execute(update(model.UserGroup).where(model.UserGroup.id == group.id).values(active=False))
        await session.refresh(policy)
        await session.refresh(user)
        assert policy.mode == "MANAGED"
        assert user.role == "manager"
        assert await session.scalar(select(model.UserPolicy.id).where(model.UserPolicy.id == policy.id)) == policy.id


@pytest.mark.asyncio
async def test_missing_native_user_cannot_be_member_or_user_policy():
    model = models()
    async with transactional_session() as session:
        _, _, group = await parents(session, model)
        for cls, values in [
            (model.GroupMember, dict(tenant_id=INSTALLATION, group_id=group.id, user_id=uuid4())),
            (model.UserPolicy, dict(tenant_id=INSTALLATION, user_id=uuid4(), mode="MANAGED")),
        ]:
            async with rejected(session):
                session.add(cls(**values))
                await session.flush()


@pytest.mark.parametrize(
    "configured",
    [None, "", "not-a-uuid", "00000000-0000-0000-0000-000000000000", "B92377F7-9585-43DE-9102-BD852A744972"],
)
def test_installation_config_missing_invalid_or_noncanonical_fails_closed(monkeypatch, configured):
    boundary = import_module("app.modules.n9_access_control.config")
    provider = import_module("app.modules.n9_access_control.provider")
    if configured is None:
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID", raising=False)
    else:
        monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", configured)
    with pytest.raises(provider.PolicyUnavailableError):
        boundary.get_installation_id()


def test_installation_config_returns_only_server_configured_namespace(monkeypatch):
    boundary = import_module("app.modules.n9_access_control.config")
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(INSTALLATION))
    assert boundary.get_installation_id() == INSTALLATION
