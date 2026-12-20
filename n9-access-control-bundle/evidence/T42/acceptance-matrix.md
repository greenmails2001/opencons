# T42 acceptance matrix

Define and review cases before running them. The IDs below index acceptance evidence and leave T01-T42 and AUTH-01-31 intact. Run mutating cases only in the isolated pilot. Record image/source, viewport and account role with each run. Previous recordings document earlier UI revisions.

| Case | Layer | Action | Expected |
|---|---|---|---|
| UI-01 | UI | Open Governance > Permissions as Native Admin | Profile list and Group use native cards, compact controls and tables; native Permissions Matrix still works |
| UI-02 | UI | Open Module Access for a Legacy user | Existing native Module Access renders, with Profile preview using native table and badge styles |
| UI-03 | UX | Create a Profile without searching | Find Core > Projects, tick the module to open the checklist, and select the permission from the backend catalog |
| UI-04 | UX | Search by module name or registered key, select a key and clear search | Search filters the list and leaves the selection intact; no text entry creates a key |
| UI-05 | UX | Select a permission with the module set to None | The editor identifies the inactive selection; user can set an access level before saving |
| UI-06 | UX | Change Base Role from Editor to Viewer | Ineligible selections are removed; protected or higher-role permissions are disabled |
| UI-07 | UX | Edit a Group, tick two Profiles and one member, save, reload | All selected values persist; operation remains revision-bound |
| UI-08 | UX | Change group/assignment scope and inspect restrictions | Scope control identifies its target and presents selected project names; advanced restrictions stay collapsed by default |
| UI-09 | UX | Save/cancel, load, report error and recover | Pending action is disabled; errors appear in the relevant editor; dismissing changes leaves stored policy intact |
| UI-10 | Theme | Switch Light and Dark using native Settings | Module rows, tables, badges and modal remain legible and share native theme tokens and fonts |
| UI-11 | Responsive | At 390px open Profile editor and Group details | Module row labels and four levels remain usable; tables scroll within their panel; no page-level horizontal overflow |
| UI-12 | A11y | Navigate checklist and action controls using keyboard | Names, checkbox state, level selection and expansion are exposed; keyboard focus remains in modal |
| FE-01 | Frontend | Run tests and targeted typecheck | All focused tests and typecheck exit 0 |
| FE-02 | Packaging | Build and load candidate from its container | Vite exit 0; expected frontend assets served by healthy pilot |
| BE-01 | Policy | Evaluate recorded permissions against live registry and role ceiling | AUTH-01/03/18/28 hold; module levels only narrow the explicitly selected rights |
| BE-02 | Policy | Combine overlapping and disjoint Group/Profile grants, scopes and caps | AUTH-05/26/27 hold; each allow is backed by one complete grant |
| BE-03 | Lifecycle | Remove membership, disable Profile or revoke policy revision | AUTH-07/08/17/19 hold; permission never expands after removal or policy error |
| BE-04 | Channels | Review workflows, alternate auth, BI, WS and jobs | AUTH-06/09-16/21-23/31 are supported with evidence or explicitly blocked |
| API-01 | API | Native Admin reads registry and manages Profile/Group | Both aliases work; selected keys and levels round-trip |
| API-02 | API | Legacy Editor reads projects and tries admin configuration | Native project visibility holds; admin configuration returns refusal |
| API-03 | API | Preview authorized and foreign project | Allowed result carries Profile/Group provenance; foreign result denied; stored mode remains Legacy |
| API-04 | API | Two updates use the same revision; submit invalid bulk member | AUTH-30 conflicts/validation, no partial mutation |
| API-05 | API | Try enrollment and a Managed business operation in synthetic staging | Closed pilot must refuse; actual Managed serving acceptance requires a working supported business path |
| DB-01 | Database | Read catalog, rows, constraints and migration head | Expected policy schema and fixture relationships match the API |
| DB-02 | Database | Run constraint/atomicity suite against disposable PostgreSQL | AUTH-29/30 hold for uniqueness, namespace/FK, transaction and durable revision |
| DB-03 | Database | Migrate an owned fixture and restore a fixture backup | AUTH-25 holds; role, policy and revocation survive rollback/restore |
| OPS-01 | Pilot | Verify exact image, health, independent DB and mounted routes | Synthetic pilot healthy; recovery inputs recorded; existing DEV/UAT unaffected |
| OPS-02 | Restart | Restart a pilot with N9 previously enabled through native module management | Native persisted enablement is reapplied, extension catalog responds without manual enable, and default opt-in remains disabled on clean installation |
| DOC-01 | Documentation | After acceptance, record current user flows and verify MP4, Vietnamese voice and SRT | Videos match the accepted image and UI, and distinguish preview from serving behavior |

A unit or preview pass is scoped to its run. Packaged UI and Managed serving are separate T42 acceptance requirements. Do not use recordings as evidence for cases they do not exercise.
