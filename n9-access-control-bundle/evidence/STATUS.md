# Access Control progress

Tasks T01–T41 completed in the development program. T42 is in progress. Task IDs and acceptance requirements are retained in the specification. Full execution evidence is retained in the internal workspace.

The configuration pilot is isolated and uses synthetic fixtures. Managed enrollment is scoped to explicitly configured synthetic users in the disposable pilot. See [acceptance matrix](T42/acceptance-matrix.md) and [case results](T42/acceptance-results.md).

The opt-in Managed read pilot passed mounted application checks on disposable PostgreSQL. It supports project lists and details for explicitly named synthetic accounts in development or staging. The exact packaged read pilot passed the same 25 HTTP expectations on independent disposable PostgreSQL. The separate Projects/BOQ opt-in passed 40 packaged HTTP expectations and focused regressions. The isolated browser preview verified enrollment, scoped project/BOQ reads, refusal without a profile and Legacy recovery. The isolated packaged image passed the Managed browser flows and native matrix save and restore. The Vite build and N9-targeted typecheck exited 0. Nine Vietnamese guides cover the scoped pilot and administration. Full application typecheck and staging sign-off remain open.

Native Projects and BOQ business controls passed focused regression and isolated API/browser development verification, including grant/revoke and independent server enforcement. Packaged verification, final business-screen recordings, and additional module coverage remain open under T42.
