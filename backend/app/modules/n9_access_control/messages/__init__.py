"""Native MessageBundle; English fallback for locales not translated yet."""

from pathlib import Path

from app.core.validation.messages import MessageBundle

_bundle = MessageBundle(messages_dir=Path(__file__).parent)


def translate(key: str, locale: str = "en", **params: object) -> str:
    return _bundle.translate(key, locale=locale, **params)


def available_locales() -> list[str]:
    return _bundle.available_locales()
