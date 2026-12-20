# Bug Assessment: ITS SAT hold and NCR navigation

- **Slug**: its-sat-ncr-traceability
- **Created**: 2026-12-03
- **Source**: Original ITS requests 3 and 5 and Spec Kit acceptance audit
- **Verdict**: valid
- **Severity**: high

## Symptom and reproduction

- A SAT can have a released state predating its measurement schema. With both stages configured for measured tests, the existing PostgreSQL scenario accepts SIT after setting SAT to released without a report. The required result is a passing, approved SAT followed by hold release. When both stages remain legacy unmeasured, their existing release behavior must remain valid.
- Release SAT and SIT for one system without explicit cross-system dependencies. Revise SAT. SIT remains released because the invalidation currently follows only explicit system dependencies.
- From a failed measured report, click Open NCR. The URL opens the project register without selecting the NCR stored on that revision.

## Root cause

`StageTestService.assert_sat` reads only SAT progress state. `QualityConceptService._stale_dependants` omits the implicit same-system dependency. The stage gate event mirror and last-stage handover check also accept states without rechecking the applicable SAT. `StageTestReportsPanel` omits the NCR register's `highlight` query parameter.

## Proposed remediation

Use the SAT report's latest revision and configured measurement applicability alongside release state. Reuse the same check during hold reconciliation and final stage eligibility. When released SAT reopens, stale released SIT for that system while preserving the native dependency traversal. Reuse the existing NCR deep link with the revision's NCR ID.

Files: `stage_tests.py`, `quality_concept/service.py`, `StageTestReportsPanel.tsx` and their existing PostgreSQL and UI test suites. Verify released SAT without approval, SAT approved and released, legacy unmeasured behavior, SIT stale after SAT revision and exact NCR navigation. No schema change is required.

## Risks

A measured SIT now needs a measured, approved SAT, including on projects configured before this change. Projects that never enabled measured SAT or SIT retain their native workflow.
