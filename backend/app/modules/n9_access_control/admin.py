"""Rehydrate native Admin actors and resolve the server policy namespace."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Role, _resolve_role
from app.modules.n9_access_control.config import get_installation_id
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.provider import PolicyUnavailableError
from app.modules.users.models import User


async def require_native_admin(session: AsyncSession, actor_id: UUID | str, *, lock: bool = False) -> User:
    """Never accept a claimed role; read the active native actor from this DB."""
    try:
        identity = UUID(str(actor_id))
    except (ValueError, TypeError, AttributeError):
        raise policy_error(403, "ADMIN_REQUIRED") from None
    query = select(User).where(User.id == identity).execution_options(populate_existing=True)
    if lock:
        query = query.with_for_update(read=True)
    actor = await session.scalar(query)
    if actor is None or not actor.is_active or actor.deleted_at is not None or _resolve_role(actor.role) != Role.ADMIN:
        raise policy_error(403, "ADMIN_REQUIRED")
    return actor


def installation_namespace() -> UUID:
    """Client bodies/claims do not select the installation-policy namespace."""
    try:
        return get_installation_id()
    except PolicyUnavailableError:
        raise policy_error(503, "POLICY_UNAVAILABLE") from None
