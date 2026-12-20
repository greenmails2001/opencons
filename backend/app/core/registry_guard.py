"""Transaction lock shared by native permission matrix writers and Managed checks."""

from hashlib import sha256
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# Dedicated PostgreSQL transaction advisory lock, independent of process state.
_LOCK_KEY = 904202624


async def lock_registry(session: AsyncSession, *, shared: bool = False) -> None:
    if shared:
        await session.execute(text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": _LOCK_KEY})
    else:
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})


async def record_registry_mutation(session: AsyncSession) -> None:
    """Invalidate the approved state transactionally, independently of audit retention."""
    if await session.scalar(text("SELECT to_regclass('oe_n9_access_registry_state')")) is None:
        # Native Admin continues to operate on installations without N9.
        return
    await session.execute(
        text(
            "INSERT INTO oe_n9_access_registry_state (slot, marker) VALUES (1, :marker) "
            "ON CONFLICT (slot) DO UPDATE SET marker = EXCLUDED.marker"
        ),
        {"marker": sha256(uuid4().bytes).hexdigest()},
    )
