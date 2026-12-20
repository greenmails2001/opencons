# Bug Verification: Schedule EVM reporting date in the UI

- **Slug**: its-evm-report-date
- **Tested**: 2026-12-03
- **Assessment**: ./assessment.md
- **Fix**: ./fix.md
- **Result**: verified

Vitest passed the date-change and clear path. Chromium selected 15 and 21 February 2026 on the deployed staging image. It verified that summary and dashboard requested the same date, with EV 180 and 580 respectively. The previous UI supplied no date control.
