# Authorization contract
## Policy algebra
For action p and resource r, evaluate:
NativeAllows(user,p,r) AND KeyAllows(key,p) AND GlobalUserCap(p,r) AND any eligible grant g.
Each eligible grant = user active membership in group + group active + assignment active + profile active + same tenant + actual user native role >= profile Base Role (or effective min on demotion, see below) + p in explicit profile allowlist + native registry permits p for profile base + profile module cap permits p + group cap permits p + resource within group/assignment scope + native project/tenant access + native workflow role gate using matching profile ceiling where applicable.
For demotion, use min(actual role, profile base) as effective ceiling; do not invalidate unrelated lower permissions automatically unless configuration rule explicitly disables assignment. At initial assignment/activation reject inconsistent role requirements (AC-05); demotion naturally shrinks. Profile Base Role itself remains unchanged; audit stale mismatch.
Native Admin canonicalizes via upstream _resolve_role/aliases, entirely outside managed flow. For auth-only/owner exceptions, managed requires explicit classified action p, registry containment and grant, even if native exception permits. Do not catch a managed deny and convert into owner allow.
Native authorization may include resource-specific rules; preserve all native gates. Group override deny scoped to that group; other groups can grant same action in same scope, unless separately approved global user cap. Scope is not unioned separately from actions. Group/assignment scope MUST specify explicit NATIVE_ACCESSIBLE or PROJECT_SET; empty PROJECT_SET denies. Resource-level caps only on supported entity adapters. For route with multiple permissions (AND/OR), preserve native boolean expression and ensure each required action passes in proper resource context; for sensitive combined operations evaluate coherent same-grant if policy declares it atomic, and test.
## Decision states
ALLOW, DENY_NATIVE, DENY_PROFILE, DENY_CEILING, DENY_MODULE, DENY_GROUP, DENY_SCOPE, DENY_KEY, DENY_UNCLASSIFIED, DENY_MANAGED_NO_GRANT, DENY_DISABLED, DENY_POLICY_UNAVAILABLE. Missing auth -> 401; deny -> 403 or native 404 for concealed resources; policy unavailable -> 503 (no fallback). Never reveal other tenant resource existence.
## Interfaces (proposed; adapt names to repo standards without changing semantics)
- Principal(user_id, native_role, tenant_id, auth_mode, key_scopes, policy_revision). Construct server-side after verified auth; not from untrusted request metadata.
- Grant(group_id, profile_id, base_role, permission_keys, module_caps, group_caps, scope, active).
- ResourceContext(module, entity_type, resource_id, project_id, tenant_id, workflow_required_role, operation). Derive from authoritative DB/query, never trust client project id alone.
- async resolve_principal(...) -> Principal
- async decide(principal, permission_key, resource_context, native_decision) -> Decision
- async restrict_query(principal, permission_key, model, query_context) -> SQLAlchemy expression or explicit deny. List and detail same semantics; paginate/filter in DB before aggregation.
- authorize_native_then_overlay(...) -> deny/allow, with native exceptions resolved BEFORE final overlay gate.
- evaluate_eligibility(...) for workflow candidates / tool discovery (display only); execution rechecks live state.
- list_effective_permissions(principal, scope_context=None): no context -> capability hints, never grants resource access.
## API routes (new only; exact prefix per loader conventions)
GET /api/v1/n9-access-control/catalog/ : registered keys, live ceilings, module/action classification, policy revision
GET/POST /profiles/; GET/PATCH /profiles/{id}/; POST /profiles/{id}/clone/; POST /profiles/{id}/deactivate/
GET/POST /groups/; GET/PATCH /groups/{id}/; replace group profiles via PUT /groups/{id}/profiles/ (transaction, expected_revision)
PUT /groups/{id}/members/ (validate all, atomic, expected_revision; support explicit delta at scale)
PUT /groups/{id}/scope/ ; PUT /groups/{id}/caps/ (P1; if capability absent return unsupported, not fake accepted)
GET /users/{id}/effective-access/?project_id=... (native admin; own safe explanation optionally separate self endpoint)
PUT /users/{id}/mode/ (native admin; explicit legacy transition audited; reject Admin)
Every mutation native Admin-only in v1. Use native guard, not delegatable permission alone. Accept expected_revision, conflict 409; malformed key/role/scope 422; unauthorized actor 403. Never leak group members across tenants.
## Existing contracts
No business URL change. /api/v1/users/me/ retains native role field and returns effective permission hints for Managed users; add optional authz_mode/revision/capability metadata by additive schema. Do not replace native role claim with profile name. Effective checks always server-side, not JWT cache.
## Example request (illustrative, not current API)
POST /profiles/ {"name":"QS Engineer", "base_role":"editor","permissions":["boq.read","boq.update"],"modules":{"boq":"edit"}}
PUT /groups/{g}/profiles/ {"profile_ids":["uuid-p1","uuid-p2"],"expected_revision":3}
## Revocation
Policy mutation transaction updates revision and audit. Start with authoritative reads per request (batch) rather than stale TTL. For write/long-running jobs recheck immediately before side effect; for WS reauthorize subscription/messages and close or invalidate revoked access. Define linearization for already-running transactions (never claim retroactive revocation); verify concurrent behavior at T24/T39. Rollout may serialize policy mutation and sensitive operation check if needed.
