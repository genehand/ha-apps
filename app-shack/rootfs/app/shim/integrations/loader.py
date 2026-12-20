"""Integration Loader for Home Assistant Shim.

Dynamically loads and runs HACS integrations with import patching.
"""

import fnmatch
import sys
import asyncio
import importlib
import importlib.util
from pathlib import Path
from typing import Any, Dict, List, Optional, Callable

from ..exception_messages import (
    async_load_exception_translations,
    clear_exception_translations,
    exception_message,
)
from ..entity_translations import (
    async_load_entity_translations,
    clear_entity_translations,
)
from ..logging import get_logger, set_current_integration
from ..hass import HomeAssistant
from ..models import ConfigEntry, _slugify_name
from ..config_entries import (
    AbortFlow,
    abort_result_from_flow_error,
    apply_step_id_fallback,
    strip_hidden_fields,
)
from ..entity import (
    EntityRegistry,
    _async_lookup_registry_device,
    async_get_entity_platform,
    register_entity_device,
)
from ..import_patch import setup_import_patching
from ..options_map import patch_select_descriptions
from .manager import IntegrationManager, IntegrationInfo

_LOGGER = get_logger(__name__)

# HA's cap for the SETUP_RETRY backoff (homeassistant/config_entries.py).
SETUP_RETRY_MAX_WAIT = 600
# HA 2026.11: a config entry can ask for a longer delay via
# ``ConfigEntryNotReady(retry_after=...)``. The backoff stays the floor, this is
# the ceiling (one day).
SETUP_RETRY_AFTER_MAX_WAIT = 86400


class IntegrationLoader:
    """Loads and manages running integrations."""

    def __init__(self, hass: HomeAssistant, integration_manager: IntegrationManager):
        self._hass = hass
        self._integration_manager = integration_manager
        self._loaded_integrations: Dict[str, Any] = {}  # domain -> module
        self._entities: Dict[str, List] = {}  # domain -> [entities]

        # Setup import patching
        self._patcher = setup_import_patching(hass)
        self._patcher.patch()

        # Setup entity registry
        self._entity_registry = EntityRegistry()
        self._entity_registry.setup(hass)

        # Track reload button entities by entry_id for targeted cleanup
        self._reload_buttons: Dict[str, Any] = {}

    async def load_integration(self, domain: str) -> bool:
        """Load an integration module.

        Args:
            domain: The domain of the integration (from manifest, e.g., 'dyson_local')
        """
        # Check if already loaded
        if domain in self._loaded_integrations:
            _LOGGER.debug(f"Integration {domain} already loaded")
            return True

        info = self._integration_manager.get_integration(domain)
        if not info:
            _LOGGER.error(f"Integration {domain} not found")
            return False

        integration_path = self._integration_manager.get_integration_path(domain)
        if not integration_path:
            _LOGGER.error(f"Integration {domain} files not found")
            return False

        # custom_components is the parent directory of the integration
        custom_components_path = integration_path.parent

        try:
            set_current_integration(domain)
            _LOGGER.debug(f"Loading integration {domain}")

            # Ensure persistent packages are in sys.path (for container mode)
            # This needs to happen before importing the integration
            persistent_path = None
            if (
                hasattr(self._integration_manager, "_persistent_packages_dir")
                and self._integration_manager._persistent_packages_dir
            ):
                persistent_path = str(
                    self._integration_manager._persistent_packages_dir
                )

            if persistent_path:
                # Cache invalidation is needed to ensure newly installed packages
                # (installed after manager init) are discoverable when loading
                importlib.invalidate_caches()
                _LOGGER.debug(f"Invalidated import cache for {domain}")

            # Check for __init__.py
            init_file = custom_components_path / "__init__.py"
            if not init_file.exists():
                await asyncio.to_thread(
                    init_file.write_text, "# custom_components package\n"
                )
                _LOGGER.info(f"Created {init_file}")

            # Add the PARENT of custom_components to Python path
            # so we can import 'custom_components.domain'
            parent_path = custom_components_path.parent
            if str(parent_path) not in sys.path:
                sys.path.insert(0, str(parent_path))
                # Invalidate import cache since we added a new path
                importlib.invalidate_caches()
                _LOGGER.debug(f"Added {parent_path} to sys.path")

            # Reaching this import means no module of this domain is live (see
            # unload_integration), so the previous generation is gone and the
            # singleton it parked in hass.data must go with it.
            self._drop_domain_data(domain)

            # Import the integration
            _LOGGER.debug(
                f"Importing custom_components.{domain} from path: {custom_components_path}"
            )
            module = await asyncio.to_thread(
                importlib.import_module, f"custom_components.{domain}"
            )
            self._loaded_integrations[domain] = module

            # Patch select descriptions to add options_map for display value translation
            # Pass the integration path so we can load translations
            await asyncio.to_thread(
                patch_select_descriptions, domain, module, integration_path
            )

            _LOGGER.debug(f"Successfully loaded integration {domain}")
            return True

        except Exception as e:
            _LOGGER.error(f"Failed to load integration {domain}: {e}")
            # Log additional diagnostic information
            _LOGGER.debug(f"sys.path at time of error: {sys.path}")
            if persistent_path:
                _LOGGER.debug(f"Expected persistent packages path: {persistent_path}")
                if Path(persistent_path).exists():
                    # List some packages to verify they exist
                    try:
                        packages = await asyncio.to_thread(
                            lambda: list(Path(persistent_path).iterdir())[:10]
                        )
                        _LOGGER.debug(
                            f"Packages in persistent path: {[p.name for p in packages]}"
                        )
                    except Exception as list_e:
                        _LOGGER.debug(f"Could not list persistent packages: {list_e}")
                else:
                    _LOGGER.warning(
                        f"Persistent packages path does not exist: {persistent_path}"
                    )
            return False
        finally:
            set_current_integration(None)

    async def setup_integration(self, entry: ConfigEntry) -> bool:
        """Setup an integration with a config entry."""
        from homeassistant.exceptions import (
            ConfigEntryAuthFailed,
            ConfigEntryError,
            ConfigEntryNotReady,
        )

        domain = entry.domain

        # Load the integration first
        if not await self.load_integration(domain):
            return False

        try:
            set_current_integration(domain)
            _LOGGER.debug(f"Setting up {domain} with entry {entry.entry_id}")

            module = self._loaded_integrations[domain]

            # Preload exception translations off the event loop, like HA's
            # ``async_load_integrations`` before component setup, so error
            # paths reading ``str(err)`` only hit the cache.
            await async_load_exception_translations(domain)
            # Entity names resolve from the same file (translation_key +
            # translation_placeholders); preload them before platforms create
            # entities.
            await async_load_entity_translations(domain)

            # Call async_setup first (initializes hass.data[domain] and global state)
            if hasattr(module, "async_setup"):
                _LOGGER.debug(f"Calling async_setup for {domain}")
                setup_result = await module.async_setup(self._hass, {})
                if not setup_result:
                    _LOGGER.warning(f"Integration {domain} async_setup returned False")

            # Check for async_setup_entry
            if not hasattr(module, "async_setup_entry"):
                _LOGGER.error(f"Integration {domain} missing async_setup_entry")
                return False

            # Check for entry migration - only call if entry version is outdated
            if hasattr(module, "async_migrate_entry"):
                try:
                    # Get the target version from the integration's config flow
                    target_version = None
                    try:
                        config_flow_module = await asyncio.to_thread(
                            importlib.import_module,
                            f"custom_components.{domain}.config_flow",
                        )
                        # Common attribute names for config entry version (module level)
                        for attr_name in ("VERSION", "ENTRIES_VERSION"):
                            if hasattr(config_flow_module, attr_name):
                                target_version = getattr(config_flow_module, attr_name)
                                break
                        # Otherwise the flow handler's own VERSION (HA reads the
                        # registered handler, not the ConfigFlow base class —
                        # reading the base would always yield 1 and skip every
                        # migration).
                        if target_version is None:
                            config_flow_class = await self._get_config_flow_class(
                                domain
                            )
                            if config_flow_class is not None:
                                target_version = getattr(
                                    config_flow_class, "VERSION", None
                                )
                    except ImportError:
                        pass

                    # Only migrate if entry version is less than target version
                    if target_version is not None and entry.version >= target_version:
                        _LOGGER.debug(
                            f"Skipping migration for {domain}: entry version {entry.version} >= target {target_version}"
                        )
                    else:
                        migrate_result = await module.async_migrate_entry(
                            self._hass, entry
                        )
                        _LOGGER.debug(
                            f"Migration result for {domain}: {migrate_result}"
                        )
                        # HA 2026.11: migrations return None, they no longer
                        # return a boolean. False still means failure for custom
                        # integrations (which core turns into a ConfigEntryError).
                        # Treating None as failure would re-run the migration on
                        # every start and never persist the new version.
                        if migrate_result is False:
                            _LOGGER.error(
                                f"Migration of {domain} config entry "
                                f"{entry.entry_id} failed"
                            )
                            entry.state = "migration_error"
                            await entry._run_unload_callbacks(self._hass)
                            return False
                        await self._save_updated_config_entry(entry)
                        _LOGGER.debug(
                            f"Saved migrated config entry {entry.entry_id} with version {entry.version}"
                        )
                except Exception as e:
                    from homeassistant.exceptions import ConfigEntryError

                    if isinstance(e, ConfigEntryError):
                        # HA 2026.11: a migration raises instead of returning
                        # False; the entry must not be set up half-migrated.
                        _LOGGER.error(
                            f"Migration of {domain} entry {entry.entry_id} "
                            f"failed: {e}"
                        )
                        entry.state = "migration_error"
                        await entry._run_unload_callbacks(self._hass)
                        return False
                    _LOGGER.warning(f"Migration check for {domain} raised: {e}")

            # Call setup with config entry context variable set
            # This allows DataUpdateCoordinator to auto-detect the config entry
            from homeassistant.config_entries import current_entry

            token = current_entry.set(entry)
            try:
                _LOGGER.debug(
                    f"Calling async_setup_entry for {domain} with entry {entry.entry_id}"
                )
                result = await module.async_setup_entry(self._hass, entry)
                _LOGGER.debug(f"async_setup_entry for {domain} returned: {result}")
            except ConfigEntryAuthFailed as e:
                # The credentials are dead: only the user can fix this. Start a
                # reauth flow so the failure is actionable instead of a silent
                # setup_error (HA error handling parity).
                _LOGGER.warning(
                    f"Config entry '{entry.title}' for {domain} integration "
                    f"could not authenticate: {exception_message(e) or 'no reason given'}"
                )
                entry.state = "setup_error"
                await entry._run_unload_callbacks(self._hass)
                entry.async_start_reauth(self._hass)
                return False
            except ConfigEntryNotReady as e:
                # Transient: HA sets SETUP_RETRY and retries with capped
                # exponential backoff, it does not fail the entry.
                self._async_schedule_setup_retry(entry, e)
                return False
            except ConfigEntryError as e:
                _LOGGER.exception(
                    f"Error setting up entry {entry.title} for {domain}: {e}"
                )
                entry.state = "setup_error"
                await entry._run_unload_callbacks(self._hass)
                return False
            except Exception as e:
                import traceback

                # Handle 503 Service Unavailable errors gracefully
                # Check for: aiohttp.client_exceptions.ContentTypeError: 503
                if "ContentTypeError" in str(e.__class__.__name__) and "503" in str(e):
                    _LOGGER.warning(
                        f"Integration {domain}: Service returned 503 Service Unavailable. "
                        f"The upstream service is temporarily unavailable. Will retry later."
                    )
                    _LOGGER.debug(f"503 error details: {e}")
                else:
                    _LOGGER.error(f"Error during async_setup_entry for {domain}: {e}")

                _LOGGER.debug(f"async_setup_entry traceback:\n{traceback.format_exc()}")
                result = False
            finally:
                current_entry.reset(token)

            # HA 2026.11: async_setup_entry returns None on success (it raises a
            # ConfigEntry* exception on failure). Custom integrations may still
            # return a boolean, so only an explicit False is a failure — reading
            # the value for truthiness would reject every migrated integration.
            if result is False:
                _LOGGER.error(
                    f"Integration {domain} async_setup_entry returned False; "
                    "raise ConfigEntryNotReady or ConfigEntryError instead"
                )
                entry.state = "setup_error"
                await entry._run_unload_callbacks(self._hass)
                return False

            if result is None:
                _LOGGER.debug(f"Successfully setup {domain} (returned None)")
            else:
                _LOGGER.debug(f"Successfully setup {domain} (returned {result!r})")

            entry.state = "loaded"
            entry._retry_count = 0
            cancel_retry = getattr(entry, "_cancel_retry_setup", None)
            if cancel_retry is not None:
                cancel_retry()
                entry._cancel_retry_setup = None

            # Create a reload button entity for this entry so users
            # can trigger a reload from Home Assistant (MQTT button press)
            await self._create_reload_button(entry)

            return True

        except Exception as e:
            import traceback

            _LOGGER.error(f"Failed to setup integration {domain}: {e}")
            _LOGGER.debug(f"Setup error traceback:\n{traceback.format_exc()}")
            entry.state = "setup_error"
            await entry._run_unload_callbacks(self._hass)
            return False
        finally:
            set_current_integration(None)

    def _async_schedule_setup_retry(
        self, entry: ConfigEntry, err: Exception
    ) -> None:
        """Set SETUP_RETRY and retry setup with capped exponential backoff.

        Mirrors HA: ``ConfigEntryNotReady`` is transient, so the entry is not
        failed; it is retried after ``min(2**tries * 5, 600)`` seconds. Without
        this, an integration that raises the documented exception (the pattern
        that replaced ``return False``) would sit in setup_error until the user
        reloads it by hand.
        """
        from homeassistant.helpers.event import async_call_later

        tries = getattr(entry, "_retry_count", 0) + 1
        wait_time = min(2 ** (tries - 1) * 5, SETUP_RETRY_MAX_WAIT)
        # HA 2026.11: ``ConfigEntryNotReady(retry_after=...)`` asks for at least
        # that long; the backoff stays the floor, so a delay that already passed
        # does not retry immediately.
        retry_after = getattr(err, "retry_after", None)
        if retry_after is not None:
            wait_time = max(
                wait_time, min(retry_after, SETUP_RETRY_AFTER_MAX_WAIT)
            )
        entry._retry_count = tries
        entry.state = "setup_retry"
        _LOGGER.info(
            f"Config entry '{entry.title}' for {entry.domain} integration not "
            f"ready yet: {exception_message(err) or 'no reason given'}; "
            f"retrying in {wait_time} seconds"
        )

        cancel_retry = getattr(entry, "_cancel_retry_setup", None)
        if cancel_retry is not None:
            cancel_retry()

        async def _retry() -> None:
            entry._cancel_retry_setup = None
            # A manual reload/unload or a successful setup in the meantime wins
            # over the retry. The module stays in _loaded_integrations after a
            # failed setup, so that mapping cannot be used as a guard here.
            if entry.state != "setup_retry":
                return
            if self._hass.config_entries.async_get_entry(entry.entry_id) is None:
                return
            await self.setup_integration(entry)

        entry._cancel_retry_setup = async_call_later(
            self._hass, wait_time, _retry
        )

    @staticmethod
    def _entry_was_set_up(entry: ConfigEntry) -> bool:
        """Return True if the integration's setup ran for this entry.

        HA's ``ConfigEntry.async_unload`` returns early unless the state is
        ``LOADED``. A ``not_loaded``/``setup_retry``/``setup_error`` entry has no
        instance, so there is nothing for ``async_unload_entry`` to tear down —
        and integrations dereference ``entry.runtime_data`` that setup never
        populated.
        """
        return getattr(entry, "state", None) == "loaded"

    async def unload_integration(
        self, entry: ConfigEntry, cleanup_mqtt: bool = True
    ) -> bool:
        """Unload an integration.

        Args:
            entry: The config entry to unload.
            cleanup_mqtt: Whether to clean up MQTT topics. Set to False during
                         server shutdown to preserve topics for reconnection.
        """
        domain = entry.domain
        module = self._loaded_integrations.get(domain)

        if module is None:
            return True

        try:
            set_current_integration(domain)
            _LOGGER.debug(f"Unloading {domain} (cleanup_mqtt={cleanup_mqtt})")

            # Entries of one domain share this module *and* the singleton it
            # built in ``hass.data[domain]``. Both are generation-scoped: they
            # may only be discarded once the last entry of the domain is down,
            # or the survivors keep running objects of a generation that no
            # longer exists (meross_lan: a stale ``Device`` built by 5.8.0 is
            # read through 6.0.0's ``device.profile``).
            siblings_stay_loaded = self._domain_has_loaded_entries(
                domain, exclude=entry
            )

            # A pending setup retry must not resurrect the integration after
            # a manual unload/reload.
            cancel_retry = getattr(entry, "_cancel_retry_setup", None)
            if cancel_retry is not None:
                cancel_retry()
                entry._cancel_retry_setup = None

            # Abort any in-progress reauth flows for this entry so stale
            # flows (and their persistent notifications) are cleaned up
            self._abort_reauth_flows(entry)

            # Set shutdown flag on hass so async_forward_entry_unload knows
            # not to clean up MQTT topics during server shutdown
            if not cleanup_mqtt:
                self._hass._shim_shutdown_in_progress = True
                _LOGGER.debug("Set _shim_shutdown_in_progress flag on hass")

            # Check for async_unload_entry. A raising unload_entry must not skip
            # the rest of the teardown: the caller (install_and_reload) goes on
            # to set the entry up again, and anything left running here becomes a
            # duplicate instance next to the new one.
            #
            # Only an entry that was actually set up has an instance to tear
            # down. HA never calls the hook otherwise (``ConfigEntry.async_unload``
            # returns early unless the state is LOADED), and integrations
            # dereference ``entry.runtime_data`` that setup never populated:
            # nest_protect aborts with "'NoneType' object has no attribute
            # 'subscription_task'" when a never-loaded entry is deleted.
            if not self._entry_was_set_up(entry):
                _LOGGER.debug(
                    "Skipping async_unload_entry for %s entry %s: state is %s, "
                    "the integration was never set up for it",
                    domain,
                    entry.entry_id,
                    getattr(entry, "state", None),
                )
            elif hasattr(module, "async_unload_entry"):
                try:
                    result = await module.async_unload_entry(self._hass, entry)
                except Exception as e:
                    import traceback

                    _LOGGER.error(f"async_unload_entry failed for {domain}: {e}")
                    _LOGGER.debug(
                        f"async_unload_entry traceback:\n{traceback.format_exc()}"
                    )
                else:
                    # HA 2026.11: unload returns None; only an explicit False
                    # is a failed unload (custom integrations may still return
                    # a boolean).
                    if result is False:
                        _LOGGER.warning(
                            f"Integration {domain} async_unload_entry returned "
                            "False; raise ConfigEntryError instead"
                        )

            # Clear shutdown flag
            if hasattr(self._hass, "_shim_shutdown_in_progress"):
                delattr(self._hass, "_shim_shutdown_in_progress")
                _LOGGER.debug("Cleared _shim_shutdown_in_progress flag from hass")

            # Force shutdown any remaining coordinators for this domain
            # This handles integrations that don't properly clean up coordinators
            try:
                from homeassistant.helpers.update_coordinator import (
                    _shutdown_coordinators_for_domain,
                )

                _shutdown_coordinators_for_domain(domain)
            except ImportError:
                pass

            # Remove the entities this entry created (this includes its reload
            # button, which carries integration_domain + config_entry_id). When
            # sibling entries stay loaded their entities belong to them, and
            # nothing in this unload would recreate them.
            await self._remove_domain_entities(
                domain,
                cleanup_mqtt=cleanup_mqtt,
                entry_id=entry.entry_id if siblings_stay_loaded else None,
            )

            # Clean up reload button tracking for this entry
            self._remove_reload_button(entry.entry_id)

            # Run callbacks registered via entry.async_on_unload(). Home
            # Assistant does this as part of entry unload; without it the
            # integration never gets to close sockets or cancel the tasks it
            # created, and a reload leaves the old instance running next to
            # the new one (localtuya: two TCP clients fighting over one device,
            # which the device answers with ECONNRESET every RECONNECT_INTERVAL).
            await entry._run_unload_callbacks(self._hass)

            # Call async_unload for global cleanup if no other entry is set up
            if not siblings_stay_loaded and hasattr(module, "async_unload"):
                _LOGGER.debug(f"Calling async_unload for {domain}")
                await module.async_unload(self._hass)

            entry.state = "not_loaded"

            if siblings_stay_loaded:
                _LOGGER.debug(
                    f"Keeping {domain} modules loaded: other entries are still set up"
                )
            else:
                # Last entry down: drop the module generation so the next setup
                # re-reads the files on disk (and, via load_integration, the
                # hass.data singleton the old modules left behind).
                self._loaded_integrations.pop(domain, None)
                self._cleanup_sys_modules(domain)

            _LOGGER.debug(f"Successfully unloaded {domain}")
            return True

        except Exception as e:
            import traceback

            _LOGGER.error(f"Failed to unload integration {domain}: {e}")
            _LOGGER.debug(f"Unload error traceback:\n{traceback.format_exc()}")
            return False
        finally:
            set_current_integration(None)

    def _domain_has_loaded_entries(
        self, domain: str, exclude: Optional[ConfigEntry] = None
    ) -> bool:
        """Return True while any entry of ``domain`` is still set up."""
        return any(
            other is not exclude and self._entry_was_set_up(other)
            for other in self._hass.config_entries.async_entries(domain)
        )

    def _drop_domain_data(self, domain: str) -> None:
        """Drop the singleton an integration cached in ``hass.data[domain]``.

        Called only when a new module generation is imported. Home Assistant
        keeps ``hass.data[domain]`` across an entry reload, but it never
        re-imports the modules in-process: doing one without the other hands
        the new classes instances built by the old ones (meross_lan 6.0.0
        renamed ``Device._profile`` to ``Device.profile``, so the ``Device``
        left in the 5.8.0 ``ComponentApi`` made ``MQTTProfile.link`` raise
        ``'Device' object has no attribute 'profile'`` after an in-app update).
        A HA update restarts the process; this reproduces that for its state.
        """
        if self._hass.data.pop(domain, None) is not None:
            _LOGGER.debug(
                f"Dropped hass.data['{domain}'] left by the previous module generation"
            )
        # A re-import may point at freshly installed translations.
        clear_exception_translations(domain)
        clear_entity_translations(domain)

    async def _remove_domain_entities(
        self,
        domain: str,
        cleanup_mqtt: bool = True,
        entry_id: Optional[str] = None,
    ) -> None:
        """Remove entities for an integration domain.

        Args:
            domain: The integration domain to remove entities for.
            cleanup_mqtt: Whether to clean up MQTT topics.
            entry_id: When set, only entities owned by that config entry are
                     removed. Used when the domain's other entries stay loaded.
        """
        entities_to_remove = []
        total_entities = sum(len(entities) for entities in self._entities.values())
        _LOGGER.debug(
            f"_remove_domain_entities: domain={domain}, entry_id={entry_id}, "
            f"total entities tracked={total_entities}, cleanup_mqtt={cleanup_mqtt}"
        )

        for platform_domain, entities in list(self._entities.items()):
            for entity in list(entities):
                entity_domain = getattr(entity, "integration_domain", None)
                if entity_domain != domain:
                    continue
                if entry_id is not None and (
                    getattr(entity, "_attr_config_entry_id", None) != entry_id
                ):
                    continue
                entities_to_remove.append((platform_domain, entity))

        _LOGGER.debug(
            f"Found {len(entities_to_remove)} entities to remove for domain {domain}"
        )

        for platform_domain, entity in entities_to_remove:
            try:
                await entity.async_remove(cleanup_mqtt=cleanup_mqtt)
                self._entities[platform_domain].remove(entity)
            except Exception as e:
                _LOGGER.warning(f"Error removing entity {entity.entity_id}: {e}")

        # Clean up empty platform lists
        for platform_domain in list(self._entities.keys()):
            if not self._entities[platform_domain]:
                del self._entities[platform_domain]

    async def _remove_platform_entities(
        self, domain: str, platform: str, cleanup_mqtt: bool = True
    ) -> bool:
        """Remove all entities for a specific platform of an integration domain.

        Args:
            domain: The integration domain (e.g., "moonraker").
            platform: The platform domain (e.g., "sensor", "light").
            cleanup_mqtt: Whether to clean up MQTT topics.

        Returns:
            True if any entities were removed, False otherwise.
        """
        platform_key = f"{domain}.{platform}"
        entities_to_remove = []

        # Check both the platform key and the raw platform name
        for platform_domain, entities in list(self._entities.items()):
            for entity in list(entities):
                entity_domain = getattr(entity, "integration_domain", None)
                if entity_domain == domain and platform_domain == platform:
                    entities_to_remove.append((platform_domain, entity))

        if not entities_to_remove:
            _LOGGER.debug(f"No {platform} entities found for {domain}")
            return True

        _LOGGER.info(
            f"Removing {len(entities_to_remove)} {platform} entities for {domain}"
        )

        for platform_domain, entity in entities_to_remove:
            try:
                await entity.async_remove(cleanup_mqtt=cleanup_mqtt)
                self._entities[platform_domain].remove(entity)
            except Exception as e:
                _LOGGER.warning(f"Error removing entity {entity.entity_id}: {e}")

        # Clean up empty platform lists
        for platform_domain in list(self._entities.keys()):
            if not self._entities[platform_domain]:
                del self._entities[platform_domain]

        return True

    async def _register_internal_entity(self, entity, platform: str) -> None:
        """Register an entity created internally (not by an integration).

        Handles entity_id generation, loader registration, entity registry,
        MQTT discovery, and state publishing — all steps normally done
        by async_forward_entry_setups for integration-created entities.

        Args:
            entity: The entity instance (must have unique_id, name, etc. set).
            platform: The platform domain (e.g., 'button').
        """
        # Generate entity_id if not set
        if not entity.entity_id:
            unique_id = getattr(entity, "unique_id", None) or str(id(entity))
            entity.entity_id = f"{platform}.{_slugify_name(unique_id)}"

        # Register with loader
        self.register_entity(platform, entity)

        # Set up entity in hass
        entity.hass = self._hass

        # Hand the entity its platform before async_added_to_hass (HA parity):
        # integrations read self.platform.config_entry from instance methods.
        config_entry_id = getattr(entity, "_attr_config_entry_id", None)
        config_entry = (
            self._hass.config_entries.async_get_entry(config_entry_id)
            if config_entry_id
            else None
        )
        entity.add_to_platform_start(
            self._hass,
            async_get_entity_platform(self._hass, platform, config_entry),
            None,
        )

        # HA's lifecycle: the prepare hook runs on every add attempt, before
        # the registry entry is processed. Raising aborts this add.
        prepare = getattr(entity, "async_prepare_to_add_to_hass", None)
        if callable(prepare):
            await prepare()

        # Register the entity's device before async_added_to_hass (HA parity);
        # the reload button's device_info may be inherited from a platform
        # entity of the same integration, in which case this matches that row.
        register_entity_device(
            self._hass, entity, getattr(entity, "_attr_config_entry_id", None)
        )

        # Add to entity registry
        registry = EntityRegistry()
        registry.setup(self._hass)
        registry.register(entity)

        await entity.async_added_to_hass()

        # Publish MQTT discovery and initial state
        if hasattr(entity, "_publish_mqtt_discovery"):
            await entity._publish_mqtt_discovery()
        entity.async_write_ha_state()

        _LOGGER.debug(
            "Registered internal entity %s (%s)",
            entity.entity_id,
            type(entity).__name__,
        )

    async def _create_reload_button(self, entry: ConfigEntry) -> None:
        """Create and register a reload button entity for a config entry.

        The button appears as a ButtonEntity with device_class='restart'
        in HA's MQTT discovery, allowing users to reload the integration
        from the HA UI.

        Args:
            entry: The config entry to create a reload button for.
        """
        # Avoid creating duplicate reload buttons
        if entry.entry_id in self._reload_buttons:
            _LOGGER.debug(
                "Reload button already exists for entry %s, skipping",
                entry.entry_id,
            )
            return

        # Lazy imports to avoid circular import at module load time
        # (shim.platforms.__init__ triggers homeassistant imports)
        from ..platforms.button import ButtonEntity, ButtonDeviceClass

        class _ReloadButtonEntity(ButtonEntity):
            """A button that reloads a specific integration config entry."""

            def __init__(
                self,
                _loader: "IntegrationLoader",
                _entry: ConfigEntry,
                _device_info: Optional[dict] = None,
            ):
                super().__init__()
                self._loader = _loader
                self._entry = _entry
                self._attr_unique_id = f"reload_{_entry.entry_id}"
                self._attr_name = f"Reload {_entry.title or _entry.domain}"
                self._attr_device_class = ButtonDeviceClass.RESTART
                self._attr_entity_category = "config"
                self._attr_integration_domain = _entry.domain
                self._attr_config_entry_id = _entry.entry_id
                self._attr_device_info = _device_info or {
                    "identifiers": {("shack", _entry.domain)},
                    "name": f"Shack - {_entry.title or _entry.domain}",
                    "manufacturer": "Shack",
                    "model": "Integration",
                }

            async def async_press(self) -> None:
                """Press the reload button — reloads the integration config entry."""
                _LOGGER.debug(
                    "Reload button pressed for %s entry %s",
                    self._entry.domain,
                    self._entry.entry_id,
                )
                await self._loader.reload_config_entry(self._entry)

        # Build device_info from the integration's entities if available,
        # otherwise use a generic Shack device
        device_info = self._get_reload_button_device_info(entry)

        button = _ReloadButtonEntity(self, entry, _device_info=device_info)
        await self._register_internal_entity(button, "button")
        self._reload_buttons[entry.entry_id] = button

        _LOGGER.debug(
            "Created reload button for %s entry %s",
            entry.domain,
            entry.entry_id,
        )

    def _remove_reload_button(self, entry_id: str) -> None:
        """Remove the reload button entity for a config entry.

        The button is cleaned up automatically by _remove_domain_entities
        during unload, so this just removes the tracking reference.

        Args:
            entry_id: The config entry ID to remove the button for.
        """
        if entry_id in self._reload_buttons:
            del self._reload_buttons[entry_id]
            _LOGGER.debug("Removed reload button tracking for entry %s", entry_id)

    def _get_reload_button_device_info(
        self, entry: ConfigEntry
    ) -> Dict[str, Any]:
        """Build device info for a reload button entity.

        Reuses the device_info of an entity of this integration, so the reload
        button appears on the same device as the integration's entities. A
        *root* device is preferred over a child one: integrations model a plug with
        outlets (meross_lan's per-channel devices) or a hub with sub-devices, and
        a per-entry control on "<plug> Channel 1" is both surprising and easy to
        miss - the first entity found used to win that race.

        Args:
            entry: The config entry.

        Returns:
            A device_info dict suitable for MQTT discovery.
        """
        # Try to find an entity from this integration to inherit its device
        inherited: Any = None
        for platform_domain, entities in self._entities.items():
            for entity in entities:
                if getattr(entity, "_attr_config_entry_id", None) != entry.entry_id:
                    continue
                entity_device = getattr(entity, "device_info", None)
                if not entity_device:
                    continue
                if not self._is_child_device_info(entity_device, entry):
                    return entity_device
                inherited = inherited or entity_device

        if inherited is not None:
            return inherited

        # Fallback: create a Shack-managed device for this integration
        return {
            "identifiers": {("shack", entry.domain)},
            "name": f"Shack - {entry.title or entry.domain}",
            "manufacturer": "Shack",
            "model": "Integration",
        }

    def _is_child_device_info(self, device_info: Any, entry: ConfigEntry) -> bool:
        """Return whether ``device_info`` belongs to a child (parent-linked) device.

        Either form counts: the deprecated ``via_device`` tuple the
        ``device_info`` itself carries (works even before the parent row exists,
        which is why the entity order must not matter) and the resolved
        ``via_device_id`` on the registry row. Read-only probe - the row is already
        registered by the time the reload button is created, and an unknown row
        simply means "not a child".
        """
        getter = (
            (lambda key: device_info.get(key))
            if isinstance(device_info, dict)
            else (lambda key: getattr(device_info, key, None))
        )
        if isinstance(getter("via_device"), (tuple, list)):
            return True

        try:
            from homeassistant.helpers import device_registry as dr

            row = _async_lookup_registry_device(
                dr.async_get(self._hass), getter("identifiers"), entry.entry_id
            )
        except Exception:  # pragma: no cover - defensive, see docstring
            return False
        if row is None:
            return False
        return bool(
            getattr(row, "via_device_id", None)
            or isinstance(getattr(row, "via_device", None), (tuple, list))
        )

    def reset_domain(self, domain: str) -> None:
        """Throw away everything the shim holds for ``domain`` in-process.

        Used by the install/update path once the new files are on disk: the
        entries are about to be set up again and must neither import the old
        modules nor find the previous generation's ``hass.data[domain]``
        singleton. Unloading the entries already does this, but only for a
        domain that was actually loaded — a domain whose setup failed after it
        cached state, or whose unload hook raised, would otherwise keep serving
        the old generation after the version changed.
        """
        self._loaded_integrations.pop(domain, None)
        self._cleanup_sys_modules(domain)
        self._drop_domain_data(domain)

    def _cleanup_sys_modules(self, domain: str) -> None:
        """Remove all cached modules for an integration domain from sys.modules.

        This ensures that subsequent importlib.import_module() calls will
        re-read the code from disk instead of returning the stale cached
        module. Must be called AFTER the integration is fully unloaded
        (entities removed, async_unload_entry called, etc.) since those
        operations still need the module reference.
        """
        prefix = f"custom_components.{domain}"
        keys_to_remove = [
            key
            for key in sys.modules
            if key == prefix or key.startswith(f"{prefix}.")
        ]
        for key in keys_to_remove:
            del sys.modules[key]
        if keys_to_remove:
            importlib.invalidate_caches()
            _LOGGER.debug(
                "Cleaned up %d cached module(s) for %s from sys.modules",
                len(keys_to_remove),
                domain,
            )

    def _abort_reauth_flows(self, entry: ConfigEntry) -> None:
        """Abort any in-progress reauth flows for a config entry.

        Mirrors HA's _abort_reauth_flows which is called when an entry is
        removed or reloaded. Each aborted flow also dismisses the
        corresponding persistent notification (see FlowManager.async_abort).
        """
        from ..config_entries import SOURCE_REAUTH

        for flow_data in self._hass.config_entries.flow.async_progress_by_handler(
            entry.domain,
            match_context={"entry_id": entry.entry_id, "source": SOURCE_REAUTH},
        ):
            flow_id = flow_data.get("flow_id")
            if flow_id:
                self._hass.config_entries.flow.async_abort(flow_id)

    async def remove_config_entry(self, entry: ConfigEntry) -> bool:
        """Remove a specific config entry and its entities."""
        domain = entry.domain

        try:
            set_current_integration(domain)
            _LOGGER.info(f"Removing config entry {entry.entry_id} for {domain}")

            # Unload the entry first. Keep the module reference: unloading pops
            # it from ``_loaded_integrations`` (and its modules from
            # ``sys.modules``), but ``async_remove_entry`` still needs it.
            module = self._loaded_integrations.get(domain)
            await self.unload_integration(entry)

            # Remove the config entry from storage
            await self._hass.config_entries.async_remove(entry.entry_id)

            # HA calls ``async_remove_entry`` after the entry is gone, so the
            # integration can clean up what it persisted for it (nest_protect
            # deletes its stored Google session). Nothing did this before, so
            # those files outlived the entry they belonged to.
            await self._async_call_remove_entry(module, entry)

            _LOGGER.info(f"Successfully removed config entry {entry.entry_id}")
            return True

        except Exception as e:
            _LOGGER.error(f"Failed to remove config entry {entry.entry_id}: {e}")
            return False
        finally:
            set_current_integration(None)

    async def _async_call_remove_entry(self, module, entry: ConfigEntry) -> None:
        """Call the integration's ``async_remove_entry`` hook.

        Mirrors ``ConfigEntry.async_remove``: ignored-source entries are skipped
        and a raising hook is logged without failing the removal (the entry is
        already gone from storage at this point).
        """
        from ..config_entries import SOURCE_IGNORE

        if module is None or entry.source == SOURCE_IGNORE:
            return

        hook = getattr(module, "async_remove_entry", None)
        if hook is None:
            return

        try:
            await hook(self._hass, entry)
        except Exception as e:  # noqa: BLE001
            import traceback

            _LOGGER.error(
                f"async_remove_entry failed for {entry.domain} entry "
                f"{entry.entry_id}: {e}"
            )
            _LOGGER.debug(
                f"async_remove_entry traceback:\n{traceback.format_exc()}"
            )

    def get_entities(
        self, domain: Optional[str] = None, integration_domain: Optional[str] = None
    ) -> List:
        """Get all entities or entities for a specific domain.

        Args:
            domain: Platform domain (e.g., 'fan', 'sensor') for MQTT routing
            integration_domain: Integration domain (e.g., 'dyson_local') for web UI filtering
        """
        if integration_domain:
            # Filter by integration domain across all platform domains
            all_entities = []
            for entities in self._entities.values():
                for entity in entities:
                    if (
                        hasattr(entity, "integration_domain")
                        and entity.integration_domain == integration_domain
                    ):
                        all_entities.append(entity)
            return all_entities

        if domain:
            return self._entities.get(domain, [])

        all_entities = []
        for entities in self._entities.values():
            all_entities.extend(entities)
        return all_entities

    def get_loaded_integrations(self) -> List[str]:
        """Get list of loaded integration domains."""
        return list(self._loaded_integrations.keys())

    @staticmethod
    def validate_entity_filters(patterns: list[str]) -> tuple[bool, Optional[str]]:
        """Validate a list of entity filter patterns.

        Args:
            patterns: List of glob patterns to validate.

        Returns:
            Tuple of (is_valid, error_message). is_valid is True if all patterns
            are valid, False otherwise. error_message contains the first error.
        """
        for pattern in patterns:
            # Check for invalid glob characters or patterns
            try:
                # Test compile the pattern
                fnmatch.translate(pattern)
            except Exception as e:
                return False, f"Invalid pattern '{pattern}': {str(e)}"

            # Check for common mistakes
            if not pattern.strip():
                return False, "Empty pattern not allowed"

            # Check pattern doesn't have invalid characters that could cause issues
            # Allow standard glob chars: * ? [] ! (escaping with \ is not standard fnmatch)
            invalid_chars = set()
            for char in pattern:
                if ord(char) < 32:  # Control characters
                    invalid_chars.add(repr(char))

            if invalid_chars:
                return (
                    False,
                    f"Pattern '{pattern}' contains invalid characters: {', '.join(invalid_chars)}",
                )

        return True, None

    def register_entity(self, domain: str, entity) -> bool:
        """Register an entity created by an integration.

        Args:
            domain: The platform domain (e.g., 'sensor', 'switch').
            entity: The entity object to register.

        Returns:
            True if entity was registered, False if it was filtered out or duplicate.
        """
        # Check if entity should be filtered
        integration_domain = getattr(entity, "integration_domain", None)
        if integration_domain and entity.entity_id:
            # Find the config entry for this entity
            entries = self._hass.config_entries.async_entries(integration_domain)
            for entry in entries:
                # Get entity name for name-based filtering
                entity_name = getattr(entity, "name", None) or getattr(
                    entity, "_attr_name", None
                )
                if entry.entity_matches_filter(entity.entity_id, entity_name):
                    _LOGGER.debug(
                        f"Entity {entity.entity_id} matches filter for entry {entry.entry_id}, skipping registration"
                    )
                    return False

        # Check for duplicates based on MQTT-safe entity ID
        # Different entity_ids can map to the same MQTT topic (e.g., firmware_restart vs FIRMWARE_RESTART)
        if entity.entity_id:
            from ..entity import get_mqtt_entity_id

            mqtt_entity_id = get_mqtt_entity_id(entity.entity_id)
            for existing_domain, existing_entities in self._entities.items():
                for existing in existing_entities:
                    if existing.entity_id:
                        existing_mqtt_id = get_mqtt_entity_id(existing.entity_id)
                        if existing_mqtt_id == mqtt_entity_id:
                            _LOGGER.debug(
                                f"Duplicate entity detected: {entity.entity_id} "
                                f"(unique_id: {getattr(entity, 'unique_id', 'N/A')}) "
                                f"would conflict with {existing.entity_id} "
                                f"(unique_id: {getattr(existing, 'unique_id', 'N/A')}). "
                                f"Both map to MQTT topic: {existing_mqtt_id}. Skipping."
                            )
                            return False

        if domain not in self._entities:
            self._entities[domain] = []

        self._entities[domain].append(entity)
        _LOGGER.debug(
            f"Registered entity {entity.entity_id} for {domain} "
            f"(integration_domain={getattr(entity, '_attr_integration_domain', None)})"
        )
        return True

    async def async_apply_entity_filters(self, entry: ConfigEntry) -> dict:
        """Apply entity filters to a config entry, removing filtered entities.

        Only removes entities that newly match filters - entities that were
        already filtered are left as-is.

        Args:
            entry: The config entry to apply filters for.

        Returns:
            Dict with 'removed' (count) and 'filtered_entities' (list of IDs).
        """
        domain = entry.domain
        removed_count = 0
        filtered_ids = []

        _LOGGER.info(f"Applying entity filters for {domain} entry {entry.entry_id}")
        _LOGGER.debug(
            f"Filter patterns: entity_id={entry.entity_filters}, name={entry.entity_name_filters}"
        )

        # Find all entities for this integration domain
        entities_to_check = []
        for platform_domain, entities in list(self._entities.items()):
            for entity in list(entities):
                entity_domain = getattr(entity, "integration_domain", None)
                if entity_domain == domain and entity.entity_id:
                    entities_to_check.append((platform_domain, entity))

        # Check each entity against filters
        for platform_domain, entity in entities_to_check:
            # Get entity name for name-based filtering
            entity_name = getattr(entity, "name", None) or getattr(
                entity, "_attr_name", None
            )
            if entry.entity_matches_filter(entity.entity_id, entity_name):
                _LOGGER.info(f"Removing filtered entity {entity.entity_id}")
                try:
                    await entity.async_remove(cleanup_mqtt=True)
                    self._entities[platform_domain].remove(entity)
                    removed_count += 1
                    filtered_ids.append(entity.entity_id)
                except Exception as e:
                    _LOGGER.warning(
                        f"Error removing filtered entity {entity.entity_id}: {e}"
                    )

        # Clean up empty platform lists
        for platform_domain in list(self._entities.keys()):
            if not self._entities[platform_domain]:
                del self._entities[platform_domain]

        _LOGGER.info(f"Applied filters for {domain}: removed {removed_count} entities")

        return {
            "removed": removed_count,
            "filtered_entities": filtered_ids,
        }

    async def _get_config_flow_class(self, domain: str):
        """Import the integration's config_flow module and find its ConfigFlow subclass.

        Scans the module for the first subclass of ``ConfigFlow`` (skipping the
        OAuth2 base handlers). Returns the class, or None if it can't be found.
        """
        try:
            config_flow_module = await asyncio.to_thread(
                importlib.import_module,
                f"custom_components.{domain}.config_flow",
            )
        except ImportError as e:
            _LOGGER.error(f"Failed to import config_flow for {domain}: {e}")
            return None

        from ..config_entries import ConfigFlow

        _SKIP_CONFIG_FLOW_NAMES = {"AbstractOAuth2FlowHandler", "OAuth2FlowHandler"}
        for attr_name in dir(config_flow_module):
            attr = getattr(config_flow_module, attr_name)
            if (
                isinstance(attr, type)
                and issubclass(attr, ConfigFlow)
                and attr is not ConfigFlow
                and attr.__name__ not in _SKIP_CONFIG_FLOW_NAMES
            ):
                return attr
        return None

    async def supports_options_flow(self, domain: str) -> bool:
        """Return whether the integration's config flow supports an options flow.

        Mirrors HA's ``ConfigEntry.supports_options``: True only if the flow
        handler overrides ``async_get_options_flow``. Used by the UI to decide
        whether to show the Reconfigure button.
        """
        if not await self.load_integration(domain):
            return False
        config_flow_class = await self._get_config_flow_class(domain)
        if config_flow_class is None:
            return False
        return config_flow_class.async_supports_options_flow(None)

    async def start_options_flow(self, entry: ConfigEntry) -> Optional[dict]:
        """Start an options flow for an existing config entry.

        Args:
            entry: The config entry to reconfigure

        Returns:
            The options flow result dict with flow_id, or None on error
        """
        domain = entry.domain

        # Load the integration first
        if not await self.load_integration(domain):
            return None

        try:
            set_current_integration(domain)

            module = self._loaded_integrations[domain]

            # Preload exception translations off the event loop, like HA's
            # ``async_load_integrations`` before component setup, so error
            # paths reading ``str(err)`` only hit the cache.
            await async_load_exception_translations(domain)
            await async_load_entity_translations(domain)

            # Call async_setup first (initializes hass.data[domain] and global state)
            # This is needed because options flows may access hass.data[DOMAIN]
            if hasattr(module, "async_setup"):
                _LOGGER.debug(f"Calling async_setup for {domain} before options flow")
                setup_result = await module.async_setup(self._hass, {})
                if not setup_result:
                    _LOGGER.warning(f"Integration {domain} async_setup returned False")

            # Ensure entry data is initialized - some integrations store entry-specific data
            # in hass.data[DOMAIN][entry_id] during async_setup_entry. If not already set up,
            # we need to call async_setup_entry to populate this data
            if entry.state != "loaded":
                _LOGGER.debug(
                    f"Entry {entry.entry_id} not loaded, calling async_setup_entry before options flow"
                )
                if hasattr(module, "async_setup_entry"):
                    from homeassistant.config_entries import current_entry

                    token = current_entry.set(entry)
                    try:
                        result = await module.async_setup_entry(self._hass, entry)
                        _LOGGER.debug(
                            f"async_setup_entry for {domain} returned: {result}"
                        )
                        # None (HA 2026.11) and True both mean success.
                        if result is not False:
                            entry.state = "loaded"
                    except Exception as e:
                        _LOGGER.warning(
                            f"Error during async_setup_entry for {domain} options flow prep: {e}"
                        )
                    finally:
                        current_entry.reset(token)

            # Check for config flow module
            config_flow_class = await self._get_config_flow_class(domain)
            if not config_flow_class:
                _LOGGER.error(f"Could not find ConfigFlow class for {domain}")
                return None

            # Check if integration has options flow support (mirrors HA: only
            # true when the handler overrides async_get_options_flow)
            if not config_flow_class.async_supports_options_flow(entry):
                _LOGGER.warning(f"Integration {domain} has no options flow support")
                return None

            # Create options flow instance
            options_flow_result = config_flow_class.async_get_options_flow(entry)
            if not options_flow_result:
                _LOGGER.error(f"Failed to create options flow for {domain}")
                return None

            # Handle both class and instance returns from async_get_options_flow
            # Some integrations return a class, others return an instance
            if isinstance(options_flow_result, type):
                # It's a class, instantiate it with config_entry
                try:
                    options_flow = options_flow_result(entry)
                except TypeError as e:
                    _LOGGER.error(
                        f"Failed to instantiate OptionsFlow for {domain}: {e}"
                    )
                    return None
            else:
                # It's already an instance
                options_flow = options_flow_result

            options_flow.hass = self._hass
            # Only set config_entry if not already set by constructor
            # (some integrations don't pass it to __init__)
            if (
                not hasattr(options_flow, "config_entry")
                or options_flow.config_entry is None
            ):
                options_flow.config_entry = entry

            # Generate flow ID
            flow_id = self._hass.config_entries.async_create_flow(
                f"{domain}_options_{entry.entry_id}"
            )
            options_flow.flow_id = flow_id

            # Store the flow object
            self._hass.config_entries._flow_progress[flow_id] = options_flow

            # Start the config flow at init step
            result = await options_flow.async_step_init(None)
            result = apply_step_id_fallback(options_flow, "init", result)
            result = self._finalize_result(flow_id, result)

            # An options flow can finish without asking anything.
            if result.get("type") == "create_entry":
                self._apply_options_result(options_flow, entry, result)

            _LOGGER.info(f"Started options flow for {domain} entry {entry.entry_id}")
            return result

        except AbortFlow as exc:
            return self._abort_flow_result(locals().get("flow_id"), exc)
        except Exception as e:
            _LOGGER.error(f"Failed to start options flow for {domain}: {e}")
            import traceback

            _LOGGER.debug(f"Options flow start traceback:\n{traceback.format_exc()}")
            return None
        finally:
            set_current_integration(None)

    async def continue_options_flow(
        self, entry: ConfigEntry, flow_id: str, user_input: dict
    ) -> Optional[dict]:
        """Continue an options flow with user input.

        Args:
            entry: The config entry being reconfigured
            flow_id: The flow ID from start_options_flow
            user_input: User-provided form data

        Returns:
            The flow result dict, or None on error
        """
        domain = entry.domain

        try:
            set_current_integration(domain)

            # Ensure entry data is initialized before continuing
            # Some integrations require hass.data[DOMAIN][entry_id]
            if entry.state != "loaded":
                _LOGGER.info(
                    f"Entry {entry.entry_id} not loaded in continue_options_flow, setting up now"
                )
                await self.setup_integration(entry)
            else:
                # Even if state says loaded, verify the data actually exists
                # (hass.data is in-memory only and may be missing after restart)
                domain_data = self._hass.data.get(domain, {})
                if isinstance(domain_data, dict) and entry.entry_id not in domain_data:
                    _LOGGER.info(
                        f"Entry {entry.entry_id} data missing from hass.data, re-setting up"
                    )
                    await self.setup_integration(entry)

            # Get the flow from hass
            flow = self._hass.config_entries._flow_progress.get(flow_id)
            if not flow:
                _LOGGER.error(f"Options flow {flow_id} not found")
                return None

            # Get the current step_id (defaults to 'init' for options flow)
            step_id = getattr(flow, "cur_step_id", "init")
            _LOGGER.debug(
                f"Continuing options flow for {domain}: step_id={step_id}, user_input={user_input}"
            )

            # HA 2026.11: drop fields a ``visible`` condition now hides.
            if user_input:
                _, user_input = strip_hidden_fields(
                    getattr(flow, "_last_form_schema", None), user_input
                )

            # Handle menu selection
            if user_input and "next_step" in user_input:
                step_id = user_input["next_step"]
                flow.cur_step_id = step_id
                step_method_name = f"async_step_{step_id}"
                step_method = getattr(flow, step_method_name, None)

                if step_method is None:
                    _LOGGER.error(
                        f"Step method {step_method_name} not found for {domain}"
                    )
                    return None

                result = await step_method(None)
            else:
                # Get the step method dynamically
                step_method_name = f"async_step_{step_id}"
                step_method = getattr(flow, step_method_name, None)

                if step_method is None:
                    _LOGGER.error(
                        f"Step method {step_method_name} not found for {domain}"
                    )
                    return None

                # Call with user input
                if not user_input:
                    result = await step_method(None)
                else:
                    result = await step_method(user_input)

            result = apply_step_id_fallback(flow, step_id, result)
            result = self._finalize_result(flow_id, result)

            # Update cur_step_id based on result type
            # If the step returns a form, update cur_step_id to match the returned step_id
            if result.get("type") == "form":
                returned_step_id = result.get("step_id")
                if returned_step_id and returned_step_id != step_id:
                    _LOGGER.debug(
                        f"Options flow step changed from {step_id} to {returned_step_id}"
                    )
                    flow.cur_step_id = returned_step_id

            # Handle create_entry - save updated config
            if result.get("type") == "create_entry":
                _LOGGER.info(
                    f"Options flow completed for {domain} entry {entry.entry_id}"
                )
                # The flow manager owns "flow data -> entry.options"; the step
                # only returns what the user entered. A legacy flow that wrote
                # entry.data directly is still saved by _save_updated_config_entry.
                self._apply_options_result(flow, entry, result)
                await self._save_updated_config_entry(entry)

            return result

        except AbortFlow as exc:
            return self._abort_flow_result(flow_id, exc)
        except Exception as e:
            _LOGGER.error(f"Failed to continue options flow for {domain}: {e}")
            import traceback

            _LOGGER.error(f"Options flow continue traceback:\n{traceback.format_exc()}")
            return None
        finally:
            set_current_integration(None)

    async def _save_updated_config_entry(self, entry: ConfigEntry) -> bool:
        """Save updated config entry data to storage.

        Args:
            entry: The config entry to save

        Returns:
            True if saved successfully
        """
        try:
            # Update the entry in hass config_entries
            self._hass.config_entries.async_update_entry(entry, data=entry.data)
            _LOGGER.debug(f"Saved updated config entry {entry.entry_id}")
            return True
        except Exception as e:
            _LOGGER.error(f"Failed to save config entry {entry.entry_id}: {e}")
            return False

    async def reload_config_entry(self, entry: ConfigEntry) -> bool:
        """Reload an integration after config changes.

        Args:
            entry: The config entry to reload

        Returns:
            True if reloaded successfully
        """
        domain = entry.domain

        try:
            set_current_integration(domain)
            _LOGGER.info(f"Reloading {domain} entry {entry.entry_id}")

            # Unload first
            await self.unload_integration(entry, cleanup_mqtt=False)

            # Reload the entry
            success = await self.setup_integration(entry)

            if success:
                _LOGGER.debug(f"Successfully reloaded {domain} entry {entry.entry_id}")
            else:
                _LOGGER.error(f"Failed to reload {domain} entry {entry.entry_id}")

            return success

        except Exception as e:
            _LOGGER.error(f"Error reloading {domain} entry {entry.entry_id}: {e}")
            return False
        finally:
            set_current_integration(None)

    def _apply_options_result(self, flow, entry: ConfigEntry, result: dict) -> bool:
        """Write a finished options flow's data to ``entry.options``.

        Mirrors ``OptionsFlowManager.async_finish_flow``: on ``create_entry`` the
        step's ``data`` *replaces* ``entry.options``. No one applied it before,
        so the options picked in the web UI were silently dropped for every
        integration that leaves persisting them to the flow manager.
        """
        if not isinstance(result, dict) or result.get("type") != "create_entry":
            return False

        options = result.get("data")
        if options is None:
            options = result.get("options")
        if options is None:
            return False

        changed = self._hass.config_entries.async_update_entry(
            entry, options=dict(options)
        )
        _LOGGER.debug(
            "Options flow for %s entry %s wrote options=%s (changed=%s)",
            entry.domain,
            entry.entry_id,
            dict(options),
            changed,
        )
        return changed

    def _finalize_result(self, flow_id: str, result: dict) -> dict:
        """Attach the flow id and discard the flow when the step ended it.

        Home Assistant's flow manager removes the progress entry as soon as a
        step returns ``abort``. Leaving it behind makes
        ``ConfigEntry.async_get_active_flows`` report a reauth/reconfigure flow
        still running, which silently blocks every later reauth of that entry.
        """
        if not isinstance(result, dict):
            return result
        result["flow_id"] = flow_id
        if result.get("type") == "form":
            # HA 2026.11: remember the form schema so the next submission can
            # drop fields its ``visible`` condition now hides.
            flow = self._hass.config_entries._flow_progress.get(flow_id)
            if flow is not None:
                flow._last_form_schema = result.get("data_schema")
        if result.get("type") == "abort":
            try:
                self._hass.config_entries.flow.async_abort(flow_id)
            except Exception as e:  # noqa: BLE001
                _LOGGER.debug(f"Could not discard aborted flow {flow_id}: {e}")
                self._hass.config_entries._flow_progress.pop(flow_id, None)
        return result

    def _abort_flow_result(self, flow_id: str, exc: AbortFlow) -> dict:
        """Turn a raised ``AbortFlow`` into an abort result and drop the flow.

        Home Assistant's flow manager catches ``AbortFlow``, discards the
        progress entry and returns an abort result; returning ``None`` instead
        (what our generic ``except Exception`` would do) leaves the user staring
        at "Failed to continue config flow" with the reason thrown away.
        """
        result = abort_result_from_flow_error(flow_id, exc)
        try:
            self._hass.config_entries.flow.async_abort(flow_id)
        except Exception as e:  # noqa: BLE001
            _LOGGER.debug(f"Could not discard aborted flow {flow_id}: {e}")
        _LOGGER.debug(f"Flow {flow_id} aborted from a step: {exc.reason}")
        return result

    async def start_config_flow(self, domain: str) -> Optional[dict]:
        """Start a config flow for an integration."""
        # Load the integration first
        if not await self.load_integration(domain):
            return None

        try:
            set_current_integration(domain)

            module = self._loaded_integrations[domain]

            # Check for config flow
            if not hasattr(module, "async_setup_entry"):
                _LOGGER.error(f"Integration {domain} missing async_setup_entry")
                return None

            # Check manifest for config_flow support
            manifest = await asyncio.to_thread(
                self._integration_manager._load_manifest, domain
            )
            if not manifest or not manifest.get("config_flow", False):
                _LOGGER.error(f"Integration {domain} has no config flow (manifest)")
                return None

            # Import config_flow module
            try:
                config_flow_module = await asyncio.to_thread(
                    importlib.import_module,
                    f"custom_components.{domain}.config_flow",
                )
            except ImportError as e:
                _LOGGER.error(f"Failed to import config_flow for {domain}: {e}")
                return None

            # Get the ConfigFlow class
            from ..config_entries import ConfigFlow

            config_flow_class = None

            # Look for ConfigFlow subclass in the config_flow module
            # Skip abstract/base OAuth2 classes that integrations import
            _SKIP_CONFIG_FLOW_NAMES = {"AbstractOAuth2FlowHandler", "OAuth2FlowHandler"}
            for attr_name in dir(config_flow_module):
                attr = getattr(config_flow_module, attr_name)
                if (
                    isinstance(attr, type)
                    and issubclass(attr, ConfigFlow)
                    and attr is not ConfigFlow
                    and attr.__name__ not in _SKIP_CONFIG_FLOW_NAMES
                ):
                    config_flow_class = attr
                    break

            if not config_flow_class:
                _LOGGER.error(f"Could not find ConfigFlow class for {domain}")
                return None

            # Create flow instance
            flow = config_flow_class()
            flow.hass = self._hass
            flow.handler = domain
            flow.context["source"] = "user"

            # Generate flow ID
            flow_id = self._hass.config_entries.async_create_flow(domain)
            flow.flow_id = flow_id

            # Store the flow object (not just the dict) so we can continue it later
            self._hass.config_entries._flow_progress[flow_id] = flow

            # Start the flow
            result = await flow.async_step_user(None)
            result = apply_step_id_fallback(flow, "user", result)
            result = self._finalize_result(flow_id, result)

            return result

        except AbortFlow as exc:
            return self._abort_flow_result(locals().get("flow_id"), exc)
        except Exception as e:
            _LOGGER.error(f"Failed to start config flow for {domain}: {e}")
            return None
        finally:
            set_current_integration(None)

    async def continue_config_flow(
        self, domain: str, flow_id: str, user_input: dict
    ) -> Optional[dict]:
        """Continue a config flow with user input."""
        try:
            set_current_integration(domain)

            # Get the flow from hass
            flow = self._hass.config_entries._flow_progress.get(flow_id)
            if not flow:
                _LOGGER.error(f"Flow {flow_id} not found")
                return None

            # Get the current step_id (defaults to 'user' for initial step)
            step_id = getattr(flow, "cur_step_id", "user")

            # HA 2026.11: a field whose ``visible`` condition no longer matches
            # is hidden, so its value must not reach the step as a stale value.
            if user_input:
                _, user_input = strip_hidden_fields(
                    getattr(flow, "_last_form_schema", None), user_input
                )

            # Handle menu selection - if next_step is present, call that step method
            if user_input and "next_step" in user_input:
                step_id = user_input["next_step"]
                # Update the flow's current step
                flow.cur_step_id = step_id
                # Call the next step method with None (first call to show form)
                step_method_name = f"async_step_{step_id}"
                step_method = getattr(flow, step_method_name, None)

                if step_method is None:
                    _LOGGER.error(
                        f"Step method {step_method_name} not found for {domain}"
                    )
                    return None

                result = await step_method(None)
            else:
                # Get the step method dynamically
                step_method_name = f"async_step_{step_id}"
                step_method = getattr(flow, step_method_name, None)

                if step_method is None:
                    _LOGGER.error(
                        f"Step method {step_method_name} not found for {domain}"
                    )
                    return None

                # Call the appropriate step method
                # If user_input is empty, pass None to show the form
                if not user_input:
                    result = await step_method(None)
                else:
                    result = await step_method(user_input)

            result = apply_step_id_fallback(flow, step_id, result)
            result = self._finalize_result(flow_id, result)

            # Update cur_step_id based on result type
            # If the step returns a form, external, or external_done, update cur_step_id
            if result.get("type") == "form":
                returned_step_id = result.get("step_id")
                if returned_step_id and returned_step_id != step_id:
                    _LOGGER.debug(
                        f"Config flow step changed from {step_id} to {returned_step_id}"
                    )
                    flow.cur_step_id = returned_step_id
            elif result.get("type") == "external":
                returned_step_id = result.get("step_id")
                if returned_step_id and returned_step_id != step_id:
                    _LOGGER.debug(
                        f"Config flow external step: {step_id} -> {returned_step_id}"
                    )
                    flow.cur_step_id = returned_step_id
            elif result.get("type") == "external_done":
                next_step_id = result.get("next_step_id")
                if next_step_id and next_step_id != step_id:
                    _LOGGER.debug(
                        f"Config flow external done, next step: {next_step_id}"
                    )
                    flow.cur_step_id = next_step_id

            return result

        except AbortFlow as exc:
            return self._abort_flow_result(flow_id, exc)
        except Exception as e:
            _LOGGER.error(f"Failed to continue config flow for {domain}: {e}")
            import traceback
            _LOGGER.debug(f"Config flow traceback:\n{traceback.format_exc()}")
            return None
        finally:
            set_current_integration(None)
