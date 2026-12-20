# Evidence references / method references
Source audit baseline: OpenConstructionERP v20.8.0 (release 2026-12-08; confirm actual target).
- https://github.com/datadrivenconstruction/OpenConstructionERP/releases/tag/v20.8.0
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/core/permissions.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/dependencies.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/users/router.py#L1940-L2008
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/boq/router.py#L312-L335
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/boq/permissions.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/approval_routes/service.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/enterprise_workflows/service.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/scim/service.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/teams/access.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/teams/entity_types.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/core/rls_setup.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/alembic/env.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/core/postgres_migrator.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/modules/bi_feed/sqlview.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/packages/oe-sdk/README.md
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/docs/platform/extend-dont-fork.md
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/app/core/hooks.py
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/frontend/src/shared/lib/permissionGates.ts
- https://github.com/datadrivenconstruction/OpenConstructionERP/blob/v20.8.0/backend/tests/unit/test_api_key_scopes.py
Method references (apply principles, not verbatim artifacts; tool invocation/version must be verified locally):
- BMAD: https://github.com/bmad-code-org/BMAD-METHOD/blob/main/docs/plan/design-ux-and-architecture.md
- BMAD TEA: https://github.com/bmad-code-org/bmad-method-test-architecture-enterprise/blob/main/docs/explanation/tea-overview.md
- Spec Kit: https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md
- Spec Kit consistency analysis: https://github.com/github/spec-kit/blob/main/templates/commands/analyze.md
- Superpowers plan: https://github.com/obra/superpowers/blob/main/skills/writing-plans/SKILL.md
- Superpowers fresh evidence: https://github.com/obra/superpowers/blob/main/skills/verification-before-completion/SKILL.md
Limits: prior source audit verified call sites and bounded search results, not complete AST inventory, real tenant DB or production deployment. T01–T07 must close these gaps.
