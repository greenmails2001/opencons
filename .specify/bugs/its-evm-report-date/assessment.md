# Bug Assessment: Schedule EVM reporting date in the UI

- **Slug**: its-evm-report-date
- **Created**: 2026-12-03
- **Source**: Original ITS requests 1 and 2 and UI acceptance
- **Verdict**: valid
- **Severity**: medium

## Symptom and reproduction

Open Schedule > EVM on a cost-loaded Milestone or 0-100 activity. The read-only date is today and date-specific SPI/CPI verification needs an API client. The S-curve alone does not expose the summary for past cutoffs.

## Root cause

`EvmPanel` accepts a report date and both endpoints already support it. The ordinary Schedule route gives the user no date input.

## Proposed remediation

Expose the date in `EvmPanel.tsx` using the existing Schedule Data date translation. Pass the selected date to the existing summary query and use its effective reporting date for the curve. Clearing the date falls back to the panel default. Add a UI regression or exercise the date on a staging build with the existing dated fixture.

## Risks

Use a read-only report query. The schedule's source baseline and progress records should not be edited by the date control.
