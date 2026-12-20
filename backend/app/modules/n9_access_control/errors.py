"""Stable localized policy errors without client or configuration disclosure."""

from fastapi import HTTPException

from app.core.i18n import get_locale
from app.modules.n9_access_control.messages import translate


def policy_error(status: int, code: str) -> HTTPException:
    """Build the additive native API error shape from a trusted code only."""
    key = f"errors.{code.lower()}"
    return HTTPException(
        status_code=status,
        detail={
            "code": code,
            "message_key": f"n9_access_control.{key}",
            "message": translate(key, locale=get_locale()),
        },
    )
