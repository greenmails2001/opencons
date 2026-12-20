# Concept: ITS field offline drafts

- **Recommended option**: Reuse the field queue for a bounded draft pilot

## Options

- Local-only draft recovery is small and limits data loss but still requires manual re-entry or upload.
- A field queue pilot is medium. Save numeric QA draft inputs and existing survey position/notes locally, then replay and show conflicts when connected.
- Full offline media and handover is large. Large GeoTIFF/STEP, sensitive certificates and offline approvals add storage, permission and integrity problems.

## Recommendation

Pilot the second option for one field crew. Store project, actor, revision and template version with an operation ID. Make retries idempotent at the server. Show explicit local save, queued, synced and conflict outcomes. Approval, status change, NCR closure and handover remain online. The pilot excludes bulk files and uploading new survey imagery.

## Acceptance to carry into Spec Kit

Test offline save, reload while disconnected, reconnect and retry, duplicate delivery, two devices editing the same stage, superseded revisions, revoked membership, user switch and storage quota failure. Verify a previously authorized user cannot replay into a different project or account.
