# Bug Fix: QA migration round-trip and demo actor scope

- **Slug**: its-regression-gates
- **Fixed**: 2026-12-03
- **Assessment**: ./assessment.md
- **Status**: applied

The migration regression removes ITS before v75 and restores v75 before ITS. Reflection verifies the model schema, ITS report table and both PostgreSQL triggers. Construction Control demo now chooses active accounts from the project roster plus its owner. Existing two-person behavior and owner fallback remain in place.
