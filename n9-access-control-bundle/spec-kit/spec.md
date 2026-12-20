# Feature specification — N9 bounded permission profiles
Feature: 001-n9-access-control | Plan: N9-PLAN-ACCESS-20261210-0001 (proposed; bind to existing ID if present)
Source of truth: constitution + this spec + contracts. PRD supplies rationale; plan/tasks implement. No implementation evidence yet.

## User stories & acceptance
US1 (P0) As native Admin, I can create and clone profiles below a native role.
- AC-01 Given Editor ceiling, when I request boq.branch_merge (minimum Manager in v20.8.0), then 422 or 403 stable error, even with handcrafted API.
- AC-02 No Admin/alias Admin profile or Admin managed membership; existing native admin unrestricted by overlay; protect last admin behavior.
- AC-03 Clone copies explicit policy, never members; new or changed upstream permission not granted without review. Raise ceiling requires authorized admin plus reviewed diff.
US2 (P0) As Admin, I assign many profiles to Group and many users to Group.
- AC-04 Group g can have P1/P2; duplicate assignment no duplicate row; removed profile stops granting unless another valid grant covers same action.
- AC-05 Adding membership never mutates native role. Assignment requiring higher base than user: reject at enrollment/assignment validation or explicitly report affected ineligible users and block activation; no silent promotion.
- AC-06 A group cap applies to all its own grants; absence of a permission in one profile is not global deny of another profile. Managed with zero grant denies.
US3 (P0) As Managed user I get only valid API rights.
- AC-07 Effective = native AND eligible complete grant AND group cap AND scope AND key cap AND invariant. Module View cannot update even if native+profile allow; no role fallback, demo bypass, ownership bypass.
- AC-08 REST JWT and API key use same authoritative context; optional auth cannot bypass profile. Key scope semantics preserved, owner live policy used.
- AC-09 Explicit Legacy retains previous behavior; unclassified managed route deny; error/revocation fail closed. Essential sessions/me/logout/account recovery only narrow approved paths.
US4 (P1) As manager I restrict record/project access and workflow.
- AC-10 Permission and data scope from same assignment; Manager(B) cannot merge(A) from Editor(A). Group cap and assignment cap intersect.
- AC-11 Native project owner/member access AND configured scope; list/detail/exports, nested relations, aggregates, search, bulk writes consistent; foreign record 404 when existence sensitive.
- AC-12 Native role step requirement also checked against *matching profile ceiling*. Native assignee, delegation, quorum, state, monetary limits and SoD preserved; group A never borrows B rank.
- AC-13 Unimplemented record kind or alternate entrypoint explicitly blocked from Managed scope, not advertised enforced.
US5 (P0/P1) As administrator I see and manage policy safely.
- AC-14 UI shows native ceiling, profile selection, effective permission and reason; controls locked; native admin page unchanged; Backend authoritative.
- AC-15 Audit before/after and revision; multiworker immediate/defined bounded revocation with no stale grant after successful committed response for protected next action; WS/jobs verify next action or invalidate; permissions cannot leak across request context.
- AC-16 Managed user cannot self-edit role/policy/membership or metadata to weaken policy. SCIM/SSO updates recompute native ceiling; managed-to-admin requires explicit transition; inactive/deleted denied.
US6 (P0/P1) As platform operator, I upgrade safely.
- AC-17 New upstream permission/route default denied until explicit classification/selection; removed/renamed keys flagged; native ceiling tightening takes effect; no upgrade auto-enroll.
- AC-18 Fresh + existing DB migration idempotent, old data unchanged, backup/restore and verified rollback preserve managed denial. No business SQL changes needed for base scope.
- AC-19 Managed feature activation only on tested route coverage; no missing read/write/alt-channel coverage for enabled features.
- AC-20 Audit/negative tests confirm all tenant and system privilege boundaries; no native Admin bypass changed.
## Non-functional requirements
As PRD NFR-01..06, measured during baseline and release. Staging evidence required for final acceptance.
## Explicit questions resolved
- Ceiling is live Native Role permissions, not just UI; Profile is explicit snapshot of selected keys, never auto-inherit newly registered keys.
- Group multiple Profile N:M. Group cap (if present) applies to all profiles of this group, absence means group adds no further cap; each profile own module cap. User access = union of complete allowed grants, global caps then apply.
- Native role actual user may be higher than profile, never used to bypass profile gate. Demotion immediately shrinks effective rights; assignments not silently upgraded.
- User with no group does NOT become legacy. Native Admin out of scope. Protected admin operations only native.
- For ordinary Managed initial default no unrestricted record/tenant access: group scope explicitly projects or native-accessible scope; never interpret an empty field as ALL.
