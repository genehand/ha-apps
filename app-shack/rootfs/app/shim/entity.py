"""Base entity classes for Home Assistant Shim.

Provides Entity base class and entity registry functionality.
"""

from enum import Enum, StrEnum
from typing import Any, Dict, List, Mapping, Optional, Callable, Set, Union
import asyncio
from datetime import datetime

from .entity_translations import translate_entity_name
from .logging import get_logger
from .frozen_dataclass_compat import FrozenOrThawed

# STATE_UNAVAILABLE is a constant from homeassistant.const
# Define it locally to avoid circular import during module load
STATE_UNAVAILABLE = "unavailable"

_LOGGER = get_logger(__name__)

# Config entry id the shim stamps on a device row when the entity carries none
# (``register_entity_device``). Mirrors HA's "the platform owns the device";
# kept in one place because registry lookups must use the same id.
DEFAULT_CONFIG_ENTRY_ID = "shack"

# State attributes the *shim* injects into the state machine (see
# ``Entity.async_write_ha_state``) and that MQTT discovery already transports as
# first-class config keys. Publishing them again on ``json_attributes_topic``
# only duplicates - or contradicts - the discovery config in the user's Home
# Assistant, so they are filtered out of the JSON attributes payload.
# ``attribution`` is deliberately absent: MQTT discovery has no equivalent key,
# so dropping it would lose information instead of de-duplicating it.
# ``friendly_name`` is here for the other half of the same problem: the shim's
# own state machine does not add it, but a real ``State`` always does,
# and the user's HA derives its own name for the MQTT entity.
MQTT_METADATA_ATTRIBUTES = frozenset(
    {
        "device_class",
        "entity_category",
        "entity_picture",
        "friendly_name",
        "icon",
        "state_class",
        "supported_features",
        "unit_of_measurement",
    }
)


class EntityDescription(metaclass=FrozenOrThawed, frozen_or_thawed=True):
    """A class that describes Home Assistant entities."""

    key: str
    device_class: Optional[str] = None
    entity_category: Optional[str] = None
    entity_registry_enabled_default: bool = True
    entity_registry_visible_default: bool = True
    has_entity_name: bool = False
    force_update: bool = False
    icon: Optional[str] = None
    name: Optional[str] = None
    translation_key: Optional[str] = None
    translation_placeholders: Optional[Mapping[str, str]] = None
    unit_of_measurement: Optional[str] = None
    disabled_by_default: bool = False


def format_device_identifiers(identifiers: Set[Union[tuple, list, str]]) -> List[str]:
    """Convert device identifiers from set of tuples to list of strings.

    Args:
        identifiers: A set containing tuples, lists, or strings representing
                     device identifiers.

    Returns:
        A list of strings with identifiers joined by dashes, with colons
        converted to dashes for MQTT compatibility.
    """
    id_list = []
    for item in identifiers:
        if isinstance(item, (list, tuple)):
            identifier = "-".join(str(x) for x in item)
        else:
            identifier = str(item)
        # Convert colons to dashes for MQTT topic compatibility
        id_list.append(identifier.replace(":", "-"))
    return id_list


def get_mqtt_safe_unique_id(unique_id: str) -> str:
    """Convert a unique_id to an MQTT-safe format.

    Replaces colons and spaces with dashes for valid MQTT topic names and identifiers.

    Args:
        unique_id: The original unique_id (may contain colons/spaces from device serials).

    Returns:
        The unique_id with colons and spaces replaced by dashes.
    """
    return unique_id.replace(":", "-").replace(" ", "-")


def get_mqtt_entity_id(entity_id: str) -> str:
    """Extract the MQTT-safe entity ID without domain prefix.

    Converts 'fan.living_room' to 'living-room' for MQTT topics.
    Replaces dots, underscores, colons, and spaces with dashes for valid MQTT topic names.
    Removes duplicate domain segments to avoid redundancy (e.g., integration
    unique_ids that include the domain twice).

    Args:
        entity_id: The full entity ID (e.g., 'fan.living_room').

    Returns:
        The entity ID without domain prefix, with dots/underscores/colons/spaces replaced by dashes,
        and duplicate domain segments removed. All lowercase for MQTT topic compatibility.
    """
    if "." in entity_id:
        entity_id = entity_id.split(".", 1)[1]

    # Replace dots, underscores, colons, and spaces with dashes for MQTT topic compatibility
    # Lowercase to ensure consistency with Home Assistant's MQTT handling
    dashed = (
        entity_id.replace(".", "-")
        .replace("_", "-")
        .replace(":", "-")
        .replace(" ", "-")
        .lower()
    )

    # Remove duplicate segments that appear later in the string
    # This handles cases like "flightradar24-40897-75808525-flightradar24-in-area"
    # which should become "flightradar24-40897-75808525-in-area"
    parts = dashed.split("-")
    seen = set()
    deduplicated = []
    for part in parts:
        if part not in seen:
            deduplicated.append(part)
            seen.add(part)

    return "-".join(deduplicated)


def get_mqtt_object_id(entity_id: str) -> str:
    """Get the MQTT-safe object_id from an entity_id.

    This is used for looking up entities from MQTT topics. The object_id
    is the entity_id without the domain prefix, with dots, underscores, and colons
    converted to dashes, and duplicate segments removed.

    Args:
        entity_id: The full entity ID (e.g., 'switch.flightradar24_41831.scanning').

    Returns:
        The MQTT-safe object_id (e.g., 'flightradar24-41831-scanning').
    """
    return get_mqtt_entity_id(entity_id)


def get_device_info_attr(device_info: Any, attr: str, default: Any = None) -> Any:
    """Safely get an attribute from device_info whether it's a dict or dataclass.

    An HA 2026.11 ``DeviceInfo`` field that was never set holds ``UNDEFINED``,
    which means "no value" here, so it is reported as ``default``. ``None`` is a
    real value and is returned as-is.

    Args:
        device_info: Device info as a dict or DeviceInfo dataclass.
        attr: The attribute name to get.
        default: Default value if attribute is not found.

    Returns:
        The attribute value or default.
    """
    if device_info is None:
        return default

    if isinstance(device_info, dict):
        value = device_info.get(attr, default)
    else:
        value = getattr(device_info, attr, default)

    if _is_undefined(value):
        return default
    return value


def _is_undefined(value: Any) -> bool:
    """Return whether ``value`` is Home Assistant's UNDEFINED sentinel.

    Resolved lazily: ``helpers.typing`` is an adopted upstream module that the
    import patch attaches after the shim modules are imported.
    """
    try:
        from homeassistant.helpers.typing import UNDEFINED
    except Exception:  # noqa: BLE001 - before patching there is no sentinel
        return False
    return value is UNDEFINED


def _iter_device_identifier_pairs(identifiers: Any):
    """Yield ``(domain, id)`` pairs from a ``DeviceInfo.identifiers`` value.

    Integrations ship identifiers as tuples, lists or bare strings (the shim's
    ``format_device_identifiers`` tolerates all three for the payload). Only
    proper 2-tuples can be looked up in a device registry, so everything else is
    skipped here rather than raising inside the lookup.
    """
    for identifier in identifiers or ():
        if isinstance(identifier, (tuple, list)) and len(identifier) == 2:
            yield (str(identifier[0]), str(identifier[1]))


def _async_lookup_registry_device(
    registry: Any, identifiers: Any, config_entry_id: Optional[str] = None
) -> Any:
    """Find the registry row for a ``device_info``, using supported APIs only.

    Two-step, mirroring what HA sanctions at 2026.10:

    1. ``async_get_device_by_identifier(identifier, config_entry_id)`` - the
       documented lookup, scoped to the owning config entry (identifiers are
       unique within one).
    2. ``registry.devices`` (a public ``Collection``) as the fallback for when
       the caller does not know the entry id, or the row is owned by another
       entry.

    Deliberately *not* ``registry._devices`` (the shim's private dict, absent
    from the real registry) and *not* ``registry.async_get_device()``
    (deprecated upstream - ``helpers.frame`` raises for embedder code).
    """
    if registry is None:
        return None

    pairs = list(_iter_device_identifier_pairs(identifiers))
    if not pairs:
        return None

    lookup = getattr(registry, "async_get_device_by_identifier", None)
    if lookup is not None and config_entry_id:
        for identifier in pairs:
            try:
                device = lookup(identifier, config_entry_id)
            except Exception:  # pragma: no cover - defensive, see docstring
                device = None
            if device is not None:
                return device

    try:
        devices = list(registry.devices)
    except Exception:  # pragma: no cover - a registry without a public view
        return None

    wanted = set(pairs)
    for device in devices:
        if wanted & set(getattr(device, "identifiers", ())):
            return device

    return None


def _format_via_device_identifier(identifier: Any) -> Optional[str]:
    """Format one parent identifier exactly like a ``device.identifiers`` entry.

    MQTT discovery matches ``device.via_device`` against the *formatted strings*
    the parent publishes in its own ``device.identifiers`` list (HA turns them
    into ``("mqtt", <string>)`` registry identifiers on both sides - see
    ``homeassistant/components/mqtt/entity.py::_via_device_identifier``), so the
    child has to send the same rendering ``format_device_identifiers`` produces
    here. A bare string or a malformed pair yields ``None``: emitting a value
    that cannot match would create an orphan stub device in Home Assistant.
    """
    if not (isinstance(identifier, (tuple, list)) and len(identifier) == 2):
        return None
    formatted = format_device_identifiers({tuple(identifier)})
    return formatted[0] if formatted else None


def _discovery_via_device(
    device_info: Any, registry_device: Any, registry: Any
) -> Optional[str]:
    """Return the MQTT discovery ``device.via_device`` value for a device.

    This is HA's child-device link in the MQTT transport: a string identifier of
    the parent device. Without it the child appears as a separate root device in
    the user's Home Assistant, which is what meross_lan's per-channel devices
    (``MSS620`` outlets and other multi-channel plugs) used to do.

    Sources, in order:

    1. ``device_info.via_device`` - the deprecated ``(domain, identifier)``
       tuple integrations still emit. Used as-is, without a registry lookup:
       HA stub-creates a parent that discovery has not announced yet
       (``mqtt.entity.ensure_via_device_exists``), so a not-yet-registered
       parent must not break the link.
    2. The registry row's ``via_device_id``/``via_device``, resolved to the
       parent row and rendered through its *first* identifier (sorted, so the
       payload is stable across restarts). This is the meross_lan path: it
       registers the channel device itself with ``via_device_id`` and hands the
       entity an identifiers-only ``DeviceInfo``.

    A self-reference is dropped: HA's registry migration clears those too.
    """
    own = _format_via_device_identifier(get_device_info_attr(device_info, "via_device"))
    if own:
        return own

    parent_id = get_device_info_attr(device_info, "via_device_id")
    if not parent_id and registry_device is not None:
        parent_id = getattr(registry_device, "via_device_id", None)

    parent = None
    if parent_id and registry is not None:
        try:
            parent = registry.async_get(parent_id)
        except Exception:  # pragma: no cover - defensive, see docstring
            parent = None

    if parent is None:
        # No parent row to read identifiers from (discovery ran before the parent
        # was registered, or the link never resolved). The deprecated tuple may
        # still be mirrored on the row.
        if registry_device is None:
            return None
        return _format_via_device_identifier(getattr(registry_device, "via_device", None))

    if getattr(parent, "id", None) == getattr(registry_device, "id", None):
        return None

    candidates = sorted(
        filter(
            None,
            (
                _format_via_device_identifier(identifier)
                for identifier in (getattr(parent, "identifiers", None) or ())
            ),
        )
    )
    return candidates[0] if candidates else None


def _device_string_attr(device: Any, attr: str) -> Optional[str]:
    """Read a device-row field that the discovery payload can transport.

    The MQTT device block is JSON-encoded, so only plain strings survive; a
    missing row, a ``None`` field and (in tests) a mock all collapse to ``None``
    instead of leaking into the payload and blowing up ``json.dumps``.
    """
    value = getattr(device, attr, None)
    return value if isinstance(value, str) else None


def build_mqtt_device_config(
    device_info: Any, hass: Any = None, config_entry_id: Optional[str] = None
) -> Dict[str, Any]:
    """Build MQTT device configuration dict from device_info.

    Only includes non-None values for manufacturer, model, and sw_version
    to avoid HA rejecting the discovery message.

    Args:
        device_info: Device info as a dict or DeviceInfo dataclass.
        hass: Optional HomeAssistant instance. When given, the registry lookup
            uses that instance's device registry; without it the shim falls back
            to the process-global registry (fine for a single instance).
        config_entry_id: Owning config entry, used for the scoped registry
            lookup. Falls back to :data:`DEFAULT_CONFIG_ENTRY_ID`, the id
            ``register_entity_device`` stamps when the platform had none.

    Returns:
        Device configuration dict for MQTT discovery.
    """
    if device_info is None:
        return {}

    config: Dict[str, Any] = {
        "identifiers": format_device_identifiers(
            get_device_info_attr(device_info, "identifiers", set())
        ),
    }

    # Look up device in registry once if we have identifiers
    registry_device = None
    registry = None
    identifiers = get_device_info_attr(device_info, "identifiers")
    if identifiers:
        try:
            from homeassistant.helpers import device_registry as dr

            registry = dr.async_get(hass)
            registry_device = _async_lookup_registry_device(
                registry, identifiers, config_entry_id or DEFAULT_CONFIG_ENTRY_ID
            )
        except Exception:
            pass

    # Try to get name from device_info first, then fall back to registry
    name = get_device_info_attr(device_info, "name")
    if not name and registry_device is not None:
        name = _device_string_attr(registry_device, "name")
    if name:
        config["name"] = name

    # Try to get manufacturer from device_info first, then fall back to registry
    manufacturer = get_device_info_attr(device_info, "manufacturer")
    if not manufacturer and registry_device is not None:
        manufacturer = _device_string_attr(registry_device, "manufacturer")
    if manufacturer:
        config["manufacturer"] = manufacturer

    # Try to get model from device_info first, then fall back to registry
    model = get_device_info_attr(device_info, "model")
    if not model and registry_device is not None:
        model = _device_string_attr(registry_device, "model")
    if model:
        config["model"] = model

    # Try to get sw_version from device_info first, then fall back to registry
    sw_version = get_device_info_attr(device_info, "sw_version")
    if not sw_version and registry_device is not None:
        sw_version = _device_string_attr(registry_device, "sw_version")
    if sw_version:
        config["sw_version"] = sw_version

    # Parent link (child device in the HA UI). Only emitted when the entity or
    # its registry row actually carries one - a root device must stay root.
    via_device = _discovery_via_device(device_info, registry_device, registry)
    if via_device:
        config["via_device"] = via_device

    return config


def build_entity_mqtt_device_config(entity: Any) -> Dict[str, Any]:
    """Build the MQTT discovery ``device`` block for an entity.

    Convenience wrapper around :func:`build_mqtt_device_config` that reads the
    entity's ``device_info`` and passes its ``hass`` (so the registry fallback
    uses the right device registry instead of the process-global one) and its
    config entry (so the lookup is scoped the same way the row was created).
    """
    return build_mqtt_device_config(
        getattr(entity, "device_info", None),
        getattr(entity, "hass", None),
        getattr(entity, "_attr_config_entry_id", None),
    )


def build_entity_mqtt_child_device_config(
    entity: Any,
) -> Optional[tuple[Dict[str, Any], Dict[str, Any]]]:
    """Build the inverted ``device``/``child_device`` payload for a child device.

    HA 2026.11 child devices use an inverted MQTT discovery shape: ``device``
    describes the *parent* physical product and ``child_device`` the logical part
    the entity lives on. The child is identified by its own identifiers, so the
    payload is only produced when the entity's row is a child and its parent row
    exists - otherwise the caller falls back to a plain device block (an
    orphaned child published as a main device is better than inventing a parent).

    Returns:
        ``(child_block, parent_block)``, or ``None`` for a non-child entity.
    """
    device_info = getattr(entity, "device_info", None)
    entry = getattr(entity, "device_entry", None)

    parent_device_id = get_device_info_attr(device_info, "parent_device_id")
    if not parent_device_id and entry is not None:
        parent_device_id = getattr(entry, "parent_device_id", None)
    if not parent_device_id or not isinstance(parent_device_id, str):
        return None

    hass = getattr(entity, "hass", None)
    try:
        from homeassistant.helpers import device_registry as dr

        parent = dr.async_get(hass).async_get(
            parent_device_id, include_child_devices=False
        )
    except Exception:  # noqa: BLE001 - no parent row means a plain device block
        parent = None
    if parent is None:
        _LOGGER.debug(
            "Child device %s: parent %s has no row; publishing it as a main "
            "device",
            getattr(entity, "entity_id", None),
            parent_device_id,
        )
        return None

    identifiers = get_device_info_attr(device_info, "identifiers")
    if not identifiers and entry is not None:
        identifiers = getattr(entry, "identifiers", None)

    child_block: Dict[str, Any] = {
        "identifiers": format_device_identifiers(identifiers or set()),
    }
    name = get_device_info_attr(device_info, "name")
    if not name and entry is not None:
        name = _device_string_attr(entry, "name")
    if name:
        child_block["name"] = name

    parent_block = build_mqtt_device_config(
        parent, hass, getattr(entity, "_attr_config_entry_id", None)
    )
    return child_block, parent_block


def register_entity_device(
    hass: Any, entity: Any, config_entry_id: Optional[str] = None
) -> Any:
    """Create/update the ``DeviceEntry`` for an entity, like HA's entity platform.

    HA registers the device from ``entity.device_info`` while adding the entity
    (``EntityPlatform._async_get_entity_device``), before
    ``async_added_to_hass``. The shim used to skip that step entirely, so the
    registry stayed empty; that breaks localtuya >= 2026.10.0, whose sub-device
    ``device_info`` resolves ``via_device_id`` through
    ``dr.async_get_device_id_by_identifier()``, which raises when the gateway
    device has no row.

    Must run *before* ``async_added_to_hass`` (integrations read the registry
    from there) and must be idempotent (entities are re-added on every reload).

    Args:
        hass: The HomeAssistant instance.
        entity: The entity being added.
        config_entry_id: Owning config entry id; falls back to the value the
            platform stamped on the entity, then to ``"shack"``.

    Returns:
        The ``DeviceEntry``, or None when the entity has no usable device info.
    """
    if config_entry_id is None:
        config_entry_id = getattr(entity, "_attr_config_entry_id", None)
    config_entry_id = config_entry_id or DEFAULT_CONFIG_ENTRY_ID

    # ``device_info`` is a property on integration entities and may raise (that
    # is the failure mode this helper exists to prevent going forward). One bad
    # entity must not abort the whole platform setup, so log loudly and go on.
    try:
        device_info = getattr(entity, "device_info", None)
    except Exception as err:
        _LOGGER.error(
            "Could not read device_info for %s (%s): %s",
            getattr(entity, "entity_id", None) or type(entity).__name__,
            type(entity).__name__,
            err,
        )
        return None

    if not device_info:
        return None

    try:
        if hasattr(device_info, "as_dict"):
            fields = dict(device_info.as_dict())
        else:
            fields = dict(device_info)
    except Exception as err:
        _LOGGER.error(
            "Could not build device fields for %s: %s",
            getattr(entity, "entity_id", None) or type(entity).__name__,
            err,
        )
        return None

    parent_device_id = fields.get("parent_device_id")
    if _is_undefined(parent_device_id):
        parent_device_id = None

    if parent_device_id is None and not fields.get("identifiers") and not fields.get(
        "connections"
    ):
        _LOGGER.debug(
            "Not registering a device for %s: device_info has no identifiers "
            "or connections",
            getattr(entity, "entity_id", None),
        )
        return None

    try:
        from homeassistant.helpers import device_registry as dr

        registry = dr.async_get(hass)
        if parent_device_id is not None:
            # ChildDeviceInfo (HA 2026.11): a logical part of a parent device.
            # The child path keeps the parent relationship, the parent's
            # lifecycle (delete/disable cascade) and area inheritance.
            device = registry.async_get_or_create_child_from_info(
                config_entry_id=config_entry_id, device_info=device_info
            )
        elif hasattr(registry, "async_get_or_create_from_info"):
            # HA 2026.11: pass the DeviceInfo as-is, so only set fields are
            # applied to an existing row.
            device = registry.async_get_or_create_from_info(
                config_entry_id=config_entry_id, device_info=device_info
            )
        else:
            device = registry.async_get_or_create(
                config_entry_id=config_entry_id, **fields
            )
    except Exception as err:
        # Loud, but not fatal: losing a device row is better than losing every
        # entity of the platform.
        _LOGGER.error(
            "Failed to register device for %s: %s",
            getattr(entity, "entity_id", None) or type(entity).__name__,
            err,
        )
        return None

    # HA sets ``entity.device_entry`` so integrations can read the registry row.
    try:
        entity.device_entry = device
    except Exception:
        pass
    return device


def get_entity_name_for_discovery(
    entity_name: Optional[str],
    device_info: Any,
    has_entity_name: bool = False,
) -> Optional[str]:
    """Get entity name for MQTT discovery, stripping device name prefix if present.

    This helper strips the device name prefix from entity names to avoid redundancy
    in Home Assistant's UI. For example, if a device is named "Living Room" and
    an entity is named "Living Room Temperature", the returned name will be
    "Temperature".

    If the entity name is exactly the same as the device name, returns None
    to indicate the entity should use the device name directly (HA convention).

    When has_entity_name is True (modern naming), the entity name is already a suffix
    and should be returned as-is (or None if it matches the device name).

    Args:
        entity_name: The entity name (full name for legacy, suffix for has_entity_name=True).
        device_info: Device info containing the device name.
        has_entity_name: Whether the entity uses modern naming (name is a suffix).

    Returns:
        The entity name for discovery, or None if entity name matches device name.
    """
    if not entity_name:
        # When has_entity_name is True, None means use device name (HA convention)
        # When has_entity_name is False, we should still return None (no name available)
        return None

    device_name = get_device_info_attr(device_info, "name")
    if not device_name:
        return entity_name

    # For modern naming (has_entity_name=True), the entity name is already a suffix
    if has_entity_name:
        # If entity name equals device name exactly, return None (HA convention)
        if entity_name == device_name:
            return None
        return entity_name

    # Legacy naming: entity name includes device name prefix
    # If entity name equals device name exactly, return None (HA convention)
    if entity_name == device_name:
        return None

    # Strip device name prefix if present (e.g., "Device Name Entity Name" -> "Entity Name")
    if entity_name.startswith(f"{device_name} "):
        return entity_name[len(f"{device_name} ") :]

    return entity_name


class EntityCategory(StrEnum):
    """Category of an entity.

    An entity with a category will:
    - Not be exposed to cloud, Alexa, or Google Assistant components
    - Not be included in indirect service calls to `all` or `none`
    """

    CONFIG = "config"
    DIAGNOSTIC = "diagnostic"


class RegistryEntry:
    """Entity registry entry compatible with HA's entity registry."""

    def __init__(
        self,
        entity_id: str,
        unique_id: str,
        config_entry_id: str,
        disabled: bool = False,
        disabled_by: Optional[str] = None,
        device_id: Optional[str] = None,
        area_id: Optional[str] = None,
    ):
        self.entity_id = entity_id
        self.unique_id = unique_id
        self.config_entry_id = config_entry_id
        self.disabled = disabled
        # ``disabled_by`` mirrors HA's registry: None means enabled,
        # "integration"/"user" means disabled. When only ``disabled`` is given
        # we derive it for backwards compatibility.
        self.disabled_by = disabled_by or ("integration" if disabled else None)
        # Device registry entry id this entity belongs to (HA ``RegistryEntry``
        # attribute). Set once the entity's device row exists.
        self.device_id = device_id
        # Assigned area (HA ``RegistryEntry.area_id``). Nothing in the shim sets
        # it today; it exists so ``area_registry``'s delete cascade has a field
        # to clear instead of raising AttributeError.
        self.area_id = area_id


class ShimEntityPlatform:
    """Minimal stand-in for Home Assistant's ``EntityPlatform``.

    HA creates one ``EntityPlatform`` per (config entry, domain) while
    forwarding an entry to its platforms, and hands it to every entity through
    ``Entity.platform``. Integrations read it from instance methods — most
    commonly ``self.platform.config_entry`` to reach the entry's
    ``runtime_data`` (nest_protect >= 0.5.0 does exactly this in
    ``async_added_to_hass``, which aborted the whole platform otherwise).

    The shim has no real platform objects, so this carries just the handful of
    attributes integrations reach for. It is created per (entry, platform) and
    reused for every entity of that platform, like HA does.
    """

    def __init__(
        self,
        hass: Any,
        platform_name: str,
        config_entry: Any = None,
    ) -> None:
        self.hass = hass
        self.platform_name = platform_name
        self.domain = platform_name
        self.config_entry = config_entry
        self.config_entry_id = getattr(config_entry, "entry_id", None)
        # HA's EntityPlatform keeps its entities in this dict.
        self.entities: Dict[str, "Entity"] = {}

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<ShimEntityPlatform {self.platform_name} "
            f"entry={self.config_entry_id}>"
        )

    def async_register_entity_service(
        self,
        name: str,
        schema: Any,
        func: Any,
        required_features: Any = None,
    ) -> None:
        """Ignore entity-service registration (no service registry wiring)."""

    def async_extract_from_service(
        self, service_call: Any, expand_group: bool = True
    ) -> list:
        """Return no entities; entity services are not dispatched here."""
        return []


def async_get_entity_platform(
    hass: Any, platform_name: str, config_entry: Any = None
) -> ShimEntityPlatform:
    """Return the cached ``ShimEntityPlatform`` for a (entry, platform) pair."""
    platforms: Dict[tuple, ShimEntityPlatform] = getattr(
        hass, "_shim_entity_platforms", None
    )
    if platforms is None:
        platforms = {}
        try:
            hass._shim_entity_platforms = platforms
        except Exception:  # noqa: BLE001 - hass may forbid attribute writes
            return ShimEntityPlatform(hass, platform_name, config_entry)

    key = (getattr(config_entry, "entry_id", None), platform_name)
    platform = platforms.get(key)
    if platform is None:
        platform = ShimEntityPlatform(hass, platform_name, config_entry)
        platforms[key] = platform
    elif config_entry is not None:
        # A reloaded entry keeps its entry_id but is a new object.
        platform.config_entry = config_entry
    return platform


class EntityRegistry:
    """Registry for tracking entities."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._entities: Dict[str, "Entity"] = {}
            cls._instance._entries_by_config_entry: Dict[str, List[RegistryEntry]] = {}
            cls._instance._hass = None
            cls._instance._overrides_cache: Dict[str, dict] = {}
            cls._instance._overrides_loaded: bool = False
        return cls._instance

    @classmethod
    def _reset_for_test(cls) -> None:
        """Clear the singleton registry state (test-only)."""
        if cls._instance is not None:
            cls._instance._entities = {}
            cls._instance._entries_by_config_entry = {}
            cls._instance._hass = None
            cls._instance._overrides_cache = {}
            cls._instance._overrides_loaded = False


    def setup(self, hass):
        """Setup registry with hass instance."""
        self._hass = hass

    def _load_overrides(self) -> Dict[str, dict]:
        """Lazily load persisted per-entity enable/disable overrides."""
        if not self._overrides_loaded:
            self._overrides_loaded = True
            storage = getattr(self._hass, "_storage", None) if self._hass else None
            if storage is not None and hasattr(storage, "load_entity_overrides"):
                try:
                    self._overrides_cache = storage.load_entity_overrides() or {}
                except Exception as e:  # noqa: BLE001
                    _LOGGER.warning("Failed to load entity overrides: %s", e)
                    self._overrides_cache = {}
        return self._overrides_cache

    def _persist_override(self, entity_id: str, disabled_by) -> None:
        """Persist a per-entity disabled_by override to storage.

        Always records the value (``None`` for force-enabled, or a string
        such as ``"user"`` for disabled) so the enabled state survives
        app-shack restarts. ``register()`` reapplies these on startup.
        """
        overrides = self._load_overrides()
        overrides[entity_id] = {"disabled_by": disabled_by}
        storage = getattr(self._hass, "_storage", None) if self._hass else None
        if storage is not None and hasattr(storage, "save_entity_overrides"):
            try:
                storage.save_entity_overrides(overrides)
            except Exception as e:  # noqa: BLE001
                _LOGGER.warning("Failed to persist entity override for %s: %s",
                                entity_id, e)

    def register(self, entity: "Entity") -> None:
        """Register an entity."""
        self._entities[entity.entity_id] = entity
        # Track by config entry ID if available
        config_entry_id = getattr(entity, "_attr_config_entry_id", None)
        if config_entry_id:
            device_entry = getattr(entity, "device_entry", None)
            entry = RegistryEntry(
                entity_id=entity.entity_id,
                unique_id=getattr(entity, "unique_id", entity.entity_id),
                config_entry_id=config_entry_id,
                disabled=not getattr(entity, "entity_registry_enabled_default", True),
                device_id=getattr(device_entry, "id", None),
            )
            # Apply any persisted UI/MQTT override so the enabled state survives
            # app-shack restarts. A stored ``disabled_by=None`` force-enables a
            # disabled-by-default entity; any other value force-disables it.
            override = self._load_overrides().get(entity.entity_id)
            if override is not None:
                stored_disabled_by = override.get("disabled_by", ...)
                if stored_disabled_by is not ...:
                    entry.disabled_by = stored_disabled_by
                    entry.disabled = stored_disabled_by is not None
            if config_entry_id not in self._entries_by_config_entry:
                self._entries_by_config_entry[config_entry_id] = []
            self._entries_by_config_entry[config_entry_id].append(entry)
        _LOGGER.debug(f"Registered entity {entity.entity_id}")

    def unregister(self, entity_id: str) -> None:
        """Unregister an entity."""
        if entity_id in self._entities:
            entity = self._entities[entity_id]
            config_entry_id = getattr(entity, "_attr_config_entry_id", None)
            if config_entry_id and config_entry_id in self._entries_by_config_entry:
                self._entries_by_config_entry[config_entry_id] = [
                    e for e in self._entries_by_config_entry[config_entry_id]
                    if e.entity_id != entity_id
                ]
            del self._entities[entity_id]
            _LOGGER.debug(f"Unregistered entity {entity_id}")

    def get(self, entity_id: str) -> Optional["Entity"]:
        """Get entity by ID."""
        return self._entities.get(entity_id)

    def get_all(self) -> List["Entity"]:
        """Get all registered entities."""
        return list(self._entities.values())

    def async_entries_for_config_entry(self, config_entry_id: str) -> List[RegistryEntry]:
        """Return registry entries for a config entry."""
        return list(self._entries_by_config_entry.get(config_entry_id, []))

    def async_entries_for_device(
        self, device_id: str, include_disabled_entities: bool = False
    ) -> List[RegistryEntry]:
        """Return registry entries for a device.

        Mirrors ``entity_registry.async_entries_for_device``. nest_protect >= 0.5.0
        calls it (with ``include_disabled_entities=True``) to map a device back
        to the bucket keys its entities were created from.
        """
        return [
            entry
            for entries in self._entries_by_config_entry.values()
            for entry in entries
            if entry.device_id == device_id
            and (include_disabled_entities or not entry.disabled)
        ]

    def async_clear_area_id(self, area_id: str) -> None:
        """Clear an area from every entity that has it.

        Called by ``helpers.area_registry`` when an area is deleted, right after
        the same call on the device registry.
        """
        for entries in self._entries_by_config_entry.values():
            for entry in entries:
                if entry.area_id == area_id:
                    entry.area_id = None

    def get_registry_entry(self, entity_id: str) -> Optional[RegistryEntry]:
        """Return the registry entry for ``entity_id``, or None."""
        for entries in self._entries_by_config_entry.values():
            for entry in entries:
                if entry.entity_id == entity_id:
                    return entry
        return None

    def async_get_entity_id(
        self, domain: str, platform: str, unique_id: str
    ) -> Optional[str]:
        """Get entity_id from domain, platform, and unique_id.

        This method is called by integrations expecting Home Assistant's entity registry API.
        Searches for an entity where: entity_id starts with domain.platform. and unique_id matches.
        """
        # Try to find entity by domain, platform, and unique_id
        for entity_id, entity in self._entities.items():
            expected_entity_id = f"{domain}.{platform}.{unique_id}"
            # Check if this entity matches the domain.platform.unique_id pattern
            if entity_id == expected_entity_id or (
                entity_id.startswith(f"{domain}.{platform}.")
                and getattr(entity, "unique_id", None) == unique_id
            ):
                return entity_id

        # Also check entries by config entry
        for config_entry_id, entries in self._entries_by_config_entry.items():
            for entry in entries:
                expected_entity_id = f"{domain}.{platform}.{entry.unique_id}"
                if entry.entity_id == expected_entity_id:
                    return entry.entity_id

        return None

    def async_update_entity(
        self, entity_id: str, *, name: str = None, icon: str = None,
        disabled_by: Optional[str] = ..., new_unique_id: str = None,
        new_entity_id: str = None, **kwargs
    ):
        """Update entity properties.

        Mirrors HA's ``entity_registry.async_update_entity``. Supports the
        fields shims commonly rely on: ``name``/``icon`` (written onto the
        Entity instance), ``new_unique_id`` (rewrites the registry entry's
        unique_id), ``new_entity_id`` (renames in place, see below), and
        ``disabled_by`` (``None`` enables the entity; any other value such as
        "integration"/"user" disables it). Extra kwargs are applied onto the
        Entity when present.

        ``new_entity_id`` follows Home Assistant 2026.11 semantics: the state
        under the old entity_id is removed, the bookkeeping (registry entry,
        state machine mapping) is moved, ``async_registry_entry_updated`` and
        the entity's ``async_entity_id_changed(old_entity_id)`` hook run, and
        the state is written under the new entity_id. The entity is *not*
        removed and re-added, so a hook that subscribes keyed on entity_id must
        update it. HA only keeps the remove-and-re-add behaviour for custom
        integrations that have not implemented the hook until 2027.11; the
        shim never did remove-and-re-add on rename, so it is simply in place.
        """
        entity = self._entities.get(entity_id)
        entry = self.get_registry_entry(entity_id)

        if new_entity_id is not None and new_entity_id != entity_id:
            self._async_rename_entity(entity_id, new_entity_id, entity, entry)
            entity_id = new_entity_id

        if entity is not None:
            if name is not None:
                entity._attr_name = name
            if icon is not None:
                entity._attr_icon = icon
            for key, value in kwargs.items():
                if hasattr(entity, key):
                    setattr(entity, key, value)

        if entry is not None:
            if new_unique_id is not None:
                entry.unique_id = new_unique_id
            if disabled_by is not ...:
                entry.disabled_by = disabled_by
                entry.disabled = disabled_by is not None
                self._persist_override(entity_id, disabled_by)
        return entity or entry

    def _async_rename_entity(
        self, old_entity_id: str, new_entity_id: str, entity, entry
    ) -> None:
        """Move an entity to a new entity_id in place (HA 2026.11 semantics)."""
        if old_entity_id.split(".")[0] != new_entity_id.split(".")[0]:
            raise ValueError(
                f"Cannot change domain of {old_entity_id} to {new_entity_id}"
            )
        if new_entity_id in self._entities:
            raise ValueError(f"Entity {new_entity_id} already exists")

        hass = self._hass

        # State under the old entity_id goes away first.
        if hass is not None:
            try:
                hass.states.async_remove(old_entity_id)
            except Exception as e:  # noqa: BLE001 - best effort, like HA
                _LOGGER.debug(f"Could not remove state {old_entity_id}: {e}")

        if entity is not None:
            self._entities.pop(old_entity_id, None)
            self._entities[new_entity_id] = entity
            entity.entity_id = new_entity_id

        if entry is not None:
            entry.entity_id = new_entity_id

        if hass is not None:
            unique_id = getattr(entity, "unique_id", None) if entity else None
            if unique_id:
                try:
                    hass.states.async_register_entity_id(unique_id, new_entity_id)
                except Exception as e:  # noqa: BLE001
                    _LOGGER.debug(
                        f"Could not remap unique_id {unique_id} to "
                        f"{new_entity_id}: {e}"
                    )

        _LOGGER.debug(f"Renamed entity {old_entity_id} to {new_entity_id}")

        if entity is None:
            return

        # HA's order: bookkeeping first, then the update notification, then the
        # entity_id hook, then the state under the new id.
        entity.async_registry_entry_updated()
        try:
            entity.async_entity_id_changed(old_entity_id)
        except Exception:  # noqa: BLE001 - HA catches and logs, rename still lands
            _LOGGER.exception(
                f"Error in async_entity_id_changed for {new_entity_id}"
            )

        # MQTT topics derive from the entity_id, so the retained discovery
        # config has to move too.
        if hass is not None:
            try:
                hass.async_add_job(
                    entity._async_move_mqtt_topics(old_entity_id)
                )
            except Exception as e:  # noqa: BLE001
                _LOGGER.debug(f"Could not move MQTT topics for rename: {e}")

        try:
            entity.async_write_ha_state()
        except Exception:  # noqa: BLE001
            _LOGGER.exception(f"Error writing state for {new_entity_id}")


class EntityAttribute:
    """Non-data descriptor for the ``Entity`` attribute surface.

    Home Assistant declares these getters as ``cached_property``, which is a
    *non-data* descriptor: an integration assigning the legacy way
    (``self.device_info = ...``, or the kwargs-driven ``setattr`` in meross_lan's
    own ``Entity.__init__``) stores an instance attribute, and ``__dict__`` wins
    over the class attribute. A plain ``@property`` is a *data* descriptor
    instead, so the same assignment raises::

        property 'device_info' of 'ProtocolSensor' object has no setter

    ``Device`` in meross_lan 6.0.0 assigns ``device_info``,
    ``extra_state_attributes`` and the ``HA_ENTITY_ATTRIBUTES`` set on every
    entity it creates, so without this its first entity cannot be constructed.

    Unlike ``cached_property`` this does not cache: the shim reads these on
    every state publish and integrations flip the ``_attr_*`` they read at
    runtime, which a one-shot cached value would freeze (HA integrations that
    change them override the property instead).
    """

    def __init__(self, func):
        self.func = func
        self.__doc__ = func.__doc__
        self.__name__ = func.__name__

    def __set_name__(self, owner, name):
        self.__name__ = name

    def __get__(self, instance, owner=None):
        if instance is None:
            return self
        return self.func(instance)


class Entity:
    """Base class for all entities."""

    # Class attributes (can be accessed via Entity.hass, Entity.platform)
    hass: Optional[Any] = None
    platform: Optional[Any] = None

    # Entity properties
    entity_id: Optional[str] = None
    _attr_attribution: str | None = None
    _attr_available: bool = True
    _attr_device_class: Optional[str] = None
    _attr_device_info: Optional[Dict[str, Any]] = None
    _attr_disabled_by_default: bool = False
    _attr_entity_category: Optional[str] = None
    _attr_entity_picture: str | None = None
    _attr_extra_state_attributes: Optional[Dict[str, Any]] = None
    _attr_force_update: bool = False
    _attr_has_entity_name: bool = False
    _attr_icon: Optional[str] = None
    _attr_integration_domain: Optional[str] = None
    _attr_name: Optional[str] = None
    _attr_should_poll: bool = False
    _attr_unique_id: Optional[str] = None
    _attr_unit_of_measurement: Optional[str] = None
    # Set by add_to_platform_start(); HA hands over the platform's update
    # semaphore. Integrations may read self.parallel_updates.
    parallel_updates: Optional[Any] = None
    _unrecorded_attributes: frozenset = frozenset()
    # Last exception message seen while computing state; used to de-duplicate
    # warnings for entities whose state property raises on every update.
    _last_state_error: Optional[str] = None

    def __init__(self):
        """Initialize the entity."""
        self._added = False
        self._available = True

    @EntityAttribute
    def translation_key(self) -> Optional[str]:
        """Return the translation key to translate the entity's name and states."""
        if hasattr(self, "_attr_translation_key"):
            return self._attr_translation_key
        description = getattr(self, "entity_description", None)
        if description is not None:
            return getattr(description, "translation_key", None)
        return None

    @EntityAttribute
    def translation_placeholders(self) -> Mapping[str, str]:
        """Return the placeholders substituted into the translated name."""
        if hasattr(self, "_attr_translation_placeholders"):
            return self._attr_translation_placeholders or {}
        description = getattr(self, "entity_description", None)
        if description is not None:
            return getattr(description, "translation_placeholders", None) or {}
        return {}

    def _translated_name(self, translation_key: str) -> Optional[str]:
        """Return the integration's translated name for ``translation_key``.

        Reads ``entity.<platform>.<translation_key>.name`` from the
        integration's English translations and substitutes
        ``self.translation_placeholders``; returns ``None`` when unavailable so
        callers fall back to deriving a name from the key.
        """
        platform = getattr(self.platform, "platform_name", None)
        return translate_entity_name(
            self.integration_domain,
            platform,
            translation_key,
            self.translation_placeholders,
        )

    def _description_name(self, description: Any) -> Optional[str]:
        """Return the name an entity description resolves to, if any."""
        if description is None:
            return None
        # First check for explicit name
        name = getattr(description, "name", None)
        if name:
            return name
        # Then the integration's translated name (with placeholders)
        translation_key = getattr(description, "translation_key", None)
        if translation_key:
            translated = self._translated_name(translation_key)
            if translated is not None:
                return translated
            return self._translation_key_to_name(translation_key)
        # Fall back to key converted to readable name
        key = getattr(description, "key", None)
        if key:
            return self._translation_key_to_name(key)
        return None

    @EntityAttribute
    def name(self) -> Optional[str]:
        """Return the name of the entity."""
        if self._attr_name is not None:
            return self._attr_name
        # Check entity_description for name
        description = getattr(self, "entity_description", None)
        if description is not None:
            return self._description_name(description)
        # Fall back to _attr_translation_key if set
        translation_key = getattr(self, "_attr_translation_key", None)
        if translation_key:
            translated = self._translated_name(translation_key)
            if translated is not None:
                return translated
            return self._translation_key_to_name(translation_key)
        return None

    def _translation_key_to_name(self, translation_key: str) -> str:
        """Convert a translation key to a human-readable name.

        Example: "outlet_temperature" -> "Outlet Temperature"
        """
        # Replace underscores with spaces and title case
        return translation_key.replace("_", " ").title()

    @EntityAttribute
    def unique_id(self) -> Optional[str]:
        """Return a unique ID."""
        return self._attr_unique_id

    @property
    def mqtt_object_id(self) -> Optional[str]:
        """Return the MQTT-safe object_id for this entity.

        This is used for looking up entities from MQTT topics where dots and
        underscores in the entity_id are converted to dashes.
        """
        if self.entity_id is None:
            return None
        return get_mqtt_object_id(self.entity_id)

    @EntityAttribute
    def device_info(self) -> Optional[Dict[str, Any]]:
        """Return device information about this entity."""
        return self._attr_device_info

    @property
    def device_entry(self) -> Optional[Any]:
        """Return the device registry entry this entity belongs to.

        Set by ``register_entity_device`` when the entity is added, mirroring
        HA's ``Entity.device_entry``.
        """
        return getattr(self, "_device_entry", None)

    @device_entry.setter
    def device_entry(self, value: Optional[Any]) -> None:
        self._device_entry = value

    @property
    def integration_domain(self) -> Optional[str]:
        """Return the integration domain that created this entity."""
        return self._attr_integration_domain

    @EntityAttribute
    def device_class(self) -> Optional[str]:
        """Return the class of this device."""
        # Check for directly assigned device_class attribute first (integrations may set entity.device_class = "...")
        if "device_class" in self.__dict__:
            return self.__dict__["device_class"]
        # Check entity_description (integrations may set via entity_description.device_class)
        if hasattr(self, "entity_description") and self.entity_description is not None:
            return getattr(self.entity_description, "device_class", None)
        return self._attr_device_class

    @EntityAttribute
    def icon(self) -> Optional[str]:
        """Return the icon to use in the frontend."""
        # Check for directly assigned icon attribute first (integrations may set entity.icon = "...")
        if "icon" in self.__dict__:
            return self.__dict__["icon"]
        # Check entity_description (integrations may set via entity_description.icon)
        if hasattr(self, "entity_description") and self.entity_description is not None:
            return getattr(self.entity_description, "icon", None)
        return self._attr_icon

    @EntityAttribute
    def entity_category(self) -> Optional[str]:
        """Return the category of this entity."""
        # Check entity_description first (integrations may set via entity_description)
        if hasattr(self, "entity_description") and self.entity_description is not None:
            desc_category = getattr(self.entity_description, "entity_category", None)
            if desc_category is not None:
                return desc_category
        return self._attr_entity_category

    @EntityAttribute
    def has_entity_name(self) -> bool:
        """Return if the entity uses the new naming scheme with the device name.

        When True, the entity name is considered a suffix to the device name.
        For example, if the device is "Living Room" and the entity name is
        "Temperature", Home Assistant displays it as "Living Room Temperature".

        When False (legacy), the entity name is the full name.
        """
        # Check entity_description first (integrations may set via entity_description)
        if hasattr(self, "entity_description") and self.entity_description is not None:
            return getattr(self.entity_description, "has_entity_name", False)
        return getattr(self, "_attr_has_entity_name", False)

    @EntityAttribute
    def unit_of_measurement(self) -> Optional[str]:
        """Return the unit of measurement of this entity."""
        return self._attr_unit_of_measurement

    @EntityAttribute
    def extra_state_attributes(self) -> Optional[Dict[str, Any]]:
        """Return entity specific state attributes."""
        return self._attr_extra_state_attributes

    @EntityAttribute
    def available(self) -> bool:
        """Return True if entity is available."""
        return self._attr_available

    @EntityAttribute
    def should_poll(self) -> bool:
        """Return True if entity has to be polled for state."""
        return self._attr_should_poll

    @EntityAttribute
    def force_update(self) -> bool:
        """Return True if state updates should be forced."""
        return self._attr_force_update

    @EntityAttribute
    def attribution(self) -> Optional[str]:
        """Return the attribution string."""
        return getattr(self, "_attr_attribution", None)

    @EntityAttribute
    def assumed_state(self) -> bool:
        """Return whether the state is presumed to be without real state."""
        return getattr(self, "_attr_assumed_state", False)

    @EntityAttribute
    def entity_picture(self) -> Optional[str]:
        """Return the entity picture."""
        return getattr(self, "_attr_entity_picture", None)

    @EntityAttribute
    def entity_registry_visible_default(self) -> bool:
        """Return if the entity should be visible by default."""
        # Check entity_description for entity_registry_visible_default
        if hasattr(self, "entity_description") and self.entity_description is not None:
            value = getattr(
                self.entity_description, "entity_registry_visible_default", None
            )
            if value is not None:
                return value
        return getattr(self, "_attr_entity_registry_visible_default", True)

    @EntityAttribute
    def capability_attributes(self) -> Optional[Dict[str, Any]]:
        """Return capability attributes."""
        return getattr(self, "_attr_capability_attributes", None)

    @EntityAttribute
    def supported_features(self) -> Optional[Any]:
        """Return the supported features of the entity."""
        return getattr(self, "_attr_supported_features", None)

    @EntityAttribute
    def state(self) -> Any:
        """Return the state of the entity."""
        return None

    def _safe_state(self) -> Any:
        """Return the entity state, falling back to STATE_UNAVAILABLE on error.

        Integration-provided state properties can raise (for example a device
        payload with an empty numeric field, where ``float('')`` fails). A
        single broken entity must never abort state publishing, so failures
        are converted to ``STATE_UNAVAILABLE``.

        Identical repeated errors are only logged once to avoid spamming the
        log on every update cycle; the warning is re-emitted if the error
        changes, and silently cleared once the state computes successfully.
        """
        try:
            state = self.state
        except Exception as exc:
            message = str(exc)
            if message != getattr(self, "_last_state_error", None):
                _LOGGER.warning(
                    f"Error computing state for {self.entity_id}: {exc}; "
                    f"setting state to unavailable"
                )
                self._last_state_error = message
            return STATE_UNAVAILABLE

        if getattr(self, "_last_state_error", None) is not None:
            self._last_state_error = None
        return state

    def _safe_available(self) -> bool:
        """Return entity availability, treating a raising property as unavailable.

        Availability is often derived from the same integration data as the
        state, so it can raise for the same reasons. Callers such as the web
        API must not blow up because one entity has a malformed payload.
        """
        try:
            return bool(self.available)
        except Exception as exc:
            _LOGGER.debug(
                f"Error computing availability for {self.entity_id}: {exc}; "
                f"treating entity as unavailable"
            )
            return False

    def _get_mqtt_base_topic(self) -> Optional[str]:
        """Get the base MQTT topic for this entity.

        Returns:
            The base topic (e.g., 'homeassistant/sensor/my-entity') or None if
            entity_id is not set.
        """
        if not self.entity_id:
            return None

        entity_id_clean = get_mqtt_entity_id(self.entity_id)
        platform = self.entity_id.split(".")[0] if "." in self.entity_id else "sensor"
        return f"homeassistant/{platform}/{entity_id_clean}"

    def _mqtt_extra_attributes(self) -> Dict[str, Any]:
        """Return the state attributes that belong on the JSON attributes topic.

        ``State.attributes`` mixes three kinds of key: integration-authored
        ``extra_state_attributes``, the capability metadata the shim injects
        itself in :meth:`async_write_ha_state` (``device_class``, ``icon``,
        ``unit_of_measurement``, ``supported_features``, ...), and the
        ``friendly_name`` a state machine adds. The first kind is what the
        attributes topic is for; the rest is already carried by the discovery
        config, so publishing it again shows up in the user's Home Assistant as
        bogus extra attributes. See :data:`MQTT_METADATA_ATTRIBUTES`.

        Keys are normalised to plain strings because a real ``State``
        uses ``EntityStateAttribute`` (a ``StrEnum``) members as keys.
        """
        state = self.hass.states.get(self.entity_id)
        if state is None or not state.attributes:
            return {}

        return {
            str(key): value
            for key, value in state.attributes.items()
            if str(key) not in MQTT_METADATA_ATTRIBUTES
        }

    def _publish_mqtt_attributes(self) -> None:
        """Publish extra_state_attributes to MQTT if present.

        This helper can be called by platform-specific _mqtt_publish methods
        to handle attribute publishing consistently across all entity types.
        """

        attributes = self._mqtt_extra_attributes()
        if not attributes:
            return

        if not hasattr(self.hass, "_mqtt_client"):
            return

        mqtt = self.hass._mqtt_client
        if not mqtt.is_connected():
            return

        base_topic = self._get_mqtt_base_topic()
        if not base_topic:
            return

        import json

        attr_topic = f"{base_topic}/attributes"
        mqtt.publish(attr_topic, json.dumps(attributes), qos=0, retain=True)

        # Republish discovery config to ensure json_attributes_topic is registered
        # This handles the case where discovery was published before attributes existed
        if hasattr(self, "_publish_mqtt_discovery"):
            attr_key = "_mqtt_attrs_registered"
            if not getattr(self, attr_key, False):
                setattr(self, attr_key, True)
                self.hass.async_add_job(self._publish_mqtt_discovery)

    def _add_mqtt_device_config(self, config: Dict[str, Any]) -> None:
        """Add the discovery device block(s) for this entity.

        A plain device contributes one ``device`` block. A 2026.11 child device
        contributes its parent as ``device`` plus its own ``child_device`` block
        (HA's inverted payload), so the entity lands on the child device instead
        of creating a new main device from its identifiers.
        """
        child = build_entity_mqtt_child_device_config(self)
        if child is not None:
            child_block, parent_block = child
            if parent_block:
                config["device"] = parent_block
                config["child_device"] = child_block
                return
        config["device"] = build_entity_mqtt_device_config(self)

    def _add_mqtt_attributes_to_config(self, config: Dict[str, Any]) -> None:
        """Add json_attributes_topic to discovery config if entity has attributes.

        Uses the same filtered payload as :meth:`_publish_mqtt_attributes`, so we
        never advertise a topic that carries nothing but capability metadata.

        Args:
            config: The MQTT discovery config dict to modify.
        """
        if not self._mqtt_extra_attributes():
            return

        base_topic = self._get_mqtt_base_topic()
        if base_topic:
            config["json_attributes_topic"] = f"{base_topic}/attributes"

    async def _publish_mqtt_discovery(self) -> None:
        """Publish MQTT discovery config.

        This should be overridden by platform-specific entity classes.
        """
        pass

    def _mqtt_publish(self) -> None:
        """Publish state to MQTT.

        This generic implementation works for any entity with a proper entity_id.
        Platform-specific subclasses may override this for specialized behavior.
        """
        if not self.entity_id:
            return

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
        state = self._safe_state()
        if state is not None:
            mqtt.publish(state_topic, str(state), qos=0, retain=True)

        # Publish attributes if present
        self._publish_mqtt_attributes()

    async def _publish_generic_mqtt_discovery(self) -> None:
        """Publish generic MQTT discovery config for any entity type.

        This method provides basic MQTT discovery for entities that don't have
        platform-specific discovery (like CoordinatorEntity-based sensors).
        It extracts the platform from the entity_id (e.g., 'sensor.xyz' -> 'sensor').
        """
        if not self.entity_id:
            return

        if not hasattr(self.hass, "_mqtt_client"):
            return

        mqtt = self.hass._mqtt_client
        if not mqtt.is_connected():
            return

        base_topic = self._get_mqtt_base_topic()
        if not base_topic:
            return

        discovery_topic = f"{base_topic}/config"

        # Build basic discovery config
        config = {
            "name": get_entity_name_for_discovery(
                self.name, self.device_info, self.has_entity_name
            ),
            "unique_id": get_mqtt_safe_unique_id(self.unique_id),
            "state_topic": f"{base_topic}/state",
        }

        if self.device_info:
            config["device"] = build_entity_mqtt_device_config(self)

        if self.device_class:
            config["device_class"] = self.device_class

        if self.icon:
            config["icon"] = self.icon

        if self.unit_of_measurement:
            config["unit_of_measurement"] = self.unit_of_measurement

        if self.entity_category:
            config["entity_category"] = self.entity_category

        # Add attributes topic if present
        self._add_mqtt_attributes_to_config(config)

        # Publish discovery
        import json

        mqtt.publish(discovery_topic, json.dumps(config), qos=0, retain=True)

    def _check_and_publish_discovery_update(self, properties: list[str]) -> bool:
        """Check if any discovery properties changed and republish if needed.

        This helper should be called from _mqtt_publish to detect when new
        properties (like icon, state_class, etc.) become available after
        the initial discovery was published.

        Args:
            properties: List of property names to check (e.g., ["icon", "state_class"])

        Returns:
            True if discovery was republished, False otherwise.
        """
        # Track which properties have been registered
        if not hasattr(self, "_mqtt_discovery_props_registered"):
            self._mqtt_discovery_props_registered = set()

        registered = self._mqtt_discovery_props_registered
        needs_update = False

        for prop in properties:
            if prop not in registered:
                try:
                    value = getattr(self, prop, None)
                except Exception as exc:
                    # getattr's default only swallows AttributeError, and these
                    # are integration-overridable properties.
                    _LOGGER.debug(
                        f"Error reading {prop} for {self.entity_id}: {exc}"
                    )
                    continue
                if value is not None:
                    registered.add(prop)
                    needs_update = True

        if needs_update:
            self.hass.async_add_job(self._publish_mqtt_discovery)
            return True

        return False

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added to hass."""
        pass

    async def async_prepare_to_add_to_hass(self) -> None:
        """Run before the entity is added to hass.

        Awaited on every add attempt — before the platform applies the entity
        registry entry (so also for adds that end up aborted, e.g. because the
        entity is disabled) and before any state is written. ``self.hass`` and
        ``self.platform`` are set; ``entity_id`` and the registry entry may not
        be. Raising aborts the add.

        Clean up with ``async_on_remove``, not ``async_will_remove_from_hass``,
        because an aborted add never reaches the latter. Added in Home
        Assistant Core 2026.10; integrations used to override
        ``add_to_platform_start`` for this.
        """

    def async_registry_entry_updated(self) -> None:
        """Run when the entity registry entry has been updated."""

    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Run when the entity_id has been changed in the entity registry.

        From Home Assistant Core 2026.11 an ``entity_id`` change no longer
        removes and re-adds the entity, so anything keyed on ``entity_id``
        (state listeners, dispatcher signals) must be updated here.
        ``self.entity_id`` already holds the new id; ``async_will_remove_from_hass``
        and ``async_added_to_hass`` are not called. Overrides must call
        ``super().async_entity_id_changed(old_entity_id)``.
        """

    def async_on_remove(self, func):
        """Add a function to call when entity is removed from hass."""
        if not hasattr(self, "_on_remove_callbacks"):
            self._on_remove_callbacks = []
        self._on_remove_callbacks.append(func)
        return func

    async def async_will_remove_from_hass(self) -> None:
        """Run when entity will be removed from hass."""
        # Call registered removal callbacks
        self._call_on_remove_callbacks()

    async def async_update(self) -> None:
        """Fetch new state data for the entity."""
        pass

    def async_write_ha_state(self) -> None:
        """Write state to the state machine."""
        _LOGGER.debug(
            f"async_write_ha_state called for {self.entity_id} (type: {type(self).__name__})"
        )
        if not self.hass or not self.entity_id:
            _LOGGER.debug(
                f"  Skipping: hass={self.hass is not None}, entity_id={self.entity_id}"
            )
            return

        state = self._safe_state()
        _LOGGER.debug(f"  State value: {state}")
        _LOGGER.debug(f"  Has _mqtt_publish: {hasattr(self, '_mqtt_publish')}")
        if state is None:
            state = STATE_UNAVAILABLE

        # Build attributes
        attributes = {}
        if self.device_class:
            attributes["device_class"] = self.device_class
        if self.icon:
            attributes["icon"] = self.icon
        if self.unit_of_measurement:
            attributes["unit_of_measurement"] = self.unit_of_measurement
        if self.attribution:
            attributes["attribution"] = self.attribution
        if self.entity_picture:
            attributes["entity_picture"] = self.entity_picture
        if self.supported_features is not None:
            features = self.supported_features
            # Convert IntFlag to int for serialization
            if isinstance(features, int) and not isinstance(features, Enum):
                attributes["supported_features"] = features
            else:
                attributes["supported_features"] = features.value if hasattr(features, "value") else int(features)
        # HA's platforms add state attributes (temperature_unit for climate and
        # water heaters since 2026.11, ip/mac/hostname for ScannerEntity).
        state_attributes = getattr(self, "state_attributes", None)
        if isinstance(state_attributes, dict):
            attributes.update(state_attributes)
        if self.extra_state_attributes:
            attributes.update(self.extra_state_attributes)

        # Set state in state machine
        self.hass.states.async_set(
            self.entity_id,
            str(state) if state is not None else STATE_UNAVAILABLE,
            attributes=attributes,
            force_update=self.force_update,
        )

        # Also publish to MQTT if platform is set up
        if hasattr(self, "_mqtt_publish"):
            _LOGGER.debug(f"  Calling _mqtt_publish for {self.entity_id}")
            try:
                self._mqtt_publish()
            except Exception as e:
                # A single broken entity must not spam the log on every update;
                # warn once per distinct error message.
                message = str(e)
                if message != getattr(self, "_last_mqtt_publish_error", None):
                    self._last_mqtt_publish_error = message
                    _LOGGER.error(
                        f"  Error in _mqtt_publish for {self.entity_id}: {e}"
                    )
            else:
                self._last_mqtt_publish_error = None
        else:
            _LOGGER.debug(f"  No _mqtt_publish method for {self.entity_id}")

    async def async_remove(
        self, *, force_remove: bool = False, cleanup_mqtt: bool = True
    ) -> None:
        """Remove entity from Home Assistant.

        Args:
            force_remove: Force removal even if entity wasn't properly added.
            cleanup_mqtt: Whether to clean up MQTT topics. Set to False during
                         server shutdown to preserve topics for reconnection.
        """
        _LOGGER.debug(
            f"async_remove called for {self.entity_id} (cleanup_mqtt={cleanup_mqtt})"
        )

        # Check if entity was properly added (some integration entities may not have _added)
        is_added = getattr(self, "_added", False)

        if is_added:
            await self.async_will_remove_from_hass()

        # Remove from state machine
        if self.hass and self.entity_id:
            self.hass.states.async_remove(self.entity_id)
            _LOGGER.debug(f"Removed {self.entity_id} from state machine")

        # Clean up MQTT topics only if explicitly requested
        if cleanup_mqtt:
            await self._cleanup_mqtt()
        else:
            _LOGGER.debug(f"Skipping MQTT cleanup for {self.entity_id}")

        # Unregister from registry
        registry = EntityRegistry()
        registry.unregister(self.entity_id)

        self._added = False
        _LOGGER.debug(f"async_remove completed for {self.entity_id}")

    async def _cleanup_mqtt(self) -> None:
        """Clean up MQTT discovery topics when entity is removed."""
        _LOGGER.debug(f"_cleanup_mqtt called for {self.entity_id}")

        if not self.hass or not self.entity_id:
            _LOGGER.debug(
                f"  Skipping cleanup: hass={self.hass is not None}, entity_id={self.entity_id}"
            )
            return

        if not hasattr(self.hass, "_mqtt_client"):
            _LOGGER.debug(f"  Skipping cleanup: no _mqtt_client attribute")
            return

        mqtt = self.hass._mqtt_client
        entity_id_clean = get_mqtt_entity_id(self.entity_id)

        # Determine platform from entity_id (e.g., "sensor.xyz" -> "sensor")
        platform = self.entity_id.split(".")[0] if "." in self.entity_id else "sensor"

        # Delete discovery config topic (empty payload with retain=True removes it)
        discovery_topic = f"homeassistant/{platform}/{entity_id_clean}/config"
        mqtt.publish(discovery_topic, "", qos=0, retain=True)
        _LOGGER.debug(f"  Published empty payload to {discovery_topic}")

        # Clear state topic
        state_topic = f"homeassistant/{platform}/{entity_id_clean}/state"
        mqtt.publish(state_topic, "", qos=0, retain=True)
        _LOGGER.debug(f"  Published empty payload to {state_topic}")

        # Clear attributes topic
        attr_topic = f"homeassistant/{platform}/{entity_id_clean}/attributes"
        mqtt.publish(attr_topic, "", qos=0, retain=True)
        _LOGGER.debug(f"  Published empty payload to {attr_topic}")

        _LOGGER.debug(f"Cleaned up MQTT topics for {self.entity_id}")

    async def _async_move_mqtt_topics(self, old_entity_id: str) -> None:
        """Move retained MQTT topics after an in-place entity_id rename.

        Discovery, state and attribute topics are derived from the entity_id,
        so the old ones are cleared and the discovery config is republished
        under the new id (the state follows from async_write_ha_state).
        """
        current_entity_id = self.entity_id
        self.entity_id = old_entity_id
        try:
            await self._cleanup_mqtt()
        finally:
            self.entity_id = current_entity_id

        if hasattr(self, "_publish_mqtt_discovery"):
            await self._publish_mqtt_discovery()

    def add_to_platform_start(
        self,
        hass,
        platform,
        parallel_updates=None,
    ) -> None:
        """Start adding an entity to a platform.

        Called by the shim's entity-add path, like HA's ``EntityPlatform``.
        Integrations must not override this; use
        ``async_prepare_to_add_to_hass`` instead (see HA 2026.10).
        """
        self.hass = hass
        self.platform = platform
        self.parallel_updates = parallel_updates

    def _call_on_remove_callbacks(self) -> None:
        """Run and clear callbacks registered with ``async_on_remove``.

        Called both when a successfully added entity is removed and when an
        add attempt is aborted (``add_to_platform_abort``), matching HA.
        """
        callbacks = getattr(self, "_on_remove_callbacks", None)
        if not callbacks:
            return
        self._on_remove_callbacks = []
        for callback in reversed(callbacks):
            try:
                callback()
            except Exception as e:  # noqa: BLE001 - one bad callback must not
                # stop the rest of the cleanup, like HA.
                _LOGGER.error(
                    f"Error in async_on_remove callback for {self.entity_id}: {e}"
                )

    def add_to_platform_abort(self) -> None:
        """Abort adding an entity to a platform.

        Mirrors HA: runs the ``async_on_remove`` cleanup, then detaches the
        entity. The shim also drops a partial registration and state, because
        its add path registers the entity before ``async_added_to_hass`` and
        there is no platform-level rollback afterwards.
        """
        self._call_on_remove_callbacks()

        hass = self.hass
        entity_id = self.entity_id
        if hass is not None and entity_id:
            try:
                hass.states.async_remove(entity_id)
            except Exception as e:  # noqa: BLE001 - best effort cleanup
                _LOGGER.debug(f"Could not remove state {entity_id}: {e}")
        if entity_id:
            EntityRegistry().unregister(entity_id)

        self.hass = None
        self.platform = None
        self.parallel_updates = None
        self._added = False
        _LOGGER.debug(f"Aborted adding {entity_id} to a platform")

    @property
    def _entity_registry_enabled_default_raw(self) -> bool:
        """The pure "enabled by default" value, ignoring registry overrides."""
        # Check instance attribute for disabled_by_default (runtime override)
        if getattr(self, "_attr_disabled_by_default", False):
            return False
        # Check entity_description for disabled_by_default (rinnai pattern)
        if hasattr(self, "entity_description") and self.entity_description is not None:
            if getattr(self.entity_description, "disabled_by_default", False):
                return False
            # Check entity_registry_enabled_default directly (meross_lan pattern)
            value = getattr(
                self.entity_description, "entity_registry_enabled_default", None
            )
            if value is not None:
                return value
        # Fall back to class attribute for entity_registry_enabled_default
        return getattr(self, "_attr_entity_registry_enabled_default", True)

    @EntityAttribute
    def entity_registry_enabled_default(self) -> bool:
        """Effective enabled state, preferring an entity-registry override.

        Mirrors HA's behaviour where the entity registry's ``disabled_by``
        wins over the integration's declared default. When the entity is
        not yet registered (e.g. during the first ``register()`` call) this
        falls back to the description/class default chain so initial
        registration still records the integration's intent.
        """
        if self.entity_id:
            registry = EntityRegistry()
            entry = registry.get_registry_entry(self.entity_id)
            if entry is not None:
                return not entry.disabled
        return self._entity_registry_enabled_default_raw

    @property
    def enabled(self) -> bool:
        """Whether the entity is currently enabled (HA ``Entity.enabled``).

        ``True`` when there is no registry entry (entity not yet
        registered) or the entry has ``disabled_by is None``; otherwise
        ``False``. Integrations consult this in ``async_update`` to bail out
        before scheduling work for a disabled entity.
        """
        if not self.entity_id:
            return self._entity_registry_enabled_default_raw
        registry = EntityRegistry()
        entry = registry.get_registry_entry(self.entity_id)
        if entry is None:
            return self._entity_registry_enabled_default_raw
        return not entry.disabled

    async def add_to_platform_finish(self) -> None:
        """Finish adding an entity to a platform.

        NOTE: this is not the live entity-add path. Entities reach the shim
        through ``ConfigEntries.async_forward_entry_setups``
        (``shim/registries.py::_do_add``) and, for shim-owned entities, through
        ``IntegrationLoader._register_internal_entity``. Both of those call
        ``register_entity_device`` + ``async_added_to_hass`` themselves; this
        method exists for integrations that call it directly and is kept in
        sync with those paths (device registration included) so the two cannot
        silently diverge again.
        """
        # Check if entity is disabled by default
        if not self.entity_registry_enabled_default:
            _LOGGER.debug(f"Skipping disabled entity {self.entity_id}")
            return

        self._added = True

        # Register the device before async_added_to_hass (HA parity): the
        # integration may read the device registry from there.
        device = register_entity_device(
            self.hass, self, getattr(self, "_attr_config_entry_id", None)
        )

        # Register with entity registry
        registry = EntityRegistry()
        registry.setup(self.hass)
        registry.register(self)

        # Register entity mapping
        if self.unique_id:
            self.hass.states.async_register_entity_id(self.unique_id, self.entity_id)
            self.hass._storage.register_entity(
                entity_id=self.entity_id,
                unique_id=self.unique_id,
                platform=self.platform.platform_name if self.platform else None,
                device_id=device.id if device is not None else None,
            )

        await self.async_added_to_hass()

        # Publish MQTT discovery if entity supports it
        if hasattr(self, "_publish_mqtt_discovery"):
            # Check if this is a platform-specific implementation (not the base class no-op)
            # by checking if the method is overridden in a subclass
            is_platform_specific = (
                type(self)._publish_mqtt_discovery is not Entity._publish_mqtt_discovery
            )
            if is_platform_specific:
                _LOGGER.debug(
                    f"Publishing MQTT discovery for {self.entity_id} (platform-specific)"
                )
                await self._publish_mqtt_discovery()
            else:
                # Use generic discovery for base Entity classes (like CoordinatorEntity)
                _LOGGER.debug(f"Publishing generic MQTT discovery for {self.entity_id}")
                await self._publish_generic_mqtt_discovery()

        self.async_write_ha_state()

    def schedule_update_ha_state(self, force_refresh: bool = False) -> None:
        """Schedule an update of the HA state."""
        if self.hass:
            self.hass.async_add_job(self.async_update_ha_state)

    async def async_update_ha_state(self, force_refresh: bool = False) -> None:
        """Update HA state."""
        if force_refresh:
            await self.async_update()
        self.async_write_ha_state()


class ToggleEntity(Entity):
    """Base class for toggle entities (switch, light, etc.)."""

    _attr_is_on: Optional[bool] = None

    @EntityAttribute
    def is_on(self) -> Optional[bool]:
        """Return True if entity is on."""
        return self._attr_is_on

    @EntityAttribute
    def state(self) -> Optional[str]:
        """Return the state."""
        if self.is_on is None:
            return None
        return "on" if self.is_on else "off"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on."""
        raise NotImplementedError()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off."""
        raise NotImplementedError()

    def turn_on(self, **kwargs: Any) -> None:
        """Turn the entity on (sync version)."""
        raise NotImplementedError()

    def turn_off(self, **kwargs: Any) -> None:
        """Turn the entity off (sync version)."""
        raise NotImplementedError()


class DysonEntity(Entity):
    """Base class for Dyson entities (from ha-dyson)."""

    _MESSAGE_TYPE = None

    def __init__(self, device, name: str):
        """Initialize the entity."""
        super().__init__()
        self._device = device
        self._attr_name = name
        self._attr_unique_id = f"{device.serial}-{self.__class__.__name__.lower()}"

        # Set up device info
        self._attr_device_info = {
            "identifiers": {(device.serial,)},
            "name": name,
            "manufacturer": "Dyson",
            "model": device.device_type,
        }

        if hasattr(device, "version"):
            self._attr_device_info["sw_version"] = device.version

    async def async_added_to_hass(self):
        """Call when entity is added."""
        self._device.add_message_listener(self._on_message)

    async def async_will_remove_from_hass(self):
        """Call when entity is removed."""
        self._device.remove_message_listener(self._on_message)

    def _on_message(self, message):
        """Handle new messages."""
        _LOGGER.debug(
            f"DysonEntity _on_message: entity={self.entity_id}, msg_type={self._MESSAGE_TYPE}, msg={message.get('msg')}"
        )
        if self._MESSAGE_TYPE is not None:
            if message.get("msg") == self._MESSAGE_TYPE:
                _LOGGER.debug(
                    f"DysonEntity calling async_write_ha_state for {self.entity_id}"
                )
                self.async_write_ha_state()
        else:
            _LOGGER.debug(
                f"DysonEntity calling async_write_ha_state for {self.entity_id} (no msg type filter)"
            )
            self.async_write_ha_state()

    @EntityAttribute
    def available(self) -> bool:
        """Return True if entity is available."""
        return self._device.connected if hasattr(self._device, "connected") else True
