# Readiness / release checklist
## G1 (pre-code)
- [ ] Existing plan and actual upstream SHA pinned; existing tasks/evidence preserved.
- [ ] BMAD PRD + ADR + epics reconciled with Spec Kit constitution/spec/plan/tasks.
- [ ] Every FR/AC mapped to task/test; unknown security decisions resolved or blocked.
- [ ] Full local source and runtime route inventory; alternate entrypoints, owner exceptions, explicit public/essential routes, direct Role calls, protected admin.
- [ ] Database catalog read-only and baseline regression, registry multiworker behavior understood.
- [ ] Spec Kit analyze or equivalent read-only consistency report; critical issues resolved explicitly before code.
## G2/G3
- [ ] Additive DB, N:M group profiles, native Admin excluded and no automatic promotion.
- [ ] Fail closed provider and explicit managed mode; protected route classification.
- [ ] API direct and alternate paths deny as expected; native legacy unaffected.
- [ ] Policy state and revocation verified, no secrets in logs.
## G4/G5
- [ ] Only supported entity/route/channel coverage advertised; unsupported paths blocked.
- [ ] Workflow role matched to grant, native SoD/quorum preserved.
- [ ] UI admin matrix/picker and effective view reflect backend; no UI-only claim.
## G6
- [ ] All required AUTH matrix tests pass on actual staging UI/API/DB; evidence linked.
- [ ] Benchmark and migration fresh/existing/rollback/restore evidence.
- [ ] Upgrade diff and drift scan passes; new keys/routes denied by default.
- [ ] Native Admin emergency recovery, backups, managed rollback deny-safe.
- [ ] Explicit sign-off for pilot/production; no external deployment without approval.
