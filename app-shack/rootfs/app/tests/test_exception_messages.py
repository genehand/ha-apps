"""Exception translation lookups must never read files on the event loop.

findpop's ``UpdateFailed`` renders its message through ``str()`` inside the
event loop, which used to call ``Path.read_text`` directly and trigger the
blocking-call detector.
"""

import json
import logging
import sys

import pytest

from shim import exception_messages as em
from shim.block_async_io import disable, enable

DOMAIN = "fake_exception_translations"


@pytest.fixture(autouse=True)
def _cleanup():
    em.clear_exception_translations()
    yield
    em.clear_exception_translations()
    sys.modules.pop(f"custom_components.{DOMAIN}", None)


def _write_integration(tmp_path):
    integration_dir = tmp_path / "custom_components" / DOMAIN
    (integration_dir / "translations").mkdir(parents=True)
    (integration_dir / "__init__.py").write_text("# fake integration\n")
    (integration_dir / "translations" / "en.json").write_text(
        json.dumps(
            {
                "exceptions": {
                    "cannot_connect": {
                        "message": "Could not reach the Fake light: {error}"
                    }
                }
            }
        )
    )
    module = type(sys)(f"custom_components.{DOMAIN}")
    module.__file__ = str(integration_dir / "__init__.py")
    sys.modules[f"custom_components.{DOMAIN}"] = module


async def test_translate_on_event_loop_does_not_block(tmp_path, caplog):
    """A cold cache translates without file I/O on the loop."""
    _write_integration(tmp_path)

    enable()
    try:
        with caplog.at_level(logging.WARNING):
            # Cache miss on the loop: falls back to the key, like upstream,
            # and warms the cache in a worker thread.
            assert (
                em.translate_exception_message(
                    DOMAIN, "cannot_connect", {"error": "boom"}
                )
                == "cannot_connect"
            )
            await em.async_load_exception_translations(DOMAIN)
            assert (
                em.translate_exception_message(
                    DOMAIN, "cannot_connect", {"error": "boom"}
                )
                == "Could not reach the Fake light: boom"
            )
    finally:
        disable()

    assert not [
        r for r in caplog.records if "blocking call" in r.getMessage().lower()
    ]


def test_sync_lookup_loads_when_no_loop_is_running(tmp_path):
    """Without an event loop (sync tests/init) the cache is filled directly."""
    _write_integration(tmp_path)

    assert (
        em.translate_exception_message(
            DOMAIN, "cannot_connect", {"error": "boom"}
        )
        == "Could not reach the Fake light: boom"
    )


def test_clear_exception_translations_forgets_domain(tmp_path):
    """Reloading an integration drops its cached strings."""
    _write_integration(tmp_path)
    assert em.translate_exception_message(DOMAIN, "cannot_connect") == (
        "Could not reach the Fake light: {error}"
    )

    (tmp_path / "custom_components" / DOMAIN / "translations" / "en.json").write_text(
        json.dumps(
            {"exceptions": {"cannot_connect": {"message": "New message"}}}
        )
    )
    assert em.translate_exception_message(DOMAIN, "cannot_connect") != "New message"
    em.clear_exception_translations(DOMAIN)
    assert em.translate_exception_message(DOMAIN, "cannot_connect") == "New message"
