"""Registry classes for Home Assistant Shim.

Manages states, services, config entries, and config flows.
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import sys
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING, Union
from datetime import datetime

from .models import State, ConfigEntry, ServiceCall, Context, _slugify_name
from .storage import Storage
from .logging import get_logger

if TYPE_CHECKING:
    from .hass import HomeAssistant

_LOGGER = get_logger(__name__)


def _entity_platform_for_entity(
    hass: "HomeAssistant", platform_name: str, entry: ConfigEntry
):
    """Return the platform object an entity is added to (HA parity).

    Entities reach ``self.platform`` before ``async_prepare_to_add_to_hass`` and
    ``async_added_to_hass``; integrations read ``self.platform.config_entry``
    from those hooks (nest_protect >= 0.5.0).
    """
    from .entity import async_get_entity_platform

    return async_get_entity_platform(hass, platform_name, entry)


class StateMachine:
    """Manages entity states."""

    def __init__(self, hass: HomeAssistant):
        self._hass = hass
        self._states: Dict[str, State] = {}
        self._listeners: List[Callable[[str, State, State], None]] = []
        self._entity_ids: Dict[str, str] = {}  # unique_id -> entity_id mapping

    def async_entity_ids(self, domain: Optional[str] = None) -> List[str]:
        """Return all entity IDs, optionally filtered by domain."""
        if domain:
            return [eid for eid in self._states.keys() if eid.startswith(f"{domain}.")]
        return list(self._states.keys())

    def get(self, entity_id: str) -> Optional[State]:
        """Get state for entity."""
        return self._states.get(entity_id)

    def async_set(
        self,
        entity_id: str,
        new_state: str,
        attributes: Optional[dict] = None,
        force_update: bool = False,
        context: Optional[dict] = None,
    ) -> None:
        """Set entity state."""
        old_state = self._states.get(entity_id)

        if old_state and old_state.state == new_state and not force_update:
            # No change, just update attributes if provided
            if attributes:
                old_state.attributes.update(attributes)
                old_state.last_updated = datetime.now()
            return

        new_state_obj = State(
            entity_id=entity_id,
            state=new_state,
            attributes=attributes or (old_state.attributes if old_state else {}),
            context=context,
        )

        self._states[entity_id] = new_state_obj

        # Notify listeners
        for listener in self._listeners:
            try:
                listener(entity_id, old_state, new_state_obj)
            except Exception as e:
                _LOGGER.error(f"Error in state listener: {e}")

    def async_remove(self, entity_id: str) -> None:
        """Remove entity state."""
        if entity_id in self._states:
            del self._states[entity_id]

    def async_register_entity_id(self, unique_id: str, entity_id: str) -> None:
        """Register unique_id to entity_id mapping."""
        self._entity_ids[unique_id] = entity_id

    def async_get_entity_id(self, unique_id: str) -> Optional[str]:
        """Get entity_id from unique_id."""
        return self._entity_ids.get(unique_id)

    def async_add_listener(
        self, listener: Callable[[str, State, State], None]
    ) -> Callable:
        """Add state change listener. Returns remove function."""
        self._listeners.append(listener)

        def remove_listener():
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove_listener


class ServiceRegistry:
    """Manages services."""

    def __init__(self, hass: HomeAssistant):
        self._hass = hass
        self._services: Dict[
            str, Dict[str, Callable]
        ] = {}  # domain -> {service: handler}

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: Optional[dict] = None,
        blocking: bool = False,
        context: Optional[dict] = None,
    ) -> None:
        """Call a service."""
        if domain not in self._services or service not in self._services[domain]:
            _LOGGER.warning(f"Service {domain}.{service} not found")
            return

        handler = self._services[domain][service]
        try:
            if inspect.iscoroutinefunction(handler):
                await handler(service_data or {})
            else:
                handler(service_data or {})
        except Exception as e:
            _LOGGER.error(f"Error calling service {domain}.{service}: {e}")

    def async_register(
        self,
        domain: str,
        service: str,
        service_func: Callable,
        supports_response: Optional[Any] = None,
        schema: Optional[Any] = None,
    ) -> None:
        """Register a service."""
        if domain not in self._services:
            self._services[domain] = {}

        self._services[domain][service] = service_func
        _LOGGER.debug(f"Registered service {domain}.{service}")


class ConfigEntries:
    """Manages config entries."""

    def __init__(self, hass: HomeAssistant, storage: Storage):
        self._hass = hass
        self._storage = storage
        self._entries: Dict[str, List[ConfigEntry]] = {}  # domain -> [entries]
        self._flow_progress: Dict[str, dict] = {}  # flow_id -> flow_data
        self._flow_id_counter = 0
        self._flow_manager = FlowManager(hass, self)

        self._load_entries()

    def _load_entries(self) -> None:
        """Load entries from storage."""
        data = self._storage.load_entries()
        for domain, entries_data in data.items():
            self._entries[domain] = [
                ConfigEntry(**entry_data) for entry_data in entries_data
            ]

    def _save_entries(self) -> None:
        """Save entries to storage."""
        data = {}
        for domain, entries in self._entries.items():
            data[domain] = [
                {
                    "entry_id": e.entry_id,
                    "version": e.version,
                    "domain": e.domain,
                    "title": e.title,
                    "data": e.data,
                    "options": e.options,
                    "pref_disable_new_entities": e.pref_disable_new_entities,
                    "source": e.source,
                }
                for e in entries
            ]
        self._storage.save_entries(data)

    def async_entries(self, domain: Optional[str] = None) -> List[ConfigEntry]:
        """Return all entries, optionally filtered by domain."""
        if domain:
            return self._entries.get(domain, [])

        all_entries = []
        for entries in self._entries.values():
            all_entries.extend(entries)
        return all_entries

    def async_get_entry(self, entry_id: str) -> Optional[ConfigEntry]:
        """Get entry by ID."""
        for entries in self._entries.values():
            for entry in entries:
                if entry.entry_id == entry_id:
                    return entry
        return None

    def async_get_known_entry(self, entry_id: str) -> ConfigEntry:
        """Return the entry with ``entry_id``, raising if it is unknown.

        Mirrors ``config_entries.async_get_known_entry``, which reauth and
        reconfigure flows go through (``ConfigFlow._get_reauth_entry``).
        """
        from .config_entries import UnknownEntry

        entry = self.async_get_entry(entry_id)
        if entry is None:
            raise UnknownEntry(entry_id)
        return entry

    def async_entry_for_domain_unique_id(
        self, domain: str, unique_id: str
    ) -> Optional[ConfigEntry]:
        """Return the entry of ``domain`` with ``unique_id``, if any.

        Mirrors ``config_entries.async_entry_for_domain_unique_id``, which
        config flows use to detect that an account is already configured
        (nest_protect >= 0.5.0 does this while reauthenticating).
        """
        if not unique_id:
            return None
        for entry in self._entries.get(domain, []):
            if entry.unique_id == unique_id:
                return entry
        return None

    async def async_add(self, entry: ConfigEntry) -> None:
        """Add a new entry."""
        if entry.domain not in self._entries:
            self._entries[entry.domain] = []

        self._entries[entry.domain].append(entry)
        self._save_entries()
        _LOGGER.info(f"Added config entry {entry.entry_id} for {entry.domain}")

    def _abort_reauth_flows(self, entry: ConfigEntry) -> None:
        """Abort any in-progress reauth flows for a config entry.

        Mirrors HA's _abort_reauth_flows which is called when an entry is
        removed or reloaded. Each aborted flow also dismisses the
        corresponding persistent notification (see FlowManager.async_abort).
        """
        from .config_entries import SOURCE_REAUTH

        for flow_data in self._hass.config_entries.flow.async_progress_by_handler(
            entry.domain,
            match_context={"entry_id": entry.entry_id, "source": SOURCE_REAUTH},
        ):
            flow_id = flow_data.get("flow_id")
            if flow_id:
                self._hass.config_entries.flow.async_abort(flow_id)

    async def async_remove(self, entry_id: str) -> None:
        """Remove an entry."""
        for domain, entries in self._entries.items():
            for i, entry in enumerate(entries):
                if entry.entry_id == entry_id:
                    self._abort_reauth_flows(entry)
                    entries.pop(i)
                    self._save_entries()
                    self._clear_devices(entry)
                    self._clear_issues(entry)
                    _LOGGER.info(f"Removed config entry {entry_id}")
                    return

    def _clear_devices(self, entry: ConfigEntry) -> None:
        """Drop the device registry rows of a removed entry (HA parity).

        HA removes a device together with its config entry
        (``ConfigEntries._async_clean_up``); without this the shim keeps rows
        for an integration that no longer exists, and those rows feed back into
        MQTT discovery name/manufacturer lookups.
        """
        try:
            from homeassistant.helpers import device_registry as dr

            dr.async_get(self._hass).async_clear_config_entry(
                entry.entry_id, entry.domain
            )
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug(f"Could not clear devices for {entry.entry_id}: {e}")

    def _clear_issues(self, entry: ConfigEntry) -> None:
        """Drop the repair issues that belong to a removed entry (HA 2026.11).

        HA deletes issues created with ``config_entry_id`` when the entry is
        removed (``ConfigEntries._async_clean_up``), the same as its devices.
        """
        try:
            from homeassistant.helpers import issue_registry as ir

            ir.async_get(self._hass).async_clear_config_entry(entry.entry_id)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug(f"Could not clear issues for {entry.entry_id}: {e}")

    def async_update_entry(self, entry: ConfigEntry, **kwargs) -> bool:
        """Update an entry.

        Returns True if changes were made, False otherwise.
        """
        changed = False
        for key, value in kwargs.items():
            if hasattr(entry, key):
                current_value = getattr(entry, key)
                if current_value != value:
                    setattr(entry, key, value)
                    changed = True

        if changed:
            self._save_entries()
            self._notify_update_listeners(entry)
            _LOGGER.debug(f"Updated config entry {entry.entry_id}")
        return changed

    def _notify_update_listeners(self, entry: ConfigEntry) -> None:
        """Run the entry's ``add_update_listener`` callbacks (HA parity).

        HA does this on every change (``ConfigEntries._async_save_and_notify``),
        and integrations rely on it to apply new config **in place** instead of
        being reloaded — the listener is what re-reads ``entry.data``/``options``
        into the running objects. The shim never called them, so an option only
        took effect on the next full entry reload.

        meross_lan is the worked example: its profile listener re-applies
        ``allow_mqtt_publish`` to the live ``MQTTConnection``s
        (``MQTTProfile.entry_update_listener`` -> ``MQTTConnection
        .entry_update_listener``). Without the callback the connection kept the
        disabled publisher installed at construction, and the device binding to
        it logged ``ValueError(MQTT publish is not allowed by configuration)``
        long after the option was switched back on.
        """
        listeners = getattr(entry, "_update_listeners", None)
        if not listeners:
            return

        title = getattr(entry, "title", None) or entry.entry_id
        domain = getattr(entry, "domain", "")
        for listener in list(listeners):
            try:
                result = listener(self._hass, entry)
                if inspect.isawaitable(result):
                    task = self._hass.async_create_task(
                        result, f"config entry update listener {title} {domain}"
                    )
                    # asyncio keeps only weak references to tasks: hold them so
                    # a listener cannot be collected mid-run (HA keeps
                    # ``hass._tasks`` for this).
                    pending = getattr(
                        self._hass, "_config_entry_listener_tasks", None
                    )
                    if pending is None:
                        pending = set()
                        self._hass._config_entry_listener_tasks = pending
                    pending.add(task)
                    task.add_done_callback(pending.discard)
            except Exception as e:  # noqa: BLE001 - one listener must not break the update
                _LOGGER.error(
                    f"Error in update listener for {domain} entry {entry.entry_id}: {e}"
                )


    async def async_reload(self, entry_id: str) -> None:
        """Reload an entry.

        Delegates to the integration loader's reload_config_entry for
        proper unload/reload lifecycle with MQTT preservation.
        """
        loader = self._hass.data.get("integration_loader")
        if not loader:
            _LOGGER.error("Integration loader not available, cannot reload")
            return

        entry = self.async_get_entry(entry_id)
        if not entry:
            _LOGGER.error(f"Entry {entry_id} not found")
            return

        await loader.reload_config_entry(entry)

    def async_schedule_reload(self, entry_id: str) -> None:
        """Schedule a reload of an entry in the background.

        Mirrors ``config_entries.async_schedule_reload``. Integrations call it
        from a push/listener callback where awaiting a reload is not allowed
        (nest_protect >= 0.5.0 reloads when the account's device list changes).
        Repeated requests for the same entry collapse onto one pending reload.
        """
        pending: Dict[str, asyncio.Task] = getattr(
            self, "_pending_reloads", None
        ) or {}
        self._pending_reloads = pending

        task = pending.get(entry_id)
        if task is not None and not task.done():
            _LOGGER.debug(f"Reload of entry {entry_id} already scheduled")
            return

        async def _reload() -> None:
            try:
                await self.async_reload(entry_id)
            except Exception as e:  # noqa: BLE001 - background task
                _LOGGER.error(f"Scheduled reload of entry {entry_id} failed: {e}")
            finally:
                pending.pop(entry_id, None)

        pending[entry_id] = self._hass.async_create_task(
            _reload(), name=f"reload_{entry_id}"
        )

    async def async_forward_entry_unload(
        self, entry: ConfigEntry, platform: str
    ) -> bool:
        """Unload a specific platform for a config entry.

        This is called by integrations during async_unload_entry to unload
        individual platforms (e.g., sensor, switch, light).

        Args:
            entry: The config entry to unload the platform for.
            platform: The platform domain to unload (e.g., "sensor", "light").

        Returns:
            True if successful, False otherwise.
        """
        try:
            # Check if shutdown is in progress (set by unload_integration during server shutdown)
            # If so, don't clean up MQTT topics to preserve them for reconnection
            shutdown_in_progress = getattr(
                self._hass, "_shim_shutdown_in_progress", False
            )
            cleanup_mqtt = not shutdown_in_progress
            _LOGGER.debug(
                f"async_forward_entry_unload: {platform} for {entry.entry_id}, "
                f"shutdown_in_progress={shutdown_in_progress}, cleanup_mqtt={cleanup_mqtt}"
            )

            # Get the loader from hass.data (set by ShimManager)
            loader = self._hass.data.get("integration_loader")
            if loader:
                # Remove entities for this specific platform/domain combination
                await loader._remove_platform_entities(
                    entry.domain, platform, cleanup_mqtt=cleanup_mqtt
                )
                _LOGGER.debug(f"Unloaded {platform} platform for {entry.entry_id}")
            return True
        except Exception as e:
            _LOGGER.warning(f"Failed to unload {platform} for {entry.entry_id}: {e}")
            return False

    def async_progress(self) -> List[dict]:
        """Return in-progress config flows."""
        return list(self._flow_progress.values())

    def async_create_flow(
        self,
        domain: str,
        context: Optional[dict] = None,
        data: Optional[dict] = None,
    ) -> str:
        """Create a new config flow."""
        self._flow_id_counter += 1
        flow_id = f"flow_{self._flow_id_counter}"

        self._flow_progress[flow_id] = {
            "flow_id": flow_id,
            "handler": domain,
            "context": context or {},
            "data": data or {},
        }

        return flow_id

    async def async_configure(
        self, flow_id: str, user_input: Optional[dict] = None
    ) -> dict:
        """Configure a flow step."""
        # This would be called by the integration's config flow
        # For now, return a placeholder
        if flow_id not in self._flow_progress:
            raise ValueError(f"Flow {flow_id} not found")

        return self._flow_progress[flow_id]

    async def async_forward_entry_setups(
        self, entry: ConfigEntry, platforms: List[str]
    ) -> None:
        """Forward entry setup to platforms."""
        _LOGGER.debug(f"Setting up platforms {platforms} for {entry.domain}")

        # Ensure custom_components parent is in path for platform imports
        custom_components_parent = str(self._hass.shim_dir)
        if custom_components_parent not in sys.path:
            sys.path.insert(0, custom_components_parent)
            _LOGGER.debug(
                f"Added {custom_components_parent} to sys.path for platform imports"
            )

        for platform in platforms:
            # Handle Platform enum values (e.g., Platform.SENSOR) by extracting the string value
            platform_name = (
                platform.value if hasattr(platform, "value") else str(platform)
            )
            _LOGGER.debug(f"Setting up platform {platform_name} for {entry.domain}")
            # Check if the platform file exists before trying to import
            # The custom_components should be in data/shim/custom_components
            platform_file = (
                self._hass.shim_dir
                / "custom_components"
                / entry.domain
                / f"{platform_name}.py"
            )
            _LOGGER.debug(f"Looking for platform file at: {platform_file}")
            _LOGGER.debug(f"File exists: {platform_file.exists()}")

            # Import and setup the platform module
            try:
                platform_module = await asyncio.to_thread(
                    importlib.import_module,
                    f"custom_components.{entry.domain}.{platform_name}",
                )
                if hasattr(platform_module, "async_setup_entry"):
                    # Track entities that need to be added
                    _entities_to_add = []
                    # Track tasks so we can await them before returning
                    _platform_tasks = []

                    # Create async_add_entities callback
                    # This needs to work both when awaited AND when called synchronously
                    # because some platform code has bugs where they don't await it
                    def async_add_entities(entities, update_before_add=False):
                        """Add entities to the platform."""
                        _entities_to_add.extend(entities)

                        # Log sub-entity creation for debugging
                        if len(entities) > 0:
                            first_entity = entities[0]
                            entity_class_name = type(first_entity).__name__
                            _LOGGER.debug(
                                f"async_add_entities called for {len(entities)} entities "
                                f"(first: {entity_class_name}) on {platform_name} platform"
                            )

                        # Schedule async work in background
                        async def _do_add():
                            for entity in entities:
                                try:
                                    # HA's add lifecycle: the entity gets hass +
                                    # its platform before its id/name are read,
                                    # then async_prepare_to_add_to_hass() runs,
                                    # and only then does the platform process its
                                    # registry entry (enabled/disabled, filters).
                                    # The domain stamps are set here too so
                                    # entity.name can resolve the integration's
                                    # translated entity names (translation_key +
                                    # translation_placeholders) from the start.
                                    entity._attr_integration_domain = entry.domain
                                    entity._attr_config_entry_id = entry.entry_id
                                    entity.hass = self._hass
                                    entity_platform = _entity_platform_for_entity(
                                        self._hass, platform_name, entry
                                    )
                                    if callable(
                                        getattr(
                                            entity, "add_to_platform_start", None
                                        )
                                    ):
                                        entity.add_to_platform_start(
                                            self._hass, entity_platform, None
                                        )
                                    else:
                                        # Not a shim Entity subclass; set the same
                                        # attributes HA's platform would.
                                        entity.platform = entity_platform

                                    # Generate entity_id if not set
                                    _LOGGER.debug(
                                        f"Entity {type(entity).__name__}: entity_id={getattr(entity, 'entity_id', None)}, unique_id={getattr(entity, 'unique_id', None)}, name={getattr(entity, 'name', None)}"
                                    )
                                    if not entity.entity_id:
                                        # Generate from platform and unique_id or name
                                        unique_id = getattr(entity, "unique_id", None)
                                        name = getattr(entity, "name", None) or getattr(
                                            entity, "_attr_name", None
                                        )
                                        _LOGGER.debug(
                                            f"Generating entity_id for {type(entity).__name__}: unique_id={unique_id}, name={name}"
                                        )
                                        if unique_id:
                                            entity.entity_id = (
                                                f"{platform_name}.{unique_id}"
                                            )
                                            _LOGGER.debug(
                                                f"Generated entity_id from unique_id: {entity.entity_id}"
                                            )
                                        elif name:
                                            # Clean up name for entity_id
                                            clean_name = _slugify_name(name)
                                            entity.entity_id = f"{platform}.{clean_name}"
                                            _LOGGER.debug(
                                                f"Generated entity_id from name: {entity.entity_id}"
                                            )
                                        else:
                                            # Fallback
                                            entity.entity_id = (
                                                f"{platform}.unknown_{id(entity)}"
                                            )

                                    # Runs on every add attempt, including ones
                                    # that end up aborted (e.g. disabled
                                    # entities); raising aborts only this entity.
                                    # Integrations moved here from
                                    # add_to_platform_start in HA 2026.10.
                                    prepare = getattr(
                                        entity,
                                        "async_prepare_to_add_to_hass",
                                        None,
                                    )
                                    if callable(prepare):
                                        await prepare()

                                    _LOGGER.debug(
                                        f"Adding entity {entity.entity_id} to {platform} platform"
                                    )

                                    # Check if entity is disabled by default
                                    entity_enabled = getattr(
                                        entity, "entity_registry_enabled_default", True
                                    )
                                    if (
                                        hasattr(entity, "entity_description")
                                        and entity.entity_description is not None
                                    ):
                                        desc_enabled = getattr(
                                            entity.entity_description,
                                            "entity_registry_enabled_default",
                                            None,
                                        )
                                        if desc_enabled is not None:
                                            entity_enabled = desc_enabled

                                    # Note: We still publish disabled entities to MQTT
                                    # so users can enable them in HA if needed.
                                    # The platform's _publish_mqtt_discovery will set
                                    # enabled_by_default: false for disabled entities.
                                    if not entity_enabled:
                                        _LOGGER.debug(
                                            f"Entity {entity.entity_id} is disabled by default, "
                                            f"but still publishing to MQTT for optional enable"
                                        )

                                    # Register entity with loader under platform domain
                                    entity_registered = True
                                    if (
                                        hasattr(self._hass, "data")
                                        and "integration_loader" in self._hass.data
                                    ):
                                        loader = self._hass.data["integration_loader"]
                                        entity_domain = (
                                            entity.entity_id.split(".")[0]
                                            if hasattr(entity, "entity_id")
                                            else entry.domain
                                        )
                                        entity_registered = loader.register_entity(
                                            entity_domain, entity
                                        )

                                    # Skip rest of setup if entity was filtered out
                                    if not entity_registered:
                                        _LOGGER.debug(
                                            f"Entity {entity.entity_id} was filtered out, skipping MQTT discovery"
                                        )
                                        continue

                                    # Add to entity registry
                                    from .entity import (
                                        EntityRegistry,
                                        register_entity_device,
                                    )

                                    # Register the entity's device *before*
                                    # async_added_to_hass (HA parity): integrations
                                    # read the device registry from there, and
                                    # localtuya >= 2026.10.0 raises if the gateway
                                    # device of a sub-device has no row yet.
                                    register_entity_device(
                                        self._hass, entity, entry.entry_id
                                    )
                                    registry = EntityRegistry()
                                    registry.register(entity)
                                    # Persisted enable/disable overrides are
                                    # applied inside register() (reading the
                                    # storage-backed overrides cache), so the
                                    # entry's enabled state survives restarts.
                                    _LOGGER.debug(
                                        f"Calling async_added_to_hass for {entity.entity_id} (type: {type(entity).__name__})"
                                    )
                                    await entity.async_added_to_hass()
                                    _LOGGER.debug(
                                        f"async_added_to_hass completed for {entity.entity_id}"
                                    )
                                    # Trigger state write to publish initial state
                                    # This is needed for coordinator-based entities where data
                                    # was fetched before the entity was added
                                    entity.async_write_ha_state()
                                    _LOGGER.debug(
                                        f"Initial state written for {entity.entity_id}"
                                    )
                                    # Publish MQTT discovery if entity supports it
                                    from .entity import Entity

                                    if hasattr(entity, "_publish_mqtt_discovery"):
                                        # Check if this is a platform-specific implementation
                                        is_platform_specific = (
                                            type(entity)._publish_mqtt_discovery
                                            is not Entity._publish_mqtt_discovery
                                        )
                                        if is_platform_specific:
                                            _LOGGER.debug(
                                                f"Publishing MQTT discovery for {entity.entity_id} (platform-specific)"
                                            )
                                            await entity._publish_mqtt_discovery()
                                        else:
                                            # Use generic discovery for base Entity classes
                                            _LOGGER.debug(
                                                f"Publishing generic MQTT discovery for {entity.entity_id}"
                                            )
                                            await entity._publish_generic_mqtt_discovery()
                                        _LOGGER.debug(
                                            f"MQTT discovery published for {entity.entity_id}"
                                        )
                                except BaseException as err:  # noqa: BLE001 - isolate per entity
                                    # One broken entity must not take the rest of the platform with
                                    # it. Cancellation still propagates so a timeout can stop the add.
                                    abort = getattr(
                                        entity, "add_to_platform_abort", None
                                    )
                                    if callable(abort):
                                        abort()
                                    if not isinstance(err, Exception):
                                        # CancelledError / KeyboardInterrupt: stop
                                        # the add, don't swallow it.
                                        raise
                                    _LOGGER.error(
                                        f"Failed to add entity {getattr(entity, 'entity_id', None)} "
                                        f"({type(entity).__name__}) on {platform_name} platform: {err!r}",
                                        exc_info=err,
                                    )

                        # Create task to run async work and store it so it doesn't get garbage collected
                        task = asyncio.create_task(_do_add())
                        _platform_tasks.append(task)
                        # Also store reference globally to ensure task completes even if caller doesn't await
                        _pending_tasks = getattr(
                            self._hass, "_pending_entity_tasks", []
                        )
                        _pending_tasks.append(task)
                        self._hass._pending_entity_tasks = _pending_tasks
                        # Clean up task when done
                        task.add_done_callback(
                            lambda t: self._hass._pending_entity_tasks.remove(t)
                            if t in getattr(self._hass, "_pending_entity_tasks", [])
                            else None
                        )
                        return task

                    await platform_module.async_setup_entry(
                        self._hass, entry, async_add_entities
                    )

                    # Wait for all entity registration tasks to complete before returning
                    if _platform_tasks:
                        results = await asyncio.gather(
                            *_platform_tasks, return_exceptions=True
                        )
                        # return_exceptions keeps one broken entity from taking
                        # the whole platform down, but it also swallows the
                        # traceback: without this the entry looks set up while
                        # entities are silently missing (nest_protect 0.5.0 did
                        # exactly that via self.platform.config_entry).
                        for result in results:
                            if isinstance(result, BaseException):
                                _LOGGER.error(
                                    f"Failed to add entities on {platform_name} "
                                    f"platform for {entry.domain}: {result!r}",
                                    exc_info=result,
                                )

                    _LOGGER.debug(
                        f"Platform {platform} setup complete for {entry.domain}"
                    )
            except ImportError as e:
                import traceback

                _LOGGER.warning(
                    f"Platform {platform} import failed for {entry.domain}: {e}"
                )
                _LOGGER.debug(f"Import traceback:\n{traceback.format_exc()}")
                _LOGGER.debug(f"sys.path at import time: {sys.path}")
            except Exception as e:
                _LOGGER.error(
                    f"Failed to setup platform {platform} for {entry.domain}: {e}"
                )

    async def async_unload_platforms(
        self, entry: ConfigEntry, platforms: List[str]
    ) -> bool:
        """Unload platforms for an entry."""
        _LOGGER.debug(f"Unloading platforms {platforms} for {entry.domain}")
        return True

    async def async_unload_platforms_or_raise(
        self, entry: ConfigEntry, platforms: List[str]
    ) -> None:
        """Unload platforms for an entry, raising on failure.

        HA 2026.11 replacement for ``async_unload_platforms`` used by migrated
        integrations: ``async_unload_entry`` returns ``None`` and raises a
        ``ConfigEntryError`` instead of returning ``False``. The shim's platform
        teardown is entity-driven and does not fail per platform, so this only
        raises if a future implementation of ``async_unload_platforms`` reports
        a failure.
        """
        from homeassistant.exceptions import ConfigEntryError

        if not await self.async_unload_platforms(entry, platforms):
            raise ConfigEntryError(
                f"Failed to unload one or more platforms for {entry.title}"
            )

    @property
    def flow(self):
        """Return the flow manager."""
        return self._flow_manager


class FlowManager:
    """Manages config entry flows."""

    def __init__(self, hass: HomeAssistant, config_entries: ConfigEntries):
        self._hass = hass
        self._config_entries = config_entries

    async def async_init(
        self,
        domain: str,
        context: Optional[dict] = None,
        data: Optional[dict] = None,
    ) -> dict:
        """Initialize a new config flow."""
        from .config_entries import AbortFlow, abort_result_from_flow_error
        from .config_entries import apply_step_id_fallback
        from .integrations.loader import IntegrationLoader

        # Get the integration loader from hass data
        loader = self._hass.data.get("integration_loader")
        if not loader:
            _LOGGER.error("Integration loader not available")
            return {"type": "abort", "reason": "loader_not_available"}

        # Start the config flow
        result = await loader.start_config_flow(domain)
        if not result:
            return {"type": "abort", "reason": "failed_to_start"}

        # Update flow context with any provided context (e.g. source from discovery)
        if context:
            flow_id = result.get("flow_id")
            flow = self._config_entries._flow_progress.get(flow_id)
            if flow:
                flow.context.update(context)

        # If there's data (discovery), continue with that step
        if data is not None:
            flow_id = result.get("flow_id")
            # Find the appropriate step method based on context source
            source = (context or {}).get("source", "user")
            step_method = f"async_step_{source}"

            flow = self._config_entries._flow_progress.get(flow_id)
            if flow and hasattr(flow, step_method):
                step_func = getattr(flow, step_method)
                try:
                    result = await step_func(data)
                except AbortFlow as exc:
                    # HA's flow manager converts the exception into an abort
                    # result; the reauth entry point is a step like any other
                    # (``_abort_if_unique_id_mismatch`` raises from here).
                    try:
                        self.async_abort(flow_id)
                    except Exception as e:  # noqa: BLE001
                        _LOGGER.debug(f"Could not discard aborted flow {flow_id}: {e}")
                        self._config_entries._flow_progress.pop(flow_id, None)
                    return abort_result_from_flow_error(flow_id, exc)
                result = apply_step_id_fallback(flow, source, result)
                result["flow_id"] = flow_id

                # Auto-complete if the step returned a form/menu with no required fields
                # This handles discovery flows that just need confirmation (like meross_lan finalize step)
                if result.get("type") in ("form", "menu"):
                    data_schema = result.get("data_schema")
                    if data_schema is not None or result.get("type") == "menu":
                        try:
                            # Check if schema has any required fields
                            has_required = False
                            if data_schema is not None and hasattr(
                                data_schema, "schema"
                            ):
                                schema_dict = data_schema.schema
                                if isinstance(schema_dict, dict):
                                    for key in schema_dict.keys():
                                        # Check if key is a Required marker
                                        if hasattr(
                                            key, "__class__"
                                        ) and key.__class__.__name__ in ("Required",):
                                            has_required = True
                                            break

                            # If no required fields, auto-submit the form
                            if not has_required:
                                _LOGGER.debug(
                                    f"Auto-submitting {result.get('type')} for flow {flow_id}, step {result.get('step_id')}"
                                )
                                step_id = result.get("step_id", "user")
                                step_method = f"async_step_{step_id}"
                                if hasattr(flow, step_method):
                                    step_func = getattr(flow, step_method)
                                    result = await step_func({})  # Empty user input
                                    result = apply_step_id_fallback(
                                        flow, step_id, result
                                    )
                                    result["flow_id"] = flow_id
                        except Exception as e:
                            _LOGGER.warning(f"Error auto-submitting form: {e}")

        # If result is create_entry, actually create the config entry
        if result.get("type") == "create_entry":
            try:
                flow = self._config_entries._flow_progress.get(flow_id)
                if flow:
                    from .models import ConfigEntry

                    entry = ConfigEntry(
                        entry_id=flow_id,
                        version=getattr(flow, "VERSION", 1),
                        domain=flow.handler,
                        title=result.get("title", "Unknown"),
                        data=result.get("data", {}),
                    )
                    # Set unique_id if available
                    if flow.unique_id:
                        entry._unique_id = flow.unique_id
                    await self._config_entries.async_add(entry)
                    _LOGGER.debug(
                        f"Created config entry {entry.entry_id} for {flow.handler}"
                    )
                    # Clean up the flow
                    self._config_entries._flow_progress.pop(flow_id, None)

                    # Set up the integration to create entities
                    loader = self._hass.data.get("integration_loader")
                    if loader:
                        try:
                            await loader.setup_integration(entry)
                            _LOGGER.debug(
                                f"Set up integration {flow.handler} for entry {entry.entry_id}"
                            )
                        except Exception as e:
                            _LOGGER.error(
                                f"Error setting up integration {flow.handler}: {e}"
                            )
            except Exception as e:
                _LOGGER.error(f"Error creating config entry from flow: {e}")

        # A flow that ended in an abort is finished: Home Assistant drops the
        # progress entry when the step returns ``abort``, and keeping it makes
        # ``async_get_active_flows`` report a reauth/reconfigure still running,
        # which blocks every later reauth of that entry until a restart.
        flow_id = result.get("flow_id")
        if result.get("type") == "abort" and flow_id:
            try:
                self.async_abort(flow_id)
            except Exception as e:  # noqa: BLE001
                _LOGGER.debug(f"Could not discard aborted flow {flow_id}: {e}")
                self._config_entries._flow_progress.pop(flow_id, None)

        return result

    def _flow_to_progress(self, flow_or_dict: Any) -> dict:
        """Convert a flow object or dict to a progress dict.

        This handles both:
        - Dict entries created by async_create_flow()
        - ConfigFlow objects stored by start_config_flow()
        """
        if isinstance(flow_or_dict, dict):
            return flow_or_dict

        # It's a ConfigFlow object - extract the relevant attributes
        flow = flow_or_dict
        return {
            "flow_id": getattr(flow, "flow_id", None),
            "handler": getattr(flow, "handler", None),
            "context": getattr(flow, "context", {}),
            "data": getattr(flow, "data", {}),
        }

    def async_progress(self) -> List[dict]:
        """Return all in-progress config flows."""
        return [
            self._flow_to_progress(flow_data)
            for flow_data in self._config_entries._flow_progress.values()
        ]

    def async_progress_by_handler(
        self,
        handler: str,
        *,
        match_context: Optional[dict] = None,
        include_uninitialized: bool = False,
    ) -> List[dict]:
        """Return in-progress config flows for a specific handler (domain).

        Args:
            handler: The domain/handler to filter by
            match_context: Optional context keys to match
            include_uninitialized: Whether to include uninitialized flows

        Returns:
            List of flow progress dicts matching the criteria
        """
        result = []
        for flow_id, flow_data in self._config_entries._flow_progress.items():
            # Convert to progress dict if needed
            progress = self._flow_to_progress(flow_data)

            # Check if flow matches the handler
            if progress.get("handler") != handler:
                continue

            flow_context = progress.get("context", {})

            # If match_context is provided, check that all keys match
            if match_context:
                if not all(
                    flow_context.get(key) == value
                    for key, value in match_context.items()
                ):
                    continue

            result.append(progress)

        return result

    def async_abort(self, flow_id: str) -> dict:
        """Abort a config flow.

        Args:
            flow_id: The flow ID to abort

        Returns:
            Abort result dict
        """
        if flow_id in self._config_entries._flow_progress:
            flow = self._config_entries._flow_progress[flow_id]

            # Dismiss reauth notification if this is a reauth flow
            flow_context = getattr(flow, "context", None) or {}
            if flow_context.get("source") == "reauth":
                domain = getattr(flow, "handler", None)
                if domain:
                    from config import dismiss_persistent_notification

                    notification_id = f"shack_reauth_{domain}"
                    asyncio.ensure_future(
                        asyncio.get_event_loop().run_in_executor(
                            None, dismiss_persistent_notification, notification_id
                        )
                    )

            del self._config_entries._flow_progress[flow_id]
            _LOGGER.debug(f"Aborted config flow {flow_id}")

        return {"type": "abort", "flow_id": flow_id}

    async def async_configure(
        self, flow_id: str, user_input: Optional[dict] = None
    ) -> dict:
        """Continue a config flow with user input.

        This is used by the OAuth2 callback to resume a flow with
        authorization code or error data.
        """
        from .integrations.loader import IntegrationLoader

        loader = self._hass.data.get("integration_loader")
        if not loader:
            _LOGGER.error("Integration loader not available")
            return {"type": "abort", "reason": "loader_not_available"}

        # Find the flow to get its handler (domain)
        flow = self._config_entries._flow_progress.get(flow_id)
        if not flow:
            _LOGGER.error(f"Flow {flow_id} not found")
            return {"type": "abort", "reason": "flow_not_found"}

        domain = getattr(flow, "handler", None)
        if not domain:
            _LOGGER.error(f"Flow {flow_id} has no handler")
            return {"type": "abort", "reason": "no_handler"}

        # Continue the config flow
        result = await loader.continue_config_flow(domain, flow_id, user_input or {})
        if not result:
            return {"type": "abort", "reason": "failed_to_continue"}

        return result
