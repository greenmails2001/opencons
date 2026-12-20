# BMAD — Brownfield architecture & ADR
## Context & planes
```mermaid
flowchart TB
 subgraph CONTROL[Control plane]
  A[Native Admin] --> M[Profile and Group management]
  M --> DB[(N9 policy tables)]
  N[Native permission registry] --> M
 end
 subgraph DECISION[Decision plane]
  P[Principal factory] --> R[Bounded policy resolver]
  N --> R
  DB --> R
  T[Native Team and Tenant scope] --> R
 end
 subgraph ENFORCE[Enforcement plane]
  H[HTTP and API key] --> P
  W[Workflow and MCP] --> P
  S[WS and background jobs] --> P
  R --> G[Authorization gates and scoped queries]
  G --> B[Native business services]
 end
 B --> D[(Existing business DB)]
```
Trust boundary: client/JWT claims, external IdP, API keys, AI agents and jobs are untrusted until native authentication + principal hydration. Server derives resource context. PostgreSQL roles and tenant RLS are separate from application profiles.
## ADR-01: preserve native role & Admin
Accepted: existing role and rank, aliases unchanged; Admin outside customization. No Admin Profile. Group does not change native role. Server protect Admin transition. Reason: minimize upstream conflict, retain native admin bypass, avoid restricting admin across every internal path.
## ADR-02: N:M Group–Profile
Accepted: dedicated assignment table; same Profile reused; multiple profiles per group AND multiple groups per user. Union only complete valid scoped grants. Optional group cap narrows every assignment. Empty/no profile denies, never implicit full.
## ADR-03: choose native extension over deep fork
Accepted: module loader, SDK, hooks/validation/audit/events, registry; typed policy provider invoked only at audited decision points, deny-only contract, mandatory provider for Managed. Generic action hook not acceptable for authorization (errors swallowed); filter hook candidate, explicit native AND overlay. No monkey patch. Propose patch upstream if appropriate; no external PR without permission.
## ADR-04: authoritative allowlist
Accepted: selected keys stored explicitly; live registry is ceiling, not auto-grant. Unknown keys fail closed. Resolve process-local registry drift: baseline tests inspect matrix persistence and multiworker; until deterministic, disallow mid-session native matrix changes for managed rollout or persist/version them through compatible mechanism approved at T07/T24. Do not silently assume matrix is durable.
## ADR-05: native role gates preserved
Accepted: workflow role/assignee/state/SoD/quorum remain; matching profile ceiling checks required role in scope. Native-only admin routes not delegated. Owner exception resolved before overlay. New routes classified; managed unknown route blocked by trusted endpoint registry/guard. No method-based auto mapping.
## ADR-06: scope staged
Accepted: application-layer group/project scope, native teams as ceiling. Record restriction adapter list/detail/export/aggregate/search/nested/bulk per kind; mark supported only when covered. Direct BI SQL and external portal excluded unless separate approved security architecture. No blanket RLS rewrite.
## ADR-07: admin/legacy/managed lifecycle
Accepted: persistent explicit mode outside membership; managed zero grants deny; failure to load mandatory provider blocks managed protected surface. Native administrators can use management even if extension broken; readiness prevents serving managed traffic open. Legacy unchanged unless user explicitly enrolls. No downgrade rollback that silently removes restrictions.
## Verified source & impact map (v20.8.0 reference, reverify on checkout)
| Path (backend/app unless indicated) | Symbol/behavior | Risk & treatment |
|---|---|---|
| core/permissions.py | role_has_permission, get_role_permissions, ROLE_HIERARCHY | reuse unchanged as ceiling; no per-user mutation |
| dependencies.py | get_current_user_payload 324; get_optional_user_payload 479; key_scopes_allow 526; RequirePermission 656; RequirePermissionOrApiKey 732; RequireRole 835 | shared guard adapters; remove managed fallback/demo bypass; optional JWT hydration; native admin guards preserved |
| dependencies.py | verify_project_access, accessible_project_ids, rls_request_context | add scoped constraints without granting native access |
| modules/users/router.py | /me 739; module-access 1940–2008 | return effective UI hints; prevent metadata bypass |
| modules/users/schemas.py, service.py, oidc.py | role validation/lifecycle, SSO | no enum rewrite; native admin transition audit |
| modules/scim/service.py | _sync_role | no automatic managed Admin; recompute native role ceiling |
| modules/boq/router.py | _require_delete_right 312–335 | author exception must not catch overlay deny; project ownership helpers |
| modules/boq/permissions.py, public.py, branch_router.py | viewer create/update by design, direct permission checks | module View cap; role fallback and branch/exports |
| modules/approval_routes/router.py, service.py | decide API + _caller_role_satisfies | preserve native gates; match scoped profile ceiling |
| modules/enterprise_workflows/router.py, service.py | _require_step_role | preserve assignment and rank; scoped profile role and action |
| modules/procurement/requisition_service.py, variations/service.py, offers/router.py, tendering/router.py | direct role checks | classify runtime vs eligibility; enforce user context |
| modules/bi_feed/router.py, service.py, sqlview.py | read permission, separate SQL access | API scope; direct SQL separate trust boundary |
| modules/mcp/auth.py, tools.py, ai_agents/service.py, erp_chat/actions/base.py, doc_assistant/sources.py | alternate principal/permission helpers | authorization at discovery + execution + context retrieval |
| modules/bim_hub/router.py, collaboration_locks/router.py, notifications/router.py, global_presence/router.py | token/session/WS checks | revoke active connections and events |
| modules/geo_hub/ogc_router.py, integrations/router.py | alternative key/scope path | preserve key gate, add owner policy |
| modules/teams/access.py, entity_types.py | project membership, record visibility helpers not all enforced | use native; enable supported types only after tests |
| core/hooks.py, core/module_loader.py, packages/oe-sdk | extension primitives | reuse; not full auth provider by default |
| modules/admin/permissions_router.py | runtime min_role changes | audit durability/multiworker; no widening |
| core/rls.py, core/rls_setup.py, database.py | tenant RLS, GUID | retain; no PostgreSQL role per profile |
| backend/alembic/env.py, core/postgres_migrator.py | create_all/stamp/heal | schema migration path checks |
| frontend/src/stores/useAuthStore.ts; shared/lib/permissionGates.ts, roles.ts, useRoleGate.ts, permissionReason.ts | role mirror/UI gates | effective permissions, keep native role |
| frontend/src/features/users/UserManagementPage.tsx; admin/PermissionsMatrixPage.tsx; boq/canDeleteBoq.ts | UI management/matrix/owner check | reuse with managed policy |
## Additional search leads (not all necessarily code changes)
role_has_permission direct consumers: survey_core, staffing, project_handbook, engineering_brief, list_views, dataflow, clash_cost_impact, qms, issues, file_comments, economics, permits, service, geo_hub, coordination_hub, design/change_orders, site_sensors, module_builder, collaboration, integrations, stakeholders, delivery_model, site_logistics, framework_agreements, design_management, estimate_archive, commitment_release, projects/file_manager_service. At T02 classify exact symbol/line, subject, operation, native condition, target adapter, test and status. Prior source audit established 41+ caller files; search not exhaustive.
## Data/access sequence
```mermaid
sequenceDiagram
 participant C as Client / agent
 participant G as Native gate
 participant P as Policy resolver
 participant R as Resource adapter
 participant D as Business DB
 C->>G: Authenticated request
 G->>G: DB role/session + native authorization
 G->>P: Principal, action, trusted context
 P->>R: Resolve scope and resource
 R->>D: Scoped query / trusted resource lookup
 R-->>P: Scope decision
 P-->>G: Allow or deny + revision
 alt Allow
 G->>D: Execute native business transaction
 else Deny
 G-->>C: 403/404/503
 end
```
## Critical security requirements
No permission/profile data trusted from JWT, UI, metadata. No broad admin bypass for managed alias. No policy fallback after exception. RLS tenant optional upstream; own app tenant filter mandatory. No allowlist computed by union(permission set) x union(project set). Project scope joins used for reads AND writes; list filter before aggregate/pages. Actual native role and profile role each independently validated. Explicitly classify transfer, cross-module access, bulk, background and public/auth-only routes. System and portal entrypoints separately scoped.
