"""Server-owned installation policy namespace; never inferred from caller data."""

import os
from uuid import UUID

from app.modules.n9_access_control.provider import PolicyUnavailableError


def get_installation_id() -> UUID:
    """Require a canonical non-nil UUID, failing closed without exposing config."""
    configured = os.environ.get("N9_ACCESS_INSTALLATION_ID", "")
    try:
        installation_id = UUID(configured)
    except (ValueError, AttributeError):
        raise PolicyUnavailableError from None
    if installation_id.int == 0 or str(installation_id) != configured:
        raise PolicyUnavailableError
    return installation_id
