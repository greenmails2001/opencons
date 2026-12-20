"""Persisted P1 ceilings apply inside each grant, in addition to native scope."""

import pytest
from sqlalchemy import select
from tests.unit.n9_access_control import test_permission_gate as shared
from tests.unit.n9_access_control.test_permission_gate import case  # noqa: F401

from app.modules.n9_access_control.models import GroupOverride, GroupScope, UserGroup
from app.modules.projects.models import Project


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("variant", "status"),
    [
        ("matching", 200),
        ("assignment_other", 403),
        ("group_other", 403),
        ("cap", 403),
        ("denied_key", 403),
        ("native_refusal", 403),
    ],
)
async def test_persisted_group_and_assignment_scope(case, variant, status):
    factory, user, project, *_ = case
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id, scope="PROJECT_SET")
        group = (await session.scalars(select(UserGroup))).one()
        assignment = (await session.scalars(select(shared.GroupProfile))).one()
        assignment.scope_mode = "PROJECT_SET"
        other = Project(name="Other", owner_id=user.id)
        session.add(other)
        await session.flush()
        target = other.id if variant == "native_refusal" else project.id
        if variant == "native_refusal":
            owner = shared.User(email="p1-owner@example.test", hashed_password="fixture", role="editor")
            session.add(owner)
            await session.flush()
            other.owner_id = owner.id
        session.add_all(
            [
                GroupScope(
                    tenant_id=shared.NS, group_id=group.id, project_id=other.id if variant == "group_other" else target
                ),
                GroupScope(
                    tenant_id=shared.NS,
                    group_id=group.id,
                    assignment_profile_id=assignment.profile_id,
                    project_id=other.id if variant == "assignment_other" else target,
                ),
            ]
        )
        if variant == "cap":
            session.add(
                GroupOverride(
                    tenant_id=shared.NS, group_id=group.id, kind="MODULE_CAP", key="projects", access_level="VIEW"
                )
            )
        elif variant == "denied_key":
            session.add(GroupOverride(tenant_id=shared.NS, group_id=group.id, kind="DENY_PERMISSION", key=shared.KEY))
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    assert (await shared.request(case, app, target=target)).status_code == status
    assert calls == ([target] if status == 200 else [])


@pytest.mark.asyncio
async def test_different_groups_cannot_combine_permission_and_project(case):
    factory, user, project, *_ = case
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id, selected=shared.KEY, scope="PROJECT_SET")
        write_group = (await session.scalars(select(UserGroup))).one()
        other = Project(name="Other scope", owner_id=user.id)
        session.add(other)
        await session.flush()
        session.add(GroupScope(tenant_id=shared.NS, group_id=write_group.id, project_id=other.id))
        await shared.add_grant(session, user.id, selected=shared.READ, scope="PROJECT_SET")
        read_group = (await session.scalars(select(UserGroup).where(UserGroup.id != write_group.id))).one()
        session.add(GroupScope(tenant_id=shared.NS, group_id=read_group.id, project_id=project.id))
    app, endpoint, calls = shared.app_fixture()
    shared.bind(app, endpoint)
    assert (await shared.request(case, app, target=project.id)).status_code == 403
    assert calls == []
    assert (await shared.request(case, app, target=other.id)).status_code == 200
    assert calls == [other.id]


@pytest.mark.asyncio
async def test_scope_foreign_keys_and_project_deletion_preserve_policy(case):
    from sqlalchemy import delete
    from sqlalchemy.exc import IntegrityError

    factory, user, project, *_ = case
    await shared.policy(case, group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id, scope="PROJECT_SET")
        group = (await session.scalars(select(UserGroup))).one()
        assignment = (await session.scalars(select(shared.GroupProfile))).one()
        valid = dict(tenant_id=shared.NS, group_id=group.id, project_id=project.id)
        session.add(GroupScope(**valid))
        await session.flush()
        failures = [
            GroupScope(**{**valid, "tenant_id": shared.OTHER}),
            GroupScope(**{**valid, "assignment_profile_id": project.id}),
            GroupScope(**valid),
            GroupOverride(tenant_id=shared.NS, group_id=group.id, kind="MODULE_CAP", key="projects"),
        ]
        for invalid in failures:
            with pytest.raises(IntegrityError):  # noqa: PT012
                async with session.begin_nested():
                    session.add(invalid)
                    await session.flush()
        with pytest.raises(IntegrityError):  # noqa: PT012
            async with session.begin_nested():
                await session.execute(delete(Project).where(Project.id == project.id))
        assert await session.scalar(select(GroupScope.project_id)) == project.id
        assert assignment.scope_mode == "NATIVE_ACCESSIBLE"


@pytest.mark.asyncio
@pytest.mark.parametrize("configured", ["managed", "scope", "cap", "assignment"])
async def test_p1_downgrade_refuses_persisted_policy(case, configured):
    from tests.pg.test_n9_access_control_migration import migrate, p1_revision

    factory, user, project, *_ = case
    await shared.policy(case, mode="MANAGED" if configured == "managed" else "LEGACY", group=False)
    async with factory.begin() as session:
        await shared.add_grant(session, user.id)
        group = (await session.scalars(select(UserGroup))).one()
        assignment = (await session.scalars(select(shared.GroupProfile))).one()
        if configured == "scope":
            session.add(GroupScope(tenant_id=shared.NS, group_id=group.id, project_id=project.id))
        elif configured == "cap":
            session.add(
                GroupOverride(
                    tenant_id=shared.NS, group_id=group.id, kind="MODULE_CAP", key="projects", access_level="VIEW"
                )
            )
        elif configured == "assignment":
            assignment.scope_mode = "PROJECT_SET"
        await session.flush()
        connection = await session.connection()
        with pytest.raises(RuntimeError, match="retain"):
            async with connection.begin_nested():
                await connection.run_sync(migrate, p1_revision().downgrade)
        assert await session.scalar(select(UserGroup.id)) == group.id
