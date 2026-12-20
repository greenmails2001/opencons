# Bug Fix: Schedule EVM reporting date in the UI

- **Slug**: its-evm-report-date
- **Fixed**: 2026-12-03
- **Assessment**: ./assessment.md
- **Status**: applied

Schedule EVM exposes the existing Data date label and sends a read-only date parameter. The S-curve uses the effective date returned by the summary, so both views refresh together. Resetting the date returns to the default cutoff.
