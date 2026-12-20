# Full EVM period close

- A planner submits an existing, validated measurement at a reporting cutoff against the approved Full EVM baseline. The submission requires a reference to the accounting record that supports cumulative AC.
- An independent user with the Full EVM approval permission can close or reject the submitted period. Rejection requires a reason and allows the measurement to be corrected and submitted again.
- One submitted or closed period is allowed per project and date, including when the project is rebaselined. Closed reports retain the baseline reference, baseline name, currency, accounting source, PV, EV, AC, BAC, SPI and CPI as submitted.
- PostgreSQL protects the approval history and the source measurement while a submission or close is active. Forecast remains available on the register without altering closed reports.
