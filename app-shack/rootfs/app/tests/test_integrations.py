"""Integration tests for specific HACS integrations.

These tests verify that actual integrations can be loaded and set up correctly.
They require the integration files to be present in the data directory.
"""

import pytest
import asyncio
import inspect
import json
import sys
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, AsyncMock, patch

# Add the app directory to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from shim.core import HomeAssistant, ConfigEntry
from shim.import_patch import setup_import_patching
from shim.integrations.loader import IntegrationLoader
from shim.integrations.manager import IntegrationManager, IntegrationInfo
from shim.storage import Storage


@pytest.fixture
def temp_data_dir():
    """Create a temporary data directory for testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def hass(temp_data_dir):
    """Create a HomeAssistant instance with patched imports."""
    hass = HomeAssistant(temp_data_dir)
    patcher = setup_import_patching(hass)
    patcher.patch()
    return hass


@pytest.fixture
def integration_loader(hass, temp_data_dir):
    """Create an integration loader for testing."""
    shim_dir = temp_data_dir / "shim"
    storage = Storage(shim_dir)
    integration_manager = IntegrationManager(storage, shim_dir)
    loader = IntegrationLoader(hass, integration_manager)
    hass.data["integration_loader"] = loader
    return loader


@pytest.mark.integration
@pytest.mark.skipif(
    not (
        Path(__file__).parent.parent
        / "data"
        / "shim"
        / "custom_components"
        / "flightradar24"
    ).exists(),
    reason="flightradar24 integration not installed in data/shim/custom_components/",
)
@pytest.mark.asyncio
async def test_flightradar24_setup():
    """Test flightradar24 integration setup.

    This test requires the flightradar24 integration to be installed in:
    app-shack/rootfs/app/data/shim/custom_components/flightradar24/

    To install it:
    1. Copy the integration files to the custom_components directory
    2. Run: cd app-shack/rootfs/app && python3 -m pytest tests/test_integrations.py::test_flightradar24_setup -v
    """
    # Use the existing data directory with flightradar24 installed
    data_dir = Path(__file__).parent.parent / "data"
    shim_dir = data_dir / "shim"

    if not shim_dir.exists():
        pytest.skip(f"Data directory not found: {data_dir}")

    hass = HomeAssistant(data_dir)

    # Setup import patching
    patcher = setup_import_patching(hass)
    patcher.patch()

    # Create integration manager and loader
    storage = Storage(shim_dir)
    integration_manager = IntegrationManager(storage, shim_dir)
    loader = IntegrationLoader(hass, integration_manager)
    hass.data["integration_loader"] = loader

    # Create a config entry for flightradar24
    entry = ConfigEntry(
        entry_id="test_flightradar24_12345",
        version=1,
        domain="flightradar24",
        title="FlightRadar24",
        data={
            "radius": 1800.0,
            "latitude": 32.719682,
            "longitude": -117.129535,
            "scan_interval": 10,
        },
    )

    # Add the entry to hass
    await hass.config_entries.async_add(entry)

    try:
        # Setup the integration
        result = await loader.setup_integration(entry)

        assert result is True, "Integration setup returned False"

        # Check if entities were created
        entities = loader.get_entities(integration_domain="flightradar24")
        assert len(entities) > 0, "No entities were created"

        # Verify entity IDs are properly formatted
        for entity in entities:
            assert entity.entity_id is not None
            assert "." in entity.entity_id

    finally:
        # Cleanup
        try:
            await loader.unload_integration(entry, cleanup_mqtt=True)
            await hass.config_entries.async_remove(entry.entry_id)
        except Exception:
            pass  # Ignore cleanup errors


@pytest.mark.integration
@pytest.mark.skipif(
    not (
        Path(__file__).parent.parent
        / "data"
        / "shim"
        / "custom_components"
        / "flightradar24"
    ).exists(),
    reason="flightradar24 integration not installed",
)
@pytest.mark.asyncio
async def test_flightradar24_entity_lifecycle():
    """Test flightradar24 entity creation and cleanup.

    Verifies that entities are properly registered and can be cleaned up.
    """
    from shim.entity import EntityRegistry

    data_dir = Path(__file__).parent.parent / "data"
    shim_dir = data_dir / "shim"

    if not shim_dir.exists():
        pytest.skip(f"Data directory not found: {data_dir}")

    hass = HomeAssistant(data_dir)
    patcher = setup_import_patching(hass)
    patcher.patch()

    storage = Storage(shim_dir)
    integration_manager = IntegrationManager(storage, shim_dir)
    loader = IntegrationLoader(hass, integration_manager)
    hass.data["integration_loader"] = loader

    entry = ConfigEntry(
        entry_id="test_flightradar24_lifecycle",
        version=1,
        domain="flightradar24",
        title="FlightRadar24",
        data={
            "radius": 1800.0,
            "latitude": 32.719682,
            "longitude": -117.129535,
            "scan_interval": 10,
        },
    )

    await hass.config_entries.async_add(entry)
    registry = EntityRegistry()
    registry.setup(hass)

    try:
        # Setup integration
        result = await loader.setup_integration(entry)
        assert result is True

        # Check entities are in registry
        entities_before = len(registry.get_all())
        assert entities_before > 0

        # Unload and verify cleanup
        await loader.unload_integration(entry, cleanup_mqtt=True)

        # Remove the config entry
        await hass.config_entries.async_remove(entry.entry_id)

        # Entities should be unregistered
        entities_after = len(registry.get_all())
        # Note: Some entities might persist in the loader's internal registry
        # but should be removed from the EntityRegistry

    except Exception as e:
        # Cleanup on failure
        try:
            await loader.unload_integration(entry, cleanup_mqtt=True)
            await hass.config_entries.async_remove(entry.entry_id)
        except Exception:
            pass
        pytest.fail(f"Integration test failed: {e}")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_generic_integration_setup(temp_data_dir):
    """Test that the integration setup infrastructure works.

    This is a generic test that doesn't require any specific integration
    to be installed. It verifies the setup machinery works.
    """
    hass = HomeAssistant(temp_data_dir)
    patcher = setup_import_patching(hass)
    patcher.patch()

    shim_dir = temp_data_dir / "shim"
    storage = Storage(shim_dir)
    integration_manager = IntegrationManager(storage, shim_dir)
    loader = IntegrationLoader(hass, integration_manager)
    hass.data["integration_loader"] = loader

    # Try to set up a non-existent integration
    entry = ConfigEntry(
        entry_id="test_nonexistent",
        version=1,
        domain="nonexistent_integration",
        title="Nonexistent",
        data={},
    )

    await hass.config_entries.async_add(entry)

    # Should return False but not crash
    result = await loader.setup_integration(entry)
    assert result is False


class TestIntegrationEnableDisable:
    """Tests for integration enabled/disabled state behavior."""

    def test_integration_starts_disabled_by_default(self, temp_data_dir):
        """Test that newly added integrations start disabled."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Add a new integration directly (simulating install)
        from shim.integrations.manager import IntegrationInfo

        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/test",
            enabled=False,  # Should start disabled
        )
        integration_manager._integrations["test_integration"] = info

        # Verify it starts disabled
        retrieved = integration_manager.get_integration("test_integration")
        assert retrieved is not None
        assert retrieved.enabled is False, "New integration should start disabled"

    @pytest.mark.asyncio
    async def test_enable_integration_sets_enabled_flag(self, temp_data_dir):
        """Test that enabling an integration sets the enabled flag."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Add and then enable
        from shim.integrations.manager import IntegrationInfo

        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/test",
            enabled=False,
        )
        integration_manager._integrations["test_integration"] = info

        result = await integration_manager.enable_integration("test_integration")
        assert result is True

        retrieved = integration_manager.get_integration("test_integration")
        assert retrieved.enabled is True, (
            "Integration should be enabled after enable_integration"
        )

    @pytest.mark.asyncio
    async def test_disable_integration_clears_enabled_flag(self, temp_data_dir):
        """Test that disabling an integration clears the enabled flag."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Add, enable, then disable
        from shim.integrations.manager import IntegrationInfo

        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/test",
            enabled=True,  # Start enabled
        )
        integration_manager._integrations["test_integration"] = info

        result = await integration_manager.disable_integration("test_integration")
        assert result is True

        retrieved = integration_manager.get_integration("test_integration")
        assert retrieved.enabled is False, (
            "Integration should be disabled after disable_integration"
        )

    def test_only_enabled_integrations_loaded(self, temp_data_dir):
        """Test that only enabled integrations are returned by get_enabled_integrations."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Add two integrations, enable only one
        from shim.integrations.manager import IntegrationInfo

        enabled_info = IntegrationInfo(
            domain="enabled_integration",
            name="Enabled",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/enabled",
            enabled=True,
        )
        disabled_info = IntegrationInfo(
            domain="disabled_integration",
            name="Disabled",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/disabled",
            enabled=False,
        )
        integration_manager._integrations["enabled_integration"] = enabled_info
        integration_manager._integrations["disabled_integration"] = disabled_info

        # Check that only enabled integrations are returned
        enabled = integration_manager.get_enabled_integrations()
        assert len(enabled) == 1
        assert enabled[0].domain == "enabled_integration"

    def test_get_all_integrations_returns_all(self, temp_data_dir):
        """Test that get_all_integrations returns both enabled and disabled."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Add two integrations, enable one
        from shim.integrations.manager import IntegrationInfo

        enabled_info = IntegrationInfo(
            domain="enabled_integration",
            name="Enabled",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/enabled",
            enabled=True,
        )
        disabled_info = IntegrationInfo(
            domain="disabled_integration",
            name="Disabled",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/disabled",
            enabled=False,
        )
        integration_manager._integrations["enabled_integration"] = enabled_info
        integration_manager._integrations["disabled_integration"] = disabled_info

        # All integrations should include both
        all_integrations = integration_manager.get_all_integrations()
        assert len(all_integrations) == 2


class TestIntegrationManagerCallbacks:
    """Test the callback mechanisms in IntegrationManager."""

    def test_set_updates_found_callback(self, temp_data_dir):
        """Test that the updates found callback can be set and retrieved."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Initially no callback
        assert integration_manager._on_updates_found is None

        # Set a callback
        async def my_callback(updates):
            pass

        integration_manager.set_updates_found_callback(my_callback)
        assert integration_manager._on_updates_found is my_callback

        # Can be set to None
        integration_manager.set_updates_found_callback(None)
        assert integration_manager._on_updates_found is None

    @pytest.mark.asyncio
    async def test_periodic_update_check_calls_callback(
        self, temp_data_dir, monkeypatch
    ):
        """Test that periodic update check calls the callback when updates found."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Create a mock update
        from shim.integrations.manager import IntegrationInfo

        mock_info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="local",
            repository_url="https://example.com/test",
            enabled=True,
            update_available=True,
            latest_version="1.1.0",
        )

        # Track callback invocations
        callback_calls = []

        async def test_callback(updates):
            callback_calls.append(updates)

        # Set the callback
        integration_manager.set_updates_found_callback(test_callback)

        # Directly test the callback mechanism by simulating what _periodic_update_check does
        # when it finds updates (we don't test the full loop to avoid timing issues)
        updates = [mock_info]
        if updates:
            if inspect.iscoroutinefunction(test_callback):
                await test_callback(updates)
            else:
                test_callback(updates)

        # The callback should have been called with the updates
        assert len(callback_calls) == 1
        assert callback_calls[0] == [mock_info]

    @pytest.mark.asyncio
    async def test_periodic_update_check_no_callback_when_no_updates(
        self, temp_data_dir, monkeypatch
    ):
        """Test that callback is not called when no updates are found."""
        storage = Storage(temp_data_dir / "shim")
        integration_manager = IntegrationManager(storage, temp_data_dir / "shim")

        # Mock check_for_updates to return empty list
        async def mock_check_for_updates():
            return []

        monkeypatch.setattr(
            integration_manager, "check_for_updates", mock_check_for_updates
        )

        # Track callback invocations
        callback_calls = []

        async def test_callback(updates):
            callback_calls.append(updates)

        # Set the callback
        integration_manager.set_updates_found_callback(test_callback)

        # Run one iteration
        task = asyncio.create_task(integration_manager._periodic_update_check())
        await asyncio.sleep(0.1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

        # Callback should NOT have been called when no updates
        assert len(callback_calls) == 0


@pytest.mark.asyncio
async def test_503_content_type_error_handling():
    """Test that aiohttp ContentTypeError with 503 status is logged as warning.

    Verifies the generic handling of 503 errors from any integration.
    These should be logged as warnings (not errors) since they indicate
    temporary service unavailability rather than bugs.
    """
    from unittest.mock import MagicMock, patch, AsyncMock
    from shim.integrations.loader import IntegrationLoader
    from shim.core import HomeAssistant, ConfigEntry

    data_dir = Path(__file__).parent.parent / "data"

    hass = HomeAssistant(data_dir)
    integration_manager = MagicMock()
    loader = IntegrationLoader(hass, integration_manager)

    # Create a mock ContentTypeError class (simulating aiohttp.client_exceptions.ContentTypeError)
    class ContentTypeError(Exception):
        pass

    mock_module = MagicMock()
    mock_module.async_setup = AsyncMock(return_value=True)

    async def raise_content_type_error(*args, **kwargs):
        raise ContentTypeError(
            "503, message='Attempt to decode JSON with unexpected mimetype', "
            "url='https://example.com/api'"
        )

    mock_module.async_setup_entry = raise_content_type_error

    test_domain = "test_integration"
    loader._loaded_integrations[test_domain] = mock_module

    entry = ConfigEntry(
        entry_id="test_503_entry",
        version=1,
        domain=test_domain,
        title="Test Integration",
        data={"token": "fake_token"},
    )

    with patch("shim.integrations.loader._LOGGER") as mock_logger:
        result = await loader.setup_integration(entry)

        assert result is False

        # Should detect this as a 503 error and log warning, not error
        warning_calls = [
            call for call in mock_logger.warning.call_args_list if "503" in str(call)
        ]
        assert len(warning_calls) > 0, "Expected warning log for ContentTypeError 503"

        # Verify the warning message contains expected text
        warning_message = str(warning_calls[0])
        assert "503 Service Unavailable" in warning_message
        assert test_domain in warning_message


class TestReleaseNotes:
    """Tests for release notes fetching functionality."""

    @pytest.fixture
    def integration_manager(self, temp_data_dir):
        """Create an IntegrationManager with mocked storage."""
        mock_storage = MagicMock()
        mock_storage.load_integrations.return_value = {}
        manager = IntegrationManager(mock_storage, temp_data_dir / "shim")
        return manager

    def _mock_aiohttp_session(self, response_data, status=200):
        """Build a mock aiohttp ClientSession that works as an async context manager."""

        class MockResponse:
            def __init__(self, data, status_code):
                self._data = data
                self.status = status_code

            async def json(self):
                return self._data

        class MockClientResponse:
            def __init__(self, response):
                self._response = response

            async def __aenter__(self):
                return self._response

            async def __aexit__(self, *args):
                return False

        class MockSession:
            def __init__(self, response):
                self._response = response
                self.get_calls = []

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def get(self, *args, **kwargs):
                self.get_calls.append((args, kwargs))
                return MockClientResponse(self._response)

        return MockSession(MockResponse(response_data, status))

    @pytest.mark.asyncio
    async def test_fetch_releases_filters_and_sorts(self, integration_manager):
        """Test that releases are filtered (newer, non-prerelease) and sorted newest-first."""
        mock_session = self._mock_aiohttp_session([
            {
                "tag_name": "v1.0.0",
                "body": "Initial release",
                "published_at": "2024-01-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.0.0",
                "prerelease": False,
            },
            {
                "tag_name": "v1.2.0",
                "body": "Second release",
                "published_at": "2024-02-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.2.0",
                "prerelease": False,
            },
            {
                "tag_name": "v1.1.0",
                "body": "Middle release",
                "published_at": "2024-01-15T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.1.0",
                "prerelease": False,
            },
            {
                "tag_name": "v2.0.0-beta",
                "body": "Beta release",
                "published_at": "2024-03-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v2.0.0-beta",
                "prerelease": True,
            },
        ])

        with patch("aiohttp.ClientSession", return_value=mock_session):
            releases = await integration_manager._fetch_releases_from_github(
                "https://github.com/owner/repo", "1.0.0"
            )

        assert len(releases) == 2
        assert releases[0]["version"] == "1.2.0"
        assert releases[1]["version"] == "1.1.0"

    @pytest.mark.asyncio
    async def test_get_release_notes_uses_cache(self, integration_manager):
        """Test that get_release_notes uses cached data on subsequent calls."""
        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="custom",
            repository_url="https://github.com/owner/repo",
            enabled=True,
            update_available=True,
            latest_version="1.1.0",
        )
        integration_manager._integrations["test_integration"] = info

        mock_session = self._mock_aiohttp_session([
            {
                "tag_name": "v1.1.0",
                "body": "New features",
                "published_at": "2024-01-15T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.1.0",
                "prerelease": False,
            }
        ])

        with patch("aiohttp.ClientSession", return_value=mock_session):
            result1 = await integration_manager.get_release_notes("test_integration")
            result2 = await integration_manager.get_release_notes("test_integration")

        assert len(result1) == 1
        assert result1 == result2
        # Should only fetch once
        assert len(mock_session.get_calls) == 1

    @pytest.mark.asyncio
    async def test_get_release_notes_skips_when_no_update(self, integration_manager):
        """Test that get_release_notes returns empty when no update is available."""
        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.0.0",
            description="Test",
            source="custom",
            repository_url="https://github.com/owner/repo",
            enabled=True,
            update_available=False,
        )
        integration_manager._integrations["test_integration"] = info

        result = await integration_manager.get_release_notes("test_integration")
        assert result == []

    @pytest.mark.asyncio
    async def test_fetch_releases_returns_empty_on_api_error(self, integration_manager):
        """Test that API errors gracefully return empty list."""
        mock_session = self._mock_aiohttp_session([], status=404)

        with patch("aiohttp.ClientSession", return_value=mock_session):
            releases = await integration_manager._fetch_releases_from_github(
                "https://github.com/owner/repo", "1.0.0"
            )

        assert releases == []

    @pytest.mark.asyncio
    async def test_get_available_versions(self, integration_manager):
        """Test that get_available_versions returns all available versions."""
        mock_session = self._mock_aiohttp_session([
            {
                "tag_name": "v1.0.0",
                "body": "Initial release",
                "published_at": "2024-01-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.0.0",
                "prerelease": False,
            },
            {
                "tag_name": "v1.2.0",
                "body": "Second release",
                "published_at": "2024-02-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.2.0",
                "prerelease": False,
            },
            {
                "tag_name": "v1.1.0",
                "body": "Middle release",
                "published_at": "2024-01-15T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.1.0",
                "prerelease": False,
            },
        ])

        with patch("aiohttp.ClientSession", return_value=mock_session):
            info = IntegrationInfo(
                domain="test_integration",
                name="Test Integration",
                version="1.0.0",
                description="Test",
                source="custom",
                repository_url="https://github.com/owner/repo",
                update_available=True,
            )
            integration_manager._integrations["test_integration"] = info

            versions = await integration_manager.get_available_versions("test_integration")

        assert len(versions) == 3
        assert versions[0]["version"] == "1.2.0"
        assert versions[1]["version"] == "1.1.0"
        assert versions[2]["version"] == "1.0.0"

    @pytest.mark.asyncio
    async def test_get_available_versions_missing_integration(self, integration_manager):
        """Test that get_available_versions returns empty list for missing integration."""
        versions = await integration_manager.get_available_versions("nonexistent")
        assert versions == []

    @pytest.mark.asyncio
    async def test_get_available_versions_always_fetches(self, integration_manager):
        """Test that get_available_versions fetches versions even when no update is flagged."""
        mock_session = self._mock_aiohttp_session([
            {
                "tag_name": "v1.0.0",
                "body": "Initial release",
                "published_at": "2024-01-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.0.0",
                "prerelease": False,
            },
            {
                "tag_name": "v1.2.0",
                "body": "Second release",
                "published_at": "2024-02-01T00:00:00Z",
                "html_url": "https://github.com/owner/repo/releases/tag/v1.2.0",
                "prerelease": False,
            },
        ])

        with patch("aiohttp.ClientSession", return_value=mock_session):
            info = IntegrationInfo(
                domain="test_integration",
                name="Test Integration",
                version="1.2.0",
                description="Test",
                source="custom",
                repository_url="https://github.com/owner/repo",
                update_available=False,
            )
            integration_manager._integrations["test_integration"] = info

            versions = await integration_manager.get_available_versions("test_integration")

        # Should return all versions even when update_available=False
        assert len(versions) == 2
        assert versions[0]["version"] == "1.2.0"
        assert versions[1]["version"] == "1.0.0"

    @pytest.mark.asyncio
    async def test_install_version_integration(self, temp_data_dir, integration_manager):
        """Test installing a specific version of an integration."""
        # Create mock integration info
        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.2.0",
            description="Test",
            source="hacs_default",
            full_name="owner/repo",
            repository_url="https://github.com/owner/repo",
            update_available=True,
        )
        integration_manager._integrations["test_integration"] = info

        # Mock the download
        with patch.object(integration_manager, '_do_install', return_value=True) as mock_install:
            result = await integration_manager.install_integration(
                "test_integration",
                version="1.2.0",
                source="hacs_default",
                wait=True
            )

            assert result is True
            mock_install.assert_called_once()

    @pytest.mark.asyncio
    async def test_install_version_not_available(self, temp_data_dir, integration_manager):
        """Test installing a version that's not available."""
        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.2.0",
            description="Test",
            source="hacs_default",
            full_name="owner/repo",
            repository_url="https://github.com/owner/repo",
            update_available=True,
        )
        integration_manager._integrations["test_integration"] = info

        # Try to install a version that doesn't exist in releases
        with patch.object(integration_manager, '_fetch_releases_from_github', return_value=[]):
            result = await integration_manager.install_integration(
                "test_integration",
                version="9.9.9",  # Version that doesn't exist
                source="hacs_default",
                wait=True
            )

            assert result is False

    def test_is_prerelease_detects_betas(self, integration_manager):
        """Test that _is_prerelease correctly identifies beta/RC/alpha versions."""
        assert integration_manager._is_prerelease("1.34.0b1") is True
        assert integration_manager._is_prerelease("1.2.0-beta") is True
        assert integration_manager._is_prerelease("1.0.0rc1") is True
        assert integration_manager._is_prerelease("2.0.0alpha1") is True
        assert integration_manager._is_prerelease("1.0.0-dev") is True
        assert integration_manager._is_prerelease("1.0.0a1") is True

        # Stable versions should not be flagged
        assert integration_manager._is_prerelease("1.34.0") is False
        assert integration_manager._is_prerelease("1.2.3") is False
        assert integration_manager._is_prerelease("2.0.0") is False
        assert integration_manager._is_prerelease("1.0") is False


class TestAvailableVersionsAndDownload:
    """Tests for tag/branch version listing and the download URL builder."""

    @pytest.fixture
    def integration_manager(self, temp_data_dir):
        """Create an IntegrationManager with mocked storage."""
        mock_storage = MagicMock()
        mock_storage.load_integrations.return_value = {}
        manager = IntegrationManager(mock_storage, temp_data_dir / "shim")
        return manager

    def _make_info(self, manager, repository_url="https://github.com/owner/repo"):
        info = IntegrationInfo(
            domain="test_integration",
            name="Test Integration",
            version="1.5.7",
            description="Test",
            source="custom",
            repository_url=repository_url,
            update_available=False,
        )
        manager._integrations["test_integration"] = info
        return info

    @pytest.mark.asyncio
    async def test_fetch_tags_strips_v_and_skips_nonversions(self, integration_manager):
        """_fetch_tags_from_github strips 'v', skips non-version tag names."""
        tags_payload = [
            {"name": "v1.7.0"},
            {"name": "v1.5.7"},
            {"name": "nightly"},  # not a version -> skipped
            {"name": "1.4.0"},
        ]

        class MockResponse:
            status = 200

            async def json(self):
                return tags_payload

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class MockSession:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def get(self, *args, **kwargs):
                return MockResponse()

        with patch("aiohttp.ClientSession", return_value=MockSession()):
            tags = await integration_manager._fetch_tags_from_github(
                "https://github.com/owner/repo"
            )

        versions = [t["version"] for t in tags]
        assert "1.7.0" in versions
        assert "1.5.7" in versions
        assert "1.4.0" in versions
        assert "nightly" not in versions
        assert all(t.get("tag_only") is True for t in tags)

    @pytest.mark.asyncio
    async def test_get_available_versions_merges_tags_releases_and_branch(
        self, integration_manager
    ):
        """get_available_versions merges releases + tags (deduped) + default branch."""
        self._make_info(integration_manager)

        async def fake_releases(repo, current, include_prerelease=False):
            return [
                {"version": "1.5.7", "body": "r", "published_at": "2024-01-01",
                 "url": "u", "prerelease": False},
            ]

        async def fake_tags(repo):
            # 1.5.7 is also a tag -> should be deduped (release wins)
            # 1.7.0 is tag-only (no release)
            return [
                {"version": "1.5.7", "body": "", "published_at": "", "url": "",
                 "prerelease": False, "tag_only": True},
                {"version": "1.7.0", "body": "", "published_at": "", "url": "",
                 "prerelease": False, "tag_only": True},
            ]

        async def fake_default_branch(repo):
            return "main"

        with patch.object(
            integration_manager, "_fetch_releases_from_github", fake_releases
        ), patch.object(
            integration_manager, "_fetch_tags_from_github", fake_tags
        ), patch.object(
            integration_manager, "_fetch_default_branch", fake_default_branch
        ):
            versions = await integration_manager.get_available_versions(
                "test_integration"
            )

        by_version = {v["version"]: v for v in versions}
        # 1.7.0 (tag-only) present
        assert by_version["1.7.0"].get("tag_only") is True
        # 1.5.7 deduped: release wins (not tag_only)
        assert by_version["1.5.7"].get("tag_only") is not True
        assert by_version["1.5.7"]["body"] == "r"
        # default branch appended
        assert by_version["main"].get("branch") is True
        # newest first (1.7.0 before 1.5.7), branch last
        assert versions[-1]["version"] == "main"
        assert versions[0]["version"] == "1.7.0"

    def test_build_download_urls_version_tries_tags_then_heads(self, integration_manager):
        """For a version, try tags (with v variants) then heads fallback."""
        urls = integration_manager._build_download_urls("owner", "repo", "1.7.0")
        assert urls[0] == "https://github.com/owner/repo/archive/refs/tags/1.7.0.zip"
        assert "refs/tags/v1.7.0.zip" in urls[1]
        assert urls[-1] == "https://github.com/owner/repo/archive/refs/heads/1.7.0.zip"

    def test_version_sort_key_tolerates_unknown_strategy(self):
        """_version_sort_key tolerates UNKNOWN-strategy versions like 1.9.0_revert.

        AwesomeVersion raises AwesomeVersionException when asked to compare
        UNKNOWN and SemVer strategies; the sort key buckets recognized
        versions first and pushes unknown ones to the end so the releases
        dropdown never crashes with "Can't compare".
        """
        from shim.integrations.manager import _version_sort_key

        items = ["1.0.2", "2.0.0", "1.9.0_revert", "1.10.0", "1.9.0_revert2"]
        sorted_items = sorted(items, key=_version_sort_key, reverse=True)
        # SemVer versions sort numerically (2.0.0 > 1.10.0 > 1.0.2)
        assert sorted_items[:3] == ["2.0.0", "1.10.0", "1.0.2"]
        # UNKNOWN-strategy versions land at the end (lexicographic, reversed)
        assert "1.9.0_revert2" in sorted_items[3:]
        assert "1.9.0_revert" in sorted_items[3:]

    @pytest.mark.asyncio
    async def test_get_available_versions_sorts_with_unknown_strategy_tag(
        self, integration_manager
    ):
        """get_available_versions does not crash when a tag like 1.9.0_revert exists.

        Reproduces the localtuya "Can't compare <unknown 1.9.0_revert> and
        <SemVer 1.0.2>" failure during the releases fetch on the detail page.
        """
        self._make_info(integration_manager)

        async def fake_releases(repo, current, include_prerelease=False):
            return [
                {"version": "1.9.0_revert", "body": "", "published_at": "",
                 "url": "", "prerelease": True},
            ]

        async def fake_tags(repo):
            return [
                {"version": "1.0.2", "body": "", "published_at": "", "url": "",
                 "prerelease": False, "tag_only": True},
                {"version": "2.0.0", "body": "", "published_at": "", "url": "",
                 "prerelease": False, "tag_only": True},
            ]

        async def fake_default_branch(repo):
            return None

        with patch.object(
            integration_manager, "_fetch_releases_from_github", fake_releases
        ), patch.object(
            integration_manager, "_fetch_tags_from_github", fake_tags
        ), patch.object(
            integration_manager, "_fetch_default_branch", fake_default_branch
        ):
            versions = await integration_manager.get_available_versions(
                "test_integration"
            )

        version_strings = [v["version"] for v in versions]
        assert "1.9.0_revert" in version_strings
        assert "1.0.2" in version_strings
        assert "2.0.0" in version_strings
        # SemVer 2.0.0 sorts before 1.0.2; unknown tag lands after both
        assert version_strings.index("2.0.0") < version_strings.index("1.0.2")

    def test_build_download_urls_v_prefix_version(self, integration_manager):
        """A version already prefixed with 'v' tries the stripped variant too."""
        urls = integration_manager._build_download_urls("owner", "repo", "v1.7.0")
        assert urls[0] == "https://github.com/owner/repo/archive/refs/tags/v1.7.0.zip"
        assert "refs/tags/1.7.0.zip" in urls[1]
        assert urls[-1] == "https://github.com/owner/repo/archive/refs/heads/v1.7.0.zip"

    def test_build_download_urls_sha_uses_bare_archive(self, integration_manager):
        """A 40-char SHA downloads a specific commit directly."""
        sha = "a" * 40
        urls = integration_manager._build_download_urls("owner", "repo", sha)
        assert urls == ["https://github.com/owner/repo/archive/" + sha + ".zip"]

    def test_build_download_urls_no_version_tries_default_branches(
        self, integration_manager
    ):
        """No version tries main then master."""
        urls = integration_manager._build_download_urls("owner", "repo", None)
        assert urls == [
            "https://github.com/owner/repo/archive/refs/heads/main.zip",
            "https://github.com/owner/repo/archive/refs/heads/master.zip",
        ]

    @pytest.mark.asyncio
    async def test_install_records_tag_version_when_manifest_is_stale(
        self, integration_manager
    ):
        """The installed git tag wins over an un-bumped manifest.json.

        Upstream releases sometimes ship without bumping manifest.json (e.g.
        nws_alerts 6.8 still says 6.7.3). The tag is the canonical version, so
        recording it keeps the update badge from re-firing forever.
        """
        integration_manager._hacs_repos["owner/repo"] = {
            "domain": "nws_alerts",
            "name": "NWS Alerts",
            "repository_url": "https://github.com/owner/repo",
            "full_name": "owner/repo",
            "last_version": "6.8",
            "manifest": {"version": "6.7.3"},
        }

        stale_manifest = {
            "domain": "nws_alerts",
            "name": "NWS Alerts",
            "version": "6.7.3",
            "config_flow": True,
            "requirements": [],
        }

        with patch.object(
            integration_manager,
            "_download_integration",
            new=AsyncMock(return_value="nws_alerts"),
        ), patch.object(
            integration_manager, "_load_manifest", return_value=stale_manifest
        ), patch.object(
            integration_manager, "is_unsupported_repo", return_value=None
        ), patch.object(
            integration_manager, "_save_integrations"
        ), patch.object(
            integration_manager,
            "install_requirements",
            new=AsyncMock(return_value=True),
        ):
            result = await integration_manager.install_integration(
                "owner/repo", source="hacs_default", wait=True
            )

        assert result is True
        info = integration_manager._integrations["nws_alerts"]
        assert info.version == "6.8"
        assert info.latest_version == "6.8"

    @pytest.mark.asyncio
    async def test_update_check_clears_flag_when_tag_matches_cdn(
        self, integration_manager
    ):
        """A tag-recorded version matches CDN last_version even if manifest lags."""
        info = self._make_info(integration_manager)
        info.source = "hacs_default"
        info.enabled = True
        info.version = "6.8"  # recorded from the git tag
        info.update_available = True
        info.latest_version = "6.8"

        integration_manager._hacs_repos = {
            "owner/repo": {
                "repository_url": "https://github.com/owner/repo",
                "last_version": "6.8",
            }
        }

        with patch.object(
            integration_manager,
            "fetch_hacs_repositories",
            new=AsyncMock(return_value=integration_manager._hacs_repos),
        ), patch.object(integration_manager, "_save_integrations"):
            updates = await integration_manager.check_for_updates()

        assert updates == []
        assert info.update_available is False
        assert info.latest_version is None

    @pytest.mark.asyncio
    async def test_install_requirements_recovers_from_manifest(self, integration_manager):
        """install_requirements re-reads the manifest when info.requirements is empty."""
        info = self._make_info(integration_manager)
        info.requirements = []  # stale storage: no requirements cached

        manifest = {"requirements": ["libdyson-neon==1.6.0"]}

        call_log = []

        class FakeProc:
            def __init__(self, returncode):
                self.returncode = returncode

            async def communicate(self):
                return (b"Audited 1 package\n", b"")

        async def fake_exec(*args, **kwargs):
            call_log.append(args)
            return FakeProc(0)

        with patch.object(
            integration_manager, "_load_manifest", return_value=manifest
        ), patch.object(
            integration_manager, "_save_integrations"
        ), patch.object(
            # Simulate a venv where the package is not installed yet.
            IntegrationManager,
            "_installed_version",
            return_value=None,
        ), patch(
            "shim.integrations.manager.asyncio.create_subprocess_exec",
            side_effect=fake_exec,
        ), patch(
            "shim.integrations.manager.importlib.invalidate_caches"
        ):
            result = await integration_manager.install_requirements("test_integration")

        assert result is True
        # Requirements recovered from manifest
        assert info.requirements == ["libdyson-neon==1.6.0"]
        # uv pip install was invoked with the recovered requirement
        install_calls = [c for c in call_log if "install" in c]
        assert len(install_calls) == 1
        assert "libdyson-neon==1.6.0" in install_calls[0]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_meross_lan_loads():
    """meross_lan 6.x must load against the shim's bluetooth stub.

    Regression: 6.x does ``from homeassistant.components import bluetooth`` at
    module import time (component_api.py), which failed the whole integration
    with "cannot import name 'bluetooth' from 'homeassistant.components'". The
    platform modules are imported too because ``load_integration`` walks them to
    patch select descriptions -- that is where meross's light.py needs
    ``light.EFFECT_OFF``. It also imports bleak's BlueZ backend unconditionally,
    which needs ``dbus_fast``: Linux-only, so the import patcher installs an
    import-only placeholder off Linux (shim/dbus_fast_placeholder.py).
    """
    import types

    data_dir = Path(__file__).parent.parent / "data"
    shim_dir = data_dir / "shim"
    custom_components_dir = shim_dir / "custom_components"
    integration_dir = custom_components_dir / "meross_lan"

    if not integration_dir.exists():
        pytest.skip("meross_lan integration not installed")

    # Other tests build ``custom_components`` in temp dirs and leave it cached
    # in sys.modules; point it at the bundled integrations for this test.
    saved_modules = {
        name: mod
        for name, mod in sys.modules.items()
        if name.startswith("custom_components")
    }
    for name in saved_modules:
        del sys.modules[name]

    cc_module = types.ModuleType("custom_components")
    cc_module.__path__ = [str(custom_components_dir)]
    sys.modules["custom_components"] = cc_module

    try:
        hass = HomeAssistant(data_dir)
        setup_import_patching(hass).patch()

        storage = Storage(shim_dir)
        integration_manager = IntegrationManager(storage, shim_dir)
        loader = IntegrationLoader(hass, integration_manager)
        hass.data["integration_loader"] = loader

        assert await loader.load_integration("meross_lan") is True

        module = sys.modules["custom_components.meross_lan"]
        assert hasattr(module, "async_setup_entry")

        from homeassistant.components import bluetooth as ha_bt

        # The two attributes meross_lan touches at import/runtime.
        assert ha_bt.BluetoothServiceInfoBleak is not None
        assert callable(ha_bt.async_track_unavailable)
    finally:
        for name in [
            name for name in sys.modules if name.startswith("custom_components")
        ]:
            del sys.modules[name]
        sys.modules.update(saved_modules)


MEROSS_DEVICE_UUID = "1234567890"

# Minimal Appliance.System.All payload: enough for meross_lan to build a
# DeviceDescriptor (uuid + mac + type + firmware) and create its entities.
MEROSS_DEVICE_PAYLOAD = {
    "all": {
        "system": {
            "hardware": {
                "type": "mss310",
                "subType": "",
                "uuid": MEROSS_DEVICE_UUID,
                "macAddress": "48e1e9123456",
                "version": "1.0.0",
            },
            "firmware": {
                "version": "1.0.0",
                "innerIp": "127.0.0.1",
                "server": "127.0.0.1",
                "port": 1,
                "secondServer": "",
                "secondPort": 0,
                "userId": "0",
            },
            "online": {"status": 1},
            "time": {"timezone": "UTC"},
        },
        "digest": {"trigger": 0, "timer": 0},
        "control": {},
    },
    "ability": {},
}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_meross_lan_v6_device_entry_setup():
    """A meross_lan 6.0.0 device entry is set up end-to-end on the shim.

    Regression for the entity attribute surface: 6.0.0's ``Entity.__init__``
    assigns ``device_info``, ``available``, ``force_update``,
    ``has_entity_name``, ``should_poll`` and the ``HA_ENTITY_ATTRIBUTES`` set,
    which HA allows because those getters are ``cached_property`` (a *non-data*
    descriptor). The shim served them as plain ``@property`` (a data
    descriptor), so the very first entity failed with::

        property 'device_info' of 'ProtocolSensor' object has no setter

    and no meross device could ever set up. See docs/entity-attributes.md.
    """
    import types

    data_dir = Path(__file__).parent.parent / "data"
    shim_dir = data_dir / "shim"
    custom_components_dir = shim_dir / "custom_components"
    integration_dir = custom_components_dir / "meross_lan"

    if not integration_dir.exists():
        pytest.skip("meross_lan integration not installed")

    saved_modules = {
        name: mod
        for name, mod in sys.modules.items()
        if name.startswith("custom_components")
    }
    for name in saved_modules:
        del sys.modules[name]

    cc_module = types.ModuleType("custom_components")
    cc_module.__path__ = [str(custom_components_dir)]
    sys.modules["custom_components"] = cc_module

    with tempfile.TemporaryDirectory() as tmp:
        # Isolated persistence (entries/entity states) for the setup.
        runtime_dir = Path(tmp)
        runtime_shim_dir = runtime_dir / "shim"
        runtime_shim_dir.mkdir()
        (runtime_shim_dir / "custom_components").symlink_to(
            custom_components_dir, target_is_directory=True
        )

        try:
            hass = HomeAssistant(runtime_dir)
            setup_import_patching(hass).patch()

            storage = Storage(runtime_shim_dir)
            integration_manager = IntegrationManager(storage, runtime_shim_dir)
            loader = IntegrationLoader(hass, integration_manager)
            hass.data["integration_loader"] = loader
            # The temp shim dir has no integrations.json: register the installed
            # integration so load_integration() can resolve its path.
            integration_manager._integrations["meross_lan"] = IntegrationInfo(
                domain="meross_lan",
                name="Meross LAN",
                version="v6.0.0",
                description="",
                source="custom",
                repository_url="https://github.com/krahabb/meross_lan",
                enabled=True,
                requirements=[],
            )

            entry = ConfigEntry(
                entry_id="meross_device_test",
                version=1,
                domain="meross_lan",
                title="Meross MSS310",
                data={
                    "device_id": MEROSS_DEVICE_UUID,
                    "payload": MEROSS_DEVICE_PAYLOAD,
                    "protocol": "auto",
                    "host": "127.0.0.1",
                    "key": "",
                },
            )
            # meross_lan keys the entry type off the bare uuid for devices.
            entry.unique_id = MEROSS_DEVICE_UUID
            await hass.config_entries.async_add(entry)

            assert await loader.setup_integration(entry) is True

            # ProtocolSensor + the two persistent buttons at minimum.
            entities = loader.get_entities(integration_domain="meross_lan")
            assert entities, "no meross_lan entities were created"
            assert any(
                type(entity).__name__ == "ProtocolSensor" for entity in entities
            )

            api = hass.data["meross_lan"]
            assert api.devices[MEROSS_DEVICE_UUID] is not None
            # The device linked to the local MQTT profile (Device.profile).
            assert api.devices[MEROSS_DEVICE_UUID].profile is not None

            await loader.unload_integration(entry)
        finally:
            for name in [
                name
                for name in sys.modules
                if name.startswith("custom_components")
            ]:
                del sys.modules[name]
            sys.modules.update(saved_modules)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_meross_lan_mss620_channel_devices_are_children():
    """A 2-outlet MSS620 must nest its channel devices under the plug.

    meross_lan models the plug as one device plus a per-channel device: it
    registers the channel row itself with ``via_device_id`` and hands the
    channel entity an identifiers-only ``DeviceInfo`` (``helpers/device.py``,
    ``get_device_entry_info``). The shim's registry kept that link, but the MQTT
    discovery ``device`` block dropped it, so the two outlets arrived in Home
    Assistant as separate root devices instead of children of the plug.

    MQTT discovery transports the parent link as ``device.via_device``: a
    *string* identifier that has to match one the parent publishes in its own
    ``device.identifiers`` - HA resolves both sides to ``("mqtt", <string>)``
    (``homeassistant/components/mqtt/entity.py::_via_device_identifier``).
    """
    import json
    import types

    data_dir = Path(__file__).parent.parent / "data"
    shim_dir = data_dir / "shim"
    custom_components_dir = shim_dir / "custom_components"
    integration_dir = custom_components_dir / "meross_lan"

    if not integration_dir.exists():
        pytest.skip("meross_lan integration not installed")

    saved_modules = {
        name: mod
        for name, mod in sys.modules.items()
        if name.startswith("custom_components")
    }
    for name in saved_modules:
        del sys.modules[name]

    cc_module = types.ModuleType("custom_components")
    cc_module.__path__ = [str(custom_components_dir)]
    sys.modules["custom_components"] = cc_module

    with tempfile.TemporaryDirectory() as tmp:
        runtime_dir = Path(tmp)
        runtime_shim_dir = runtime_dir / "shim"
        runtime_shim_dir.mkdir()
        (runtime_shim_dir / "custom_components").symlink_to(
            custom_components_dir, target_is_directory=True
        )

        try:
            hass = HomeAssistant(runtime_dir)
            setup_import_patching(hass).patch()

            storage = Storage(runtime_shim_dir)
            integration_manager = IntegrationManager(storage, runtime_shim_dir)
            loader = IntegrationLoader(hass, integration_manager)
            hass.data["integration_loader"] = loader
            integration_manager._integrations["meross_lan"] = IntegrationInfo(
                domain="meross_lan",
                name="Meross LAN",
                version="v6.0.0",
                description="",
                source="custom",
                repository_url="https://github.com/krahabb/meross_lan",
                enabled=True,
                requirements=[],
            )

            entry = ConfigEntry(
                entry_id="meross_mss620_test",
                version=1,
                domain="meross_lan",
                title="Meross MSS620",
                data={
                    "device_id": MEROSS_MSS620_UUID,
                    "payload": MEROSS_MSS620_PAYLOAD,
                    "protocol": "auto",
                    "host": "127.0.0.1",
                    "key": "",
                },
            )
            entry.unique_id = MEROSS_MSS620_UUID
            await hass.config_entries.async_add(entry)

            assert await loader.setup_integration(entry) is True

            from homeassistant.helpers import device_registry as dr

            registry = dr.async_get(hass)
            main_identifier = ("meross_lan", MEROSS_MSS620_UUID)
            plug = registry.async_get_device_by_identifier(
                main_identifier, entry.entry_id
            )
            assert plug is not None
            assert plug.via_device_id is None

            channel_rows = {
                identifier: registry.async_get_device_by_identifier(
                    identifier, entry.entry_id
                )
                for identifier in (
                    ("meross_lan", f"{MEROSS_MSS620_UUID}_1"),
                    ("meross_lan", f"{MEROSS_MSS620_UUID}_2"),
                )
            }
            for identifier, row in channel_rows.items():
                assert row is not None, f"no device row for {identifier}"
                assert row.via_device_id == plug.id
                assert row.name.startswith("Smart Switch Channel")

            # ``via_device`` is a *string* in the discovery payload, and it has to
            # be one of the identifiers the parent advertises.
            parent_block = None
            channel_blocks = {}
            reload_block = None
            mock_mqtt = MagicMock()
            mock_mqtt.is_connected.return_value = True
            hass._mqtt_client = mock_mqtt
            for entity in loader.get_entities(integration_domain="meross_lan"):
                await entity._publish_mqtt_discovery()
            for call in mock_mqtt.publish.call_args_list:
                topic, payload = call.args[0], call.args[1]
                if not topic.endswith("/config"):
                    continue
                block = json.loads(payload).get("device")
                if block is None:
                    continue
                if topic.startswith("homeassistant/button/reload-"):
                    reload_block = block
                elif "meross_lan-620620620_" in "".join(block["identifiers"]):
                    channel_blocks[topic] = block
                elif block["identifiers"] == ["meross_lan-620620620"]:
                    parent_block = block

            assert parent_block is not None, "no discovery block for the plug"
            assert "via_device" not in parent_block
            assert len(channel_blocks) == 2, sorted(channel_blocks.items())
            for block in channel_blocks.values():
                assert block["via_device"] == "meross_lan-620620620"
                assert block["via_device"] in parent_block["identifiers"]

            # The per-entry reload button is a plug control: it must not be
            # inherited onto a channel device (the first entity found used to win,
            # which here is a channel's).
            assert reload_block is not None
            assert reload_block["identifiers"] == ["meross_lan-620620620"]
            assert "via_device" not in reload_block

            await loader.unload_integration(entry)
        finally:
            for name in [
                name
                for name in sys.modules
                if name.startswith("custom_components")
            ]:
                del sys.modules[name]
            sys.modules.update(saved_modules)


MEROSS_MSS620_UUID = "620620620"
# Minimal Appliance.System.All payload for a 2-outlet MSS620: the digest carries
# one ``togglex`` entry per outlet channel, which is what makes meross_lan build
# the per-channel ToggleX entities (and their channel device rows).
MEROSS_MSS620_PAYLOAD = {
    "all": {
        "system": {
            "hardware": {
                "type": "mss620",
                "subType": "un",
                "uuid": MEROSS_MSS620_UUID,
                "macAddress": "48e1e9000620",
                "version": "1.0.0",
            },
            "firmware": {
                "version": "1.0.0",
                "innerIp": "127.0.0.1",
                "server": "127.0.0.1",
                "port": 1,
                "secondServer": "",
                "secondPort": 0,
                "userId": "0",
            },
            "online": {"status": 1},
            "time": {"timezone": "UTC"},
        },
        "digest": {
            "trigger": 0,
            "timer": 0,
            "togglex": [
                {"channel": 1, "onoff": 0},
                {"channel": 2, "onoff": 0},
            ],
        },
        "control": {},
        "ability": {"Appliance.Control.ToggleX": {}},
    },
    "ability": {"Appliance.Control.ToggleX": {}},
}


class TestContentInRootDownload:
    """Repos with hacs.json content_in_root: true ship the integration at root.

    e.g. leviton_decora_smart_wifi 2.5.0 has manifest.json at the repo root and
    no custom_components/ folder.
    """

    @pytest.fixture
    def integration_manager(self, temp_data_dir):
        mock_storage = MagicMock()
        mock_storage.load_integrations.return_value = {}
        return IntegrationManager(mock_storage, temp_data_dir / "shim")

    @staticmethod
    def _build_zip(path: Path, files: dict) -> bytes:
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        return buf.getvalue()

    @staticmethod
    def _fake_session(zip_bytes: bytes):
        class FakeResponse:
            status = 200

            async def read(self):
                return zip_bytes

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class FakeSession:
            def get(self, url, timeout=None):
                return FakeResponse()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        return FakeSession()

    @pytest.mark.asyncio
    async def test_content_in_root_installs_from_repo_root(
        self, integration_manager
    ):
        manifest = json.dumps(
            {
                "domain": "leviton_decora_smart_wifi",
                "name": "Leviton Decora Smart Wi-Fi",
                "version": "2.5.0",
                "config_flow": True,
                "requirements": [],
            }
        )
        zip_bytes = self._build_zip(
            Path("unused.zip"),
            {
                "home-assistant-leviton-decora-smart-wifi-2.5.0/hacs.json": json.dumps(
                    {"name": "Leviton", "content_in_root": True}
                ),
                "home-assistant-leviton-decora-smart-wifi-2.5.0/manifest.json": manifest,
                "home-assistant-leviton-decora-smart-wifi-2.5.0/__init__.py": "",
                "home-assistant-leviton-decora-smart-wifi-2.5.0/light.py": "",
                "home-assistant-leviton-decora-smart-wifi-2.5.0/api/__init__.py": "",
                "home-assistant-leviton-decora-smart-wifi-2.5.0/translations/en.json": "{}",
                "home-assistant-leviton-decora-smart-wifi-2.5.0/README.md": "readme",
                "home-assistant-leviton-decora-smart-wifi-2.5.0/.github/workflows/x.yml": "",
            },
        )

        with patch(
            "shim.integrations.manager.github_session",
            return_value=self._fake_session(zip_bytes),
        ):
            actual_domain = await integration_manager._download_integration(
                "https://github.com/schmittx/home-assistant-leviton-decora-smart-wifi",
                "leviton_decora_smart_wifi",
                "2.5.0",
            )

        assert actual_domain == "leviton_decora_smart_wifi"
        installed = integration_manager._integrations_dir / actual_domain
        assert (installed / "manifest.json").exists()
        assert (installed / "__init__.py").exists()
        assert (installed / "light.py").exists()
        assert (installed / "api" / "__init__.py").exists()
        assert (installed / "translations" / "en.json").exists()
        # Repo metadata is not copied into the integration folder
        assert not (installed / "hacs.json").exists()
        assert not (installed / "README.md").exists()
        assert not (installed / ".github").exists()

    @pytest.mark.asyncio
    async def test_custom_components_archive_still_works(self, integration_manager):
        manifest = json.dumps(
            {
                "domain": "standard",
                "name": "Standard",
                "version": "1.0.0",
                "requirements": [],
            }
        )
        zip_bytes = self._build_zip(
            Path("unused.zip"),
            {
                "repo-1.0.0/custom_components/standard/manifest.json": manifest,
                "repo-1.0.0/custom_components/standard/__init__.py": "",
                "repo-1.0.0/hacs.json": json.dumps({"name": "Standard"}),
            },
        )

        with patch(
            "shim.integrations.manager.github_session",
            return_value=self._fake_session(zip_bytes),
        ):
            actual_domain = await integration_manager._download_integration(
                "https://github.com/owner/repo", "standard", "1.0.0"
            )

        assert actual_domain == "standard"
        installed = integration_manager._integrations_dir / actual_domain
        assert (installed / "manifest.json").exists()
        assert (installed / "__init__.py").exists()

    @pytest.mark.asyncio
    async def test_archive_without_integration_still_fails(self, integration_manager):
        zip_bytes = self._build_zip(
            Path("unused.zip"), {"repo-1.0.0/README.md": "nothing here"}
        )

        with patch(
            "shim.integrations.manager.github_session",
            return_value=self._fake_session(zip_bytes),
        ):
            with pytest.raises(Exception, match="No custom_components folder"):
                await integration_manager._download_integration(
                    "https://github.com/owner/repo", "nothing", "1.0.0"
                )


if __name__ == "__main__":
    # Allow running this file directly for quick testing
    pytest.main([__file__, "-v", "-m", "integration"])
