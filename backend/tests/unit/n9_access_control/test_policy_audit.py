"""Policy audit and revision through native HTTP, JWT and owned PostgreSQL."""

import asyncio
import json
from collections import Counter
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session
from tests.unit.n9_access_control.test_groups import body as group_body
from tests.unit.n9_access_control.test_profiles import NAMESPACE, OTHER_NAMESPACE, PREFIX, auth, body, module
from tests.unit.n9_access_control.test_profiles import api as api

from app.config import get_settings
from app.core import crypto
from app.core.audit import AuditEntry
from app.core.audit_log import ActivityLog, AuditContext, get_audit_context, reset_audit_context, set_audit_context
from app.core.audit_router import router as audit_router
from app.core.permissions import register_core_permissions
from app.middleware.actor_context import ActorContextMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.modules.n9_access_control.models import GroupMember, PermissionProfile, PolicyRevision, UserGroup, UserPolicy
from app.modules.users.models import User
from app.modules.users.service import create_access_token

HEADER = "X-N9-Policy-Revision"
PROFILE = "n9_access_profile"
GROUP = "n9_access_group"


@pytest_asyncio.fixture
async def policy_api(api, monkeypatch):
    _, factory, users, tokens = api
    register_core_permissions()
    monkeypatch.setattr(get_settings(), "jwt_previous_secrets", "")
    app = FastAPI()
    app.add_middleware(ActorContextMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.include_router(module("router").router, prefix=PREFIX)
    app.include_router(audit_router)
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        yield client, factory, users, tokens


async def request(api, method, path, data=None, *, role="admin", request_id=None):
    client, _, _, tokens = api
    headers = auth(tokens, role)
    if request_id:
        headers["X-Request-ID"] = request_id
    return await client.request(method, f"{PREFIX}/{path}", headers=headers, json=data)


async def stored(factory):
    async with factory() as session:
        counter = await session.scalar(select(PolicyRevision).where(PolicyRevision.tenant_id == NAMESPACE))
        rows = (await session.scalars(select(AuditEntry).where(AuditEntry.entity_type.in_([PROFILE, GROUP])))).all()
        return counter.revision if counter else None, sorted(rows, key=lambda row: row.details["policy_revision"])


async def history(api, entry_id, *, role="admin"):
    return await request(api, "GET", f"history/{entry_id}/", role=role)


@pytest.mark.asyncio
async def test_every_mutation_commits_one_global_revision_and_recoverable_event(policy_api):
    _, factory, users, _ = policy_api
    initial = await request(policy_api, "GET", "catalog/")
    assert initial.json().get("policy_revision") == 0
    assert await stored(factory) == (None, [])

    created = await request(policy_api, "POST", "profiles/", body(), role="owner", request_id="policy-create-1")
    assert created.status_code == 201, created.text
    profile = created.json()
    profile_path = f"profiles/{profile['id']}/"
    group = await request(policy_api, "POST", "groups/", group_body())
    assert group.status_code == 201, group.text
    group_id = group.json()["id"]
    group_path = f"groups/{group_id}/"
    editor = str(users["editor"].id)
    calls = [
        ("PATCH", profile_path, {"expected_revision": 1, "permissions": ["boq.read"]}, "update", 2),
        ("POST", f"{profile_path}clone/", {"expected_revision": 2, "name": "Cloned policy"}, "clone", 1),
        (
            "PUT",
            f"{group_path}profiles/",
            {"expected_revision": 1, "profile_ids": [profile["id"]]},
            "replace_profiles",
            2,
        ),
        ("PUT", f"{group_path}members/", {"expected_revision": 2, "user_ids": [editor]}, "replace_members", 3),
        ("PATCH", group_path, {"expected_revision": 3, "name": "Updated group"}, "update", 4),
        ("POST", f"{profile_path}deactivate/", {"expected_revision": 2}, "deactivate", 3),
        ("POST", f"{group_path}deactivate/", {"expected_revision": 4}, "deactivate", 5),
    ]
    responses = [created, group]
    for method, path, data, _, object_revision in calls:
        response = await request(policy_api, method, path, data)
        assert response.status_code in (200, 201), response.text
        assert response.json()["revision"] == object_revision
        responses.append(response)
    assert [response.headers.get(HEADER) for response in responses] == [str(i) for i in range(1, 10)]

    revision, entries = await stored(factory)
    assert revision == 9
    assert [entry.details["policy_revision"] for entry in entries] == list(range(1, 10))
    assert [entry.action for entry in entries] == ["create", "create", *(call[3] for call in calls)]
    assert [entry.details["object_revision"] for entry in entries] == [1, 1, 2, 1, 2, 3, 4, 3, 5]
    assert entries[0].user_id == users["owner"].id
    assert entries[0].details["request_id"] == created.headers["X-Request-ID"] == "policy-create-1"

    snapshots = []
    for entry, response in zip(entries, responses, strict=True):
        opened = await history(policy_api, entry.id, role="superuser")
        assert opened.status_code == 200, opened.text
        result = opened.json()
        snapshots.append(result)
        assert result["policy_revision"] == int(response.headers[HEADER])
        assert result["actor_id"] == str(entry.user_id)
        assert result["namespace"] == str(NAMESPACE)
        assert result["entity_id"] == entry.entity_id
    assert snapshots[0]["before"] is None
    assert snapshots[0]["after"] == profile
    assert snapshots[2]["before"] == profile
    assert snapshots[2]["after"] == responses[2].json()
    assert snapshots[3]["before"] is None
    assert snapshots[3]["after"]["id"] == responses[3].json()["id"]
    assert snapshots[4]["before"]["group"]["profile_ids"] == []
    assert snapshots[4]["after"]["group"]["profile_ids"] == [profile["id"]]
    assert snapshots[5]["before"]["members"] == []
    assert snapshots[5]["after"]["members"] == [{"user_id": editor, "active": True}]
    assert snapshots[6]["before"]["members"] == snapshots[6]["after"]["members"]
    assert snapshots[7]["after"]["active"] is False
    assert snapshots[8]["after"]["group"]["active"] is False

    detail = await request(policy_api, "GET", f"profiles/{responses[3].json()['id']}/")
    assert detail.json() == responses[3].json()
    assert HEADER not in detail.headers
    catalog = await request(policy_api, "GET", "catalog/")
    assert catalog.json()["policy_revision"] == revision
    async with factory() as session:
        assert await session.scalar(select(User.role).where(User.id == users["owner"].id)) == "owner"
        assert await session.scalar(select(User.role).where(User.id == users["editor"].id)) == "editor"
        assert (await session.get(PermissionProfile, UUID(profile["id"]))).revision == 3
        assert (await session.get(UserGroup, UUID(group_id))).revision == 5


@pytest.mark.asyncio
async def test_native_audit_readers_only_receive_encrypted_policy_details(policy_api):
    client, factory, users, tokens = policy_api
    transport_marker = "opaque-private-policy-user-agent"
    client.headers["User-Agent"] = transport_marker
    private_profile_name = "Private permission profile marker"
    private_group_name = "Private group marker"
    profile = await request(policy_api, "POST", "profiles/", body(name=private_profile_name))
    group = await request(policy_api, "POST", "groups/", group_body(name=private_group_name))
    group_id = group.json()["id"]
    profile_id = profile.json()["id"]
    user_id = str(users["editor"].id)
    async with factory() as session:
        session.add(UserPolicy(tenant_id=NAMESPACE, user_id=users["editor"].id, mode="MANAGED", revision=8))
        await session.commit()
    assigned = await request(
        policy_api, "PUT", f"groups/{group_id}/profiles/", {"expected_revision": 1, "profile_ids": [profile_id]}
    )
    joined = await request(
        policy_api, "PUT", f"groups/{group_id}/members/", {"expected_revision": 2, "user_ids": [user_id]}
    )
    removed = await request(policy_api, "PUT", f"groups/{group_id}/members/", {"expected_revision": 3, "user_ids": []})
    assert assigned.status_code == joined.status_code == removed.status_code == 200
    async with factory() as session:
        assert await session.scalar(select(UserPolicy.mode)) == "MANAGED"
        assert await session.scalar(select(UserPolicy.revision)) == 8
        assert await session.scalar(select(GroupMember.active)) is False

    for entity, expected_count in [(PROFILE, 1), (GROUP, 4)]:
        for path, field in [("/api/v1/audit", "details"), ("/api/v1/audit/timeline/", "metadata")]:
            response = await client.get(path, headers=auth(tokens, "manager"), params={"entity_type": entity})
            assert response.status_code == 200, response.text
            rows = response.json()
            assert len(rows) == expected_count
            for row in rows:
                assert transport_marker not in json.dumps(row)
                assert row.get("ip_address") is None
                if field == "metadata":
                    assert row["user_agent"] is None
                summary = row[field]
                assert set(summary) == {"namespace", "object_revision", "policy_revision", "request_id", "snapshot"}
                assert crypto.is_encrypted(summary["snapshot"])
                assert row.get("before_state") is None and row.get("after_state") is None
                for private in (private_profile_name, private_group_name, "boq.update", user_id, profile_id):
                    assert private not in json.dumps(summary)

    _, events = await stored(factory)
    entry = events[-1]
    assert (await history(policy_api, entry.id, role="manager")).status_code == 403
    opened = (await history(policy_api, entry.id)).json()
    assert opened["before"]["members"] == [{"user_id": user_id, "active": True}]
    assert opened["after"]["members"] == [{"user_id": user_id, "active": False}]


@pytest.mark.asyncio
async def test_policy_snapshot_plaintext_is_canonical_for_equivalent_maps(policy_api, monkeypatch):
    _, factory, users, _ = policy_api
    snapshot = module("schemas").ProfileView(
        id=uuid4(),
        name="Canonical map fixture",
        base_role="editor",
        active=True,
        revision=1,
        created_by=users["admin"].id,
        updated_by=users["admin"].id,
        permissions=["boq.read"],
        modules={"core": "NONE", "boq": "VIEW"},
    )
    reordered = snapshot.model_copy(update={"modules": dict(reversed(list(snapshot.modules.items())))})
    plaintexts = []
    encrypt = crypto.encrypt_secret

    def capture_plaintext(value):
        plaintexts.append(value)
        return encrypt(value)

    monkeypatch.setattr(crypto, "encrypt_secret", capture_plaintext)
    async with factory() as session:
        # This exercises serialization of equivalent trusted events. Counter
        # uniqueness and operation authorization are covered by the HTTP tests.
        for value in (snapshot, reordered):
            await module("policy_audit").write_policy_event(
                session,
                namespace=NAMESPACE,
                actor_id=users["admin"].id,
                entity_type=PROFILE,
                action="create",
                policy_revision=1,
                request_id="canonical-snapshot",
                before=None,
                after=value,
            )
        await session.commit()
        entries = (await session.scalars(select(AuditEntry).where(AuditEntry.entity_type == PROFILE))).all()
    assert len(plaintexts) == len(entries) == 2
    assert plaintexts[0] == plaintexts[1]
    assert entries[0].details["snapshot"] != entries[1].details["snapshot"]


@pytest.mark.asyncio
async def test_policy_audit_restores_native_context_after_success_and_failure(policy_api):
    _, factory, users, _ = policy_api
    original = AuditContext(
        actor_id=str(users["editor"].id),
        tenant_id=str(users["manager"].id),
        ip_address="192.0.2.5",
        user_agent="opaque-private-direct-user-agent",
        request_id="untrusted-context-correlation",
    )
    token = set_audit_context(original)
    try:
        async with factory() as session:
            await module("group_service").create_group(
                session, actor_id=users["admin"].id, data=module("schemas").GroupCreate(**group_body())
            )
            assert get_audit_context() == original
            await session.commit()
        await reject_writes(factory, "oe_core_audit_log", "INSERT")
        async with factory() as session:
            with pytest.raises(HTTPException) as failure:
                await module("group_service").create_group(
                    session, actor_id=users["admin"].id, data=module("schemas").GroupCreate(**group_body())
                )
            assert failure.value.status_code == 503
            assert get_audit_context() == original
            await session.commit()
        async with factory() as session:
            mirror = (await session.scalars(select(ActivityLog).where(ActivityLog.entity_type == GROUP))).one()
            primary = (await session.scalars(select(AuditEntry).where(AuditEntry.entity_type == GROUP))).one()
            assert mirror.actor_id == users["admin"].id
            assert mirror.tenant_id == users["manager"].id
            assert mirror.request_id == primary.details["request_id"]
            assert mirror.request_id != original.request_id
            assert mirror.ip_address is None and mirror.user_agent is None
    finally:
        reset_audit_context(token)


@pytest.mark.asyncio
async def test_history_requires_namespace_valid_envelope_and_trusted_rotation_keys(policy_api, monkeypatch):
    client, factory, users, _ = policy_api
    result = await request(policy_api, "POST", "profiles/", body())
    assert result.status_code == 201, result.text
    revision, entries = await stored(factory)
    assert revision == 1 and len(entries) == 1
    original = entries[0]
    settings = get_settings()
    previous = settings.jwt_secret
    monkeypatch.setattr(settings, "jwt_previous_secrets", previous)
    monkeypatch.setattr(settings, "jwt_secret", token_urlsafe(48))
    admin_headers = {"Authorization": f"Bearer {create_access_token(users['admin'], settings)}"}
    url = f"{PREFIX}/history/{original.id}/"
    rotated = await client.get(url, headers=admin_headers)
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["after"] == result.json()

    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(OTHER_NAMESPACE))
    assert (await client.get(url, headers=admin_headers)).status_code == 404
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(NAMESPACE))
    for untrusted in ("openestimate-local-dev-key", "short-value"):
        monkeypatch.setattr(settings, "jwt_previous_secrets", f"{previous},{untrusted}")
        assert (await client.get(url, headers=admin_headers)).status_code == 503
        denied = await client.post(f"{PREFIX}/profiles/", headers=admin_headers, json=body())
        assert denied.status_code == 503
    monkeypatch.setattr(settings, "jwt_previous_secrets", "")
    assert (await client.get(url, headers=admin_headers)).status_code == 503
    monkeypatch.setattr(settings, "jwt_previous_secrets", previous)

    envelope = crypto.decrypt_secret(original.details["snapshot"])
    assert envelope
    for details in [
        {**original.details, "snapshot": envelope},
        {**original.details, "snapshot": "gAAAAA-invalid"},
        {**original.details, "snapshot": crypto.encrypt_secret('{"unrelated":"value"}')},
        {**original.details, "namespace": str(OTHER_NAMESPACE)},
        {**original.details, "policy_revision": 999},
        {**original.details, "object_revision": 999},
        {**original.details, "request_id": "swapped-context"},
    ]:
        async with factory() as session:
            entry = await session.get(AuditEntry, original.id)
            entry.details = details
            await session.commit()
        response = await client.get(url, headers=admin_headers)
        assert response.status_code == (404 if details["namespace"] != str(NAMESPACE) else 503), response.text
        assert result.json()["name"] not in response.text
    async with factory() as session:
        entry = await session.get(AuditEntry, original.id)
        entry.details = original.details
        entry.user_id = users["owner"].id
        await session.commit()
    assert (await client.get(url, headers=admin_headers)).status_code == 503
    async with factory() as session:
        entry = await session.get(AuditEntry, original.id)
        entry.user_id = original.user_id
        entry.entity_id = str(uuid4())
        await session.commit()
    assert (await client.get(url, headers=admin_headers)).status_code == 503
    assert (await stored(factory))[0] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("unsafe", ["openestimate-local-dev-key", "short-value"])
async def test_unsafe_current_key_refuses_write_and_readback(policy_api, monkeypatch, unsafe):
    _, factory, users, _ = policy_api
    created = await request(policy_api, "POST", "groups/", group_body())
    assert created.status_code == 201
    before_rev, entries = await stored(factory)
    assert before_rev == 1 and len(entries) == 1
    monkeypatch.setattr(get_settings(), "jwt_secret", unsafe)
    async with factory() as session:
        with pytest.raises(HTTPException) as failure:
            await module("group_service").create_group(
                session, actor_id=users["admin"].id, data=module("schemas").GroupCreate(**group_body())
            )
        assert failure.value.status_code == 503
        with pytest.raises(HTTPException) as failure:
            await module("policy_audit").get_policy_history(session, actor_id=users["admin"].id, event_id=entries[0].id)
        assert failure.value.status_code == 503
        await session.commit()
    assert (await stored(factory))[0] == 1
    async with factory() as session:
        assert (await session.scalars(select(UserGroup))).one().name == created.json()["name"]


async def reject_writes(factory, table, operation):
    async with factory() as session:
        await session.execute(
            text("""
            CREATE FUNCTION t15_reject_write() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'T15 fixture write failure'; END;
            $$;
        """)
        )
        await session.execute(
            text(
                f"CREATE TRIGGER t15_reject_write BEFORE {operation} ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION t15_reject_write()"
            )
        )
        await session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["audit", "initial_revision", "revision", "snapshot"])
async def test_direct_caught_failure_then_commit_preserves_policy_counter_and_audit(policy_api, monkeypatch, fault):
    _, factory, users, _ = policy_api
    group = None
    if fault in {"revision", "snapshot"}:
        result = await request(policy_api, "POST", "groups/", group_body())
        assert result.status_code == 201
        group = result.json()
    if fault == "audit":
        await reject_writes(factory, "oe_core_audit_log", "INSERT")
    if fault in {"initial_revision", "revision"}:
        await reject_writes(factory, "oe_n9_access_policy_revision", "INSERT" if group is None else "UPDATE")
    if fault == "snapshot":

        def fail_encryption(_):
            raise ValueError("T15 fixture encryption failure")

        monkeypatch.setattr(crypto, "encrypt_secret", fail_encryption)
    service, schemas = module("group_service"), module("schemas")
    async with factory() as session:
        if group is None:
            mutation = service.create_group(
                session, actor_id=users["admin"].id, data=schemas.GroupCreate(**group_body())
            )
        else:
            mutation = service.update_group(
                session,
                actor_id=users["admin"].id,
                group_id=UUID(group["id"]),
                data=schemas.GroupUpdate(name="A write which must roll back", expected_revision=1),
            )
        with pytest.raises(HTTPException) as failure:
            await mutation
        assert failure.value.status_code == 503
        await session.commit()

    revision, entries = await stored(factory)
    async with factory() as session:
        groups = (await session.scalars(select(UserGroup))).all()
    if group is None:
        assert groups == entries == []
        assert revision is None
    else:
        assert revision == 1 and len(entries) == 1
        assert len(groups) == 1 and groups[0].revision == 1 and groups[0].name == group["name"]


@pytest.mark.asyncio
async def test_mirror_failure_keeps_strict_primary_event_and_policy_commit(policy_api):
    _, factory, _, _ = policy_api
    await reject_writes(factory, "oe_activity_log", "INSERT")
    response = await request(policy_api, "POST", "groups/", group_body())
    assert response.status_code == 201, response.text
    revision, entries = await stored(factory)
    assert revision == 1 and len(entries) == 1
    assert response.headers.get(HEADER) == "1"
    assert (await history(policy_api, entries[0].id)).status_code == 200


@pytest.mark.asyncio
async def test_native_outer_commit_failure_returns_no_success_and_persists_nothing(policy_api):
    _, factory, _, _ = policy_api
    created = await request(policy_api, "POST", "groups/", group_body())
    group = created.json()
    outer_failures = 0

    def detect_written_event(session, flush_context):
        if any(isinstance(row, AuditEntry) and row.entity_type == GROUP for row in session.new):
            session.info["t15_fixture_policy_flush"] = True

    def fail_only_outer(session):
        nonlocal outer_failures
        # Native commit and each savepoint release send before_commit.
        if session.info.get("t15_fixture_policy_flush") and session.get_nested_transaction() is None:
            outer_failures += 1
            raise RuntimeError("T15 fixture outer commit failure")

    event.listen(Session, "after_flush", detect_written_event)
    event.listen(Session, "before_commit", fail_only_outer)
    try:
        result = await request(
            policy_api, "PATCH", f"groups/{group['id']}/", {"expected_revision": 1, "name": "Uncommitted response"}
        )
    finally:
        event.remove(Session, "after_flush", detect_written_event)
        event.remove(Session, "before_commit", fail_only_outer)
    assert outer_failures == 1
    assert result.status_code == 500 and HEADER not in result.headers
    revision, entries = await stored(factory)
    assert revision == 1 and len(entries) == 1
    async with factory() as session:
        row = await session.get(UserGroup, UUID(group["id"]))
        assert row.revision == 1 and row.name == group["name"]


@pytest.mark.asyncio
async def test_distinct_objects_racing_on_empty_counter_receive_serial_commits(policy_api):
    _, factory, _, _ = policy_api
    one, two = await asyncio.gather(
        request(policy_api, "POST", "groups/", group_body()),
        request(policy_api, "POST", "profiles/", body()),
    )
    assert one.status_code == two.status_code == 201
    assert {one.headers.get(HEADER), two.headers.get(HEADER)} == {"1", "2"}
    revision, entries = await stored(factory)
    assert revision == 2 and len(entries) == 2
    assert {entry.entity_id: str(entry.details["policy_revision"]) for entry in entries} == {
        response.json()["id"]: response.headers[HEADER] for response in (one, two)
    }


@pytest.mark.asyncio
async def test_same_object_conflict_and_invalid_bulk_do_not_publish_false_success(policy_api):
    _, factory, users, _ = policy_api
    created = await request(policy_api, "POST", "groups/", group_body())
    path = f"groups/{created.json()['id']}/members/"
    editor, manager = str(users["editor"].id), str(users["manager"].id)
    races = await asyncio.gather(
        *[
            request(policy_api, "PUT", path, {"expected_revision": 1, "user_ids": [user_id]})
            for user_id in [editor, manager]
        ]
    )
    success, conflict = sorted(races, key=lambda response: response.status_code)
    assert success.status_code == 200 and conflict.status_code == 409
    assert success.headers.get(HEADER) == "2" and HEADER not in conflict.headers
    invalid = await request(policy_api, "PUT", path, {"expected_revision": 2, "user_ids": [editor, str(uuid4())]})
    assert invalid.status_code == 422 and HEADER not in invalid.headers
    revision, entries = await stored(factory)
    assert revision == 2 and len(entries) == 2
    async with factory() as session:
        member = (await session.scalars(select(GroupMember))).one()
        assert str(member.user_id) in success.json()["user_ids"] and member.active


@pytest.mark.asyncio
async def test_profile_and_member_eligibility_serialize_before_object_lock(policy_api):
    _, factory, users, _ = policy_api
    profile = (
        await request(policy_api, "POST", "profiles/", body(base_role="viewer", permissions=["boq.read"]))
    ).json()
    group_id = (await request(policy_api, "POST", "groups/", group_body())).json()["id"]
    assigned = await request(
        policy_api, "PUT", f"groups/{group_id}/profiles/", {"expected_revision": 1, "profile_ids": [profile["id"]]}
    )
    assert assigned.status_code == 200
    engine = factory.kw["bind"].sync_engine
    waiting = asyncio.Event()
    locks = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        if "FOR UPDATE" in statement:
            locks.append(statement)
            waiting.set()

    async with factory() as changing:
        await module("profile_service").update_profile(
            changing,
            actor_id=users["admin"].id,
            profile_id=UUID(profile["id"]),
            data=module("schemas").ProfileUpdate(expected_revision=1, base_role="manager"),
        )
        assert module("mutation").pending_policy_revision(changing) == 4
        event.listen(engine, "before_cursor_execute", capture)
        pending = asyncio.create_task(
            request(
                policy_api,
                "PUT",
                f"groups/{group_id}/members/",
                {"expected_revision": 2, "user_ids": [str(users["viewer"].id)]},
            )
        )
        try:
            await asyncio.wait_for(waiting.wait(), timeout=5)
            assert "oe_n9_access_policy_revision" in locks[0]
            assert not pending.done()
            assert (await stored(factory))[0] == 3
            await changing.commit()
            with pytest.raises(HTTPException):
                module("mutation").pending_policy_revision(changing)
            denied = await asyncio.wait_for(pending, timeout=5)
            assert denied.status_code == 422 and HEADER not in denied.headers
        finally:
            event.remove(engine, "before_cursor_execute", capture)
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
    revision, entries = await stored(factory)
    assert revision == 4 and len(entries) == 4 and entries[-1].action == "update"
    async with factory() as session:
        assert (await session.get(UserGroup, UUID(group_id))).revision == 2
        assert (await session.scalars(select(GroupMember))).all() == []


@pytest.mark.asyncio
async def test_query_counts_for_catalog_and_first_and_later_mutations(policy_api):
    _, factory, _, _ = policy_api
    engine = factory.kw["bind"].sync_engine
    statements = Counter()

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements[statement.split()[0]] += 1

    event.listen(engine, "before_cursor_execute", capture)
    counts = {}
    try:
        requests = [
            ("catalog", "GET", "catalog/", None),
            ("first profile", "POST", "profiles/", body()),
            ("following group", "POST", "groups/", group_body()),
        ]
        for label, method, path, data in requests:
            statements.clear()
            response = await request(policy_api, method, path, data)
            assert response.status_code < 300, response.text
            counts[label] = dict(statements)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    print(f"T15 query counts: {counts}")
    assert counts["catalog"].get("SELECT") == 3
    assert counts["first profile"].get("SELECT") == 5
    assert counts["following group"].get("SELECT") == 3
