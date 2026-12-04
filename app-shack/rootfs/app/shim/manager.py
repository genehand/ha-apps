"""Main Shim Manager for Home Assistant Integration Bridge.

Orchestrates the shim, MQTT bridge, and integrations.
"""

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from paho.mqtt.client import Client, MQTTMessage

from config import get_addon_slug, send_persistent_notification
from .logging import get_logger
from .hass import HomeAssistant
from .models import ConfigEntry
from .storage import Storage
from .import_patch import setup_import_patching
from .entity import EntityRegistry, get_mqtt_object_id
from .integrations.manager import InstallTask, IntegrationManager
from .integrations.loader import IntegrationLoader
from .github import GitHubAuth

if TYPE_CHECKING:
    from ..mqtt_bridge import MqttBridge

_LOGGER = get_logger(__name__)

# Colour command topic -> (turn_on kwarg, expected channel count). HA's basic
# MQTT light schema publishes a bare "r,g,b" style payload for these topics.
COLOR_COMMAND_KWARGS: Dict[str, tuple] = {
    "rgb_set": ("rgb_color", 3),
    "rgbw_set": ("rgbw_color", 4),
    "rgbww_set": ("rgbww_color", 5),
}


def parse_color_payload(payload: str, channel_count: int) -> Optional[tuple]:
    """Parse an HA light colour payload ("r,g,b", "r,g,b,w", ...).

    Returns None when the payload is empty, has the wrong number of channels,
    or carries a value outside HA's 0..255 range.
    """
    if not payload:
        return None
    try:
        channels = tuple(int(channel) for channel in payload.split(","))
    except ValueError:
        return None
    if len(channels) != channel_count:
        return None
    if any(channel < 0 or channel > 255 for channel in channels):
        return None
    return channels


class ShimManager:
    """Main manager for the HA shim."""

    def __init__(
        self,
        config_dir: Path,
        mqtt_bridge: "MqttBridge",
        mqtt_base_topic: str = "shim",
    ):
        self._config_dir = Path(config_dir)
        self._mqtt_bridge = mqtt_bridge
        self._mqtt_client = mqtt_bridge.client if mqtt_bridge else None
        self._mqtt_base_topic = mqtt_base_topic

        # Initialize core HA shim
        _LOGGER.debug("Initializing Home Assistant shim")
        self._hass = HomeAssistant(self._config_dir)
        self._hass._mqtt_client = self._mqtt_client  # Give hass access to MQTT

        # Initialize storage
        self._storage = self._hass._storage

        # Initialize integration management
        self._integration_manager = IntegrationManager(
            self._storage,
            self._hass.shim_dir,
        )

        # Initialize GitHub device-flow auth (token persisted to shim_dir).
        # Loaded here so the IntegrationManager can pick it up at start().
        self._github_auth = GitHubAuth(self._hass.shim_dir)

        # Initialize integration loader
        self._integration_loader = IntegrationLoader(
            self._hass, self._integration_manager
        )

        # Store loader reference for FlowManager access
        self._hass.data["integration_loader"] = self._integration_loader

        # State tracking
        self._running = False
        self._update_check_task = None

        # Semaphore to limit concurrent integration setups (max 5 parallel)
        self._setup_semaphore = asyncio.Semaphore(5)

        # Loading state tracking
        self._loading_complete = False
        self._loading_event = asyncio.Event()
        self._loading_task = None

    async def start(self) -> None:
        """Start the shim manager (phase 1 - fast setup).

        This performs the fast initialization that must complete before
        the web server starts:
        - MQTT subscriptions
        - HACS repository fetch
        - Basic state setup

        Integration loading happens separately via start_integration_loading().
        """
        _LOGGER.debug("Starting Shim Manager (phase 1 - fast setup)")
        self._running = True

        # Load cached GitHub token (if any) and hand it to the
        # IntegrationManager so api.github.com requests are authenticated.
        if self._github_auth.is_authenticated():
            self._integration_manager.set_github_token(
                self._github_auth.get_token()
            )
            _LOGGER.info("GitHub token loaded from disk")
        else:
            _LOGGER.info(
                "No GitHub token configured - using anonymous API "
                "requests (rate-limited to 60/hour). Visit the Shack "
                "web UI Settings to sign in."
            )

        # Setup application credentials storage
        from .stubs.application_credentials import (
            setup_application_credentials,
            _async_provide_implementation,
        )
        from .stubs.oauth2 import async_add_implementation_provider

        setup_application_credentials(self._hass, self._hass.shim_dir)
        async_add_implementation_provider(
            self._hass, "application_credentials", _async_provide_implementation
        )
        _LOGGER.debug("Application credentials storage initialized")

        # Registries come from the wheel now, and upstream loads them
        # during bootstrap, which the shim does not run. Without this an
        # integration asking for the floor/label/category/issue registry gets an
        # empty one -- silently, since those APIs never fail, they just report
        # that nothing exists.
        await self._async_load_registries()

        # Setup MQTT subscriptions
        self._setup_mqtt_subscriptions()

        # Fetch HACS repositories (fast, cached)
        _LOGGER.debug("Checking HACS repository list")
        await self._integration_manager.fetch_hacs_repositories()

        # Start integration manager background tasks
        # Set callback so periodic updates trigger MQTT publish
        self._integration_manager.set_updates_found_callback(
            self._on_updates_found_callback
        )
        await self._integration_manager.start_background_tasks()

        _LOGGER.debug("Shim Manager phase 1 complete (ready for web server)")

    async def _async_load_registries(self) -> None:
        """Load the upstream registries (upstream does this in bootstrap)."""
        from homeassistant.helpers import (
            area_registry,
            category_registry,
            floor_registry,
            issue_registry,
            label_registry,
        )

        for module in (
            area_registry,
            floor_registry,
            label_registry,
            category_registry,
            issue_registry,
        ):
            # Already-created registries were created *unloaded*; async_load()
            # asserts on that, so skip rather than trip the assert.
            if module.DATA_REGISTRY in self._hass.data:
                continue
            try:
                await module.async_load(self._hass)
            except Exception:
                _LOGGER.exception("Could not load %s", module.__name__)

    async def start_integration_loading(self) -> None:
        """Start loading integrations in the background (phase 2).

        This runs after the web server is started, allowing the UI to be
        accessible while integrations are being set up.
        """
        _LOGGER.info("Starting integration loading in background (phase 2)")

        # Load and setup enabled integrations in the background
        self._loading_task = asyncio.create_task(self._load_integrations_background())

        # Initial update check and notify (in background, don't block startup)
        asyncio.create_task(self._initial_update_check())

        # Start periodic update checks
        self._update_check_task = asyncio.create_task(self._periodic_update_checks())

    async def _load_integrations_background(self) -> None:
        """Background task to load all enabled integrations."""
        try:
            await self._load_enabled_integrations()
            self._loading_complete = True
            self._loading_event.set()
            _LOGGER.info("Integration loading complete")
        except Exception as e:
            _LOGGER.error(f"Error during integration loading: {e}")
            # Still mark as complete so web UI isn't stuck
            self._loading_complete = True
            self._loading_event.set()

    @property
    def is_loading(self) -> bool:
        """Check if integrations are still being loaded."""
        return not self._loading_complete

    async def wait_for_loading(self) -> None:
        """Wait for integration loading to complete."""
        await self._loading_event.wait()

    async def stop(self) -> None:
        """Stop the shim manager."""
        _LOGGER.info("Stopping Shim Manager")
        self._running = False

        # Cancel update check task
        if self._update_check_task:
            self._update_check_task.cancel()
            try:
                await self._update_check_task
            except asyncio.CancelledError:
                pass

        # Stop integration manager background tasks
        await self._integration_manager.stop_background_tasks()

        # Unload all integrations without cleaning up MQTT topics
        # (preserve topics for reconnection on restart)
        _LOGGER.info("Starting graceful shutdown of integrations...")
        for domain in self._integration_loader.get_loaded_integrations():
            entries = self._hass.config_entries.async_entries(domain)
            for entry in entries:
                _LOGGER.debug(
                    f"Unloading {domain} entry {entry.entry_id} (cleanup_mqtt=False)"
                )
                try:
                    await self._integration_loader.unload_integration(
                        entry, cleanup_mqtt=False
                    )
                except Exception as e:
                    # Log but don't fail shutdown for external integration errors
                    _LOGGER.warning(
                        f"Error unloading {domain} entry {entry.entry_id} during shutdown: {e}"
                    )

        # Close all cached aiohttp client sessions to prevent
        # 'Unclosed client session' warnings
        try:
            from homeassistant.helpers.aiohttp_client import _async_close_clientsessions

            await _async_close_clientsessions()
            _LOGGER.debug("Closed aiohttp client sessions")
        except Exception as e:
            _LOGGER.debug(f"Error closing aiohttp sessions: {e}")

        _LOGGER.debug("Shim Manager stopped")

    def _setup_mqtt_subscriptions(self) -> None:
        """Setup MQTT command subscriptions."""

        # Add a catch-all handler for debugging
        def on_message(client, userdata, msg):
            _LOGGER.debug(
                f"MQTT message received: {msg.topic} = {msg.payload.decode()[:100]}"
            )

        if self._mqtt_client:
            self._mqtt_client.on_message = on_message

        # Subscribe to command topics for all entity types
        # Use # wildcard to match all command topics (set, percentage_set, preset_mode_set, etc.)
        topics = [
            ("homeassistant/+/+/set", self._on_entity_command),
            ("homeassistant/+/+/+/set", self._on_entity_command),
            ("homeassistant/+/+/percentage_set", self._on_entity_command),
            ("homeassistant/+/+/preset_mode_set", self._on_entity_command),
            ("homeassistant/+/+/oscillation_set", self._on_entity_command),
            ("homeassistant/+/+/brightness_set", self._on_entity_command),
            ("homeassistant/+/+/effect_set", self._on_entity_command),
            ("homeassistant/+/+/color_temp_set", self._on_entity_command),
            ("homeassistant/+/+/rgb_set", self._on_entity_command),
            ("homeassistant/+/+/rgbw_set", self._on_entity_command),
            ("homeassistant/+/+/rgbww_set", self._on_entity_command),
            ("homeassistant/+/+/temperature_set", self._on_entity_command),
            ("homeassistant/+/+/mode_set", self._on_entity_command),
            (
                f"{self._mqtt_base_topic}/integrations/+/enable",
                self._on_enable_integration,
            ),
            (
                f"{self._mqtt_base_topic}/integrations/+/disable",
                self._on_disable_integration,
            ),
            (
                f"{self._mqtt_base_topic}/integrations/+/update",
                self._on_update_integration,
            ),
            # Per-entity enable/disable so HA can stop/start app-shack polling
            # an endpoint at runtime (mirrors HA's entity registry toggle).
            ("homeassistant/+/+/enable", self._on_entity_enable),
            ("homeassistant/+/+/disable", self._on_entity_disable),
            # Per-entity refresh: ask app-shack to fetch ONLY this endpoint now
            # (replicates smartcar's explicit-update path; minimizes API calls
            # since the coordinator skips the default-batch when an explicit
            # request is queued). Drives smartcar's "customized polling".
            ("homeassistant/+/+/refresh", self._on_entity_refresh),
        ]

        for topic, callback in topics:
            result, mid = self._mqtt_bridge.subscribe(topic, callback)
            _LOGGER.debug(
                f"Subscribed to MQTT topic: {topic} (result={result}, mid={mid})"
            )

    def _on_entity_command(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle entity command from MQTT."""
        try:
            topic = message.topic
            payload = message.payload.decode()
            _LOGGER.debug(f"Received MQTT command: topic={topic}, payload={payload}")

            # Parse topic: homeassistant/<domain>/<entity_id>/<command>
            # Command can be: set, percentage_set, preset_mode_set, oscillation_set, etc.
            parts = topic.split("/")
            if len(parts) < 4:
                _LOGGER.warning(f"Invalid topic format: {topic}")
                return

            domain = parts[1]
            object_id = parts[2]
            # Convert dash-separated object_id back to underscore format
            # MQTT topics use dashes, but entity IDs use underscores
            object_id = object_id.replace("-", "_")
            entity_id = f"{domain}.{object_id}"
            # Last part is the command type (e.g., "set", "percentage_set", "preset_mode_set")
            command_type = parts[-1]
            _LOGGER.debug(
                f"Parsed command: domain={domain}, entity_id={entity_id}, command_type={command_type}"
            )

            # Find entity - try both reconstructed entity_id and MQTT-safe object_id
            entity = self._find_entity(entity_id, object_id=parts[2])
            if not entity:
                _LOGGER.warning(
                    f"Entity {entity_id} (object_id: {parts[2]}) not found for command"
                )
                return

            _LOGGER.debug(f"Found entity {entity_id}, routing command")
            _LOGGER.debug(f"  Command type: {command_type}, payload: '{payload}'")
            # Route command to entity (thread-safe)
            self._hass.async_run_job(self._route_command, entity, command_type, payload)

        except Exception as e:
            _LOGGER.error(f"Error handling entity command: {e}")

    async def _route_command(
        self, entity: Any, command_type: str, payload: str
    ) -> None:
        """Route a command to the appropriate entity method."""
        try:
            _LOGGER.debug(
                f"Routing command: entity={entity.entity_id}, type={command_type}, payload={payload}"
            )
            if command_type == "set":
                # Check for text entity first (has async_set_value but not turn_on)
                if hasattr(entity, "async_set_value"):
                    # Text entity set value
                    _LOGGER.debug(
                        f"Setting text value for {entity.entity_id} to '{payload}'"
                    )
                    await entity.async_set_value(payload)
                elif payload.upper() == "PRESS":
                    # Button press command
                    _LOGGER.debug(f"Pressing button {entity.entity_id}")
                    if hasattr(entity, "async_press"):
                        await entity.async_press()
                    elif hasattr(entity, "press"):
                        entity.press()
                    else:
                        _LOGGER.warning(
                            f"Entity {entity.entity_id} has no press method"
                        )
                elif payload.upper() == "ON":
                    _LOGGER.debug(f"Turning ON entity {entity.entity_id}")
                    if hasattr(entity, "async_turn_on"):
                        await entity.async_turn_on()
                    elif hasattr(entity, "turn_on"):
                        entity.turn_on()
                    else:
                        _LOGGER.warning(
                            f"Entity {entity.entity_id} has no turn_on method"
                        )
                elif payload.upper() == "OFF":
                    _LOGGER.debug(f"Turning OFF entity {entity.entity_id}")
                    if hasattr(entity, "async_turn_off"):
                        await entity.async_turn_off()
                    elif hasattr(entity, "turn_off"):
                        entity.turn_off()
                    else:
                        _LOGGER.warning(
                            f"Entity {entity.entity_id} has no turn_off method"
                        )
                elif hasattr(entity, "async_set_native_value"):
                    # Number entity set value
                    if not payload:
                        _LOGGER.warning(
                            f"Ignoring empty payload for number {entity.entity_id}"
                        )
                        return
                    try:
                        value = float(payload)
                    except ValueError as exc:
                        _LOGGER.warning(
                            f"Invalid number payload for {entity.entity_id}: {payload!r} ({exc})"
                        )
                        return
                    _LOGGER.debug(
                        f"Setting native value for {entity.entity_id} to {value}"
                    )
                    await entity.async_set_native_value(value)
                else:
                    _LOGGER.warning(
                        f"No handler for set command on {entity.entity_id} (payload: {payload!r})"
                    )
                # Refresh state after ON/OFF/PRESS/SET_VALUE/NUMBER command
                await self._refresh_entity_state(entity)

            elif command_type == "percentage_set":
                # Fan speed
                if not payload:
                    _LOGGER.warning(
                        f"Ignoring empty payload for percentage_set on {entity.entity_id}"
                    )
                    return
                try:
                    pct = int(payload)
                except ValueError:
                    _LOGGER.warning(
                        f"Invalid percentage payload for {entity.entity_id}: {payload!r}"
                    )
                    return
                _LOGGER.debug(f"  Routing percentage_set: payload='{payload}', int={pct}")
                if hasattr(entity, "async_set_percentage"):
                    _LOGGER.debug(f"  Calling async_set_percentage with {pct}")
                    await entity.async_set_percentage(pct)
                elif hasattr(entity, "set_percentage"):
                    _LOGGER.debug(f"  Calling set_percentage with {pct}")
                    entity.set_percentage(pct)
                await self._refresh_entity_state(entity)

            elif command_type == "preset_mode_set":
                # Fan preset mode
                if hasattr(entity, "async_set_preset_mode"):
                    await entity.async_set_preset_mode(payload)
                elif hasattr(entity, "set_preset_mode"):
                    entity.set_preset_mode(payload)
                await self._refresh_entity_state(entity)

            elif command_type == "oscillation_set":
                # Fan oscillation
                # HA's MQTT fan publishes payload_oscillation_on/off, which
                # default to "oscillate_on"/"oscillate_off" (not "ON"/"OFF").
                # Accept both the HA defaults and the plain ON/OFF form.
                oscillating = payload.upper() in (
                    "ON",
                    "OSCILLATE_ON",
                    "TRUE",
                    "1",
                )
                if hasattr(entity, "async_oscillate"):
                    await entity.async_oscillate(oscillating)
                elif hasattr(entity, "oscillate"):
                    entity.oscillate(oscillating)
                await self._refresh_entity_state(entity)

            elif command_type == "brightness_set":
                # Light brightness
                if not payload:
                    _LOGGER.warning(
                        f"Ignoring empty payload for brightness_set on {entity.entity_id}"
                    )
                    return
                try:
                    brightness = int(payload)
                except ValueError:
                    _LOGGER.warning(
                        f"Invalid brightness payload for {entity.entity_id}: {payload!r}"
                    )
                    return
                if hasattr(entity, "async_turn_on"):
                    await entity.async_turn_on(brightness=brightness)
                elif hasattr(entity, "turn_on"):
                    entity.turn_on(brightness=brightness)
                await self._refresh_entity_state(entity)

            elif command_type == "effect_set":
                # Light effect. HA's basic MQTT light schema publishes the bare
                # effect name, and only offers names from the advertised
                # `effect_list`, so it arrives already validated.
                if not payload:
                    _LOGGER.warning(
                        f"Ignoring empty payload for effect_set on {entity.entity_id}"
                    )
                    return
                if hasattr(entity, "async_turn_on"):
                    await entity.async_turn_on(effect=payload)
                elif hasattr(entity, "turn_on"):
                    entity.turn_on(effect=payload)
                await self._refresh_entity_state(entity)

            elif command_type == "color_temp_set":
                # Light color temperature. HA's MQTT light publishes Kelvin
                # (the shim advertises ``color_temp_kelvin``), which is also
                # the keyword modern integrations read.
                if not payload:
                    _LOGGER.warning(
                        f"Ignoring empty payload for color_temp_set on {entity.entity_id}"
                    )
                    return
                try:
                    kelvin = int(float(payload))
                except ValueError:
                    _LOGGER.warning(
                        f"Invalid color temp payload for {entity.entity_id}: {payload!r}"
                    )
                    return
                if hasattr(entity, "async_turn_on"):
                    await entity.async_turn_on(color_temp_kelvin=kelvin)
                elif hasattr(entity, "turn_on"):
                    entity.turn_on(color_temp_kelvin=kelvin)
                await self._refresh_entity_state(entity)

            elif command_type in COLOR_COMMAND_KWARGS:
                # Light colour. HA's basic MQTT schema sends "r,g,b", and
                # "r,g,b,w" / "r,g,b,cw,ww" for the wider modes.
                color_kwarg, channel_count = COLOR_COMMAND_KWARGS[command_type]
                channels = parse_color_payload(payload, channel_count)
                if channels is None:
                    _LOGGER.warning(
                        f"Invalid {command_type} payload for {entity.entity_id}: {payload!r}"
                    )
                    return
                if hasattr(entity, "async_turn_on"):
                    await entity.async_turn_on(**{color_kwarg: channels})
                elif hasattr(entity, "turn_on"):
                    entity.turn_on(**{color_kwarg: channels})
                await self._refresh_entity_state(entity)

            elif command_type == "temperature_set":
                # Climate or water heater temperature
                if not payload:
                    _LOGGER.warning(
                        f"Ignoring empty payload for temperature_set on {entity.entity_id}"
                    )
                    return
                try:
                    temp = float(payload)
                except ValueError:
                    _LOGGER.warning(
                        f"Invalid temperature payload for {entity.entity_id}: {payload!r}"
                    )
                    return
                if hasattr(entity, "async_set_temperature"):
                    await entity.async_set_temperature(temperature=temp)
                elif hasattr(entity, "set_temperature"):
                    entity.set_temperature(temperature=temp)
                # Refresh state after temperature change
                await self._refresh_entity_state(entity)

            elif command_type == "mode_set":
                # Climate HVAC mode or water heater operation mode
                if hasattr(entity, "async_set_hvac_mode"):
                    # Climate entity
                    await entity.async_set_hvac_mode(payload)
                elif hasattr(entity, "set_hvac_mode"):
                    entity.set_hvac_mode(payload)
                elif hasattr(entity, "async_set_operation_mode"):
                    # Water heater entity
                    await entity.async_set_operation_mode(payload)
                elif hasattr(entity, "set_operation_mode"):
                    entity.set_operation_mode(payload)
                # Refresh state after mode change
                await self._refresh_entity_state(entity)

        except Exception as e:
            _LOGGER.error(
                f"Error routing command to {getattr(entity, 'entity_id', 'unknown')}: {e}"
            )
            _LOGGER.exception("Full traceback:")

    async def _refresh_entity_state(self, entity: Any) -> None:
        """Refresh entity state after command execution.

        This ensures the new state is published to MQTT after a command changes it.
        """
        try:
            if hasattr(entity, "async_update"):
                _LOGGER.debug(f"Calling async_update for {entity.entity_id}")
                await entity.async_update()
            if hasattr(entity, "async_write_ha_state"):
                _LOGGER.debug(f"Calling async_write_ha_state for {entity.entity_id}")
                entity.async_write_ha_state()
        except Exception as e:
            _LOGGER.warning(
                f"Error refreshing state for {getattr(entity, 'entity_id', 'unknown')}: {e}"
            )

    def _find_entity(
        self, entity_id: str, object_id: Optional[str] = None
    ) -> Optional[Any]:
        """Find an entity by ID.

        Args:
            entity_id: The full entity ID (e.g., 'switch.living_room').
            object_id: Optional MQTT-safe object_id for matching entities with
                      complex unique_ids that have dots (e.g., from flightradar24).
        """
        domain = entity_id.split(".")[0]
        _LOGGER.debug(f"_find_entity: looking for {entity_id} in domain {domain}")

        entities = self._integration_loader.get_entities(domain)
        _LOGGER.debug(
            f"_find_entity: got {len(entities) if entities else 0} entities for domain {domain}"
        )
        if entities:
            for entity in entities:
                entity_entity_id = getattr(entity, "entity_id", None)
                _LOGGER.debug(f"  Checking entity: {entity_entity_id}")

                # Check exact entity_id match
                if entity_entity_id == entity_id:
                    return entity

                # Check MQTT-safe object_id match if provided
                if object_id and hasattr(entity, "mqtt_object_id"):
                    if entity.mqtt_object_id == object_id:
                        _LOGGER.debug(f"    Matched by mqtt_object_id: {object_id}")
                        return entity

                # For Dyson and other integrations that use the original object_id format,
                # check if the entity_id ends with the object_id (case-insensitive)
                if object_id and entity_entity_id:
                    entity_object_id = entity_entity_id.split(".")[-1]
                    # Normalize both: replace dashes with underscores for comparison
                    normalized_entity = entity_object_id.replace("-", "_").lower()
                    normalized_object = object_id.replace("-", "_").lower()
                    if normalized_entity == normalized_object:
                        _LOGGER.debug(
                            f"    Matched by normalized object_id: {object_id}"
                        )
                        return entity

        return None

    def _on_entity_enable(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle per-entity enable from MQTT.

        Topic: ``homeassistant/<domain>/<object_id>/enable``. Flips the
        entity registry entry to enabled (``disabled_by=None``) and asks
        the entity's coordinator to refresh so its endpoint is polled
        immediately instead of waiting for the next scheduled interval.
        """
        try:
            parts = message.topic.split("/")
            if len(parts) < 4:
                _LOGGER.warning(f"Invalid enable topic: {message.topic}")
                return
            domain = parts[1]
            object_id = parts[2]
            entity_id = f"{domain}.{object_id.replace('-', '_')}"
            entity = self._find_entity(entity_id, object_id=object_id)
            if not entity:
                _LOGGER.warning(
                    f"Entity {entity_id} not found for enable command"
                )
                return
            self._hass.async_run_job(
                self.apply_entity_enabled, entity, True
            )
        except Exception as e:
            _LOGGER.error(f"Error enabling entity: {e}")

    def _on_entity_disable(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle per-entity disable from MQTT.

        Topic: ``homeassistant/<domain>/<object_id>/disable``. Marks the
        entity registry entry disabled (``disabled_by=\"user\"\"``) so the
        coordinator's next batch omits its endpoint. No refresh is
        triggered; in-flight requests keep their result but subsequent
        polls stop.
        """
        try:
            parts = message.topic.split("/")
            if len(parts) < 4:
                _LOGGER.warning(f"Invalid disable topic: {message.topic}")
                return
            domain = parts[1]
            object_id = parts[2]
            entity_id = f"{domain}.{object_id.replace('-', '_')}"
            entity = self._find_entity(entity_id, object_id=object_id)
            if not entity:
                _LOGGER.warning(
                    f"Entity {entity_id} not found for disable command"
                )
                return
            self._hass.async_run_job(
                self.apply_entity_enabled, entity, False
            )
        except Exception as e:
            _LOGGER.error(f"Error disabling entity: {e}")

    def _on_entity_refresh(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle per-entity refresh from MQTT.

        Topic: ``homeassistant/<domain>/<object_id>/refresh``. Replicates
        smartcar's explicit-update path: queue ONLY this entity's endpoint
        on its coordinator (``batch_sensor``) then request an immediate
        refresh. Because the coordinator skips ``_batch_add_defaults``
        whenever an explicit request is queued, only this endpoint is
        fetched (minimizing API calls) rather than every enabled endpoint.

        This is the app-shack equivalent of HA's ``homeassistant.update_entity``
        service for integrations whose real entities run inside app-shack
        (HA's MQTT entities are passive and won't forward a refresh).
        """
        try:
            parts = message.topic.split("/")
            if len(parts) < 4:
                _LOGGER.warning(f"Invalid refresh topic: {message.topic}")
                return
            domain = parts[1]
            object_id = parts[2]
            entity_id = f"{domain}.{object_id.replace('-', '_')}"
            entity = self._find_entity(entity_id, object_id=object_id)
            if not entity:
                _LOGGER.warning(
                    f"Entity {entity_id} not found for refresh command"
                )
                return
            self._hass.async_run_job(self._refresh_entity, entity)
        except Exception as e:
            _LOGGER.error(f"Error refreshing entity: {e}")

    async def _refresh_entity(self, entity: Any) -> None:
        """Fetch only ``entity``'s endpoint now (explicit-update path).

        Path 1 (preferred): the integration exposes a per-entity batch API
        on its coordinator (e.g. smartcar's ``batch_sensor``). We queue
        only this entity so the coordinator's default-batch is skipped.
        ``batch_sensor`` asserts the endpoint is scope-enabled, so we guard.

        Path 2 (fallback): plain ``async_request_refresh()`` with no batch —
        used by coordinator-based entities without a per-entity batch API.
        This refreshes using the coordinator's default batch behavior.
        """
        entity_id = getattr(entity, "entity_id", None)
        coordinator = getattr(entity, "coordinator", None)
        if coordinator is None or not hasattr(
            coordinator, "async_request_refresh"
        ):
            _LOGGER.debug(
                "Entity %s has no refreshable coordinator; nothing to do",
                entity_id,
            )
            return

        # Path 1: per-entity explicit batch (smartcar-style).
        batch = getattr(coordinator, "batch_sensor", None)
        if batch is not None:
            # ``batch_sensor`` (smartcar) asserts is_scope_enabled(key); guard
            # so an out-of-scope refresh logs instead of crashing.
            is_scope_enabled = getattr(coordinator, "is_scope_enabled", None)
            description = getattr(entity, "entity_description", None)
            key = getattr(description, "key", None)
            if is_scope_enabled is not None and key is not None:
                try:
                    if not is_scope_enabled(key, verbose=True):
                        _LOGGER.warning(
                            "Skipping refresh of %s: required scope not granted",
                            entity_id,
                        )
                        return
                except Exception as e:  # noqa: BLE001
                    _LOGGER.debug(
                        "is_scope_enabled check failed for %s (%s); "
                        "attempting refresh anyway",
                        entity_id,
                        e,
                    )
            try:
                batch(entity)
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning(
                    "batch_sensor(%s) failed (%s); falling back to "
                    "whole-coordinator refresh",
                    entity_id,
                    e,
                )
                # Fall through to path 2 (plain refresh)

        _LOGGER.info("Entity %s refresh requested via MQTT", entity_id)
        await coordinator.async_request_refresh()

    async def apply_entity_enabled(self, entity: Any, enabled: bool, *,
                                    refresh: bool = True) -> None:
        """Apply an enable/disable toggle to the entity registry.

        Shared by the MQTT inbound handlers and the web UI endpoints:
        - flips the registry ``disabled_by`` (persisted to storage via
          ``EntityRegistry.async_update_entity``)
        - republishes the entity's MQTT discovery so the new
          ``enabled_by_default`` flag reaches HA
        - on enable, optionally requests a coordinator refresh so the
          endpoint is polled immediately (set ``refresh=False`` to skip)

        The entity registry is app-shack's internal one
        (``EntityRegistry``); integration coordinators such as smartcar's
        read it via ``async_entries_for_config_entry`` to decide which
        endpoints to batch.
        """
        entity_id = getattr(entity, "entity_id", None)
        if not entity_id:
            return
        registry = EntityRegistry()
        registry.setup(self._hass)
        if enabled:
            registry.async_update_entity(entity_id, disabled_by=None)
            _LOGGER.info(
                "Entity %s enabled; republishing discovery" +
                (" and requesting coordinator refresh" if refresh else ""),
                entity_id,
            )
            await self._republish_entity_discovery(entity)
            if refresh:
                coordinator = getattr(entity, "coordinator", None)
                if coordinator is not None and hasattr(
                    coordinator, "async_request_refresh"
                ):
                    await coordinator.async_request_refresh()
        else:
            registry.async_update_entity(entity_id, disabled_by="user")
            _LOGGER.info(
                "Entity %s disabled; republishing discovery; future polls "
                "will omit it",
                entity_id,
            )
            await self._republish_entity_discovery(entity)

    async def _republish_entity_discovery(self, entity: Any) -> None:
        """Re-publish the entity's MQTT discovery with the current state.

        ``_publish_mqtt_discovery`` re-reads ``entity_registry_enabled_default``,
        which now consults the registry, so the rewritten discovery payload
        flips ``enabled_by_default`` to match the new enabled/disabled state.
        HA's MQTT integration updates the existing discovered entity in place.
        """
        publish = getattr(entity, "_publish_mqtt_discovery", None)
        if publish is None or not callable(publish):
            return
        try:
            await publish()
        except Exception as e:  # noqa: BLE001
            _LOGGER.warning(
                "Failed to republish MQTT discovery for %s: %s",
                getattr(entity, "entity_id", "?"), e,
            )

    def _on_enable_integration(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle integration enable command."""
        try:
            topic = message.topic
            domain = topic.split("/")[-2]
            self._hass.async_run_job(
                self._integration_manager.enable_integration, domain
            )
        except Exception as e:
            _LOGGER.error(f"Error enabling integration: {e}")

    def _on_disable_integration(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle integration disable command."""
        try:
            topic = message.topic
            domain = topic.split("/")[-2]
            self._hass.async_run_job(self._disable_integration, domain)
        except Exception as e:
            _LOGGER.error(f"Error disabling integration: {e}")

    async def _disable_integration(self, domain: str) -> None:
        """Disable and unload an integration."""
        # First unload all config entries to stop coordinators
        entries = self._hass.config_entries.async_entries(domain)
        if entries:
            _LOGGER.info(
                f"Unloading {len(entries)} config entries for disabled integration {domain}"
            )
            for entry in entries:
                await self._integration_loader.unload_integration(entry)

        # Then disable in the manager
        await self._integration_manager.disable_integration(domain)

    def _on_update_integration(
        self, client: Client, userdata: Any, message: MQTTMessage
    ) -> None:
        """Handle integration update command."""
        try:
            topic = message.topic
            domain = topic.split("/")[-2]
            self._hass.async_run_job(self._update_integration, domain)
        except Exception as e:
            _LOGGER.error(f"Error updating integration: {e}")

    async def _update_integration(self, domain: str) -> None:
        """Update an integration to the latest version."""
        info = self._integration_manager.get_integration(domain)
        if not info or not info.update_available:
            return

        # Determine the correct identifier for installation
        # For HACS default repos, we need the full_name (owner/repo)
        # For custom repos, we can use the domain
        full_name = info.full_name

        # If full_name is missing (existing integration from before this field was added),
        # try to resolve it by matching repository_url
        if info.source == "hacs_default" and not full_name:
            _LOGGER.debug(f"Resolving full_name for {domain} from repository_url")
            full_name = self._integration_manager.resolve_full_name_by_url(
                info.repository_url
            )
            if full_name:
                # Store it for future updates
                await asyncio.to_thread(
                    self._integration_manager.update_integration_field,
                    domain,
                    full_name=full_name,
                )
                _LOGGER.info(f"Resolved and stored full_name for {domain}: {full_name}")

        if info.source == "hacs_default" and full_name:
            install_target = full_name
            source = "hacs_default"
        elif info.source == "custom":
            install_target = domain
            source = "custom"
        else:
            _LOGGER.error(
                f"Cannot update {domain}: unable to resolve repository (source={info.source}, full_name={full_name})"
            )
            return

        # Unload → install files → reload config entries (shared path)
        success = await self.install_and_reload(
            domain,
            install_target,
            version=info.latest_version,
            source=source,
        )

        if success:
            # Clear update status for this integration
            info.update_available = False
            info.latest_version = None
            info._release_notes_cache = None
            await asyncio.to_thread(
                self._integration_manager._save_integrations
            )

            _LOGGER.info(f"Successfully updated {domain}")

            # Re-check updates and republish to clear the MQTT topic
            updates = await self._integration_manager.check_for_updates()
            await self._publish_update_notification(updates)
        else:
            _LOGGER.error(f"Failed to update {domain} to {info.latest_version}")

    async def install_and_reload(
        self,
        domain: str,
        install_target: str,
        version: Optional[str] = None,
        source: str = "hacs_default",
    ) -> bool:
        """Install integration files and reload any loaded config entries.

        Unloads any currently-loaded config entries for ``domain`` (which also
        purges ``custom_components.<domain>`` from ``sys.modules`` via the
        loader's ``_cleanup_sys_modules``), installs the new files, then
        re-imports and sets up the entries again.

        This is the shared reload-safe path for the UI "Update", "Install
        version", and "Install ref" actions. Without unloading first, those
        actions would install new files on disk but keep the integration
        running from the previously cached module objects, so the new code
        would only take effect after a manual reload or restart.

        ``install_integration`` also runs ``install_requirements``, which evicts
        any *library* the manifest requires from ``sys.modules`` when it
        actually upgrades it. Purging ``custom_components.<domain>`` alone is not
        enough: the integration is re-imported here, and its ``import
        aiofindpop`` would otherwise hand it the module object loaded from the
        version that was on disk before pip ran.

        Args:
            domain: integration domain; used to look up config entries to
                unload/reload.
            install_target: full_name (for ``hacs_default``) or domain (for
                ``custom``) — passed straight to ``install_integration``.
            version: specific version or git ref to install (None = latest).
            source: "hacs_default" or "custom".

        Returns:
            True if the install (and thus reload) succeeded, False otherwise.
        """
        entries = self._hass.config_entries.async_entries(domain)

        # Unload first so the module is purged from sys.modules; the cleanup
        # in unload_integration ensures importlib re-reads from disk next time.
        for entry in entries:
            await self._integration_loader.unload_integration(entry)

        # Install new files (blocking). For an existing integration this
        # rmtree()s the integration dir, so stale __pycache__ is wiped too.
        success = await self._integration_manager.install_integration(
            install_target, version=version, source=source, wait=True
        )

        if not success:
            _LOGGER.error(
                f"Failed to install {domain} "
                f"(target={install_target}, version={version})"
            )
            return False

        # The files on disk are now a different version. Anything the unload
        # loop could not tear down (an entry that failed to load in the first
        # place, or an unload hook that raised) must not serve the entries we
        # set up next: the module objects and the hass.data[domain] singleton
        # they built both belong to the version we just replaced.
        self._integration_loader.reset_domain(domain)

        # Reload entries to activate the newly installed code.
        for entry in entries:
            await self._integration_loader.setup_integration(entry)

        _LOGGER.info(f"Successfully installed and reloaded {domain}")
        return True

    async def _load_enabled_integrations(self) -> None:
        """Load all enabled integrations in parallel with limited concurrency."""
        # Install requirements for ALL integrations first (even disabled)
        # This allows config flows to work for disabled integrations
        all_integrations = self._integration_manager.get_all_integrations()
        _LOGGER.info(
            f"Checking requirements for {len(all_integrations)} integrations"
        )
        for info in all_integrations:
            # Runs for every integration on every start; install_requirements()
            # skips anything already satisfied, so log per integration at debug.
            _LOGGER.debug(f"Checking requirements for {info.domain}")
            requirements_success = await self._integration_manager.install_requirements(
                info.domain
            )
            if not requirements_success:
                _LOGGER.error(f"Failed to install requirements for {info.domain}")

        # Now load only the enabled integrations in parallel
        enabled = self._integration_manager.get_enabled_integrations()
        _LOGGER.info(f"Loading {len(enabled)} enabled integrations in parallel")

        # Collect all setup tasks
        setup_tasks = []
        task_info = []  # Track (domain, entry_id) for logging

        for info in enabled:
            _LOGGER.debug(f"Preparing to load enabled integration: {info.domain}")

            # Get config entries for this integration
            entries = self._hass.config_entries.async_entries(info.domain)

            if not entries and not info.config_flow:
                # Create a default entry if none exists and integration doesn't require config
                entry = ConfigEntry(
                    entry_id=f"{info.domain}_default",
                    version=1,
                    domain=info.domain,
                    title=info.name,
                    data={},
                )
                await self._hass.config_entries.async_add(entry)
                entries = [entry]

            # Create a setup task for each entry (will be run in parallel with limited concurrency)
            for entry in entries:
                setup_tasks.append(self._setup_integration_with_semaphore(entry))
                task_info.append((info.domain, entry.entry_id))

        # Run all setups in parallel (semaphore limits concurrency to 5)
        if setup_tasks:
            _LOGGER.info(
                f"Starting parallel setup of {len(setup_tasks)} config entries "
                f"(max 5 concurrent)"
            )
            results = await asyncio.gather(*setup_tasks, return_exceptions=True)

            # Log results
            success_count = 0
            failures = []
            for (domain, entry_id), result in zip(task_info, results):
                if isinstance(result, Exception):
                    _LOGGER.error(f"Failed to setup {domain} ({entry_id}): {result}")
                    failures.append((domain, entry_id, str(result)))
                elif result:
                    success_count += 1
                    _LOGGER.debug(f"Successfully setup {domain} ({entry_id})")
                else:
                    _LOGGER.error(
                        f"Failed to setup {domain} ({entry_id}) - returned False"
                    )
                    failures.append((domain, entry_id, "Setup returned False"))

            _LOGGER.info(
                f"Integration loading complete: {success_count}/{len(setup_tasks)} "
                f"config entries loaded successfully"
            )

            # Send persistent notification if there were failures
            if failures:
                await self._send_failure_notification(failures)

    async def _setup_integration_with_semaphore(self, entry: ConfigEntry) -> bool:
        """Setup an integration with semaphore-controlled concurrency.

        Args:
            entry: The config entry to setup.

        Returns:
            True if setup succeeded, False otherwise.
        """
        async with self._setup_semaphore:
            return await self._integration_loader.setup_integration(entry)

    async def _send_failure_notification(
        self, failures: List[tuple[str, str, str]]
    ) -> None:
        """Send a persistent notification to HA about integration setup failures.

        Args:
            failures: List of (domain, entry_id, error_message) tuples.
        """
        if not failures:
            return

        total = len(failures)
        title = f"Shack: {total} integration setup failure{'s' if total > 1 else ''}"

        # Build message with list of failed integrations
        lines = []
        for domain, entry_id, error in failures[:10]:
            lines.append(f"- **{domain}**: {error}")

        if total > 10:
            lines.append(f"\n... and {total - 10} more")

        message = "\n".join(lines)

        # Run in executor since send_persistent_notification is synchronous
        await asyncio.get_event_loop().run_in_executor(
            None,
            send_persistent_notification,
            message,
            title,
            "shack_setup_failures",  # notification_id - replaces previous notification
        )

    async def _initial_update_check(self) -> None:
        """Check for updates on startup and send notification if any found.

        This runs in the background immediately after startup to notify
        users of available updates without waiting for the periodic check.
        """
        try:
            # Give integrations a moment to fully initialize
            await asyncio.sleep(5)

            if not self._running:
                return

            _LOGGER.info("Running initial update check")
            updates = await self._integration_manager.check_for_updates()

            if updates:
                _LOGGER.info(f"Found {len(updates)} available updates on startup")
                # Publish update entities to HA's Settings > Updates panel
                await self._publish_update_notification(updates)
            else:
                _LOGGER.debug("No updates available on startup")

        except Exception as e:
            _LOGGER.debug(f"Initial update check failed: {e}")

    async def _periodic_update_checks(self) -> None:
        """Periodically check for integration updates."""
        while self._running:
            try:
                await asyncio.sleep(86400)  # Check once per day

                if not self._running:
                    break

                _LOGGER.info("Checking for integration updates")
                updates = await self._integration_manager.check_for_updates()

                if updates:
                    _LOGGER.info(f"Found {len(updates)} available updates")
                    # Publish update notification to MQTT
                    await self._publish_update_notification(updates)

            except asyncio.CancelledError:
                break
            except Exception as e:
                _LOGGER.error(f"Error in update check: {e}")

    async def _publish_update_notification(self, updates: List) -> None:
        """Publish update notification to MQTT.

        Creates a single consolidated MQTT update entity that shows in
        HA's Settings > Updates panel with information about all available updates.
        """
        if not self._mqtt_client:
            return

        await self._publish_consolidated_update_entity(updates)

    async def _publish_consolidated_update_entity(self, updates: List) -> None:
        """Publish a single consolidated MQTT update entity for all Shack updates.

        This creates one native HA update entity that shows in Settings > Updates
        with information about all available Shack integration updates combined.
        """
        # Local import to avoid circular dependency at module load time
        from . import __version__ as SHACK_VERSION

        if not self._mqtt_client:
            return

        # Get all installed integrations to count them
        all_integrations = self._integration_manager.get_enabled_integrations()
        total_integrations = len(all_integrations)

        # Build update info
        update_count = len(updates)
        has_updates = update_count > 0

        # Get add-on slug for ingress URL (falls back to hardcoded if not available)
        addon_slug = await asyncio.to_thread(get_addon_slug)
        ingress_path = f"/app/{addon_slug}" if addon_slug else "/app/df3bd192_shack"

        # Build release summary listing all updates
        if has_updates:
            integration_list = "\n\n".join(
                [f"• {u.name}: {u.version} → {u.latest_version}" for u in updates[:10]]
            )
            if update_count > 10:
                integration_list += f"\n\n... and {update_count - 10} more"
            release_summary = f"[Open Shack UI]({ingress_path})\n\n{integration_list}"
            title = f"Shack: {update_count} update{'s' if update_count > 1 else ''} available"
        else:
            release_summary = f"All Shack integrations are up to date\n\n[Open Shack UI]({ingress_path})"
            title = "Shack"

        entity_id = "shack_updates"
        discovery_topic = f"homeassistant/update/{entity_id}/config"
        state_topic = f"homeassistant/update/{entity_id}/state"
        command_topic = f"{self._mqtt_base_topic}/updates/install"

        # Discovery config for MQTT update platform
        # Use single state_topic with JSON payload - HA auto-parses JSON
        # Add origin to identify this as an MQTT Discovery entity
        config = {
            "name": "Integration Updates",
            "unique_id": entity_id,
            "state_topic": state_topic,
            "command_topic": command_topic,
            "payload_install": "install",
            "force_update": True,
            "enabled_by_default": True,
            "origin": {
                "name": "Shack",
                "sw_version": SHACK_VERSION,
                "support_url": "https://github.com/genehand/ha-apps",
            },
            "device": {
                "identifiers": ["shack"],
                "name": "Shack",
                "manufacturer": "Custom",
                "model": "Integration Bridge",
                "suggested_area": "None",
                "configuration_url": f"homeassistant://app/{addon_slug}" if addon_slug else "homeassistant://app/df3bd192_shack",
            },
        }

        # Publish discovery config (retained)
        self._mqtt_client.publish(
            discovery_topic, json.dumps(config), qos=0, retain=True
        )

        # Publish state as JSON with all update info
        # installed_version and latest_version must differ for badge to show
        # Use actual version from first update, or placeholder if none
        if has_updates:
            first_update = updates[0]
            installed_version = first_update.version
            latest_ver = first_update.latest_version
        else:
            installed_version = "0.0.0"
            latest_ver = "0.0.0"

        state_payload = {
            "installed_version": installed_version,
            "latest_version": latest_ver,
            "title": title,
            "release_summary": release_summary,
        }

        self._mqtt_client.publish(
            state_topic,
            json.dumps(state_payload),
            qos=0,
            retain=True,
        )

        if has_updates:
            _LOGGER.debug(
                "Published consolidated update entity: %s Shack integration updates available",
                update_count,
            )
        else:
            _LOGGER.debug("Published consolidated update entity: all up to date")

    # Public API for web UI
    def get_hass(self) -> HomeAssistant:
        """Get the HomeAssistant shim instance."""
        return self._hass

    def get_mqtt_bridge(self) -> "MqttBridge":
        """Get the MQTT bridge."""
        return self._mqtt_bridge

    def get_integration_manager(self) -> IntegrationManager:
        """Get the integration manager."""
        return self._integration_manager

    def get_integration_loader(self) -> IntegrationLoader:
        """Get the integration loader."""
        return self._integration_loader

    def get_github_auth(self) -> GitHubAuth:
        """Get the GitHub auth manager."""
        return self._github_auth

    async def install_integration(self, full_name_or_domain: str, **kwargs):
        """Install an integration.

        Returns InstallTask for async installs or bool for legacy blocking installs.
        """
        result = await self._integration_manager.install_integration(
            full_name_or_domain, **kwargs
        )

        # If it's an InstallTask (async install), register a callback
        # to refresh update entity when the install completes
        if isinstance(result, InstallTask):
            original_callback = result.callback

            async def _on_install_complete(
                full_name: str, status: str, error_message: Optional[str]
            ):
                if original_callback:
                    if inspect.iscoroutinefunction(original_callback):
                        await original_callback(full_name, status, error_message)
                    else:
                        original_callback(full_name, status, error_message)
                if status == "complete":
                    _LOGGER.info("Install completed, refreshing update entity")
                    await self._refresh_update_entity()

            result.callback = _on_install_complete
        else:
            # Synchronous/legacy result - refresh immediately
            if result:
                await self._refresh_update_entity()

        return result

    async def _refresh_update_entity(self) -> None:
        """Re-check for updates and re-publish the update entity."""
        _LOGGER.debug("Refreshing update entity after install")
        updates = await self._integration_manager.check_for_updates()
        await self._publish_update_notification(updates)

    async def _on_updates_found_callback(self, updates: List) -> None:
        """Callback for when periodic update check finds updates.

        This is called by IntegrationManager when it finds updates during
        its periodic check, allowing us to publish to MQTT.
        """
        _LOGGER.info(
            f"Periodic check found {len(updates)} updates, publishing notification"
        )
        await self._publish_update_notification(updates)

    async def create_config_entry(
        self, domain: str, data: dict, options: Optional[dict] = None
    ) -> Optional[ConfigEntry]:
        """Create a new config entry for an integration."""
        info = self._integration_manager.get_integration(domain)
        if not info:
            return None

        # Get unique_id from data if present (config flows often set this)
        unique_id = data.get("unique_id")

        # Domain in IntegrationInfo is already the actual domain from manifest
        # Use timestamp with underscore separator to avoid CSS selector issues
        # (dots and colons in IDs break querySelector)
        import time

        entry_id = f"{domain}_{int(time.time() * 1000)}"

        # Look up the integration's ConfigFlow version for correct migration
        entry_version = 1
        try:
            import importlib
            from shim.config_entries import ConfigFlow

            config_flow_module = await asyncio.to_thread(
                importlib.import_module,
                f"custom_components.{domain}.config_flow",
            )
            for attr_name in ("VERSION", "ENTRIES_VERSION"):
                if hasattr(config_flow_module, attr_name):
                    entry_version = getattr(config_flow_module, attr_name)
                    break
            else:
                # Find the ConfigFlow subclass (class name may vary, e.g.
                # SmartcarOAuth2FlowHandler rather than ConfigFlow)
                _SKIP_NAMES = {"AbstractOAuth2FlowHandler", "OAuth2FlowHandler"}
                for attr_name in dir(config_flow_module):
                    attr = getattr(config_flow_module, attr_name)
                    if (
                        isinstance(attr, type)
                        and issubclass(attr, ConfigFlow)
                        and attr is not ConfigFlow
                        and attr.__name__ not in _SKIP_NAMES
                        and hasattr(attr, "VERSION")
                    ):
                        entry_version = getattr(attr, "VERSION")
                        break
        except (ImportError, AttributeError):
            pass

        entry = ConfigEntry(
            entry_id=entry_id,
            version=entry_version,
            domain=domain,
            title=data.get("name", info.name),
            data=data,
            options=options or {},
        )

        # Set unique_id if available (meross_lan and other integrations depend on this)
        if unique_id:
            entry.unique_id = unique_id

        await self._hass.config_entries.async_add(entry)

        # If integration is already enabled, set up the new entry immediately
        if info.enabled:
            await self._integration_loader.setup_integration(entry)

        return entry
