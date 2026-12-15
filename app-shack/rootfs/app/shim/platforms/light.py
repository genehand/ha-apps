"""Light platform shim.

Bridges LightEntity to MQTT light discovery.
"""

from enum import StrEnum
from typing import Any, Dict, List, Optional, Tuple

from ..entity import (
    ToggleEntity,
    EntityDescription,
    EntityAttribute,
    format_device_identifiers,
    get_device_info_attr,
    get_entity_name_for_discovery,
    get_mqtt_safe_unique_id,
)
from ..frozen_dataclass_compat import FrozenOrThawed
from ..logging import get_logger

_LOGGER = get_logger(__name__)

DOMAIN = "light"


class ColorMode(StrEnum):
    """Color modes for light entities."""

    UNKNOWN = "unknown"
    ONOFF = "onoff"
    BRIGHTNESS = "brightness"
    COLOR_TEMP = "color_temp"
    HS = "hs"
    XY = "xy"
    RGB = "rgb"
    RGBW = "rgbw"
    RGBWW = "rgbww"
    WHITE = "white"


class LightEntityDescription(
    EntityDescription, metaclass=FrozenOrThawed, frozen_or_thawed=True
):
    """Describe a light entity."""


# Light features
SUPPORT_BRIGHTNESS = 1
SUPPORT_COLOR_TEMP = 2
SUPPORT_EFFECT = 4
SUPPORT_FLASH = 8
SUPPORT_COLOR = 16
SUPPORT_TRANSITION = 32
SUPPORT_WHITE_VALUE = 128

ATTR_BRIGHTNESS = "brightness"
ATTR_COLOR_TEMP = "color_temp"
ATTR_COLOR_TEMP_KELVIN = "color_temp_kelvin"
ATTR_EFFECT = "effect"
ATTR_EFFECT_LIST = "effect_list"
ATTR_HS_COLOR = "hs_color"
ATTR_MIN_COLOR_TEMP_KELVIN = "min_color_temp_kelvin"
ATTR_MAX_COLOR_TEMP_KELVIN = "max_color_temp_kelvin"
ATTR_RGB_COLOR = "rgb_color"
ATTR_RGBW_COLOR = "rgbw_color"
ATTR_RGBWW_COLOR = "rgbww_color"
ATTR_XY_COLOR = "xy_color"
ATTR_WHITE_VALUE = "white_value"
ATTR_WHITE = "white"
ATTR_TRANSITION = "transition"
ATTR_FLASH = "flash"

# Kelvin bounds HA uses when an integration only speaks mireds
# (homeassistant/components/light/const.py).
DEFAULT_MIN_KELVIN = 2000  # 500 mireds
DEFAULT_MAX_KELVIN = 6535  # 153 mireds

# Color modes that carry no brightness control of their own.
_NO_BRIGHTNESS_MODES = frozenset({ColorMode.ONOFF, ColorMode.UNKNOWN})


def mired_to_kelvin(mireds: int) -> int:
    """Convert a color temperature in mireds to Kelvin."""
    if not mireds:
        return 0
    return round(1_000_000 / mireds)


# Sentinel integrations put in an effect list to offer "no effect"
# (homeassistant/components/light/const.py).
EFFECT_OFF = "off"


class LightEntity(ToggleEntity):
    """Base class for light entities."""

    _attr_brightness: Optional[int] = None
    _attr_color_mode: Optional[str] = None
    _attr_color_temp: Optional[int] = None  # in mireds (legacy integrations)
    _attr_color_temp_kelvin: Optional[int] = None
    _attr_effect: Optional[str] = None
    _attr_effect_list: Optional[List[str]] = None
    _attr_hs_color: Optional[Tuple[float, float]] = None
    _attr_is_on: bool = False
    _attr_max_color_temp_kelvin: Optional[int] = None
    _attr_max_mireds: int = 500  # warmest (2000 K)
    _attr_min_color_temp_kelvin: Optional[int] = None
    _attr_min_mireds: int = 153  # coldest (6536 K)
    _attr_rgb_color: Optional[Tuple[int, int, int]] = None
    _attr_rgbw_color: Optional[Tuple[int, int, int, int]] = None
    _attr_rgbww_color: Optional[Tuple[int, int, int, int, int]] = None
    _attr_supported_color_modes: Optional[List[str]] = None
    _attr_supported_features: int = 0
    _attr_xy_color: Optional[Tuple[float, float]] = None
    _attr_white_value: Optional[int] = None

    @property
    def brightness(self) -> Optional[int]:
        """Return the brightness of this light between 0..255."""
        return self._attr_brightness

    @property
    def color_mode(self) -> Optional[str]:
        """Return the color mode of the light."""
        return self._attr_color_mode

    @property
    def color_temp(self) -> Optional[int]:
        """Return the CT color value in mireds."""
        return self._attr_color_temp

    @EntityAttribute
    def color_temp_kelvin(self) -> Optional[int]:
        """Return the CT color value in Kelvin.

        Falls back to the mireds attribute so integrations that still set
        ``_attr_color_temp`` (the deprecated HA surface) keep reporting.
        """
        if self._attr_color_temp_kelvin is not None:
            return self._attr_color_temp_kelvin
        if self._attr_color_temp is None:
            return None
        return mired_to_kelvin(self._attr_color_temp)

    @EntityAttribute
    def min_color_temp_kelvin(self) -> int:
        """Return the warmest color_temp_kelvin that this light supports."""
        if self._attr_min_color_temp_kelvin is not None:
            return self._attr_min_color_temp_kelvin
        return mired_to_kelvin(self._attr_max_mireds) or DEFAULT_MIN_KELVIN

    @EntityAttribute
    def max_color_temp_kelvin(self) -> int:
        """Return the coldest color_temp_kelvin that this light supports."""
        if self._attr_max_color_temp_kelvin is not None:
            return self._attr_max_color_temp_kelvin
        return mired_to_kelvin(self._attr_min_mireds) or DEFAULT_MAX_KELVIN

    @property
    def effect(self) -> Optional[str]:
        """Return the current effect."""
        return self._attr_effect

    @property
    def effect_list(self) -> Optional[List[str]]:
        """Return the list of supported effects."""
        return self._attr_effect_list

    @property
    def hs_color(self) -> Optional[Tuple[float, float]]:
        """Return the hue and saturation color value [float, float]."""
        return self._attr_hs_color

    @EntityAttribute
    def is_on(self) -> bool:
        """Return True if entity is on."""
        return self._attr_is_on

    @property
    def max_mireds(self) -> int:
        """Return the warmest color temp this light supports in mireds."""
        return self._attr_max_mireds

    @property
    def min_mireds(self) -> int:
        """Return the coldest color temp this light supports in mireds."""
        return self._attr_min_mireds

    @property
    def rgb_color(self) -> Optional[Tuple[int, int, int]]:
        """Return the rgb color value [int, int, int]."""
        return self._attr_rgb_color

    @property
    def rgbw_color(self) -> Optional[Tuple[int, int, int, int]]:
        """Return the rgbw color value [int, int, int, int]."""
        return self._attr_rgbw_color

    @property
    def rgbww_color(self) -> Optional[Tuple[int, int, int, int, int]]:
        """Return the rgbww color value [int, int, int, int, int]."""
        return self._attr_rgbww_color

    @property
    def supported_color_modes(self) -> Optional[List[str]]:
        """Flag supported color modes."""
        return self._attr_supported_color_modes

    @EntityAttribute
    def supported_features(self) -> int:
        """Flag supported features."""
        return self._attr_supported_features

    @property
    def xy_color(self) -> Optional[Tuple[float, float]]:
        """Return the xy color value [float, float]."""
        return self._attr_xy_color

    def _resolved_color_modes(self) -> set[ColorMode]:
        """Return the entity's color modes, modern surface first.

        HA 2026.10 moved brightness and colour capability off the deprecated
        `supported_features` bitmask and onto `supported_color_modes`, so a
        correct RGB light reports `supported_features == 0`. Only integrations
        that never adopted color modes fall back to the old bits.
        """
        modes: set[ColorMode] = set()
        for mode in self.supported_color_modes or ():
            try:
                modes.add(ColorMode(mode))
            except ValueError:
                _LOGGER.debug(
                    f"Ignoring unknown color mode {mode!r} on {self.entity_id}"
                )
        if modes:
            return modes

        features = self.supported_features or 0
        if features & SUPPORT_COLOR:
            modes.add(ColorMode.RGB)
        elif features & SUPPORT_COLOR_TEMP:
            modes.add(ColorMode.COLOR_TEMP)
        elif features & SUPPORT_BRIGHTNESS:
            modes.add(ColorMode.BRIGHTNESS)
        return modes

    def _supports_brightness(self, color_modes: set[ColorMode]) -> bool:
        """Return True when the light can dim."""
        if color_modes - _NO_BRIGHTNESS_MODES:
            return True
        return bool(self.supported_features & SUPPORT_BRIGHTNESS)

    @staticmethod
    def _color_command_topic_suffix(color_modes: set[ColorMode]) -> Optional[str]:
        """Return the most specific colour topic family this light speaks.

        HA derives `supported_color_modes` from the command topics it sees, so
        exactly one family may be advertised or the entity reports `unknown`.
        """
        if ColorMode.RGBWW in color_modes:
            return "rgbww"
        if ColorMode.RGBW in color_modes:
            return "rgbw"
        if color_modes & {ColorMode.RGB, ColorMode.HS, ColorMode.XY}:
            return "rgb"
        return None

    def _advertises_color_mode(self, color_modes: set[ColorMode]) -> bool:
        """Return True when HA needs the active mode spelled out.

        A single-mode light is fully described by its command topics; with more
        than one HA reports `unknown` and only a `color_mode` value can tell it
        whether the device is in colour or colour-temperature mode.
        """
        return len(color_modes) > 1 and self.color_mode is not None

    def _advertised_effects(self) -> Optional[List[str]]:
        """Return the effect list to advertise, or None when there is none.

        HA's basic MQTT light schema builds the effect picker only when it sees
        both `effect_list` and an `effect_command_topic`, and validates every
        incoming effect name against that list. A light with no effects must
        therefore advertise neither, or HA offers a picker that publishes
        names straight to a topic nothing answers.
        """
        effects = self.effect_list
        return list(effects) if effects else None

    @property
    def white_value(self) -> Optional[int]:
        """Return the white value of this light between 0..255."""
        return self._attr_white_value

    def turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        raise NotImplementedError()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        await self.hass.async_add_executor_job(self.turn_on, **kwargs)

    def turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        raise NotImplementedError()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        await self.hass.async_add_executor_job(self.turn_off, **kwargs)

    def _mqtt_publish(self) -> None:
        """Publish state to MQTT."""
        if not hasattr(self.hass, "_mqtt_client"):
            return

        mqtt = self.hass._mqtt_client
        if not mqtt.is_connected():
            return

        base_topic = self._get_mqtt_base_topic()
        if not base_topic:
            return

        # Publish state
        state_topic = f"{base_topic}/state"
        state = "ON" if self.is_on else "OFF"
        mqtt.publish(state_topic, state, qos=0, retain=True)

        # Publish brightness
        if self.brightness is not None:
            bright_topic = f"{base_topic}/brightness"
            mqtt.publish(bright_topic, str(self.brightness), qos=0, retain=True)

        # Publish color temp (Kelvin - HA's current surface)
        if self.color_temp_kelvin is not None:
            ct_topic = f"{base_topic}/color_temp"
            mqtt.publish(ct_topic, str(self.color_temp_kelvin), qos=0, retain=True)

        # Publish the playing effect. HA ignores an empty payload on the effect
        # state topic, but clearing the retained message still stops a restart
        # from resurrecting an effect that is no longer playing.
        if self._advertised_effects() is not None:
            mqtt.publish(
                f"{base_topic}/effect",
                self.effect or "",
                qos=0,
                retain=True,
            )

        # Publish colour (basic MQTT schema payload: "r,g,b" / "r,g,b,w" ...)
        color_modes = self._resolved_color_modes()
        if self._advertises_color_mode(color_modes):
            mqtt.publish(
                f"{base_topic}/color_mode",
                str(self.color_mode),
                qos=0,
                retain=True,
            )
        color_topic = self._color_command_topic_suffix(color_modes)
        if color_topic == "rgb" and self.rgb_color is not None:
            mqtt.publish(
                f"{base_topic}/rgb",
                ",".join(str(channel) for channel in self.rgb_color),
                qos=0,
                retain=True,
            )
        elif color_topic == "rgbw" and self.rgbw_color is not None:
            mqtt.publish(
                f"{base_topic}/rgbw",
                ",".join(str(channel) for channel in self.rgbw_color),
                qos=0,
                retain=True,
            )
        elif color_topic == "rgbww" and self.rgbww_color is not None:
            mqtt.publish(
                f"{base_topic}/rgbww",
                ",".join(str(channel) for channel in self.rgbww_color),
                qos=0,
                retain=True,
            )

        # Publish attributes using base class helper
        self._publish_mqtt_attributes()

    async def _cleanup_mqtt(self) -> None:
        """Clean up MQTT topics."""
        await super()._cleanup_mqtt()

        if not self.hass or not self.entity_id:
            return

        if not hasattr(self.hass, "_mqtt_client"):
            return

        mqtt = self.hass._mqtt_client
        base_topic = self._get_mqtt_base_topic()
        if not base_topic:
            return

        # Clean up brightness topic
        bright_topic = f"{base_topic}/brightness"
        mqtt.publish(bright_topic, "", qos=0, retain=True)

        # Clean up color temp topic
        ct_topic = f"{base_topic}/color_temp"
        mqtt.publish(ct_topic, "", qos=0, retain=True)

        # Clean up colour topics
        for suffix in ("rgb", "rgbw", "rgbww", "color_mode", "effect"):
            mqtt.publish(f"{base_topic}/{suffix}", "", qos=0, retain=True)

    async def _publish_mqtt_discovery(self) -> None:
        """Publish MQTT discovery when added."""
        if not hasattr(self.hass, "_mqtt_client"):
            return

        mqtt = self.hass._mqtt_client
        base_topic = self._get_mqtt_base_topic()
        if not base_topic:
            return

        discovery_topic = f"{base_topic}/config"

        # Build discovery config
        # Strip device name prefix from entity name if present
        entity_name = get_entity_name_for_discovery(
            self.name, self.device_info, self.has_entity_name
        )
        config = {
            "name": entity_name,
            "unique_id": get_mqtt_safe_unique_id(self.unique_id),
            "state_topic": f"{base_topic}/state",
            "command_topic": f"{base_topic}/set",
        }

        if self.device_info:
            self._add_mqtt_device_config(config)

        # Add features. HA's basic MQTT schema derives `supported_color_modes`
        # (and therefore the brightness slider and colour picker) from the
        # command topics, not from a discovery key, so advertise per mode.
        color_modes = self._resolved_color_modes()

        if self._supports_brightness(color_modes):
            config["brightness_command_topic"] = f"{base_topic}/brightness_set"
            config["brightness_state_topic"] = f"{base_topic}/brightness"

        if ColorMode.COLOR_TEMP in color_modes:
            config["color_temp_command_topic"] = f"{base_topic}/color_temp_set"
            config["color_temp_state_topic"] = f"{base_topic}/color_temp"
            config["color_temp_kelvin"] = True
            config["min_kelvin"] = self.min_color_temp_kelvin
            config["max_kelvin"] = self.max_color_temp_kelvin

        color_topic = self._color_command_topic_suffix(color_modes)
        if color_topic is not None:
            config[f"{color_topic}_command_topic"] = f"{base_topic}/{color_topic}_set"
            config[f"{color_topic}_state_topic"] = f"{base_topic}/{color_topic}"

        # With more than one colour mode HA cannot infer the active one (it
        # reports `unknown`), so tell it what the device is doing. A
        # single-mode light is fully described by its topics above.
        if self._advertises_color_mode(color_modes):
            config["color_mode_state_topic"] = f"{base_topic}/color_mode"

        # HA sends a bare effect name (its basic schema applies no JSON
        # wrapper), which `effect_set` routes to `async_turn_on(effect=...)`.
        effects = self._advertised_effects()
        if effects is not None:
            config["effect_list"] = effects
            config["effect_command_topic"] = f"{base_topic}/effect_set"
            config["effect_state_topic"] = f"{base_topic}/effect"

        if self.icon:
            config["icon"] = self.icon

        if self.entity_category:
            config["entity_category"] = self.entity_category

        # Add enabled_by_default if entity is disabled by default
        if not self.entity_registry_enabled_default:
            config["enabled_by_default"] = False

        # Add attributes topic using base class helper
        self._add_mqtt_attributes_to_config(config)

        # Publish discovery
        import json

        mqtt.publish(discovery_topic, json.dumps(config), qos=0, retain=True)


class LightEntityFeature:
    """Supported features of the light entity."""

    EFFECT = 4
    FLASH = 8
    TRANSITION = 32


class LightService(StrEnum):
    """Store keys for light services (homeassistant/components/light/const.py)."""

    TOGGLE = "toggle"
    TURN_OFF = "turn_off"
    TURN_ON = "turn_on"


class LightServiceArgument(StrEnum):
    """Store keys for light service arguments (homeassistant/components/light/const.py)."""

    BRIGHTNESS = "brightness"
    BRIGHTNESS_PCT = "brightness_pct"
    BRIGHTNESS_STEP = "brightness_step"
    BRIGHTNESS_STEP_PCT = "brightness_step_pct"
    COLOR_NAME = "color_name"
    COLOR_TEMP_KELVIN = "color_temp_kelvin"
    EFFECT = "effect"
    FLASH = "flash"
    HS_COLOR = "hs_color"
    PROFILE = "profile"
    RGB_COLOR = "rgb_color"
    RGBW_COLOR = "rgbw_color"
    RGBWW_COLOR = "rgbww_color"
    TRANSITION = "transition"
    WHITE = "white"
    XY_COLOR = "xy_color"
