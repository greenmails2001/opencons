# Verification Matrix — AUTH-01..31
All statuses NOT_RUN. T01 resolves actual test commands. Unit tests supplement, not replace HTTP/DB/UI staging evidence. For every test capture commit, fixture IDs (redacted), command/output, exit and coverage. A single failure of negative/security test blocks release.
| ID | Test / given, when | Expected | Level | Tasks |
|---|---|---|---|---|
| AUTH-01 | Editor profile tries boq.branch_merge (Manager) via direct CRUD | reject; no row stored | API/DB | T11 T14 T34 |
| AUTH-02 | Managed profile excludes boq.update; direct HTTP update | 403; no data mutation despite native fallback | API/DB | T19 T26 T38 |
| AUTH-03 | Module View/None + selected write/API key | write denied; read only if allowed; None denies both | API/UI | T18 T19 T26 T34 T38 |
| AUTH-04 | Author deletes own BOQ; Profile denies | 403 managed; Legacy exception unchanged | API/DB | T25 T26 T38 |
| AUTH-05 | Group A Editor/A + B Manager/B; merge A | deny A, allow B if native permits; no role+scope mixing | API/DB | T13 T17 T23 T26 T27 T35 T37 |
| AUTH-06 | key wider than profile; optional JWT/alternate endpoint | deny, scope intersection, stale claims cannot widen | API | T16 T20 T21 T31 T32 |
| AUTH-07 | revoke while JWT/worker active, next protected request | deny without logout; concurrent policy revisions consistent | API/DB | T15 T19 T21 T24 T38 |
| AUTH-08 | remove last membership/disable last profile | Managed state retained; no grant | API/DB | T13 T17 T22 T35 T36 |
| AUTH-09 | step Manager, matching Profile Editor, actual user Manager | deny; cannot borrow higher rank | workflow | T17 T29 T30 |
| AUTH-10 | native manager; profile lacks decide or wrong resource | deny workflow action | workflow | T17 T23 T28 T29 T30 |
| AUTH-11 | denied tool discovery/execution/retrieval | tool/data unavailable; no side effect | MCP/AI | T31 |
| AUTH-12 | list/nested/search/aggregate outside project/tenant | filtered before pagination/aggregation | API/DB | T26 T27 T28 T32 T33 |
| AUTH-13 | direct detail foreign UUID, wrong project id supplied | 404 if concealed; never reveal data | API | T26 T27 T28 T33 |
| AUTH-14 | export/BI/API foreign project or missing permission | no leaked rows/files, no unauthorized aggregates | API/BI | T26 T28 T32 T33 T37 |
| AUTH-15 | mixed-scope bulk update/delete/import | fail atomic unless explicitly documented safe partial behavior | API/DB | T26 T28 T33 |
| AUTH-16 | SCIM/OIDC demote, inactive/deleted, forged claims | live ceiling shrinks or auth denied | API/identity | T16 T22 |
| AUTH-17 | DB/provider unavailable, unclassified route | fail closed (503 or 403), no side effect | API/staging | T16 T19 T21 T22 T25 |
| AUTH-18 | new, renamed or removed permission, module, route on upgrade | unknown denied; no auto grants; drift reported | upgrade | T03 T11 T18 T34 T41 |
| AUTH-19 | multiple workers / startup / matrix edits | consistent ceiling/revision; blocked if nondeterministic | integration | T15 T24 T33 T41 |
| AUTH-20 | Legacy and native admin regression | baseline preserved incl admin-only and native exceptions | integration | T08 T19 T20 T22 T25 T36 T38 T41 |
| AUTH-21 | disable/uninstall module while managed exists | managed protected traffic denied or stopped | staging | T22 T40 |
| AUTH-22 | WS subscription gets revoked | next action denied; revoke stream/rejoin per contract | WS | T24 T32 |
| AUTH-23 | queued/running job permission revoked | recheck before side effect; no stale auth | job/AI | T24 T31 T32 |
| AUTH-24 | non-admin mutates group/profile, self-upgrade | reject, no mutation, audit | API/DB/UI | T11 T12 T13 T14 T34 |
| AUTH-25 | fresh/upgrade/rollback schema + upstream upgrade | config retained; rollback no permission expansion | DB/staging | T10 T40 T41 |
| AUTH-26 | group has 2+ profiles; 2+ groups; deactivation; overlapping grants | union only valid complete grants; unique row; no auto grant from empty | API/DB/UI | T03 T09 T12 T13 T17 T23 T35 T37 |
| AUTH-27 | group cap View across all profiles; workflow role from wrong group | deny update/step; native invariants retained | API/workflow | T04 T17 T23 T28 T29 T30 T33 T37 |
| AUTH-28 | create Admin/owner/superuser alias profile or enroll native Admin | reject; Admin existing behavior unchanged | API/UI | T11 T14 T22 T34 T36 |
| AUTH-29 | cross-tenant FK/assignment and DB migration | rejected; no foreign data; existing rows unchanged | DB/API | T09 T10 T23 T40 |
| AUTH-30 | concurrent updates same revision, bulk assign invalid user | conflict 409; transaction atomic; audit revision | API/DB | T12 T13 T15 T24 T35 |
| AUTH-31 | managed user auto-promoted via SCIM/OIDC/admin lifecycle or forged alias | reject/hold unsafe transition; approved atomic native Admin exit only; last admin guard preserved | integration | T14 T22 T36 |
## Property tests
For all registered keys, all supported actual roles and profile bases: Effective ⊆ NativeRegistry(user.role) ∩ NativeRegistry(profile.base) for every managed grant. No group/profile change without explicit allowlist can increase rights. Removing membership/assignment/cap widening test: removal and narrowing cannot increase rights. A new grant may increase rights only inside same scope and ceiling. Runtime tests for public/essential endpoints ensure only classified own-account operation escapes business policy. New route fails coverage guard.
## Nonfunctional
Compare p95 and query count vs baseline under representative group/profile fanout and pagination; benchmark actual staging fixture. Verify concurrent revision updates, race between revocation and protected action, worker restart, failed provider and rollback. Do not log secrets or sensitive record contents.
