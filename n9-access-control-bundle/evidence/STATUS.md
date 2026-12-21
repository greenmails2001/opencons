# Access Control progress

Tasks T01–T41 completed in the development program. T42 is in progress. Task IDs and acceptance requirements are retained in the specification. Full execution evidence is retained in the internal workspace.

The configuration pilot is isolated and uses synthetic fixtures. Managed enrollment is scoped to explicitly configured synthetic users in the disposable pilot. See [acceptance matrix](T42/acceptance-matrix.md) and [case results](T42/acceptance-results.md).

The opt-in Managed read pilot passed mounted application checks on disposable PostgreSQL. It supports project lists and details for explicitly named synthetic accounts in development or staging. The exact packaged read pilot passed the same 25 HTTP expectations on independent disposable PostgreSQL. The separate Projects/BOQ opt-in passed 40 packaged HTTP expectations and focused regressions. Browser acceptance for Managed business flows and final guides remain pending.
