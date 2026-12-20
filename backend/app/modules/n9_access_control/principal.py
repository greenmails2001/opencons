"""Read request authority from native authentication and the local installation."""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from asyncpg import InterfaceError, PostgresError
from fastapi import HTTPException
from sqlalchemy import String, cast, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.managed_permission import ApiKeyFacts
from app.core.permissions import Role, _resolve_role
from app.dependencies import ApiKeyPrincipal, reject_revoked_session, reject_token_issued_before_password_change
from app.modules.n9_access_control.config import get_installation_id
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import PolicyRevision, UserPolicy
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.n9_access_control.provider import Principal as ProviderPrincipal
from app.modules.users.models import User


@dataclass(frozen=True, kw_only=True)
class VerifiedJwtSubject:
    """Identity and timing facts supplied by a successful native JWT door.

    The native door owns signature, token type and expiration verification.
    Construct this only from its authenticated result, keeping its iat/sid
    even when absent on a legacy credential. The DTO itself proves no identity.
    """

    user_id: UUID
    issued_at: int | float | None
    session_id: str | None


@dataclass(frozen=True)
class Principal(ProviderPrincipal):
    """Installation-bound request subject for Legacy or Managed processing."""

    user_id: str
    native_role: str
    tenant_id: str
    auth_mode: Literal["LEGACY", "MANAGED"]
    key_scopes: tuple[str, ...] | None
    policy_revision: int


@dataclass(frozen=True)
class NativeAdminPrincipal:
    """Native authority with its verified key cap and no installation policy."""

    user_id: str
    key_scopes: tuple[str, ...] | None
    native_role: Literal["admin"] = field(init=False, default="admin")
    auth_mode: Literal["NATIVE_ADMIN"] = field(init=False, default="NATIVE_ADMIN")


async def resolve_principal(
    session: AsyncSession, subject: VerifiedJwtSubject | ApiKeyPrincipal | ApiKeyFacts
) -> Principal | NativeAdminPrincipal:
    """Resolve before policy writes using the caller's request session.

    Native JWT watermark and session revocation are rechecked here. API key
    validation belongs to its native door and supplies an owner and key scopes.
    Native Admin callers still require the native key scope check when using a key.

    An installation-bound principal requires valid configuration even for Legacy.
    Native admission must independently establish persisted mode before continuing
    without optional policy assembly. Factory failures always propagate.
    """
    if isinstance(subject, VerifiedJwtSubject):
        user_id, key_scopes = subject.user_id, None
    elif isinstance(subject, ApiKeyFacts):
        user_id, key_scopes = subject.user_id, subject.key_scopes
    elif isinstance(subject, ApiKeyPrincipal):
        user_id, key_scopes = subject.user.id, tuple(subject.scopes)
    else:
        raise TypeError("A native authenticated credential is required")

    user_query = select(User.role, User.password_changed_at).where(
        User.id == user_id, User.is_active.is_(True), User.deleted_at.is_(None)
    )
    try:
        # Reading mapped columns bypasses stale ORM objects. Disable autoflush
        # so this read cannot persist pending changes to authority.
        with session.no_autoflush:
            native = (await session.execute(user_query)).one_or_none()
            if native is None:
                raise HTTPException(status_code=401, detail="User not found or inactive")
            if isinstance(subject, VerifiedJwtSubject):
                reject_token_issued_before_password_change(subject.issued_at, native.password_changed_at)
                await reject_revoked_session(session, subject.session_id, user_id)
            if _resolve_role(native.role) is Role.ADMIN:
                return NativeAdminPrincipal(str(user_id), key_scopes)

            installation_id = get_installation_id()
            # Join all of this user's policy rows. A foreign or duplicate row
            # under a different installation is an inconsistency, not absence.
            policy_query = (
                user_query.add_columns(
                    UserPolicy.id.is_not(None).label("policy_present"),
                    cast(UserPolicy.tenant_id, String).label("policy_namespace"),
                    UserPolicy.mode,
                    UserPolicy.revision.label("user_revision"),
                    PolicyRevision.id.is_not(None).label("counter_present"),
                    PolicyRevision.revision.label("installation_revision"),
                )
                .outerjoin_from(User, UserPolicy, UserPolicy.user_id == User.id)
                .outerjoin_from(User, PolicyRevision, PolicyRevision.tenant_id == installation_id)
            )
            live = (await session.execute(policy_query)).one_or_none()
    except (SQLAlchemyError, PolicyUnavailableError, OSError, PostgresError, InterfaceError):
        raise policy_error(503, "POLICY_UNAVAILABLE") from None

    if live is None:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    # Use authority from the same statement as the policy and revision.
    if isinstance(subject, VerifiedJwtSubject):
        reject_token_issued_before_password_change(subject.issued_at, live.password_changed_at)
    native_role = _resolve_role(live.role)
    if native_role is Role.ADMIN:
        return NativeAdminPrincipal(str(user_id), key_scopes)
    if native_role is None or (
        live.counter_present and (type(live.installation_revision) is not int or live.installation_revision < 1)
    ):
        raise policy_error(503, "POLICY_UNAVAILABLE")

    revision = live.installation_revision or 0
    mode: Literal["LEGACY", "MANAGED"] = "LEGACY"
    if live.policy_present:
        if (
            live.policy_namespace != str(installation_id)
            or live.mode not in ("LEGACY", "MANAGED")
            or type(live.user_revision) is not int
            or not 1 <= live.user_revision <= revision
        ):
            raise policy_error(503, "POLICY_UNAVAILABLE")
        if live.mode == "MANAGED":
            mode = "MANAGED"

    return Principal(str(user_id), native_role.value, str(installation_id), mode, key_scopes, revision)
