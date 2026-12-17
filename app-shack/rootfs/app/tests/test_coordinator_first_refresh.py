"""A failed first coordinator refresh must abort setup with ConfigEntryNotReady.

findpop's coordinator raises ``UpdateFailed(translation_domain=..., translation_key=...)``
when the device is unreachable. Two divergences from upstream showed up in the log as

    Error fetching findpop data:
    Failed to setup platform light for findpop: 'NoneType' object has no attribute 'led_count'

The shim's ``UpdateFailed`` dropped the translation arguments (empty message), and
``async_config_entry_first_refresh`` did not raise ``ConfigEntryNotReady``, so the
integration continued with ``coordinator.data is None`` and the light platform
crashed dereferencing it.
"""

import importlib
import json
import logging
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest

from shim.core import ConfigEntry, HomeAssistant
from shim.import_patch import setup_import_patching
from shim.integrations.loader import IntegrationLoader
from shim.integrations.manager import IntegrationInfo, IntegrationManager
from shim.storage import Storage

DOMAIN = "fake_translated_coordinator"

INIT_TEMPLATE = '''
"""Fake integration whose coordinator fails its first refresh."""

import logging

from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

_LOGGER = logging.getLogger(__name__)


class FakeCoordinator(DataUpdateCoordinator):
    async def _async_update_data(self):
        raise UpdateFailed(
            translation_domain="{domain}",
            translation_key="cannot_connect",
            translation_placeholders={{"error": "boom"}},
            retry_after=30,
        )


async def async_setup_entry(hass, entry):
    coordinator = FakeCoordinator(
        hass, _LOGGER, name="{domain}", config_entry=entry
    )
    await coordinator.async_config_entry_first_refresh()
    # Only reached if the shim wrongly let setup continue with data=None.
    entry.runtime_data = coordinator
    raise AssertionError("setup continued after a failed first refresh")
'''


def _reset_custom_components():
    for name in [
        n for n in sys.modules if n == "custom_components" or n.startswith("custom_components.")
    ]:
        del sys.modules[name]
    importlib.invalidate_caches()


@pytest.fixture
def temp_data_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
async def hass(temp_data_dir):
    hass = HomeAssistant(temp_data_dir)
    setup_import_patching(hass).patch()
    yield hass


@pytest.fixture(autouse=True)
def _cleanup():
    _reset_custom_components()
    yield
    _reset_custom_components()


def _write_integration(shim_dir, domain=DOMAIN):
    integration_dir = shim_dir / "custom_components" / domain
    (integration_dir / "translations").mkdir(parents=True, exist_ok=True)
    (integration_dir / "__init__.py").write_text(
        textwrap.dedent(INIT_TEMPLATE.format(domain=domain))
    )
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
    (integration_dir / "manifest.json").write_text(
        f'{{"domain": "{domain}", "name": "Fake", "version": "1.0.0",'
        ' "config_flow": false, "requirements": []}'
    )
    return integration_dir


def test_update_failed_renders_translated_message(temp_data_dir):
    """Translation arguments produce the integration's message, not ''."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.update_coordinator import UpdateFailed

    integration_dir = _write_integration(temp_data_dir)
    module = type(sys)(f"custom_components.{DOMAIN}")
    module.__file__ = str(integration_dir / "__init__.py")
    sys.modules[f"custom_components.{DOMAIN}"] = module
    try:
        exc = UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="cannot_connect",
            translation_placeholders={"error": "boom"},
        )
        assert isinstance(exc, HomeAssistantError)
        assert str(exc) == "Could not reach the Fake light: boom"
        assert exc.translation_domain == DOMAIN
        assert exc.translation_key == "cannot_connect"
    finally:
        del sys.modules[f"custom_components.{DOMAIN}"]


def test_update_failed_translation_falls_back_to_key(temp_data_dir):
    """A missing translation logs the key, like upstream."""
    from homeassistant.helpers.update_coordinator import UpdateFailed

    exc = UpdateFailed(
        translation_domain="no_such_integration", translation_key="cannot_connect"
    )
    assert str(exc) == "cannot_connect"


async def test_first_refresh_raises_config_entry_not_ready(tmp_path, caplog):
    """A failed first refresh raises ConfigEntryNotReady and logs no error."""
    from homeassistant.exceptions import ConfigEntryNotReady
    from homeassistant.helpers.update_coordinator import (
        DataUpdateCoordinator,
        UpdateFailed,
    )

    hass = HomeAssistant(config_dir=tmp_path)

    class FailingCoordinator(DataUpdateCoordinator):
        async def _async_update_data(self):
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": "boom"},
                retry_after=42,
            )

    coordinator = FailingCoordinator(
        hass, logging.getLogger("test.coordinator"), name=DOMAIN
    )
    with caplog.at_level(logging.ERROR), pytest.raises(ConfigEntryNotReady) as excinfo:
        await coordinator.async_config_entry_first_refresh()

    err = excinfo.value
    assert err.retry_after == 42
    assert err.translation_domain == DOMAIN
    assert err.translation_key == "cannot_connect"
    assert "cannot_connect" in str(err)
    assert coordinator.data is None
    assert coordinator.last_update_success is False
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_loader_retries_instead_of_setting_up_platforms(
    hass, temp_data_dir, monkeypatch, caplog
):
    """The setup path ends in setup_retry, not a platform AttributeError."""
    _reset_custom_components()
    shim_dir = temp_data_dir / "shim"
    integration_manager = IntegrationManager(Storage(shim_dir), shim_dir)
    loader = IntegrationLoader(hass, integration_manager)
    hass.data["integration_loader"] = loader

    _write_integration(shim_dir)
    integration_manager._integrations[DOMAIN] = IntegrationInfo(
        domain=DOMAIN,
        name="Fake",
        version="1.0.0",
        description="Fake translated coordinator",
        source="local",
        repository_url="https://example.com/fake",
        enabled=True,
    )

    scheduled = []
    import homeassistant.helpers.event as ha_event

    monkeypatch.setattr(
        ha_event,
        "async_call_later",
        lambda hass_, delay, action: scheduled.append((delay, action)) or (lambda: None),
    )

    entry = ConfigEntry(
        entry_id=f"{DOMAIN}_entry", version=1, domain=DOMAIN, title="Fake Light"
    )
    await hass.config_entries.async_add(entry)

    with caplog.at_level(logging.INFO):
        assert await loader.setup_integration(entry) is False

    assert entry.state == "setup_retry"
    assert [delay for delay, _ in scheduled] == [30]
    assert any(
        "not ready yet: Could not reach the Fake light: boom" in record.message
        and record.levelno == logging.INFO
        for record in caplog.records
    )
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


async def test_subclass_can_forward_log_failures_positionally(tmp_path):
    """moonraker overrides _async_refresh and calls super()._async_refresh(False).

    The upstream signature accepts ``log_failures`` positionally; making it
    keyword-only broke moonraker's setup with a TypeError.
    """
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

    hass = HomeAssistant(config_dir=tmp_path)

    class ForwardingCoordinator(DataUpdateCoordinator):
        async def _async_update_data(self):
            return {"ok": True}

        async def _async_refresh(self, log_failures: bool = True, *args, **kwargs):
            return await super()._async_refresh(False, *args, **kwargs)

    coordinator = ForwardingCoordinator(
        hass, logging.getLogger("test.coordinator"), name="forwarding"
    )
    await coordinator.async_refresh()
    assert coordinator.last_update_success is True
    assert coordinator.data == {"ok": True}
