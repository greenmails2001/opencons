# Existing behavior and decisions

- Schedule scalar PV uses elapsed days. Weighted physical-progress steps already exist, so the milestone method adds dates to those steps rather than creating a duplicate checklist.
- The separate Full EVM register takes manually maintained baseline periods and measurements. Schedule methods feed the Schedule EVM calculation and its snapshots. They do not rewrite approved Full EVM baselines.
- Quality Concept already has stage definitions, preconditions and a release workflow. ITS reports add independent approvals and immutable revisions to the configured measurement workflow. NCR and project handover keep their native identities.
- Equipment and georeferenced survey captures already have distinct owners. Extend each source register and keep entered coordinates separate from equipment telemetry or a survey's footprint.
- Use equipment- and project-specific acceptance criteria. Example thresholds are illustrative until the project has authorized them.
