# T42 acceptance results - 2026-12-20

Scope: current source on the Vite development preview at loopback isolated port, with the isolated packaged synthetic pilot backend at loopback isolated port. Desktop viewport was 1280 x 800 and mobile was 390 x 844. Original pilot at isolated port contains the older frontend; revised packaged browser ran at isolated port, and the final restart-fixed candidate runs at isolated port with matching frontend SHA-256. The current acceptance matrix contains 29 cases, including the restart defect found during package verification.

## Defects and remediation

- UI-05: an explicit selected key under a None cap was silently ineffective. Show an accessible, module-specific message and preserve the explicit selection. Do not broaden the cap on selecting a key.
- UI-04: search forced expansion despite the disclosure control appearing actionable. Disable that control only while search forces it open.
- UI-09: profile inputs and cancel remained active while saving; errors appeared both in the dialog and on the page. Guard submission, disable inputs and cancel during save, and clear the dialog mutation error on dismissal.
- UI-08: after removing an assigned profile the selected scope target could remain stale. Resolve the scope against currently assigned IDs. Replace the project multi-select with native compact table and checkboxes. Preserve unavailable selected projects/profiles explicitly.
- UI-11: module row could overflow at narrow widths. Use the shared native ModuleAccessRow with flex wrapping and the existing theme typography and button styles.

Regression before changes: 3 failures in 7 tests. After changes: 23 passed in 7 files covering N9, native user feature, and permission gates. Targeted TypeScript passed. Backend and disposable PostgreSQL: 1,005 passed and 1 skipped.

- OPS-02: startup skipped an explicitly enabled opt-in module because the native module loader only applied persisted disabled states. A fresh-process regression reproduced the defect before the fix. The loader now reapplies persisted enabled states for compatible discovered modules, retaining manifest defaults when no persisted state exists.

Raw logs, image metadata, deployment details and test-account identifiers are retained in the internal workspace.

## Acceptance status

| Case | Status | Evidence |
|---|---|---|
| UI-01 | Pass (packaged) | Native Admin changed the Projects read minimum from Viewer to Editor in the matrix, confirmed the change, and restored Viewer. Both PATCH requests returned 200 and the cells reflected the saved values. The earlier packaged API check refused the Editor mutation. |
| UI-02 | Pass (packaged) | Native Module Access for Pilot Editor showed LEGACY with the compact preview table. projects.read was ALLOW for Pilot project and DENY_NATIVE for Other project. |
| UI-03 | Pass (packaged) | Ticked Projects, verified no implicit permission, checked projects.read, saved the synthetic Profile and reopened it with the permission checked. |
| UI-04 | Pass (packaged) | Searched projects.read, retained selected state, and found only the matching key. Disclosure remained expanded and disabled while searching. |
| UI-05 | Pass (packaged) | Switching Projects to None retained the explicit check and added an accessible inactive notice. Returning to View removed the notice. |
| UI-06 | Pass (packaged) | Viewer could read but could not select projects.update. Editor could select update. Returning to Viewer cleared update and kept read. |
| UI-07 | Pass (packaged) | Saved two Profile assignments and one synthetic member on a temporary Group. Closing/reopening Group showed both Profiles and member still selected. |
| UI-08 | Pass (packaged) | Saved Pilot project for the specific Profile assignment, HTTP 200. Closing/reopening and selecting the assignment restored the project check. Restrictions started collapsed. |
| UI-09 | Pass (packaged + regression) | Duplicate Profile name rejected with a single settled inline error. Cancel removed it and reopened a blank editor. Pending action guard also passed regression. |
| UI-10 | Pass (packaged) | Native Settings Light and Dark switched the Profile table surface and text. Both used Inter Variable. |
| UI-11 | Pass (packaged) | On final packaged UI at 390px: document width 382px, dialog scroll/client 380px and four native levels present. Preview additionally measured all controls within the viewport; all four Projects levels fit (row x=19.75 to 362.25). Group card client and scroll width both 350px, buttons 26.25px. |
| UI-12 | Pass (packaged) | Fixed WideModal registration order after the initial focus restoration failure. Verified Tab and Shift+Tab wrap, Escape closes, and focus returns to New profile on isolated port. See focus-restore-before.log and focus-restore-after.log (52 tests passed). |
| FE-01 | Pass (targeted) | The current Managed browser revision passed 34 frontend tests and the N9-targeted incremental typecheck (exit 0). The full application typecheck hit the Node heap limit. |
| FE-02 | Pass (packaged) | Vite build exited 0 for the Managed browser revision. The isolated container served exactly the built index and reported 262/262 modules loaded, a healthy database, and frontend assets available. |
| BE-01 | Pass (suite) | Registry, ceiling and cap coverage passed in backend-regression.log. |
| BE-02 | Pass (suite) | Group provenance and complete-grant evaluation passed in backend-regression.log. |
| BE-03 | Pass (suite) | Revision, lifecycle and revocation coverage passed in backend-regression.log. |
| BE-04 | Partial | T39 channel coverage and T42 global admission regressions passed. The scoped Projects/BOQ pilot now has packaged evidence. Other business routes and channels remain closed. |
| API-01 | Pass (pilot) | Mounted canonical and underscore catalog URLs passed. Profile creation and Group assignments round-tripped through the final candidate UI and mounted API. |
| API-02 | Pass | HTTP admin catalog refused for Legacy Editor and only Pilot project visible. |
| API-03 | Pass | Allowed project preview includes group/profile provenance; foreign project denied; mode remains Legacy. |
| API-04 | Pass | Real isolated pilot: two profiles assigned, stale revision rejected 409 and invalid bulk membership rejected 422 with unchanged policy. Temporary synthetic group deactivated. |
| API-05 | Pass (scoped packaged pilot) | The read pilot matched 25 HTTP expectations. The explicit Projects/BOQ pilot matched 40 on an independent disposable database, including allowed and denied mutations and Legacy recovery. |
| DB-01 | Pass (pilot) | Fresh read-only transaction in synthetic pilot database reports n9ac03_registry_state, 11 tables, Pilot group has 2 Profiles and 1 member, zero Managed accounts. See db-acceptance.log. |
| DB-02 | Pass (suite) | Both N9 migration test modules passed in the disposable PostgreSQL regression. Mounted API-04 separately checked atomicity and stale revisions. |
| DB-03 | Prior evidence | T40 verified owned PG dump/restore with fixture policies; T42 dry run passed. |
| OPS-01 | Pass (pilot) | isolated pilot container at isolated port, digest in final-ui-image-id.txt. Verified health 262/262 modules, DB and frontend. Old pilot at isolated port, DEV and other UAT healthy. |
| OPS-02 | Pass (pilot) | Initial container restart reproduced 261/262 loaded and required manual enable; regression failed before fix and 20 loader/state tests passed after. Replacement container loaded N9 on fresh boot from persisted native enablement. See restart-before.log, restart-after.log and acceptance-restart-verify.log. |
| DOC-01 | Pass (scoped pilot guides) | Nine Vietnamese guides recorded from the accepted image cover configuration, effective access preview, Native Permissions Matrix, Managed reads and Legacy recovery. Each has narration, translucent captions and a separate SRT. |

Browser navigation succeeded after a retry. The final candidate at isolated port passed the focus and mobile reruns. Native matrix write, Managed serving and final documentation are open. All documentation/recordings from earlier revisions are historical. No new guide was recorded while the acceptance cases remain open.

Follow-up packaged browser run at isolated port used a temporary synthetic Profile and Group. Both were deactivated through native N9 endpoints after the run (HTTP 200). The existing Pilot Group was used read-only.

## Managed read pilot follow-up

- The pilot is explicit and defaults off. Use a disposable DEV or staging installation with N9 Access Control loaded, an approved native registry checkpoint, and synthetic users listed by UUID in `N9_ACCESS_MANAGED_PILOT_USER_IDS`. Production ignores this setting.
- The pilot admits bearer-authenticated native project list and detail reads. The native checks, permission ceiling, group scope, and registry checkpoint still apply. Write operations and other business channels remain closed.
- The complete mounted application matched 25 HTTP expectations on a new PostgreSQL database. The synthetic account enrolled via Native Admin, read its permitted project, was refused access to a foreign project and write operation, and returned to Legacy after pilot access was withdrawn.
- Reproduce with `python scripts/audit/n9_access_sandbox.py -- python ../scripts/audit/n9_access_managed_pilot.py` from the repository root using the backend Python environment. The script asserts that the selected database is disposable.
- API-05 passes for the read-only synthetic pilot. The targeted admission and project adapter regression passed 92 tests. The packaged backend image also matched all 25 HTTP expectations on independent disposable PostgreSQL. General Managed serving and final documentation remain open. T42 stays in progress.

## Projects and BOQ pilot follow-up

- The default pilot still serves project list and detail reads only. Set `N9_ACCESS_MANAGED_PILOT_SCOPE=projects-boq` on a disposable installation to verify the expanded scope. Endpoint and HTTP method pairs are admitted explicitly. The existing native permission registry and resource adapters determine the permission and scope for each request.
- The global admission regression first failed because an in-scope BOQ read was refused at the application gate. After the change, 72 focused tests passed, followed by 7 mode and admission tests covering the final guard assertions. BOQ cases include list, detail, export, mutation, missing permissions and permissions split across groups. Unsupported routes, including branch merge, remain closed.
- The rebuilt image matched 40 HTTP expectations with a fresh database. Native Admin changed and restored the native project-read ceiling. A synthetic Managed Editor could read and update the assigned project, read/create/update BOQs there, and could neither access the unrelated owned project nor delete its own BOQ without an explicit grant. Stored rows confirmed permitted updates and survival after the refused delete. Removal from the pilot denied access until Native Admin explicitly restored Legacy mode.
- To rerun the expanded source smoke, use the read-pilot command above with `N9_ACCESS_MANAGED_PILOT_SCOPE=projects-boq`. For the packaged run, use the same audit script in the candidate image against a fresh disposable database.
- The browser still presents the Managed workspace boundary. Browser evidence for actual Managed business flows, final recordings and staging sign-off remain open.

## Managed browser pilot follow-up

- Native Admin opened User Management > Module Access, confirmed Enable Managed pilot, and saw the fixture account move from LEGACY to MANAGED. The server exposes the control only when the target is eligible, explicitly listed and the native registry checkpoint is valid.
- The fixture Editor signed in through the login form and saw one project at a 411 px viewport. The unauthorized project was absent. Project detail returned HTTP 200. BOQ returned HTTP 403 before the group received a Profile with BOQ read and returned HTTP 200 afterward. The native table displayed the newly created fixture BOQ.
- Native Admin confirmed Restore Legacy mode in the browser and the panel returned to LEGACY. Both mode changes returned HTTP 200.
- Frontend regression passed 34 tests. PostgreSQL admission and mode regression passed 21 tests. Browser used Vite with the isolated packaged backend and a restored synthetic pilot database. Full frontend build hit the configured Node heap limit during the first attempt. Packaged frontend verification, native matrix save in the browser and final guides are open.

## Packaged Managed browser acceptance

- Source revision `cd68ca57` built with Vite in 5m 13s. The initial build was killed by the host during rendering. The successful retry temporarily stopped two isolated N9 pilot web containers and restarted both afterward. The full application typecheck exhausted its Node heap at 8704 MiB. The N9-targeted incremental typecheck exited 0.
- The release candidate ran with a restored synthetic PostgreSQL database. Health reported 262/262 modules loaded and a matching migration head. The served index matched the built file byte for byte.
- Browser verified Legacy to Managed enrollment, one visible project, an omitted out-of-scope project, BOQ denial before a grant and a visible BOQ after a read Profile was assigned. Browser recovery returned the account to Legacy. Native Admin changed and restored the native matrix cell through the UI on the same disposable installation.
- Three recorded Managed guides passed MP4 decoding with video and Vietnamese audio streams. Each has a matching separate SRT. Internal evidence includes the recordings and HTTP logs. Wider final guide coverage and pilot sign-off remain open.

## Administration guides on the packaged pilot

Six additional guides cover Profile creation, live catalog search and Base Role ceiling, multiple Profile assignments and membership, per-Profile project scope, effective access preview, and native matrix change and restore. They use the same packaged image as the three Managed guides. All six MP4s decoded with audio and video, and separate Vietnamese SRT files are present. The recording Group and Profile were deactivated after verification and the fixture user remained in Legacy mode. The media and runtime logs are in the internal evidence.

## Native business-screen controls follow-up

- Managed Projects uses the native ProjectCard and standard UI components for scoped detail and rename. Managed BOQ uses the native list, create modal, rename dialog, and CSV export. The resource capability endpoint evaluates the same verified subject, registered permission and resource adapter as the business handler. Its response determines available controls; each business endpoint independently enforces the permission. Unreviewed operations remain closed.
- Focused backend regression: 15 passed. Focused frontend regression: 33 passed. The isolated API verification passed project list/detail and rename/restore, BOQ creation (201), rename and export (200), denied deletion (403), grant and revocation, and granted deletion (204). All mutations used disposable fixture data.
- The final browser check on Vite with the isolated backend passed scoped project display, edit and restore, absent BOQ delete control before the grant, visible control after grant, and absent control after revocation. No unexpected 401/403 calls to branding, partner pack or Data Paths were recorded. The fixture Profile was restored after the check.
- Full frontend packaging remains open. A standard Vite build with an 8192 MiB Node heap reached rendering and exited 137. A temporary unminified build using 7680 MiB reached the Node heap limit and exited 134. All three temporarily paused N9 pilot web containers restarted and subsequently reported healthy. The application served by Vite and the isolated API image is development verification evidence; packaged browser acceptance and final business-screen recordings remain outstanding.
- Tender and Procurement have native adjudication adapters for comparison export, tender award and PO approval. Their list/detail and ancillary dependencies require review before opening either module to Managed accounts. Tender must preserve bid sealing and linked-BOQ checks. Procurement must preserve project scope, purchase order status and approval workflow. No new Managed admission for either module was enabled.

## Final online DEV pilot (2026-12-21)

- Application source `f63e70ce` built successfully in 8m 28s with a temporary DEV-only Vite configuration (minification and compressed-size reporting disabled). Workbox reported a precache glob warning. Online browser behavior was tested. Offline caching and production bundling are outside this pilot.
- Image `opencons:n9-t42-native-ui-f63e70ce`, ID `sha256:42d953b696d8d1cc7ceb59dcd80befe15a47b4050bc26c54d4c18bfa479968f8`, served the exact packaged index, SHA-256 `640d707cf40e12f7b52f2e1257230cd47d8e120bfdf1848f5618ef0b06e447d3`. Isolated PostgreSQL was healthy at `n9ac03_registry_state`. The same image restarted with all 262 modules, persisted N9 enablement and the same index hash.
- Packaged browser and API checks passed for Projects scope, detail and renaming, and for BOQ creation, rename, CSV, grant, revoke and delete. Unassigned delete was refused by the API and unavailable in the UI. Post-restart checks confirmed Native Admin catalog access, Managed denial from the catalog, and refusal of Tender and Procurement list routes. The only Managed account in the fixture database was the explicitly enrolled synthetic account. No demonstration BOQ rows remained.
- DOC-01 passed for the approved pilot. Two final business guides were recorded against this image after API and browser acceptance, alongside the nine existing administration guides. Both MP4s decoded with video and Vietnamese audio and have separate SRT files. The corresponding screen actions were checked during capture. Files are retained in the internal workspace.
- Recovery decision: use the previously rehearsed T40 restore and T41 upgrade evidence together with the current restart smoke test. If the pilot has to be withdrawn, stop its isolated web container and keep the Managed admission boundary and policy data intact for review. The existing DEV service was restarted with its original image and volume. Existing UAT services stayed online.
- Release decision: approved synthetic DEV pilot scope only, Projects and BOQ online. Tender and Procurement and any broader enrollment or production rollout remain closed.
- FE-01 recheck: N9-focused TypeScript on the final source exited 0 with an 8192 MiB heap after a 4096 MiB heap failure. Focused backend and frontend regression results remain 15/15 and 33/33 respectively. The full application TypeScript pass from T41 is historical; this pilot acceptance uses the targeted final-source check.
