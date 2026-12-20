"""Typed deny-only extension boundary; this module is not a policy engine.

Principal/resource protocols describe trusted server-owned inputs. Authentication,
DB hydration, policy evaluation and route admission belong to subsequent tasks.
A consumer must preserve native authorization and treat provider failure as a
refusal, never as permission to fall back to a native role or token grant.
"""

from typing import Protocol, runtime_checkable


@runtime_checkable
class Principal(Protocol):
    """Authenticated server-side subject, not unverified JWT claims."""

    user_id: str
    native_role: str
    tenant_id: str
    auth_mode: str
    key_scopes: tuple[str, ...] | None
    policy_revision: int


@runtime_checkable
class ResourceContext(Protocol):
    """Authoritatively resolved resource and required native workflow role."""

    module: str
    entity_type: str
    resource_id: str | None
    project_id: str | None
    tenant_id: str
    workflow_required_role: str | None
    operation: str


class Decision(Protocol):
    """Bounded policy result; actual decision semantics are implemented at T17."""

    allowed: bool
    code: str
    policy_revision: int


@runtime_checkable
class AuthorizationProvider(Protocol):
    """Async authorization port whose result can only narrow native access."""

    async def decide(
        self,
        principal: Principal,
        permission_key: str,
        resource_context: ResourceContext,
        native_decision: bool,
    ) -> Decision:
        """Evaluate a complete action/resource grant against native authority."""
        ...


class PolicyUnavailableError(RuntimeError):
    """Required Managed policy cannot be evaluated; callers must fail closed."""

    code = "DENY_POLICY_UNAVAILABLE"

    def __init__(self) -> None:
        super().__init__("Managed authorization policy is unavailable")


class UnavailableAuthorizationProvider:
    """Explicit unavailable boundary; even an affirmative native check denies."""

    async def decide(
        self,
        principal: Principal,
        permission_key: str,
        resource_context: ResourceContext,
        native_decision: bool,
    ) -> Decision:
        """Refuse evaluation without revealing subject, resource or policy data."""
        raise PolicyUnavailableError
