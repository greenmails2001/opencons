# Implementation plan — proposed N9-PLAN-ACCESS-20261210-0001
Scope: brownfield feature; actual repository not present in this drafting session. All paths are reference/proposed. Resolve exact commit, installed tools, existing plan, instructions and test commands first. No implementation has been run.

Execution binding (2026-12-13): the paragraph above records the original draft context. This plan is adopted in-place as `N9-PLAN-ACCESS-20261210-0001` for `repository checkout`, HEAD718b1816 + T01 dirty-source manifest, upstreamv20.6.1. Existing ITS/EVM work is preserved; no parallel backlog or ID renumbering. `tasks.md` State and `../evidence/STATUS.md` carry actual progress. G1 permits disabled isolated implementation only, not Managed activation. Installation namespace/audit/registry bindings and supplemental T35→T23 prerequisite are in `../evidence/T07/local-bindings.md`; full independent readiness verdict in `../evidence/T07/g1-review.md`. Test fixtures are disposable; no serving deployment or real-user change is implied by the user's dev designation.
## Phase and gates (retain T01–T42)
| Phase | Tasks | Deliverable | Gate |
|---|---|---|---|
| P1 Baseline | T01–T07 | inventory, test baseline, decision log | G1 readiness: endpoint/callsite/DB coverage inventory, no unresolved critical requirement |
| P2 Extension | T08–T15 | module, migration, profile/group N:M, mode/revision | G2 CRUD + constraints + native admin safety, no managed activation |
| P3 Enforcement | T16–T25 | principal, resolver, gate, route classification, revocation | G3 deny-first with native and alternate path tests; sandbox only |
| P4 Integrations | T26–T33 | scoped modules/workflows/AI/WS/BI, native teams | G4 per-module verified enforcement or blocked; no blanket claim |
| P5 UI | T34–T38 | native-compatible pages & effective hints | G5 UI + API parity, no client-only security |
| P6 Validation | T39–T42 | staging, migration, upgrade, rollout checklist | G6 production release decision; explicit approval for rollout |
Dependencies across phases in tasks.md. Independence is only declared where no shared files/DB contention. Use worktree if existing repo policy supports it; no resetting or altering upstream branch.
## Architecture implementation
- Module app/modules/n9_access_control (or loader-conformant package discovered T08). Models use native Base/GUID. Profile/Group CRUD uses native SDK, admin guard, validation; audit transaction + revision.
- Native auth remains canonical. Integrate typed deny-only provider at trusted gates, not role_has_permission global mutation. Keep native legacy behavior including native exceptions; managed deny cannot be swallowed by native exception.
- Classify every operation/alias incl HTTP, socket, API keys, tool calls, jobs: native-only admin, public/essential, managed supported, blocked. Route metadata must be verified from actual app route table; no URL prefix guessing or proxy-only protection. If cannot prove managed unknown route denied, do not enroll managed users. No direct DB SQL BI security claim.
- Scope enforcement via native project/team plus resource-resolved constraints. Context-free routes may use explicit non-resource policy only when classified. Do not allow broad permission hints to substitute a record check.
- Native registry changes: verify live rank and persistence; explicit selected keys. Registry changes/new keys and runtime worker divergence are release blockers.
- Revocation: start without TTL cache and baseline query count. Authoritative DB on protected next request; transaction semantics defined by T24; later cache only with invalidation/revision and failure test. WS/job recheck or cancel, no stale execution.
## Tool ownership and workflow
BMAD product/architecture review at G1 and when ADR changes; PRD + architecture + epic/story become shared baseline. Spec Kit constitution/spec/plan/tasks/checklist/analyze provides traceability and implementation plan. Superpowers writing-plans for task-level exact interfaces/test command, TDD, systematic debugging, requesting-code-review, verification-before-completion; use only applicable installed skills and record versions. Do not recreate three plans. If installed framework names differ, inspect and use supported invocation.
## Test execution
T01 discovers repo exact commands (pyproject/lockfiles/tests CI scripts/frontend package). Examples not verified: pytest backend/tests/...; frontend package runner; Alembic upgrade head on isolated database; app startup route inventory; native scripts check_permission_registration.py, check_role_mirrors_match_the_backend.py, check_security_class_ratchets.py, check_migration_heads.py. Record actual resolved command, env, commit, exit code and output location. Do not run on production. G1 baseline failures separate from introduced regressions.
## Release and rollback
Stage with fixture tenants/accounts and feature disabled; verify all alternate channels, then allow an explicit pilot scope with admin approval. Any failing negative test or unknown route blocks enroll/release. Disable traffic or retain deny provider during rollback for existing Managed users. Keep migrations additive, backup restore test, system admin recovery. Do not automatically switch Managed back to Legacy. No production deployment implied by this plan.
## Upgrade protocol
Pin old/new SHAs; diff native role and registry, routes, alias/mount, direct checks, workflow, migration and SDK. Generate manifests and compare coverage. Unknown operation denied, new permission not auto-selected. Revalidate all profile ceiling, stale keys, active admin transition, group scope. Run baseline and full matrix in staging. No upgrade if critical security drift; document ADR if necessary.
