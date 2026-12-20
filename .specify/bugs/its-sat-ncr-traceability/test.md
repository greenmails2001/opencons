# Bug Verification: ITS SAT hold and NCR navigation

- **Slug**: its-sat-ncr-traceability
- **Tested**: 2026-12-03
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

PostgreSQL reproduced the false acceptance before the fix. The post-fix ITS lane passed all four cases, including missing SAT approval, preserved legacy flow, SAT revision invalidation, and blocked O&M delivery while Critical remains open. PostgreSQL refused both UPDATE and DELETE of an approved report. The QA and handover regression suite passed 42 tests. Chromium opened the actual linked NCR from FAT on the deployed staging image.
