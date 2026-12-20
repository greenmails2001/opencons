"""One savepoint for policy configuration, installation revision and primary audit."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.middleware.request_id import get_request_id
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import PolicyRevision
from app.modules.n9_access_control.policy_audit import PolicyAction, PolicyEntity, PolicySnapshot, write_policy_event

POLICY_REVISION_HEADER = "X-N9-Policy-Revision"
_SESSION_REVISION = "n9_access_control.policy_revision"


@dataclass
class PolicyChange:
    prior_revision: int
    before: PolicySnapshot | None = None
    after: PolicySnapshot | None = None


async def current_policy_revision(session: AsyncSession, namespace: UUID) -> int:
    revision = await session.scalar(select(PolicyRevision.revision).where(PolicyRevision.tenant_id == namespace))
    return 0 if revision is None else revision


async def _lock_revision(session: AsyncSession, namespace: UUID) -> tuple[PolicyRevision, bool]:
    query = (
        select(PolicyRevision)
        .where(PolicyRevision.tenant_id == namespace)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = await session.scalar(query)
    if row is not None:
        return row, False

    row = await session.scalar(
        insert(PolicyRevision)
        .values(tenant_id=namespace, revision=1)
        .on_conflict_do_nothing(index_elements=[PolicyRevision.tenant_id])
        .returning(PolicyRevision)
    )
    if row is not None:
        return row, True
    return (await session.scalars(query)).one(), False


@asynccontextmanager
async def policy_mutation(
    session: AsyncSession, namespace: UUID, actor_id: UUID, entity_type: PolicyEntity, action: PolicyAction
) -> AsyncIterator[PolicyChange]:
    async with session.begin_nested():
        try:
            row, initialized = await _lock_revision(session, namespace)
        except SQLAlchemyError:
            raise policy_error(503, "POLICY_UNAVAILABLE") from None
        change = PolicyChange(prior_revision=0 if initialized else row.revision)
        yield change
        if change.after is None:
            raise policy_error(503, "POLICY_UNAVAILABLE")
        if not initialized:
            row.revision += 1
            try:
                await session.flush()
            except SQLAlchemyError:
                raise policy_error(503, "POLICY_UNAVAILABLE") from None
        revision = row.revision
        await write_policy_event(
            session,
            namespace=namespace,
            actor_id=actor_id,
            entity_type=entity_type,
            action=action,
            policy_revision=revision,
            request_id=get_request_id() or str(uuid4()),
            before=change.before,
            after=change.after,
        )
    session.info[_SESSION_REVISION] = (_caller_transaction(session), revision)


def _caller_transaction(session: AsyncSession):
    native = session.sync_session
    return native.get_nested_transaction() or native.get_transaction()


def pending_policy_revision(session: AsyncSession) -> int:
    """Revision flushed by the last successful mutation in the caller's active transaction."""
    transaction, revision = session.info.get(_SESSION_REVISION, (None, None))
    if transaction is None or transaction is not _caller_transaction(session) or not transaction.is_active:
        raise policy_error(503, "POLICY_UNAVAILABLE")
    return revision
