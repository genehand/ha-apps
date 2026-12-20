"""Entity-name translations from an integration's ``translations/en.json``.

Home Assistant renders an entity name from the integration's translated
``entity.<platform>.<translation_key>.name`` template, substituting the
description's ``translation_placeholders`` (e.g. Moonraker's
``"named_temperature"`` -> ``"{name} Temperature"`` with
``{"name": "Nozzle"}``). The shim has no translation backend, so this module
reads the English file and caches its ``entity`` section per
``(domain, module file)``.

Like :mod:`shim.exception_messages`, the file is never read on the event loop:
the synchronous lookup path only ever reads the cache (falling back to the
title-cased translation key), and ``async_load_entity_translations`` preloads
it in a worker thread during integration setup.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Mapping

from .exception_messages import translation_files, translations_cache_key
from .logging import get_logger

_LOGGER = get_logger(__name__)

# Cache: (domain, module file) -> the ``entity`` section of its translations
# file. The module file in the key means a reloaded module re-reads its file.
_entity_cache: dict[tuple[str, str | None], dict[str, Any]] = {}
# In-flight worker-thread loads, kept referenced so they are not GC'd.
_pending_loads: dict[tuple[str, str | None], asyncio.Task[dict[str, Any]]] = {}


def _load_entity_translations_sync(domain: str) -> dict[str, Any]:
    """Read ``domain``'s ``entity`` translation section from disk (blocking)."""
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
        section = data.get("entity") if isinstance(data, dict) else None
        result = section if isinstance(section, dict) else {}
        break
    _entity_cache[key] = result
    return result


def _on_load_done(
    key: tuple[str, str | None], task: asyncio.Task[dict[str, Any]]
) -> None:
    _pending_loads.pop(key, None)
    if not task.cancelled() and (err := task.exception()) is not None:
        _LOGGER.debug("Could not load entity translations for %s: %s", key[0], err)


async def async_load_entity_translations(domain: str) -> dict[str, Any]:
    """Load (and cache) ``domain``'s entity translations off the event loop."""
    key = translations_cache_key(domain)
    cached = _entity_cache.get(key)
    if cached is not None:
        return cached
    task = _pending_loads.get(key)
    if task is None:
        task = asyncio.create_task(
            asyncio.to_thread(_load_entity_translations_sync, domain)
        )
        _pending_loads[key] = task
        task.add_done_callback(lambda t: _on_load_done(key, t))
    return await asyncio.shield(task)


def _schedule_load(domain: str, key: tuple[str, str | None]) -> None:
    """Warm the cache in the background when the loop is running."""
    if key in _entity_cache or key in _pending_loads:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(
        asyncio.to_thread(_load_entity_translations_sync, domain)
    )
    _pending_loads[key] = task
    task.add_done_callback(lambda t: _on_load_done(key, t))


def clear_entity_translations(domain: str | None = None) -> None:
    """Drop cached entity translations (all domains when domain is None)."""
    if domain is None:
        _entity_cache.clear()
        return
    for key in [k for k in _entity_cache if k[0] == domain]:
        del _entity_cache[key]


def _get_entity_section(domain: str) -> dict[str, Any]:
    """Return ``domain``'s cached ``entity`` section, warming it in background."""
    key = translations_cache_key(domain)
    cached = _entity_cache.get(key)
    if cached is not None:
        return cached
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return _load_entity_translations_sync(domain)
    _schedule_load(domain, key)
    return {}


def translate_entity_name(
    domain: str | None,
    platform_domain: str | None,
    translation_key: str | None,
    placeholders: Mapping[str, str] | None = None,
) -> str | None:
    """Return the translated entity name for a translation key, if available.

    Looks up ``entity.<platform_domain>.<translation_key>.name`` in the
    integration's English translations and substitutes ``placeholders``.
    Returns ``None`` when the integration, platform or key has no translation,
    so the caller can fall back to its own naming heuristic.
    """
    if not domain or not platform_domain or not translation_key:
        return None
    section = _get_entity_section(domain).get(platform_domain)
    if not isinstance(section, dict):
        return None
    entry = section.get(translation_key)
    if not isinstance(entry, dict):
        return None
    name = entry.get("name")
    if not isinstance(name, str) or not name:
        return None
    try:
        return name.format(**(placeholders or {}))
    except (KeyError, IndexError, ValueError):
        # Upstream logs a warning and returns the untranslated template when a
        # placeholder is missing; keep the template rather than losing the name.
        return name
