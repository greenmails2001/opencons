# Feature Specification: ITS project controls

**Feature branch**: `001-opencons-its-controls`
**Status**: Implementation and verification

## User scenarios and testing

### 1. Cost-loaded work packages

A planner selects Linear, Milestone, or 0-100 in the WBS activity table. Existing activities remain Linear. Milestone distributes the activity budget by the relative weights of its milestone steps at their planned and completed dates. A 0-100 activity plans its full budget on its planned finish and earns it on its recorded completion date. Validate SPI, CPI and the S-curve against the same milestone dates on a procurement-heavy schedule.

### 2. Commissioning, QA and handover

A project team configures measurements by test type. A tester records a FAT, SAT or SIT report. A failed report raises a traceable NCR. QA approves only a passing test, and SIT requires a passing, approved SAT. An independent QA user confirms Critical closure. Acceptance and O&M handover remain blocked while an applicable Critical issue is unconfirmed. A reviewer can trace an approved report and its revisions.

### 3. Equipment and location

An asset manager registers an ITS device with serial, MAC, IP, CO/CQ references and calibration expiry. A field engineer locates surveys, WBS activities and assets by station chainage and can open their entered GPS position. Records without a location remain valid.

## Functional requirements

- FR-001 Preserve existing Linear schedule results and currency rounding.
- FR-002 Use dated evidence for Milestone and 0-100 PV and EV. Include those dates in the S-curve.
- FR-003 Follow Draft, Submitted, Reviewed and Approved for measured FAT, SAT and SIT reports. Freeze approved content in PostgreSQL and maintain predecessor history through revisions.
- FR-004 Validate measurements using the configured comparator, unit and limits at submission. Require approval evidence for QA hold points. A measured SIT requires the latest SAT revision to pass, be approved and have its hold released. Reopening SAT invalidates its released SIT.
- FR-005 Create one NCR per failed report revision. Use project-scoped relationships, open the linked NCR from the report, and avoid duplicate records on retries.
- FR-006 Prevent acceptance and O&M handover while any in-scope Critical issue lacks independent QA closure.
- FR-007 Store ITS metadata in a one-to-one profile for native equipment records. Surface calibration expiry in the equipment register.
- FR-008 Store station chainage in metres and GPS as a coordinate pair. Keep survey footprints and original records available.

## Success criteria

- A 30% procurement milestone adds 30% of its package budget on its relevant plan or completion date, regardless of elapsed time.
- A rejected test is traceable to exactly one NCR. Invalid approval and premature handover are refused through the application.
- Updating or removing an approved ITS report fails at the database boundary. A revision opens as Draft without changing approved content.
- An asset manager can identify expired calibration without opening each record. Project staff can filter location records along a route.

## Assumptions and scope

Project specifications provide measurement limits, approved units and test templates. Dates in schedule EV are evidence dates. The existing Linear actual-cost curve remains an approximation where no dated actuals exist. Offline field entry is future work.
