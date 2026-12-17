"""Home Assistant update_coordinator stub module.

Provides DataUpdateCoordinator, CoordinatorEntity, and UpdateFailed.
"""

import sys
import types
import urllib.error
from typing import Generic, TypeVar, Optional
import asyncio

from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError

from ..exception_messages import (
    async_load_exception_translations,
    exception_message,
    translate_exception_message,
)
from ..logging import get_logger

_LOGGER = get_logger(__name__)

# Global registry to track all coordinators by domain
_coordinator_registry = {}


def _register_coordinator(coordinator):
    """Register a coordinator in the global registry."""
    domain = None
    if coordinator.config_entry:
        domain = coordinator.config_entry.domain
    if domain:
        if domain not in _coordinator_registry:
            _coordinator_registry[domain] = []
        _coordinator_registry[domain].append(coordinator)
        _LOGGER.debug(
            f"Registered coordinator '{coordinator.name}' for domain '{domain}'"
        )


def _unregister_coordinator(coordinator):
    """Unregister a coordinator from the global registry."""
    domain = None
    if coordinator.config_entry:
        domain = coordinator.config_entry.domain
    if domain and domain in _coordinator_registry:
        if coordinator in _coordinator_registry[domain]:
            _coordinator_registry[domain].remove(coordinator)
            _LOGGER.debug(
                f"Unregistered coordinator '{coordinator.name}' for domain '{domain}'"
            )


def shutdown_coordinators_for_domain(domain):
    """Force shutdown all coordinators for a domain."""
    if domain in _coordinator_registry:
        coordinators = _coordinator_registry[domain].copy()
        count = len(coordinators)
        for coordinator in coordinators:
            if not coordinator._shutdown_requested:
                _LOGGER.debug(
                    f"Force shutting down coordinator '{coordinator.name}' for disabled integration '{domain}'"
                )
                coordinator.hass.async_create_task(coordinator.async_shutdown())
            _unregister_coordinator(coordinator)
        if count > 0:
            _LOGGER.debug(
                f"Shutdown {count} coordinator(s) for domain '{domain}'"
            )
        del _coordinator_registry[domain]


T = TypeVar("T")


class DataUpdateCoordinator(Generic[T]):
    """Stub DataUpdateCoordinator that supports generic subscripting."""

    def __init__(
        self,
        hass,
        logger,
        *,
        name,
        update_method=None,
        update_interval=None,
        config_entry=None,
    ):
        self.hass = hass
        self.logger = logger
        self.name = name
        self.update_method = update_method
        self.update_interval = update_interval
        # If config_entry not provided, get from context variable (like real HA)
        if config_entry is None:
            from homeassistant.config_entries import current_entry

            self.config_entry = current_entry.get()
        else:
            self.config_entry = config_entry
        self.data = None
        self._shutdown_requested = False
        self._last_update_success = True
        self.last_exception = None
        self._listeners = {}
        self._last_listener_id = 0
        self._unsub_refresh = None

        # Register this coordinator
        _register_coordinator(self)

        # Start periodic updates if interval is set
        if update_interval:
            self._schedule_refresh()

    def _schedule_refresh(self):
        """Schedule the next refresh."""
        if self._shutdown_requested or not self.update_interval:
            return

        if self._unsub_refresh:
            self._unsub_refresh.cancel()

        async def _refresh():
            await asyncio.sleep(self.update_interval.total_seconds())
            if not self._shutdown_requested:
                try:
                    await self.async_refresh()
                except Exception as e:
                    # Errors are already logged by async_refresh;
                    # swallow here to avoid unhandled task exception noise.
                    _LOGGER.debug(
                        f"Coordinator '{self.name}' scheduled refresh failed: {e}"
                    )
                self._schedule_refresh()

        self._unsub_refresh = self.hass.async_create_task(_refresh())

    def async_add_listener(self, update_callback, context=None):
        """Add a listener for data updates."""
        self._last_listener_id += 1
        listener_id = self._last_listener_id
        self._listeners[listener_id] = (update_callback, context)

        def remove_listener():
            self._listeners.pop(listener_id, None)
            if not self._listeners:
                self._unschedule_refresh()

        return remove_listener

    def _unschedule_refresh(self):
        """Unschedule any pending refresh."""
        if self._unsub_refresh:
            self._unsub_refresh.cancel()
            self._unsub_refresh = None

    def async_update_listeners(self):
        """Update all registered listeners."""
        _LOGGER.debug(
            f"DataUpdateCoordinator '{self.name}' updating {len(self._listeners)} listeners"
        )
        # Track the most recent error per callback so an integration that raises
        # on every refresh (e.g. code that reads a coordinator key that is
        # missing) logs once instead of once per listener per cycle.
        if not hasattr(self, "_last_listener_errors"):
            self._last_listener_errors = {}
        errors = self._last_listener_errors
        seen = set()
        for update_callback, _ in list(self._listeners.values()):
            callback_name = getattr(update_callback, '__name__', repr(update_callback))
            seen.add(callback_name)
            try:
                update_callback()
            except Exception as e:
                import traceback
                message = str(e)
                if errors.get(callback_name) != message:
                    errors[callback_name] = message
                    _LOGGER.error(
                        f"Error in listener callback {callback_name} for coordinator '{self.name}': {e}"
                    )
                _LOGGER.debug(f"Listener callback traceback: {traceback.format_exc()}")
        # Forget errors for callbacks that no longer exist (e.g. removed entities).
        for callback_name in list(errors):
            if callback_name not in seen:
                del errors[callback_name]

    async def async_shutdown(self):
        """Cancel any scheduled refresh and ignore new runs."""
        self._shutdown_requested = True
        self._unschedule_refresh()
        _unregister_coordinator(self)

    async def _async_update_data(self):
        """Fetch the latest data from the source.

        Can be overridden by subclasses instead of using update_method.
        """
        if self.update_method is None:
            raise NotImplementedError("Update method not implemented")
        return await self.update_method()

    async def async_refresh(self):
        """Refresh data and log errors."""
        await self._async_refresh()

    async def _async_refresh(
        self,
        log_failures: bool = True,
        raise_on_auth_failed: bool = False,
        scheduled: bool = False,
        raise_on_entry_error: bool = False,
    ):
        """Refresh data, logging failures when ``log_failures`` is set.

        ``async_config_entry_first_refresh`` passes ``log_failures=False`` like
        upstream: the setup retry path logs the entry as not ready once, instead
        of every coordinator logging an error on top of it.

        The full upstream parameter list is accepted (positionally or by
        keyword) because subclasses like moonraker override this method and
        forward ``log_failures`` positionally to ``super()._async_refresh``.
        """
        if self._shutdown_requested:
            _LOGGER.debug(
                f"Coordinator '{self.name}' refresh skipped: shutdown requested"
            )
            return

        previous_update_success = self._last_update_success

        try:
            _LOGGER.debug(f"Coordinator '{self.name}' fetching data...")
            data = await self._async_update_data()
            self._validate_refresh_data(data)
            self.data = data
            self._last_update_success = True
            self.last_exception = None
            _LOGGER.debug(
                f"Coordinator '{self.name}' data fetched successfully: {self.data}"
            )
        except UpdateFailed as err:
            # Match Home Assistant: only log an error when the coordinator is
            # transitioning from a successful state, and log an unreachable
            # device at info level (HA 2026.12) instead of as an error.
            self.last_exception = err
            if log_failures and err.translation_domain and err.translation_key:
                # Warm the translation cache off the event loop before
                # ``str(err)`` resolves the message from it.
                await async_load_exception_translations(err.translation_domain)
            if self._last_update_success:
                if log_failures:
                    if isinstance(err, UpdateFailedUnreachable):
                        self.logger.info(f"{self.name} is unavailable: {err}")
                    else:
                        self.logger.error(f"Error fetching {self.name} data: {err}")
            self._last_update_success = False
        except (UnboundLocalError, NameError) as e:
            # Handle buggy integrations that use 'raise X from error' where
            # 'error' variable doesn't exist
            error_str = str(e)
            if "error" in error_str.lower() and (
                "not associated" in error_str or "not defined" in error_str
            ):
                msg = f"Integration bug: tried to chain from undefined error variable in {self.name}"
                if log_failures:
                    self.logger.error(f"Error fetching {self.name} data: {msg}")
                self._last_update_success = False
                self.last_exception = e
            else:
                if log_failures:
                    self.logger.error(f"Error fetching {self.name} data: {e}")
                self._last_update_success = False
                self.last_exception = e
        except Exception as e:
            if log_failures:
                self.logger.error(f"Error fetching {self.name} data: {e}")
            self._last_update_success = False
            self.last_exception = e

        if self._last_update_success and not previous_update_success:
            self.logger.info(f"Fetching {self.name} data recovered")

        # Notify listeners on success or on transition from success to failure
        if self._last_update_success or previous_update_success:
            self.async_update_listeners()

    @staticmethod
    def _validate_refresh_data(data):
        """Reject a JSON-RPC error envelope returned as if it were real data.

        Some clients (notably ``moonraker_api``) resolve JSON-RPC errors as a
        normal result ``{"error": {"code": ..., "message": ...}}`` instead of
        raising, so ``_async_update_data`` reports success with data that has
        none of the keys the entities expect. Treating that as a failed update
        preserves the last good ``self.data``, so listener callbacks keep
        reading a valid payload while the coordinator reports failure.
        """
        if not isinstance(data, dict):
            return
        error = data.get("error")
        # A JSON-RPC 2.0 error object always carries both "code" and "message".
        if isinstance(error, dict) and "code" in error and "message" in error:
            raise UpdateFailed(f"upstream returned error: {error}")

    async def async_request_refresh(self):
        """Request a refresh."""
        await self.async_refresh()

    async def async_config_entry_first_refresh(self):
        """Perform first refresh on config entry setup.

        Raises ``ConfigEntryNotReady`` when the first update failed, like
        upstream. Without this the integration carries on with
        ``coordinator.data is None`` and every platform dies with an
        ``AttributeError`` while setting up entities.
        """
        await self._async_refresh(
            log_failures=False,
            raise_on_auth_failed=True,
            raise_on_entry_error=True,
        )
        if self.last_update_success:
            return

        cause = self.last_exception
        translation_domain = getattr(cause, "translation_domain", None)
        translation_key = getattr(cause, "translation_key", None)
        # Errors the coordinator handles itself have no translation of their own.
        if translation_key is None and (
            translation_key := _setup_retry_translation_key(cause)
        ):
            translation_domain = "homeassistant"
        placeholders = getattr(cause, "translation_placeholders", None)
        if translation_domain and translation_key:
            await async_load_exception_translations(translation_domain)
            message = translate_exception_message(
                translation_domain, translation_key, placeholders
            )
        else:
            message = exception_message(cause)
        raise ConfigEntryNotReady(
            message,
            translation_domain=translation_domain,
            translation_key=translation_key,
            translation_placeholders=placeholders,
            retry_after=getattr(cause, "retry_after", None),
        ) from cause

    def async_set_updated_data(self, data):
        """Manually update data, notify listeners and reset update failure."""
        self.data = data
        self._last_update_success = True
        self.async_update_listeners()

    @property
    def last_update_success(self):
        """Return True if last update was successful."""
        return self._last_update_success


def _setup_retry_translation_key(cause):
    """Return the built-in translation key for a generic setup failure."""
    if cause is None:
        return None
    import socket

    if isinstance(cause, (TimeoutError, socket.timeout, urllib.error.URLError)):
        if isinstance(cause, urllib.error.URLError) and not isinstance(
            cause.reason, TimeoutError
        ):
            return "update_failed"
        return "update_failed_timeout"
    try:
        from aiohttp import ClientError
    except ImportError:  # pragma: no cover - aiohttp is a hard dependency
        return None
    if isinstance(cause, ClientError):
        return "update_failed"
    return None


class UpdateFailed(HomeAssistantError):
    """Exception to indicate an update failure.

    Handles malformed messages that integrations might pass,
    such as printf-style format strings without proper formatting.

    Subclasses ``HomeAssistantError`` like upstream's, so the translation
    arguments integrations pass (``translation_domain``, ``translation_key``,
    ``translation_placeholders``) are kept and ``str()`` renders the translated
    message instead of an empty string. ``retry_after`` (HA 2025.11) is carried
    on the exception like upstream's.
    """

    def __init__(self, *args, retry_after=None, **kwargs):
        # Handle the case where the message is a printf-style format string
        # but args weren't properly passed (common integration bug)
        if len(args) == 1 and isinstance(args[0], str) and "%" in args[0]:
            # Convert to a safe string without formatting
            args = (
                args[0].replace("%s", "?").replace("%d", "?").replace("%r", "?"),
            )
        # Handle the normal case with proper formatting
        elif len(args) > 1 and isinstance(args[0], str):
            try:
                args = (args[0] % args[1:],)
            except (TypeError, ValueError):
                # If formatting fails, use the raw message
                args = (args[0],)
        super().__init__(*args, **kwargs)
        self.retry_after = retry_after

    def __str__(self):
        if self._message is not None:
            return self._message
        if self.generate_message and self.translation_key:
            self._message = translate_exception_message(
                self.translation_domain,
                self.translation_key,
                self.translation_placeholders,
            )
            return self._message
        self._message = Exception.__str__(self)
        return self._message


class UpdateFailedUnreachable(UpdateFailed):
    """Raised when an update failed because the device or service is unreachable.

    HA 2026.12: a subclass of ``UpdateFailed`` that the coordinator logs at
    *info* level instead of *error* on the first failure. Use it for a device
    that was switched off, not for a service that answered with an error.
    """


_T = TypeVar("_T")


class CoordinatorEntity(Generic[_T]):
    """A base class for entities using DataUpdateCoordinator."""

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.coordinator_context = None

    async def async_added_to_hass(self):
        """When entity is added to hass."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_listener(
                self._handle_coordinator_update, self.coordinator_context
            )
        )

    def _handle_coordinator_update(self):
        """Handle updated data from the coordinator."""
        _LOGGER.debug(
            f"CoordinatorEntity {getattr(self, 'entity_id', 'unknown')} handling coordinator update"
        )
        self.async_write_ha_state()

    @property
    def available(self):
        return self.coordinator.last_update_success


def create_coordinator_stubs(hass, homeassistant, entity_module):
    """Create update_coordinator stub module and register in sys.modules."""
    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")

    # Expose the shutdown function
    update_coordinator._shutdown_coordinators_for_domain = shutdown_coordinators_for_domain

    # Create a proper CoordinatorEntity class with Entity as base
    _T = TypeVar("_T")

    class _CoordinatorEntityImpl(Generic[_T], entity_module.Entity):
        """A base class for entities using DataUpdateCoordinator."""

        def __init__(self, coordinator):
            self.coordinator = coordinator
            self.coordinator_context = None

        async def async_added_to_hass(self):
            """When entity is added to hass."""
            await super().async_added_to_hass()
            self.async_on_remove(
                self.coordinator.async_add_listener(
                    self._handle_coordinator_update, self.coordinator_context
                )
            )

        def _handle_coordinator_update(self):
            """Handle updated data from the coordinator."""
            _LOGGER.debug(
                f"CoordinatorEntity {getattr(self, 'entity_id', 'unknown')} handling coordinator update"
            )
            self.async_write_ha_state()

        @property
        def available(self):
            return self.coordinator.last_update_success

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = UpdateFailed
    # HA 2026.12: a failed update because the device is unreachable, logged at
    # info level. A subclass, so an integration catching UpdateFailed still
    # catches it.
    update_coordinator.UpdateFailedUnreachable = UpdateFailedUnreachable
    update_coordinator.CoordinatorEntity = _CoordinatorEntityImpl

    homeassistant.helpers.update_coordinator = update_coordinator
    sys.modules["homeassistant.helpers.update_coordinator"] = update_coordinator

    return homeassistant
