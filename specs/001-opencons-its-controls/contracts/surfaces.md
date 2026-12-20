# Application surfaces

- Schedule Table edits method and location on the existing activity PATCH. Schedule Progress sets milestone weights and dates. Scalar EV and SPI/CPI come from the schedule EVM summary. The chart uses the v2 schedule dashboard for the same report date.
- Quality Concept exposes report list, draft and action operations under its project-scoped stage-progress routes. Failed reports persist the source link to an NCR. Critical clearance is checked when issuing acceptance and O&M handover.
- Equipment reads and writes the nested ITS profile through the existing equipment endpoints. The list can filter calibration status and search the profile identifiers.
- The survey capture list and schedule activity list accept an exact station in metres. Survey location edits patch the capture and leave its source footprint intact.
