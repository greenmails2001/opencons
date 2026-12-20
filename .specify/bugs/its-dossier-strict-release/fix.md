# Fix: Strict release for controlled dossiers

Add a manager-controlled, per-package strict-release switch. For strict packages, the API checks current dossier findings and Critical clearance before a build, release or delivery. A snapshot previously built with errors cannot pass the strict delivery path. Generic packages retain their existing workflow. The project-specific CO, CQ and calibration checklist slots require verified evidence through OpenCons. No database migration is required for this setting.
