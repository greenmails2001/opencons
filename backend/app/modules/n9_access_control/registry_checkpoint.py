"""Explicit native registry approval backed by durable mutation markers."""

import hashlib
import json
import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit, permissions
from app.core.registry_guard import lock_registry
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.models import PolicyRevision, registry_state
from app.modules.n9_access_control.mutation import _lock_revision, current_policy_revision
from app.modules.n9_access_control.provider import PolicyUnavailableError

_ENTITY = "n9_registry_checkpoint"


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def registry_fingerprint(registry=None) -> str:
    registry = registry if registry is not None else permissions.permission_registry
    return _digest(
        {
            "permissions": registry.list_all(),
            "modules": {name: sorted(keys) for name, keys in registry.list_modules().items()},
            "rank": {role.value: rank for role, rank in permissions.ROLE_HIERARCHY.items()},
            "aliases": {alias: role.value for alias, role in permissions.ROLE_ALIASES.items()},
        }
    )


async def native_marker(session: AsyncSession) -> str:
    marker = await session.scalar(select(registry_state.c.marker).where(registry_state.c.slot == 1))
    return marker if marker is not None else _digest(None)


async def checkpoint_status(session: AsyncSession, actor_id: UUID):
    await require_native_admin(session, actor_id)
    await lock_registry(session, shared=True)
    namespace = installation_namespace()
    return {
        "fingerprint": registry_fingerprint(),
        "native_marker": await native_marker(session),
        "policy_revision": await current_policy_revision(session, namespace),
    }


async def approve_checkpoint(
    session: AsyncSession, *, actor_id: UUID, expected_revision: int, fingerprint: str, marker: str
):
    await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    async with session.begin_nested():
        await lock_registry(session)
        row, initialized = await _lock_revision(session, namespace)
        actor = await require_native_admin(session, actor_id, lock=True)
        if (0 if initialized else row.revision) != expected_revision:
            raise policy_error(409, "REVISION_CONFLICT")
        if fingerprint != registry_fingerprint() or marker != await native_marker(session):
            raise policy_error(409, "REVISION_CONFLICT")
        if not initialized:
            row.revision += 1
        await session.flush()
        state = {
            "fingerprint": fingerprint,
            "native_marker": marker,
            "policy_revision": row.revision,
        }
        statement = insert(registry_state).values(
            slot=1,
            marker=marker,
            namespace=namespace,
            approved_marker=marker,
            fingerprint=fingerprint,
            approved_revision=row.revision,
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[registry_state.c.slot],
                set_={
                    "namespace": namespace,
                    "approved_marker": marker,
                    "fingerprint": fingerprint,
                    "approved_revision": row.revision,
                },
            )
        )
        await audit.audit_log(
            session,
            action="approve",
            entity_type=_ENTITY,
            entity_id=str(namespace),
            user_id=str(actor.id),
            details=state,
        )
        return state


async def require_checkpoint(session: AsyncSession, namespace: UUID) -> str:
    # Shared lock keeps native writers behind protected transactions. It does not
    # make detached workers adopt the edited process's in-memory registry.
    await lock_registry(session, shared=True)
    # All policy mutation paths lock this installation row before changing their objects.
    revision = await session.scalar(
        select(PolicyRevision.revision).where(PolicyRevision.tenant_id == namespace).with_for_update(read=True)
    )
    state = (await session.execute(select(registry_state).where(registry_state.c.slot == 1))).mappings().one_or_none()
    fingerprint = registry_fingerprint()
    if (
        state is None
        or state["namespace"] != namespace
        or state["approved_revision"] is None
        or not 1 <= state["approved_revision"] <= (revision or 0)
        or state["fingerprint"] != fingerprint
        or state["approved_marker"] != state["marker"]
        or not isinstance(state["marker"], str)
        or re.fullmatch(r"[0-9a-f]{64}", state["marker"]) is None
    ):
        raise PolicyUnavailableError
    return fingerprint
