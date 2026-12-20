# Research: ITS field offline drafts

OpenCons already has a Workbox app shell, IndexedDB storage, a mutation queue, a field session and a conflict UI. Punch list photos and field registers consume these facilities. The ITS stage report panel writes its draft with the normal API client. Survey upload and station/GPS editing use ordinary requests. Their current paths are therefore online.

Some queue adapters fall back to memory or swallow storage failures. An ITS report must not say "saved offline" until the storage transaction has actually committed. Data is scoped to the authenticated OpenCons user and project. Synchronization must recheck current membership, the stage status, current revision and template.
