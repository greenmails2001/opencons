# DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
# Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
"""Bill of Quantities module.

Provides BOQ management with hierarchical positions, cost calculations,
and integration with project and validation modules.
"""

import logging


def register_boq_runtime() -> None:
    """Register native authorization, validation and job handlers."""

    from app.modules.boq import import_jobs
    from app.modules.boq.permissions import register_boq_permissions
    from app.modules.boq.validators import (
        register_boq_branch_rules,
        register_boq_markup_rules,
        register_boq_resource_rules,
        register_boq_roundtrip_rules,
    )

    register_boq_permissions()
    import_jobs.register_boq_import_job_handler()
    register_boq_markup_rules()
    register_boq_resource_rules()
    register_boq_branch_rules()
    register_boq_roundtrip_rules()


async def on_startup() -> None:
    """Module startup hook - register the runtime and sweep stale uploads."""
    from app.modules.boq import import_jobs

    register_boq_runtime()
    # A crash between an upload and the end of its job leaves the file behind.
    try:
        import_jobs.sweep_stale_uploads()
    except Exception:  # noqa: BLE001 - housekeeping never stops the module from starting
        logging.getLogger(__name__).warning("Sweeping stale import uploads failed", exc_info=True)
