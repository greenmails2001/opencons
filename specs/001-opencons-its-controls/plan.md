# Implementation Plan: ITS project controls

## Technical context

OpenCons uses FastAPI, SQLAlchemy and Alembic with PostgreSQL. React/Vite uses the existing schedule, commissioning, equipment and survey surfaces. Use native OpenCons project permissions and keep the current branch separate from the deployed runtime.

## Constitution check

Reuse the schedule and progress-step records, Quality Concept stage gates, native NCR and equipment register. Use explicit constraints and migrations for new relationships. Test same-project access, rejection paths and compatibility before release. UI changes reuse OpenCons table and panel components and translation tooling.

## Work

1. Extend the schedule EVM method and weighted steps. Feed the scalar EVM, 4D/5D and planned-value surfaces. Add method and evidence dates to the WBS table and progress panel, and pass the selected reporting date to both EVM views.
2. Extend QA stages with measurement reports, role-separated approval, database immutability, NCR links and handover blockers.
3. Extend equipment with an ITS profile and calibration status.
4. Add station and GPS fields to the schedule and site survey. Validate and index scope plus station.
5. Verify calculation, permission, migration, and UI paths in an isolated environment.

The next evaluation for offline field entry should cover IndexedDB drafts, client-generated operation IDs, server-side idempotency and conflict review. Server gates apply at synchronization.
