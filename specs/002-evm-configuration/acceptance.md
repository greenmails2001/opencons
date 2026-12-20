# EVM configuration acceptance

| Requirements | Verification |
| --- | --- |
| FR-01 Bulk and row changes | Activity Grid selection and filtering tests. Chromium bulk preview, apply and undo. |
| FR-02 Project / WBS inheritance | PostgreSQL API tests cover nearest ancestor, override/reset, other editable schedules and newly created activity inheritance. Actual move API preserves prior reporting-date calculations. |
| FR-03 Milestone templates | PostgreSQL verifies reuse and independent measured progress. The template adds dated EVM milestones, and Progress displays their completion evidence separately. |
| FR-04 Global Change | API and Chromium cover matching rules. Preview token is revalidated and stale submissions are rejected. |
| FR-05 Impact and audit | PostgreSQL covers before/after rollup, undo conflicts, foreign ID denial and migration checks. Chromium fixture returned PV 1,000 and AC 180, EV 180 to 0, SPI 0.18 to 0 and CPI 1 to 0. |
| FR-06 Preserve history | PostgreSQL covers saved baseline and snapshot preservation, prior-date summary and earlier S-curve points after applying a new method. |

## Evidence

- 43 backend tests passed on isolated PostgreSQL, including the legacy migration round-trip.
- 40 frontend tests passed across Activity Grid, EVM, configuration dialog and Progress. Scoped ESLint, Ruff and diff checks passed.
- Chromium passed against the isolated staging API and Vite dev. The run used a staging fixture and undid the bulk change. The accessible field labels were corrected and the test rerun.
- Migration `vits02_evm_station` to `vits03_evm_config` matched the schema on a clone of the existing UAT database.
- The full TypeScript checks passed. Vite hit the memory limit on the local host. The final bundle built on isolated environment, its SHA-256 matched at transfer, and the packaged image `opencons:evm-config-uat` passed health and Chromium on isolated staging. The packaged smoke passed bulk preview, apply, undo and conditional preview.

The release changes are on branch `002-evm-configuration`. Work Package conditions reference a configured Schedule Codes value. Company-wide authorization and contract package integration remain in their current modules. This change preserves recorded reports and the EVM policy used by prior-date live calculations. A permanent period close including fixed, dated accounting actuals is planned separately.
