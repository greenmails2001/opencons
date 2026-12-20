# Verification: Strict release for controlled dossiers

The initial regression reproduced the manager override on an incomplete package. After implementation, all 26 closeout dossier tests passed, including strict rejection and successful strict build, download, delivery and resend with complete evidence. The restored Cao Toc ABCD package returned HTTP 409 with the strict switch enabled and allow_incomplete supplied.

## Production verification, 2026-12-03

Production on `opencons:its-prod-strict-20261203` passed the same check against the actual Cao Toc ABCD package. The package reported 12 required slots and strict release enabled. The issue endpoint and dossier build with `allow_incomplete` each returned HTTP 409. Public health passed after the origin restarted, with the schema matching the models and Alembic head. The actual dossier still requires the missing project evidence before release.
