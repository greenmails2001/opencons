# Data model

| Record | Changes and invariants |
|---|---|
| Schedule activity | EVM method, optional 0-100 evidence date, station in metres and WGS84 coordinates. Linear is the migration default. |
| Activity progress step | Optional plan and completion dates. A completion date belongs to a completed milestone. The activity owns the step. |
| Quality Concept stage definition | Measurement templates by equipment type, with explicit units and comparators. |
| ITS stage report | Definition snapshot, responses, verdict, author, reviewer, approver, revision lineage and optional NCR. PostgreSQL validates the state transitions and immutable content. |
| Equipment | ITS profile with unique MAC, host IP, CO/CQ references, expiry and fixed site location. The native equipment row owns its serial. |
| Survey capture | Point coordinates and station in metres. Existing footprint continues to describe captured area. |

PostgreSQL refuses a partial coordinate pair and out-of-range coordinates. Scope plus station indexes serve exact lookups. The QA role and project authorization are evaluated by OpenCons.
