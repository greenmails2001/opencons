# Implementation plan

1. Add project and WBS policy, existing-data migration and stable parent traversal. Preserve existing Activity method values as overrides and create new activities in inherited mode.
2. Add a Schedule configuration API. Use the same preview and apply operation for bulk, row, project and WBS settings, weighted milestone templates, Global Change and undo. Scope native permission and project membership, serialize apply per project and journal the old configuration with the new.
3. Resolve effective-dated methods and milestone input changes at the existing EVM summary, 4D/5D, curve and planned-value call sites. Preserve the existing formula and snapshot/baseline storage behavior.
4. Add Schedule selection controls, design-system configuration dialog, source labels, preview metrics and audit history. Validate on isolated PostgreSQL and frontend fixtures.

## Selected design

A compact preview/apply API, effective-dated audit and a single Schedule dialog combine the three evaluated interface designs. Existing legacy per-activity values are preserved as overrides until reset. Configuration becomes effective on the server date. Preview dates may be used to simulate the proposal and should be labelled as such. Project changes may touch activities on multiple schedules, while monetary impact is displayed for the schedule being viewed.

P6 informs WBS defaults and a reviewable Global Change operation. Microsoft Project informs separating measured completion from earned-value recognition. Project-specific thresholds, three-point EAC scenarios and accounting actuals by reporting date are follow-up proposals, outside this implementation.
