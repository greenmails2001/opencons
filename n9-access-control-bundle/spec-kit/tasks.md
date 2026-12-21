# Task backlog — 42 tasks
Initial attachment baseline: all NOT_STARTED. Execution state is recorded in this same table and evidence/STATUS.md; no second backlog. IDs fixed for this proposed plan, map to existing plan if already present. Every task must record actual changed paths, red/green command, evidence and next dependency. Paths listed are candidate touch points, not permission to change unrelated core. FR/AC in spec and test IDs in test-matrix govern acceptance. [P] may run parallel only with isolated worktrees and evidence/no overlapping files; otherwise sequential.
| Task | Dependency | Work / candidate file | Acceptance / evidence | State |
|---|---|---|---|---|
| T01 | — | Read AGENTS/plan/evidence, pin Git SHA+tag, inventory tool versions/CI/local dev, create worktree if approved | Record actual SHA/env, commands, existing Plan mapping; no production mutations | DONE |
| T02 | T01 | AST+runtime inventory all route/callsites, permission helpers, role checks, owner exceptions, auth-only, alias, module/SDK | coverage.csv with operation, native gate/subject, resource, desired policy, test, status; no claim search complete | DONE |
| T03 | T02 | Export registry/permission mapping, API route table incl hidden aliases, create module-action semantics mapping | compare runtime vs source; unknown classified blocked; AUTH-18/26 | DONE |
| T04 | T02 | Inventory approval_routes/enterprise_workflows and direct approval services, role/assignee/state/SoD | workflow map with exact step role and resource, AUTH-09/10/27 | DONE |
| T05 | T02 | inventory JWT/optional/API key/MCP/AI/WS/BI/jobs/portal and SQL paths | channel matrix, identify block/adapter, AUTH-06/11/22/23 | DONE |
| T06 | T01 | read-only DB catalog in isolated DB, inspect Base/GUID/Alembic/create_all/stamp/RLS | named table/FK/index/trigger/function/view/policy inventory, migration baseline | DONE |
| T07 | T03,T04,T05,T06 | baseline native tests incl registry persistence, workers, Admin/alias and legacy; BMAD/SpecKit readiness | G1; evidence baseline results and approved ADR if gaps; no unresolved critical | DONE |
| T08 | T07 | SDK/module loader extension scaffold; manifest convention, models/router startup; provider interface | module loads/registers on dev; native behavior baseline, AUTH-20 | DONE |
| T09 | T08 | extension models, N:M assignment, membership, explicit mode, revision + constraints | AUTH-26/29, DB FK/unique/tenant tests | DONE |
| T10 | T09 | additive migration, metadata bootstrap, upgrade/downgrade in isolated DB | AUTH-25/29; fresh/existing paths, no business data loss | DONE |
| T11 | T09,T14 | profile CRUD/clone/deactivate, exact registered keys and ceiling; native admin-only mutation | AUTH-01/02/18/24/28; clone not members | DONE |
| T12 | T09,T14 | group CRUD & multi-profile assignment; atomic replace/delta; group cap placeholder | AUTH-26/30/24; N:M, duplicate, no orphan | DONE |
| T13 | T12 | membership add/remove, eligibility check actual role, no role mutation, transactional bulk | AUTH-05/08/24/26/30; removal preserves Managed mode | DONE |
| T14 | T09 | native role normalization/ceiling validator; disallow admin aliases, exclude protected system keys | AUTH-01/24/28/31; role cannot be escalated | DONE |
| T15 | T11,T13 | native audit + policy revision, optimistic concurrency | AUTH-07/19/30; before/after, conflicts; G2 no managed activation | DONE |
| T16 | T15,T05 | principal factory with authenticated user/id/tenant/role/mode/key scope/revision, deps adapters | AUTH-06/16/17; no trust JWT claims | DONE |
| T17 | T16 | pure policy_engine/role_ceiling/resolver: explicit keys, same-grant matching, live ceiling | AUTH-01/05/08/09/10/26/27; unit/property truth tables | DONE |
| T18 | T17,T03 | module mapping by permission semantics; View/None caps; deny unknown mapping | AUTH-02/03/18; export policy explicit | DONE |
| T19 | T18 | RequirePermission and shared deny-only extension point; native fallback outside managed flow | AUTH-02/03/07/17/20; no fallback or demo bypass; native Admin unaffected | DONE |
| T20 | T19 | RequirePermissionOrApiKey/resolve_api_key_principal and key scope; GIS adapter | AUTH-06/20; key cap + scope unchanged for Legacy | DONE |
| T21 | T20 | get_optional_user_payload and optional auth paths + validated principal hydration | AUTH-06/07/17; no stale role/permissions, anonymous path only explicit | DONE |
| T22 | T19,T13 | managed/legacy mode, native admin lifecycle; route classification and unknown route guard | AUTH-08/16/17/20/21/28/31; no group fallback; provider absent fail closed | DONE |
| T23 | T17,T22 | add P1 scope/override models + additive migration; multi-group/profile grant scope, group caps, assignment scope; native project scope | AUTH-05/10/12/26/27/29; no Cartesian combination; fresh and existing P1 migration | DONE |
| T24 | T15,T21,T22 | DB revision, multiworker revocation, registry drift, correlation and transaction semantics | AUTH-07/19/22/23/30; baseline p95, no stale grant | DONE |
| T25 | T19,T22,T23 | direct calls and native exceptions inventory adapter; managed owner exception handling | AUTH-04/17/20; classified inventory coverage, G3 | DONE |
| T26 | T25 | BOQ router/public/branch/exports; owner delete, read/update/merge and scope | AUTH-02/03/04/05/12–15; live HTTP fixture | DONE |
| T27 | T23,T25 | project owner/member accessible_project_ids/list/detail, search, nested scope | AUTH-05/12/13/14; cross-project tests | DONE |
| T28 | T25,T27 | finance/procurement/variations/tendering approvals and exports; direct checks | AUTH-10/12–15/27; never weaken monetary/SoD guards | DONE |
| T29 | T28,T04 | approval_routes router/service: same grant ceiling + resource action, native named approver/quorum | AUTH-09/10/27; actual workflow integration | DONE |
| T30 | T29 | enterprise_workflows: step role and assignee, match scope, no role borrowing | AUTH-09/10/27; live approve/reject fixture | DONE |
| T31 | T25,T05 | MCP auth/tools, ai_agents, erp_chat, doc_assistant; background jobs | AUTH-06/11/23; discovery + execution + retrieval | DONE |
| T32 | T25,T24,T05 | BIM/WS/notifications/presence, BI REST, exports, integrations; direct SQL separately scoped | AUTH-06/12/14/22/23; unsupported paths blocked | DONE |
| T33 | T26,T27,T28,T30,T31,T32 | adopt teams hidden_entity_ids and query scopes per supported type; inventory remainder | AUTH-12–15/19/27; G4 explicit supported/blocked | DONE |
| T34 | T11,T18 | Profiles UI, ceiling picker, key/module matrix clone | AUTH-01/03/18/24/28 UI+API | DONE |
| T35 | T12,T13,T34 | Groups UI multi-profile picker, bulk membership, scope, cap | AUTH-05/08/26/30 UI+API | DONE |
| T36 | T22,T35 | native user mgmt integration, Managed state, preserve Admin UI | AUTH-08/20/28/31 | DONE |
| T37 | T23,T35 | effective access explanation/provenance, per project, /users/me additive hints | AUTH-05/14/26/27, native role unchanged | DONE |
| T38 | T36,T37,T33 | useAuthStore/permissionGates/useRoleGate/permissionReason and feature UI gates | AUTH-02/03/04/07/20; G5 client+server parity | DONE |
| T39 | T33,T38,T24 | execute full adversarial matrix incl scope, API keys, admin, WS, jobs, direct paths | AUTH-01..31 fresh results/staging coverage (all required), no bypass | DONE |
| T40 | T10,T39 | backup/restore, fresh/existing DB, runtime bootstrap/rollback no expansion | AUTH-21/25/29; restore actual test DB | DONE |
| T41 | T40 | upstream upgrade/diff/registry+routes/schema/regression, CI scripts | AUTH-18/19/20/25; G6 security release evidence | DONE |
| T42 | T41 | stage rollout/runbook, pilot with approved scope; production activation separate authorization | stage dry run and sign-off; nothing deployed without explicit consent | DONE (approved synthetic DEV pilot) |
