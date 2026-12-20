# Superpowers — execution and evidence
Do not run every framework for every step. BMAD for unresolved architecture/product decisions; Spec Kit for normative artifacts/consistency; Superpowers for precise test-first execution. Detect actual installation and versions first. For unavailable skill, record blocker or equivalent evidence-based method; do not claim tool ran.
## Boot
Read AGENTS.md, repo rules, existing plan/tasks/state/branch/diffs/evidence. Pin SHA, discover installed workflows commands (e.g. Spec Kit skill or /speckit.*; do not assume invocation). Use approved isolated worktree; preserve other changes. Read docs in README order. If an existing master plan exists, reconcile without resetting or duplicating IDs.
## Per-task loop
1. Choose eligible task (dependencies DONE with evidence). Read exact interfaces, AC and tests from spec/contracts/test-matrix. For non-code audit, define evidence artifact and verifiable command first.
2. Writing-plans: create small task brief with exact files/functions, test name/given-when-then, dependencies, expected output, command and rollback. No speculative broad rewrite.
3. TDD: failing test for changed behavior, run and verify correct failure; minimal code to pass; rerun relevant test; refactor without expanding scope. If native test baseline fails, record exact known failure and diagnose; do not suppress it silently.
4. Systematic debugging: reproduce, inspect root cause, formulate/test hypothesis, fix and rerun. No random patch or blanket replacing all role comparisons.
5. Review: security invariants, scope, native semantics, migrations, diff, direct paths, negative tests; if review skill available use it; no external PR without permission. Distinguish review evidence vs test evidence.
6. Verification-before-completion: fresh complete command and exit; inspect output, actual UI/API/DB as required, record evidence. Mock-only not completion for scoped integration. If fails, fix or block. Update ledger and dependency graph, proceed next eligible task within authorization.
## Evidence record schema
Task ID; Phase/Epic/Story; source commit/branch; files; requirement/test ID; actual command/env/fixtures; expected and observed output; exit code; evidence path; review; known deviations/ruling; state; next task. No fabricated status. Keep result logs and test output redacted.
## Security release rules
Native Admin outside customization (alias normalized). N:M group/profile no elevation of Native Role. Managed request cannot bypass even if group absent, owner, stale JWT, API key or alternate route. Route unknown = blocked. Check same grant action & scope, plus workflow required rank. Do not reset user to Legacy as rollback. Production migration/activation requires explicit approval.
