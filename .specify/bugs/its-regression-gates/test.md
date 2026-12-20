# Bug Verification: QA migration round-trip and demo actor scope

- **Slug**: its-regression-gates
- **Tested**: 2026-12-03
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

The first PostgreSQL regression run found dependent-object errors during legacy downgrade and two demo hold-point rows naming outsiders. The same QA/migration/handover suite passed all 42 tests after the fix. A second lane covering schedule, Geo Hub, ITS equipment and demo handover seed also passed all 42 tests. Ruff passed for the changed Python files. Embedded PostgreSQL teardown reported a logging cleanup warning after test completion.
