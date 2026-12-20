"""Protected snapshots stored in the strict native primary audit log."""

import base64
import binascii
import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, ValidationError, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings, jwt_secret_is_known_weak, jwt_secret_is_too_short
from app.core import audit, crypto
from app.core.audit_log import AuditContext, get_audit_context, reset_audit_context, set_audit_context
from app.modules.n9_access_control.admin import installation_namespace, require_native_admin
from app.modules.n9_access_control.errors import policy_error
from app.modules.n9_access_control.schemas import (
    GroupCapSelection,
    GroupView,
    PolicyDTO,
    ProfileView,
    Revision,
    ScopeSelection,
    UserModeView,
)

PolicyEntity = Literal["n9_access_profile", "n9_access_group", "n9_access_user_policy"]
PolicyAction = Literal["create", "update", "deactivate", "clone", "replace_profiles", "replace_members"]
RequestID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class MemberSnapshot(PolicyDTO):
    user_id: UUID
    active: bool


class GroupSnapshot(PolicyDTO):
    group: GroupView
    inactive_profile_ids: list[UUID]
    members: list[MemberSnapshot]
    scopes: list[ScopeSelection] = Field(default_factory=list)
    caps: GroupCapSelection = Field(default_factory=GroupCapSelection)


PolicySnapshot = ProfileView | GroupSnapshot | UserModeView


class PolicyAuditEvent(PolicyDTO):
    version: Literal[1]
    namespace: UUID
    entity_type: PolicyEntity
    entity_id: UUID
    actor_id: UUID
    action: PolicyAction
    object_revision: Revision
    policy_revision: Revision
    request_id: RequestID
    before: PolicySnapshot | None
    after: PolicySnapshot

    @model_validator(mode="after")
    def validate_snapshots(self):
        profile = self.entity_type == "n9_access_profile"
        user_policy = self.entity_type == "n9_access_user_policy"
        snapshot_type = ProfileView if profile else UserModeView if user_policy else GroupSnapshot
        creation = self.action in {"create", "clone"}
        if (
            (self.action == "clone" and not profile)
            or (self.action in {"replace_profiles", "replace_members"} and self.entity_type != "n9_access_group")
            or (user_policy and self.action not in {"create", "update"})
            or (self.before is None) != creation
        ):
            raise ValueError("Policy action does not match its snapshots")
        for snapshot, revision in [(self.before, self.object_revision - 1), (self.after, self.object_revision)]:
            if snapshot is None:
                if revision != 0:
                    raise ValueError("New policy object must begin at revision one")
                continue
            if not isinstance(snapshot, snapshot_type):
                raise ValueError("Policy snapshot does not match its entity type")
            state = snapshot.group if isinstance(snapshot, GroupSnapshot) else snapshot
            if state.id != self.entity_id or state.revision != revision or revision < 1:
                raise ValueError("Policy snapshot does not match its entity revision")
        return self


def _require_safe_keys() -> None:
    settings = get_settings()
    previous = [secret.strip() for secret in (settings.jwt_previous_secrets or "").split(",") if secret.strip()]
    if any(
        jwt_secret_is_known_weak(secret) or jwt_secret_is_too_short(secret)
        for secret in [settings.jwt_secret, *previous]
    ):
        raise policy_error(503, "POLICY_UNAVAILABLE")


def _require_fernet(token: object) -> str:
    # Prefix excludes the native plaintext fallback. Canonical encoding and the
    # Fernet frame are checked before native authenticated decryption.
    if isinstance(token, str) and crypto.is_encrypted(token):
        try:
            frame = base64.b64decode(token, altchars=b"-_", validate=True)
            if (
                len(frame) >= 73
                and frame[0] == 0x80
                and (len(frame) - 57) % 16 == 0
                and base64.urlsafe_b64encode(frame).decode("ascii") == token
            ):
                return token
        except (ValueError, binascii.Error):
            pass
    raise policy_error(503, "POLICY_UNAVAILABLE")


async def write_policy_event(
    session: AsyncSession,
    *,
    namespace: UUID,
    actor_id: UUID,
    entity_type: PolicyEntity,
    action: PolicyAction,
    policy_revision: int,
    request_id: str,
    before: PolicySnapshot | None,
    after: PolicySnapshot,
) -> None:
    _require_safe_keys()
    state = after.group if isinstance(after, GroupSnapshot) else after
    event = PolicyAuditEvent(
        version=1,
        namespace=namespace,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=state.id,
        action=action,
        object_revision=state.revision,
        policy_revision=policy_revision,
        request_id=request_id,
        before=before,
        after=after,
    )
    try:
        plaintext = json.dumps(event.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        token = _require_fernet(crypto.encrypt_secret(plaintext))
        current = get_audit_context()
        context_token = set_audit_context(
            AuditContext(
                actor_id=str(event.actor_id),
                tenant_id=current.tenant_id if current is not None else None,
                request_id=event.request_id,
            )
        )
        try:
            await audit.audit_log(
                session,
                action=event.action,
                entity_type=event.entity_type,
                entity_id=str(event.entity_id),
                user_id=str(event.actor_id),
                details={
                    "namespace": str(event.namespace),
                    "object_revision": event.object_revision,
                    "policy_revision": event.policy_revision,
                    "request_id": event.request_id,
                    "snapshot": token,
                },
            )
        finally:
            reset_audit_context(context_token)
    except Exception:
        raise policy_error(503, "POLICY_UNAVAILABLE") from None


async def get_policy_history(session: AsyncSession, *, actor_id: UUID, event_id: UUID) -> PolicyAuditEvent:
    await require_native_admin(session, actor_id)
    namespace = installation_namespace()
    entry = await session.scalar(
        select(audit.AuditEntry)
        .where(
            audit.AuditEntry.id == event_id,
            audit.AuditEntry.entity_type.in_(("n9_access_profile", "n9_access_group", "n9_access_user_policy")),
            audit.AuditEntry.details["namespace"].as_string() == str(namespace),
        )
        .execution_options(populate_existing=True)
    )
    if entry is None:
        raise policy_error(404, "NOT_FOUND")
    _require_safe_keys()
    token = _require_fernet(entry.details.get("snapshot"))
    try:
        plaintext = crypto.decrypt_secret(token)
        if plaintext is None:
            raise policy_error(503, "POLICY_UNAVAILABLE")
        event = PolicyAuditEvent.model_validate_json(plaintext, strict=True)
    except (ValidationError, ValueError):
        raise policy_error(503, "POLICY_UNAVAILABLE") from None
    expected = {
        "namespace": str(event.namespace),
        "object_revision": event.object_revision,
        "policy_revision": event.policy_revision,
        "request_id": event.request_id,
        "snapshot": token,
    }
    if (
        event.namespace != namespace
        or event.actor_id != entry.user_id
        or str(event.entity_id) != entry.entity_id
        or event.entity_type != entry.entity_type
        or event.action != entry.action
        or entry.details != expected
        or type(entry.details["object_revision"]) is not int
        or type(entry.details["policy_revision"]) is not int
    ):
        raise policy_error(503, "POLICY_UNAVAILABLE")
    return event
