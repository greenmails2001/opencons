"""Admission from verified native credential facts, independent of optional provider availability."""

import logging
import os
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import permissions

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class JwtFacts:
    """Facts established by the successful native bearer door."""

    user_id: UUID
    native_role: str
    issued_at: float | int | None
    session_id: str | None
    native_permissions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ApiKeyFacts:
    """Owner and narrowing scopes copied by the successful native key door."""

    user_id: UUID
    native_role: str
    key_scopes: tuple[str, ...]


class VerifiedJwtPayload(dict[str, Any]):
    """Retain normal native mapping and JSON behavior for existing consumers."""

    __slots__ = ("_facts",)

    def __init__(self, payload: dict[str, Any], facts: JwtFacts):
        super().__init__(payload, role=facts.native_role, permissions=list(facts.native_permissions))
        self._facts = facts

    @property
    def facts(self) -> JwtFacts:
        return self._facts


def parse_subject(value: object) -> UUID:
    if not isinstance(value, str):
        raise HTTPException(401, "Invalid token subject")
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(401, "Invalid token subject") from None


# This projection must be available even when the optional extension cannot import.
# Read every row for this native identity: a foreign row must never look like absence.
_MODE = text("""
    SELECT p.tenant_id, p.mode, p.revision AS user_revision, r.revision
    FROM oe_n9_access_user_policy p
    LEFT JOIN oe_n9_access_policy_revision r ON r.tenant_id = p.tenant_id
    WHERE p.user_id = :user_id
""")


def _managed_provider():
    from app.modules.n9_access_control.permission_gate import authorize_managed

    return authorize_managed


async def _managed_policy_revision(session: AsyncSession, user_id: UUID) -> int | None:
    row = (await session.execute(_MODE, {"user_id": str(user_id)})).one_or_none()
    if row is None:
        return None
    namespace = UUID(row.tenant_id)
    if (
        str(namespace) != row.tenant_id
        or namespace.int == 0
        or row.tenant_id != os.environ.get("N9_ACCESS_INSTALLATION_ID")
        or row.mode not in ("LEGACY", "MANAGED")
        or type(row.user_revision) is not int
        or type(row.revision) is not int
        or not 1 <= row.user_revision <= row.revision
    ):
        raise ValueError("Inconsistent policy mode")
    return row.revision if row.mode == "MANAGED" else None


async def _has_managed_policy(session: AsyncSession, user_id: UUID) -> bool:
    return await _managed_policy_revision(session, user_id) is not None


async def managed_self_service_revision(session: AsyncSession, user_id: UUID, native_role: str) -> int | None:
    if permissions._resolve_role(native_role) is permissions.Role.ADMIN:
        return None
    try:
        with session.no_autoflush:
            return await _managed_policy_revision(session, user_id)
    except Exception:
        logger.exception("Unable to verify access policy metadata")
        raise HTTPException(503, "Access policy is unavailable") from None


async def guard_native_admin_promotion(session: AsyncSession, user_id: UUID, target_role: str) -> None:
    """Serialize existing-account promotion with policy mode changes."""
    if permissions._resolve_role(target_role) is not permissions.Role.ADMIN:
        return

    from app.modules.users.models import User

    try:
        with session.no_autoflush:
            role = await session.scalar(select(User.role).where(User.id == user_id).with_for_update())
            if role is None:
                raise HTTPException(404, "User not found")
            if permissions._resolve_role(role) is permissions.Role.ADMIN:
                return
            managed = await _has_managed_policy(session, user_id)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unable to verify policy for native Admin promotion")
        raise HTTPException(503, "Access policy is unavailable") from None
    if managed:
        raise HTTPException(409, "Leave Managed mode before assigning the native Admin role")


async def guard_managed_http_admission(
    session: AsyncSession, subject: JwtFacts | ApiKeyFacts, *, admit_self_service: bool = False
) -> None:
    """Keep serving admission closed outside reviewed self-service operations."""
    if permissions._resolve_role(subject.native_role) is permissions.Role.ADMIN:
        return
    try:
        with session.no_autoflush:
            managed = await _has_managed_policy(session, subject.user_id)
    except Exception:
        logger.exception("Unable to verify policy for HTTP admission")
        raise HTTPException(503, "Access policy is unavailable") from None
    if managed and not admit_self_service:
        raise HTTPException(403, "Managed operation is not admitted")


async def guard_live_actor_admission(session: AsyncSession, user_id: UUID | str, *, key: str | None = None) -> None:
    """Recheck admission for a server-bound actor before deferred work."""
    from app.modules.users.models import User

    try:
        identity = UUID(str(user_id))
        user = await session.get(User, identity, populate_existing=True)
    except Exception:
        logger.exception("Unable to verify deferred actor")
        raise HTTPException(503, "Access policy is unavailable") from None
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(403, "Actor unavailable")
    await guard_managed_http_admission(session, JwtFacts(user.id, user.role, None, None, ()))
    if key is not None and not permissions.permission_registry.role_has_permission(user.role, key):
        raise HTTPException(403, f"Missing permission: {key}")


async def restrict_verified_permission(
    session: AsyncSession, subject: JwtFacts | ApiKeyFacts, request: Request | None, key: str
) -> bool:
    """True completes Managed authorization. False continues the original native gate."""
    if permissions._resolve_role(subject.native_role) is permissions.Role.ADMIN:
        return False
    try:
        with session.no_autoflush:
            if not await _has_managed_policy(session, subject.user_id):
                return False
            provider = _managed_provider()
            if not permissions.permission_registry.role_has_permission(subject.native_role, key):
                raise HTTPException(403, f"Missing permission: {key}")
            if await provider(session, subject, request, key) is not True:
                raise ValueError("Invalid provider response")
            if request is not None:
                if not hasattr(request.state, "n9_managed_checks"):
                    request.state.n9_managed_checks = set()
                request.state.n9_managed_checks.add((request.scope.get("endpoint"), key))
            return True
    except HTTPException as exc:
        if exc.status_code in (401, 403, 404, 503):
            raise
        raise HTTPException(503, "Access policy is unavailable") from None
    except Exception:
        logger.exception("Unable to authorize verified user against installation policy")
        raise HTTPException(503, "Access policy is unavailable") from None


def managed_permission_checked(request: Request, key: str) -> bool:
    return (request.scope.get("endpoint"), key) in getattr(request.state, "n9_managed_checks", ())


def managed_resource_filter(request: Request, key: str) -> frozenset[str] | None:
    """Read the request-bound collection selection established by the permission gate."""
    binding = (request.scope.get("endpoint"), key)
    filters = getattr(request.state, "n9_resource_filters", {})
    selected = filters.get(binding)
    if managed_permission_checked(request, key) and not isinstance(selected, frozenset):
        raise HTTPException(503, "Managed resource filter is unavailable")
    return selected
