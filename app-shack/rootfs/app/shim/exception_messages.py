"""Render translated Home Assistant exception messages.

Upstream ``HomeAssistantError.__str__`` asks ``homeassistant.helpers.translation``
for ``component.<domain>.exceptions.<key>.message``. That module is not part of
the shim's upstream tier (it imports ``homeassistant.loader``'s model layer), so
a translated exception read through ``str()`` either raised or logged an empty
message. This resolves the same string straight from the integration's
``translations/en.json`` and falls back to the key, which is what upstream
returns when a translation is not cached.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

from .logging import get_logger

_LOGGER = get_logger(__name__)

# Cache: resolved translations file path -> the ``exceptions`` section of it.
_exceptions_cache: dict[str, dict[str, Any]] = {}


def _candidate_files(domain: str) -> list[Path]:
    """Return the translation files that may hold ``domain``'s exceptions."""
    directories: list[Path] = []

    module = sys.modules.get(f"custom_components.{domain}")
    module_file = getattr(module, "__file__", None) if module is not None else None
    if module_file:
        directories.append(Path(module_file).resolve().parent)
    else:
        try:
            spec = importlib.util.find_spec(f"custom_components.{domain}")
        except (ImportError, ValueError, AttributeError):
            spec = None
        if spec is not None:
            if spec.submodule_search_locations:
                directories.extend(Path(p) for p in spec.submodule_search_locations)
            elif spec.origin:
                directories.append(Path(spec.origin).resolve().parent)

    # Built-in domains (e.g. ``homeassistant``'s update_failed) ship in the wheel.
    try:
        builtin = importlib.util.find_spec("homeassistant")
    except (ImportError, ValueError):
        builtin = None
    if builtin is not None and builtin.origin:
        directories.append(
            Path(builtin.origin).resolve().parent / "components" / domain
        )

    files: list[Path] = []
    for directory in directories:
        files.append(directory / "translations" / "en.json")
        files.append(directory / "strings.json")
    return files


def _load_exceptions(domain: str) -> dict[str, Any]:
    """Return ``domain``'s ``exceptions`` translation section, if any."""
    for path in _candidate_files(domain):
        key = str(path)
        cached = _exceptions_cache.get(key)
        if cached is not None:
            return cached
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.debug("Could not read translations from %s: %s", path, err)
            continue
        exceptions = data.get("exceptions") if isinstance(data, dict) else None
        result = exceptions if isinstance(exceptions, dict) else {}
        _exceptions_cache[key] = result
        return result
    return {}


def translate_exception_message(
    domain: str | None,
    key: str | None,
    placeholders: dict[str, str] | None = None,
) -> str:
    """Return the English message for ``domain``'s exception ``key``.

    Falls back to the key itself when the translation is missing, matching
    upstream's ``async_get_exception_message``.
    """
    if not key:
        return ""
    if not domain:
        return key
    entry = _load_exceptions(domain).get(key)
    if not isinstance(entry, dict):
        return key
    message = entry.get("message")
    if not isinstance(message, str) or not message:
        return key
    message = message.rstrip(".")
    if placeholders:
        with suppress(KeyError, IndexError, ValueError):
            message = message.format(**placeholders)
    return message


def exception_message(err: BaseException | None) -> str:
    """Return a translated ``str(err)`` without importing ``helpers.translation``."""
    if err is None:
        return ""
    if getattr(err, "generate_message", False) and getattr(err, "translation_key", None):
        return translate_exception_message(
            getattr(err, "translation_domain", None),
            err.translation_key,
            getattr(err, "translation_placeholders", None),
        )
    try:
        return str(err)
    except Exception:  # noqa: BLE001 - a broken __str__ must not kill the log line
        return type(err).__name__
