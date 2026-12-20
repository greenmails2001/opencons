# Schedule EVM Configuration

## Requirements

- FR-01. Planners can select individual activities, all activities or all activities matching the current filters. They can filter by EVM method, update a selection and keep row overrides.
- FR-02. Effective method follows activity override, nearest WBS ancestor with a configured method, then project default. New activities inherit. Existing activities keep their original method until explicitly reset.
- FR-03. Planners can create and reuse weighted milestone templates. Applying a template adds dated EVM milestone steps without recalculating measured Physical, Duration or Units progress.
- FR-04. Global Change combines WBS scope, Activity Code, Activity Type and Work Package conditions with AND, then changes or resets the EVM method. Work Package is represented by an assigned Schedule Activity Code value.
- FR-05. Every configuration change shows affected activities and before/after PV, EV, AC, SPI and CPI at a data date. Apply validates that preview is current, writes the change and audit together, and supports conflict-safe compensating undo.
- FR-06. Preserve approved baseline payloads, recorded reports and historical reporting-date methods. Continue using the existing EVM engine. Percent Complete Type remains independent.

## Acceptance

A planner can move a selection from Linear to 0-100 after reviewing the impact, find the changes by EVM Method, and undo when no later action conflicts. Nested descendants inherit the nearest configured WBS, a row override stays effective, and reset restores inheritance. Applying a template leaves physical percent unchanged. Stale previews, foreign IDs and conflicting undo are rejected. A historical calculation keeps the prior method while current calculations use the new method. Existing saved baseline and snapshot contents are unchanged by configuration commands.
