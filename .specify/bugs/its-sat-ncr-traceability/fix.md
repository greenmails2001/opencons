# Bug Fix: ITS SAT hold and NCR navigation

- **Slug**: its-sat-ncr-traceability
- **Fixed**: 2026-12-03
- **Assessment**: ./assessment.md
- **Status**: applied

SIT uses the current passing, approved SAT report and release state on measured work. Reopening SAT stales released SIT on the same system. The release request, reconciliation and final-stage checks use the shared condition. The report link carries the exact NCR ID in the native NCR highlight route.

The PostgreSQL test first reproduced the missing rejection. Post-fix coverage includes legacy unmeasured SAT, valid approval and release, and stale SIT after SAT revision. The frontend test verifies the exact NCR URL. No schema changes.
