# Bug Assessment: QA migration round-trip and demo actor scope

- **Slug**: its-regression-gates
- **Created**: 2026-12-03
- **Source**: PostgreSQL regression suite during ITS handover audit
- **Verdict**: valid
- **Severity**: high

The legacy Quality Concept migration test invokes v75 downgrade directly on the current ORM schema. The ITS report has a foreign key to v75 stage progress, so this invalid test order fails. Run ITS downgrade first and replay both revisions in order. Verify the report and triggers are present after upgrade.

Construction Control demo chooses its inspector and approver from all installation accounts. Two existing Quality Concept seed tests prove that this labels a project hold gate with an outsider. Restrict candidates to the active project roster plus its owner and retain the existing owner fallback.
