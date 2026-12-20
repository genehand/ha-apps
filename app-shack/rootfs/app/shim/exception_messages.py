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

import asyncio
import importlib.util
import json
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

from .logging import get_logger

_LOGGER = get_logger(__name__)

# Cache: (domain, module file) -> the ``exceptions`` section of its
# translations file. The module file keeps a reloaded/replaced module from
# reading the previous generation's strings.
_exceptions_cache: dict[tuple[str, str | None], dict[str, Any]] = {}
# In-flight worker-thread loads, kept referenced so they are not GC'd.
_pending_loads: dict[tuple[str, str | None], asyncio.Task[dict[str, Any]]] = {}


def translations_cache_key(domain: str) -> tuple[str, str | None]:
    """Return the cache key for ``domain``'s currently imported module."""
    module = sys.modules.get(f"custom_components.{domain}")
    module_file = getattr(module, "__file__", None) if module is not None else None
    return domain, module_file


def translation_files(domain: str) -> list[Path]:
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


def _load_exceptions_sync(domain: str) -> dict[str, Any]:
    """Read ``domain``'s ``exceptions`` section from disk (blocking).

    Suitable for ``asyncio.to_thread``; also called directly when no event
    loop is running (module init, sync tests).
    """
    key = translations_cache_key(domain)
    result: dict[str, Any] = {}
    for path in translation_files(domain):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.debug("Could not read translations from %s: %s", path, err)
            continue
        exceptions = data.get("exceptions") if isinstance(data, dict) else None
        result = exceptions if isinstance(exceptions, dict) else {}
        break
    _exceptions_cache[key] = result
    return result


def _on_load_done(
    key: tuple[str, str | None], task: asyncio.Task[dict[str, Any]]
) -> None:
    _pending_loads.pop(key, None)
    if not task.cancelled() and (err := task.exception()) is not None:
        _LOGGER.debug("Could not load translations for %s: %s", key[0], err)


async def async_load_exception_translations(domain: str) -> dict[str, Any]:
    """Load (and cache) ``domain``'s exception translations off the event loop.

    Mirrors Home Assistant's ``async_load_integrations``: translations are
    preloaded in a worker thread so the synchronous ``__str__`` path only ever
    reads from the cache.
    """
    key = translations_cache_key(domain)
    cached = _exceptions_cache.get(key)
    if cached is not None:
        return cached
    task = _pending_loads.get(key)
    if task is None:
        task = asyncio.create_task(asyncio.to_thread(_load_exceptions_sync, domain))
        _pending_loads[key] = task
        task.add_done_callback(lambda t: _on_load_done(key, t))
    return await asyncio.shield(task)


def _schedule_load(domain: str, key: tuple[str, str | None]) -> None:
    """Warm the cache in the background when the loop is running."""
    if key in _exceptions_cache or key in _pending_loads:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(asyncio.to_thread(_load_exceptions_sync, domain))
    _pending_loads[key] = task
    task.add_done_callback(lambda t: _on_load_done(key, t))


def clear_exception_translations(domain: str | None = None) -> None:
    """Drop cached exception translations (all domains when ``domain`` is None)."""
    if domain is None:
        _exceptions_cache.clear()
        return
    for key in [k for k in _exceptions_cache if k[0] == domain]:
        del _exceptions_cache[key]


def _load_exceptions(domain: str) -> dict[str, Any]:
    """Return ``domain``'s ``exceptions`` translation section, if any.

    Never performs file I/O on the event loop: when the cache is cold and a
    loop is running, it warms the cache in a worker thread and returns ``{}``
    for this call (the caller falls back to the translation key, which is what
    upstream returns for uncached translations).
    """
    key = translations_cache_key(domain)
    cached = _exceptions_cache.get(key)
    if cached is not None:
        return cached
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _load_exceptions_sync(domain)
    _schedule_load(domain, key)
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
