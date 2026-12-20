"""Membership through native JWT/HTTP and actual owned disposable PostgreSQL."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, func, select
from tests.unit.n9_access_control.test_groups import create_group, replace_profiles
from tests.unit.n9_access_control.test_profiles import NAMESPACE, OTHER_NAMESPACE, PREFIX, auth, create_profile, module
from tests.unit.n9_access_control.test_profiles import api as api

from app.config import get_settings
from app.core.i18n import SUPPORTED_LOCALES, set_locale
from app.modules.n9_access_control.models import GroupMember, PermissionProfile, UserGroup, UserPolicy
from app.modules.projects.access import project_access
from app.modules.projects.models import Project
from app.modules.teams.models import TeamMembership
from app.modules.users.models import User
from app.modules.users.service import create_access_token


async def replace(api, group, ids, revision=None, headers=None):
    client, _, _, tokens = api
    return await client.put(
        f"{PREFIX}/groups/{group['id']}/members/",
        headers=auth(tokens) if headers is None else headers,
        json={"expected_revision": group["revision"] if revision is None else revision, "user_ids": ids},
    )


async def state(factory, gid):
    async with factory() as session:
        group = await session.get(UserGroup, UUID(gid))
        links = (await session.scalars(select(GroupMember).where(GroupMember.group_id == group.id))).all()
        return group.revision, {str(link.user_id): (link.id, link.active) for link in links}


async def direct(session, actor, group, ids, revision=1):
    return await module("membership_service").replace_group_members(
        session,
        actor_id=actor,
        group_id=UUID(group["id"]),
        data=module("schemas").GroupMembersReplace(expected_revision=revision, user_ids=ids),
    )


@pytest.mark.asyncio
async def test_nm_duplicates_empty_profile_group_has_no_enrollment_or_native_access(api):
    _, factory, users, _ = api
    first, second = await create_group(api), await create_group(api)
    ids = [str(users[key].id) for key in ["manager", "editor", "viewer"]]
    async with factory() as session:
        roles = dict((await session.execute(select(User.id, User.role))).all())
        teams = await session.scalar(select(func.count()).select_from(TeamMembership))
        project = Project(name="Native access stays independent", owner_id=users["admin"].id)
        session.add(project)
        await session.commit()
        fact = (await project_access(session, [project.id], users["editor"].id))[project.id]
        assert not fact.is_member and not fact.is_owned_by(str(users["editor"].id))
    response = await replace(api, first, ids + [ids[0]])
    assert response.status_code == 200, response.text
    assert response.json() == {"group_id": first["id"], "revision": 2, "user_ids": sorted(ids)}
    assert (await replace(api, second, [ids[1]])).status_code == 200
    repeated = await replace(api, first, ids, revision=2)
    assert repeated.status_code == 200 and repeated.json()["revision"] == 3
    async with factory() as session:
        assert await session.scalar(select(func.count()).select_from(GroupMember)) == 4
        assert await session.scalar(select(func.count()).select_from(UserPolicy)) == 0
        assert await session.scalar(select(func.count()).select_from(PermissionProfile)) == 0
        assert dict((await session.execute(select(User.id, User.role))).all()) == roles
        assert await session.scalar(select(func.count()).select_from(TeamMembership)) == teams
        fact = (await project_access(session, [project.id], users["editor"].id))[project.id]
        assert not fact.is_member and not fact.is_owned_by(str(users["editor"].id))
        assert all(g.active and g.scope_mode == "PROJECT_SET" for g in (await session.scalars(select(UserGroup))).all())


@pytest.mark.asyncio
async def test_remove_reactivate_preserves_link_id_managed_policy_and_unrelated_group(api):
    _, factory, users, _ = api
    group, other = await create_group(api), await create_group(api)
    uid = str(users["editor"].id)
    assert (await replace(api, group, [uid])).status_code == 200
    assert (await replace(api, other, [uid])).status_code == 200
    async with factory() as session:
        session.add(UserPolicy(tenant_id=NAMESPACE, user_id=users["editor"].id, mode="MANAGED", revision=8))
        await session.commit()
    before, unrelated = await state(factory, group["id"]), await state(factory, other["id"])
    removed = await replace(api, group, [], revision=2)
    assert removed.status_code == 200 and removed.json()["user_ids"] == []
    assert await state(factory, group["id"]) == (3, {uid: (before[1][uid][0], False)})
    assert (await replace(api, group, [uid, uid], revision=3)).status_code == 200
    assert await state(factory, group["id"]) == (4, {uid: (before[1][uid][0], True)})
    assert await state(factory, other["id"]) == unrelated
    async with factory() as session:
        policy = await session.scalar(select(UserPolicy))
        assert policy.mode == "MANAGED" and policy.revision == 8
        assert await session.scalar(select(User.role).where(User.id == users["editor"].id)) == "editor"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["missing", "inactive", "erased", "admin", "owner", "superuser", "field", "unknown"])
async def test_invalid_bulk_is_atomic(api, bad):
    _, factory, users, _ = api
    group = await create_group(api)
    retained = str(users["editor"].id)
    assert (await replace(api, group, [retained])).status_code == 200
    before = await state(factory, group["id"])
    async with factory() as session:
        if bad in ["admin", "owner", "superuser"]:
            bad_id = users[bad].id
        elif bad == "missing":
            bad_id = uuid4()
        else:
            user = User(
                email=f"member-{uuid4()}@example.test",
                hashed_password="fixture",
                role="viewer" if bad in ["inactive", "erased"] else bad,
                is_active=bad != "inactive",
                deleted_at=datetime.now(UTC) if bad == "erased" else None,
            )
            session.add(user)
            await session.commit()
            bad_id = user.id
    response = await replace(api, group, [str(users["manager"].id), retained, str(bad_id)], revision=2)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "MEMBERS_UNAVAILABLE"
    assert await state(factory, group["id"]) == before


@pytest.mark.asyncio
async def test_all_active_profile_bases_and_retained_native_roles_are_checked(api):
    _, factory, users, _ = api
    low = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    high = await create_profile(api, base_role="manager")
    group = await create_group(api)
    assigned = await replace_profiles(api, group, [low["id"], high["id"]])
    assert assigned.status_code == 200
    group = assigned.json()
    denied = await replace(api, group, [str(users["editor"].id)])
    assert denied.status_code == 422, denied.text
    assert await state(factory, group["id"]) == (2, {})
    assert (await replace(api, group, [str(users["manager"].id)])).status_code == 200
    async with factory() as session:
        user = await session.get(User, users["manager"].id)
        user.role = "viewer"
        await session.commit()
    assert (await replace(api, group, [str(users["manager"].id)], revision=3)).status_code == 422
    assert (await state(factory, group["id"]))[0] == 3


@pytest.mark.asyncio
async def test_inactive_profile_excluded_and_later_reactivation_revalidates(api):
    client, _, users, tokens = api
    profile = await create_profile(api, base_role="manager")
    group = await create_group(api)
    assigned = await replace_profiles(api, group, [profile["id"]])
    assert assigned.status_code == 200
    group = assigned.json()
    response = await client.post(
        f"{PREFIX}/profiles/{profile['id']}/deactivate/", headers=auth(tokens), json={"expected_revision": 1}
    )
    assert response.status_code == 200
    added = await replace(api, group, [str(users["viewer"].id)])
    assert added.status_code == 200, added.text
    reactivated = await client.patch(
        f"{PREFIX}/profiles/{profile['id']}/", headers=auth(tokens), json={"expected_revision": 2, "active": True}
    )
    assert reactivated.status_code == 422, reactivated.text


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("is_active", False), ("deleted_at", datetime.now(UTC)), ("role", "admin")])
async def test_stale_user_reloaded_and_invalid_bulk_caught_commit_is_atomic(api, field, value):
    _, factory, users, _ = api
    group = await create_group(api)
    async with factory() as cached, factory() as writer:
        stale = await cached.get(User, users["editor"].id)
        assert stale.role == "editor" and stale.is_active and stale.deleted_at is None
        live = await writer.get(User, stale.id)
        setattr(live, field, value)
        await writer.commit()
        with pytest.raises(HTTPException) as denied:
            await direct(cached, users["admin"].id, group, [users["manager"].id, stale.id])
        assert denied.value.status_code == 422
        await cached.commit()
    assert await state(factory, group["id"]) == (1, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("is_active", False), ("deleted_at", datetime.now(UTC))])
async def test_removal_of_invalid_existing_member_is_allowed(api, field, value):
    _, factory, users, _ = api
    group = await create_group(api)
    uid = str(users["editor"].id)
    assert (await replace(api, group, [uid])).status_code == 200
    async with factory() as session:
        user = await session.get(User, users["editor"].id)
        setattr(user, field, value)
        await session.commit()
    response = await replace(api, group, [], revision=2)
    assert response.status_code == 200, response.text
    assert response.json()["user_ids"] == []
    assert (await state(factory, group["id"]))[1][uid][1] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"user_ids": []},
        {"user_ids": [], "expected_revision": True},
        {"user_ids": [], "expected_revision": "1"},
        {"user_ids": [], "expected_revision": 0},
        {"user_ids": ["invalid"], "expected_revision": 1},
        {"user_ids": [1], "expected_revision": 1},
        {"user_ids": None, "expected_revision": 1},
        {"user_ids": [], "expected_revision": 1, "tenant_id": str(OTHER_NAMESPACE)},
        {"user_ids": [], "expected_revision": 1, "actor_id": str(uuid4())},
        {"user_ids": [str(uuid4())] * 4097, "expected_revision": 1},
    ],
)
async def test_strict_request_rejects_invalid_input_without_mutation(api, payload):
    client, factory, _, tokens = api
    group = await create_group(api)
    response = await client.put(f"{PREFIX}/groups/{group['id']}/members/", headers=auth(tokens), json=payload)
    assert response.status_code == 422, response.text
    assert await state(factory, group["id"]) == (1, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("role,expected", [(None, 401), ("inactive", 401), ("manager", 403), ("viewer", 403)])
async def test_native_auth_enforces_admin(api, role, expected):
    _, factory, users, tokens = api
    group = await create_group(api)
    response = await replace(api, group, [str(users["editor"].id)], headers=auth(tokens, role) if role else {})
    assert response.status_code == expected, response.text
    assert await state(factory, group["id"]) == (1, {})


@pytest.mark.asyncio
async def test_forged_claim_direct_bad_actors_and_missing_configuration(api, monkeypatch):
    _, factory, users, _ = api
    group = await create_group(api)
    forged = create_access_token(users["editor"], get_settings(), extra_claims={"role": "admin"})
    assert (await replace(api, group, [], headers={"Authorization": f"Bearer {forged}"})).status_code == 403
    async with factory() as session:
        for actor in [users["editor"].id, users["inactive"].id, uuid4()]:
            with pytest.raises(HTTPException) as denied:
                await direct(session, actor, group, [])
            assert denied.value.status_code == 403
        actor = await session.get(User, users["admin"].id)
        actor.deleted_at = datetime.now(UTC)
        await session.commit()
        with pytest.raises(HTTPException) as denied:
            await direct(session, actor.id, group, [])
        assert denied.value.status_code == 403
        actor.deleted_at = None
        await session.commit()
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
        with pytest.raises(HTTPException) as unavailable:
            await direct(session, actor.id, group, [])
        assert unavailable.value.status_code == 503
        await session.commit()
    assert await state(factory, group["id"]) == (1, {})


@pytest.mark.asyncio
async def test_foreign_missing_stale_refusals_survive_direct_caught_commit(api):
    _, factory, users, _ = api
    group = await create_group(api)
    async with factory() as session:
        foreign = UserGroup(tenant_id=OTHER_NAMESPACE, name="Foreign", scope_mode="PROJECT_SET")
        session.add(foreign)
        await session.commit()
        for gid, revision, status in [(foreign.id, 1, 404), (uuid4(), 1, 404), (UUID(group["id"]), 99, 409)]:
            with pytest.raises(HTTPException) as denied:
                await direct(session, users["admin"].id, {"id": str(gid)}, [users["editor"].id], revision)
            assert denied.value.status_code == status
            await session.commit()
    assert (await replace(api, {"id": str(foreign.id), "revision": 1}, [])).status_code == 404
    assert await state(factory, group["id"]) == (1, {})
    assert await state(factory, str(foreign.id)) == (1, {})


@pytest.mark.asyncio
async def test_concurrent_same_revision_one_winner_and_cached_group_revision_refresh(api):
    _, factory, users, _ = api
    group = await create_group(api)

    async def change(uid):
        async with factory() as session:
            try:
                result = await direct(session, users["admin"].id, group, [uid])
                await session.commit()
                return result.revision
            except HTTPException as exc:
                await session.commit()
                return exc.status_code

    assert sorted(await asyncio.gather(change(users["editor"].id), change(users["manager"].id))) == [2, 409]
    async with factory() as cached:
        stale = await cached.get(UserGroup, UUID(group["id"]))
        assert stale.revision == 2
        before = await state(factory, group["id"])
        assert (await replace(api, group, [], revision=2)).status_code == 200
        with pytest.raises(HTTPException) as conflict:
            await direct(cached, users["admin"].id, group, [users["viewer"].id], revision=2)
        assert conflict.value.status_code == 409
        await cached.commit()
    after = await state(factory, group["id"])
    assert after[0] == 3 and set(after[1]) == set(before[1]) and all(not flag for _, flag in after[1].values())


@pytest.mark.asyncio
async def test_profile_lock_wait_refreshes_new_base_and_rejects_atomically(api):
    _, factory, users, _ = api
    profile = await create_profile(api, base_role="viewer", permissions=["boq.read"])
    group = await create_group(api)
    assigned = await replace_profiles(api, group, [profile["id"]])
    assert assigned.status_code == 200
    group = assigned.json()
    async with factory() as blocker, factory() as replacing:
        cached = await replacing.get(PermissionProfile, UUID(profile["id"]))
        current = await blocker.scalar(
            select(PermissionProfile).where(PermissionProfile.id == cached.id).with_for_update()
        )
        current.base_role = "manager"
        await blocker.flush()
        waiting = asyncio.Event()
        engine = factory.kw["bind"].sync_engine

        def capture(connection, cursor, statement, parameters, context, executemany):
            if "oe_n9_access_profile" in statement and "FOR UPDATE" in statement:
                waiting.set()

        event.listen(engine, "before_cursor_execute", capture)
        pending = asyncio.create_task(direct(replacing, users["admin"].id, group, [users["viewer"].id], revision=2))
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
            assert not pending.done()
            await blocker.commit()
            with pytest.raises(HTTPException) as denied:
                await asyncio.wait_for(pending, timeout=5)
            assert denied.value.status_code == 422
            await replacing.commit()
        finally:
            event.remove(engine, "before_cursor_execute", capture)
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
    assert await state(factory, group["id"]) == (2, {})


def test_dtos_and_all_locale_keys_are_strict():
    schemas, messages = module("schemas"), module("messages")
    with pytest.raises(ValidationError):
        schemas.GroupMembersView(group_id=uuid4(), revision=1, user_ids=[], role="admin")
    with pytest.raises(ValidationError):
        schemas.GroupMembersReplace(expected_revision=1, user_ids=[b"b92377f7-9585-43de-9102-bd852a744972"])
    for locale in SUPPORTED_LOCALES:
        bundle = json.loads((Path(messages.__file__).parent / f"{locale}.json").read_text())
        assert bundle["errors"]["members_unavailable"]
        if locale not in ["en", "vi"]:
            assert messages.translate("errors.members_unavailable", locale=locale) == messages.translate(
                "errors.members_unavailable", locale="en"
            )


@pytest.mark.asyncio
async def test_membership_error_uses_native_vietnamese_locale(api):
    group = await create_group(api)
    set_locale("vi")
    try:
        response = await replace(api, group, [str(uuid4())])
    finally:
        set_locale("en")
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["message_key"] == "n9_access_control.errors.members_unavailable"
    assert detail["message"] == "Một người dùng được chọn không đủ điều kiện tham gia Group."


@pytest.mark.asyncio
async def test_direct_invalid_bulk_preserves_prior_links_when_error_is_caught_and_committed(api):
    _, factory, users, _ = api
    group = await create_group(api)
    async with factory() as session:
        link = GroupMember(tenant_id=NAMESPACE, group_id=UUID(group["id"]), user_id=users["editor"].id)
        session.add(link)
        await session.commit()
    before = await state(factory, group["id"])
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await direct(session, users["admin"].id, group, [users["manager"].id, uuid4()])
        assert denied.value.status_code == 422
        await session.commit()
    assert await state(factory, group["id"]) == before
