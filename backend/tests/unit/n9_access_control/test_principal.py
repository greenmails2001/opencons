"""Principal authority from native authentication and owned PostgreSQL."""

import asyncio
import hashlib
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from importlib import import_module
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from asyncpg import InterfaceError, PostgresError
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests._pg import isolated_engine

from app import dependencies
from app.config import get_settings
from app.modules.n9_access_control.models import GroupMember, PolicyRevision, UserGroup, UserPolicy
from app.modules.n9_access_control.provider import Principal as ProviderPrincipal
from app.modules.users.models import APIKey, User, UserSession
from app.modules.users.service import create_access_token

NAMESPACE = UUID("b92377f7-9585-43de-9102-bd852a744972")
OTHER_NAMESPACE = UUID("1fad82eb-f147-418c-ab1b-cf1e586fda67")


@pytest_asyncio.fixture
async def factory(monkeypatch):
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(NAMESPACE))
    monkeypatch.setattr(get_settings(), "jwt_secret", token_urlsafe(48))
    async with isolated_engine() as engine:
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(dependencies, "async_session_factory", session_factory)
        yield session_factory


def principal_module():
    try:
        return import_module("app.modules.n9_access_control.principal")
    except ModuleNotFoundError as exc:
        if exc.name != "app.modules.n9_access_control.principal":
            raise
        pytest.fail("T16 authoritative principal factory is missing", pytrace=False)


async def add_user(factory, role="editor"):
    async with factory.begin() as session:
        user = User(email=f"principal-{uuid4()}@example.test", hashed_password="fixture", role=role)
        session.add(user)
    return user


async def authenticate_jwt(credentials):
    return await dependencies.get_current_user_payload(credentials, get_settings())


def bearer(user, *, claims=None, sid=None):
    return HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=create_access_token(user, get_settings(), extra_claims=claims, sid=sid)
    )


async def resolve_jwt(session, authenticated):
    module = principal_module()
    subject = module.VerifiedJwtSubject(
        user_id=UUID(authenticated["sub"]), issued_at=authenticated.get("iat"), session_id=authenticated.get("sid")
    )
    return await module.resolve_principal(session, subject)


async def add_policy(factory, user_id, *, mode="MANAGED", revision=2, policy_revision=7, namespace=NAMESPACE):
    async with factory.begin() as session:
        session.add(UserPolicy(user_id=user_id, tenant_id=namespace, mode=mode, revision=revision))
        if policy_revision is not None:
            session.add(PolicyRevision(tenant_id=namespace, revision=policy_revision))


@pytest.mark.asyncio
async def test_signed_jwt_policy_claims_cannot_replace_persisted_managed_state(factory):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    credentials = bearer(
        user,
        claims={
            "role": "admin",
            "permissions": ["users.manage"],
            "tenant_id": str(OTHER_NAMESPACE),
            "auth_mode": "LEGACY",
            "key_scopes": ["users.manage"],
            "policy_revision": 199,
        },
    )
    authenticated = await authenticate_jwt(credentials)
    async with factory() as session:
        principal = await resolve_jwt(session, authenticated)
    assert isinstance(principal, ProviderPrincipal)
    assert principal.user_id == str(user.id)
    assert principal.native_role == "editor"
    assert principal.tenant_id == str(NAMESPACE)
    assert principal.auth_mode == "MANAGED"
    assert principal.key_scopes is None
    assert principal.policy_revision == 7
    with pytest.raises(FrozenInstanceError):
        principal.auth_mode = "LEGACY"


@pytest.mark.asyncio
async def test_cached_user_mode_and_counter_cannot_hide_concurrent_commits(factory):
    user = await add_user(factory, "manager")
    await add_policy(factory, user.id, mode="LEGACY")
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as reader:
        cached_user = await reader.get(User, user.id)
        cached_policy = await reader.scalar(select(UserPolicy))
        cached_revision = await reader.scalar(select(PolicyRevision))
        assert (cached_user.role, cached_policy.mode, cached_revision.revision) == ("manager", "LEGACY", 7)
        before = await resolve_jwt(reader, authenticated)
        async with factory.begin() as writer:
            await writer.execute(update(User).where(User.id == user.id).values(role="field_worker"))
            await writer.execute(
                update(UserPolicy).where(UserPolicy.user_id == user.id).values(mode="MANAGED", revision=3)
            )
            await writer.execute(update(PolicyRevision).where(PolicyRevision.tenant_id == NAMESPACE).values(revision=8))
        after = await resolve_jwt(reader, authenticated)
    assert (before.native_role, before.auth_mode, before.policy_revision) == ("manager", "LEGACY", 7)
    assert (after.native_role, after.auth_mode, after.policy_revision) == ("field_worker", "MANAGED", 8)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["inactive", "erased", "deleted"])
async def test_user_is_revalidated_after_native_authentication(factory, change):
    user = await add_user(factory)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory.begin() as writer:
        if change == "deleted":
            await writer.execute(delete(User).where(User.id == user.id))
        else:
            values = {"is_active": False} if change == "inactive" else {"deleted_at": datetime.now(UTC)}
            await writer.execute(update(User).where(User.id == user.id).values(**values))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["password", "session"])
async def test_jwt_invalidated_after_native_authentication_is_rejected(factory, change):
    user = await add_user(factory)
    sid = uuid4().hex
    async with factory.begin() as writer:
        writer.add(UserSession(sid=sid, user_id=user.id, expires_at=datetime.now(UTC) + timedelta(days=1)))
    credentials = bearer(user, sid=sid)
    authenticated = await authenticate_jwt(credentials)
    async with factory.begin() as writer:
        if change == "password":
            watermark = datetime.fromtimestamp(authenticated["iat"] + 2, UTC)
            await writer.execute(update(User).where(User.id == user.id).values(password_changed_at=watermark))
        else:
            await writer.execute(update(UserSession).where(UserSession.sid == sid).values(revoked_at=datetime.now(UTC)))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    with pytest.raises(HTTPException) as native_denied:
        await authenticate_jwt(credentials)
    assert denied.value.status_code == native_denied.value.status_code == 401
    assert denied.value.detail == native_denied.value.detail


@pytest.mark.asyncio
async def test_no_policy_and_zero_counter_are_legacy_for_native_field_role(factory):
    user = await add_user(factory, "site_foreman")
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        principal = await resolve_jwt(session, authenticated)
    assert (principal.native_role, principal.auth_mode, principal.policy_revision) == ("site_foreman", "LEGACY", 0)


@pytest.mark.asyncio
async def test_disabled_group_without_profiles_does_not_erase_managed_mode(factory):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    async with factory.begin() as writer:
        group = UserGroup(
            tenant_id=NAMESPACE, name="No eligible profiles", active=False, scope_mode="NATIVE_ACCESSIBLE"
        )
        writer.add(group)
        await writer.flush()
        writer.add(GroupMember(tenant_id=NAMESPACE, group_id=group.id, user_id=user.id))
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        principal = await resolve_jwt(session, authenticated)
    assert principal.auth_mode == "MANAGED"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "owner", "superuser"])
async def test_native_admin_can_resolve_without_extension_installation_or_tables(factory, monkeypatch, role):
    user = await add_user(factory, role)
    authenticated = await authenticate_jwt(bearer(user))
    monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    async with factory.begin() as session:
        await session.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO unavailable_user_policy"))
        await session.execute(text("ALTER TABLE oe_n9_access_policy_revision RENAME TO unavailable_policy_revision"))
        principal = await resolve_jwt(session, authenticated)
    assert isinstance(principal, principal_module().NativeAdminPrincipal)
    assert (principal.native_role, principal.auth_mode) == ("admin", "NATIVE_ADMIN")
    assert principal.key_scopes is None


@pytest.mark.asyncio
@pytest.mark.parametrize("installation", [None, "invalid", str(OTHER_NAMESPACE)])
async def test_bad_or_wrong_namespace_cannot_convert_managed_to_legacy(factory, monkeypatch, installation):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    if installation is None:
        monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    else:
        monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", installation)
        await add_policy(factory, user.id, mode="LEGACY", namespace=OTHER_NAMESPACE)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503


@pytest.mark.asyncio
async def test_foreign_managed_policy_cannot_be_read_as_absent(factory, monkeypatch):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    monkeypatch.setenv("N9_ACCESS_INSTALLATION_ID", str(OTHER_NAMESPACE))
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503


@pytest.mark.asyncio
async def test_installation_bound_legacy_principal_requires_config(factory, monkeypatch):
    user = await add_user(factory)
    await add_policy(factory, user.id, mode="LEGACY")
    monkeypatch.delenv("N9_ACCESS_INSTALLATION_ID")
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503


@pytest.mark.asyncio
async def test_principal_read_does_not_flush_pending_policy_or_native_role(factory):
    user = await add_user(factory)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        current = await session.get(User, user.id)
        current.role = "admin"
        policy = UserPolicy(user_id=user.id, tenant_id=NAMESPACE, mode="MANAGED", revision=1)
        counter = PolicyRevision(tenant_id=NAMESPACE, revision=1)
        session.add_all([policy, counter])
        principal = await resolve_jwt(session, authenticated)
        assert current in session.dirty
        assert policy in session.new
        assert counter in session.new
    assert (principal.native_role, principal.auth_mode, principal.policy_revision) == ("editor", "LEGACY", 0)


@pytest.mark.asyncio
async def test_bare_subject_id_cannot_be_resolved_as_authenticated(factory):
    user = await add_user(factory)
    async with factory() as session:
        with pytest.raises(TypeError):
            await principal_module().resolve_principal(session, user.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("policy_revision", [None, 1])
async def test_missing_or_older_installation_counter_is_unavailable_for_managed(factory, policy_revision):
    user = await add_user(factory)
    await add_policy(factory, user.id, policy_revision=policy_revision)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503


@pytest.mark.asyncio
async def test_missing_policy_schema_returns_503_even_without_explicit_mode(factory):
    user = await add_user(factory)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory.begin() as writer:
        await writer.execute(text("ALTER TABLE oe_n9_access_user_policy RENAME TO unavailable_user_policy"))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503
    assert denied.value.detail["code"] == "POLICY_UNAVAILABLE"


@pytest.mark.asyncio
@pytest.mark.parametrize("namespace", [None, str(NAMESPACE).upper()])
async def test_readable_policy_schema_drift_never_becomes_legacy(factory, namespace):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory.begin() as writer:
        # Deliberate drift in this owned clone, without weakening the actual
        # model/migration. A malformed persisted Managed row still must deny.
        await writer.execute(text("ALTER TABLE oe_n9_access_user_policy ALTER COLUMN tenant_id DROP NOT NULL"))
        await writer.execute(
            text(
                "ALTER TABLE oe_n9_access_user_policy DROP CONSTRAINT ck_oe_n9_access_user_policy_ck_n9_user_policy_namespace"
            )
        )
        await writer.execute(
            text("UPDATE oe_n9_access_user_policy SET tenant_id=:namespace WHERE user_id=:user_id"),
            {"namespace": namespace, "user_id": str(user.id)},
        )
    async with factory() as reader:
        with pytest.raises(HTTPException) as unavailable:
            await resolve_jwt(reader, authenticated)
    assert unavailable.value.status_code == 503
    assert unavailable.value.detail["code"] == "POLICY_UNAVAILABLE"


@pytest.mark.asyncio
async def test_readable_counter_schema_drift_is_not_an_absent_counter(factory):
    user = await add_user(factory)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory.begin() as writer:
        writer.add(PolicyRevision(tenant_id=NAMESPACE, revision=1))
    async with factory.begin() as writer:
        await writer.execute(text("ALTER TABLE oe_n9_access_policy_revision ALTER COLUMN revision DROP NOT NULL"))
        await writer.execute(text("UPDATE oe_n9_access_policy_revision SET revision=NULL"))
    async with factory() as reader:
        with pytest.raises(HTTPException) as unavailable:
            await resolve_jwt(reader, authenticated)
    assert unavailable.value.status_code == 503
    assert unavailable.value.detail["code"] == "POLICY_UNAVAILABLE"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [ConnectionRefusedError, TimeoutError, PostgresError, InterfaceError])
async def test_connection_failure_after_native_authentication_returns_unavailable(factory, failure):
    user = await add_user(factory)
    await add_policy(factory, user.id)
    authenticated = await authenticate_jwt(bearer(user))

    async def fail_connect():
        raise failure("owned test connection failure")

    # The creator deterministically refuses before opening any socket. Native
    # authentication above used the real disposable PostgreSQL instance.
    unavailable_engine = create_async_engine("postgresql+asyncpg://", async_creator=fail_connect)
    try:
        async with async_sessionmaker(unavailable_engine)() as reader:
            with pytest.raises(HTTPException) as unavailable:
                await resolve_jwt(reader, authenticated)
        assert unavailable.value.status_code == 503
        assert unavailable.value.detail["code"] == "POLICY_UNAVAILABLE"
    finally:
        await unavailable_engine.dispose()


@pytest.mark.asyncio
async def test_unknown_native_role_cannot_produce_principal(factory):
    user = await add_user(factory, "unknown-role")
    await add_policy(factory, user.id)
    authenticated = await authenticate_jwt(bearer(user))
    async with factory() as session:
        with pytest.raises(HTTPException) as denied:
            await resolve_jwt(session, authenticated)
    assert denied.value.status_code == 503


async def authenticate_key(factory, user_id, scopes):
    secret = token_urlsafe(32)
    async with factory.begin() as writer:
        writer.add(
            APIKey(
                user_id=user_id,
                name="Principal fixture",
                key_hash=hashlib.sha256(secret.encode()).hexdigest(),
                key_prefix=secret[:8],
                permissions=scopes,
            )
        )
    request = Request({"type": "http", "headers": [(b"x-api-key", secret.encode())], "client": ("127.0.0.1", 1234)})
    return await dependencies.resolve_api_key_principal(request)


@pytest.mark.asyncio
async def test_concurrent_native_key_owners_keep_distinct_live_roles_and_immutable_key_caps(factory):
    owner = await add_user(factory, "owner")
    managed = await add_user(factory, "manager")
    await add_policy(factory, managed.id)
    admin_key = await authenticate_key(factory, owner.id, ["boq.read"])
    empty_key = await authenticate_key(factory, managed.id, [])
    async with factory.begin() as writer:
        await writer.execute(
            update(User).where(User.id == managed.id).values(role="viewer", password_changed_at=datetime.now(UTC))
        )

    async def resolve(key):
        async with factory() as session:
            return await principal_module().resolve_principal(session, key)

    admin, principal = await asyncio.gather(resolve(admin_key), resolve(empty_key))
    admin_key.scopes.append("boq.update")
    empty_key.scopes.append("boq.update")
    assert (admin.user_id, admin.native_role, admin.auth_mode) == (str(owner.id), "admin", "NATIVE_ADMIN")
    assert (principal.user_id, principal.native_role, principal.auth_mode) == (str(managed.id), "viewer", "MANAGED")
    assert admin.key_scopes == ("boq.read",)
    assert principal.key_scopes == ()
    assert not dependencies.key_scopes_allow(admin.key_scopes, "boq.update")
    assert dependencies.key_scopes_allow(principal.key_scopes, "boq.read")
    assert not dependencies.key_scopes_allow(principal.key_scopes, "boq.read", require_declared=True)
