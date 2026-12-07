# Upstream Home Assistant Code (imported, not vendored)

Home Assistant is a dependency: `homeassistant==<pin>` in `rootfs/app/pyproject.toml`.
The shim imports the modules HA keeps free of its model layer **verbatim** and
re-implements only the rest. There is nothing to fetch and nothing to clean up by
hand any more — the wheel is the source of truth, `uv.lock` is the pin.

Short version for `AGENTS.md` readers: **do not copy upstream code into the shim, and
do not grow the stub layer when the wheel module already works here.** Check the tier
below first.

## The upstream tier

`shim/import_patch.py` lists it: `UPSTREAM_UTIL_MODULES`,
`UPSTREAM_HELPER_MODULES`, plus `const`, `exceptions` and `generated.*`.

| imported from the wheel | why it qualifies |
|---|---|
| `const`, `exceptions`, `generated.*` | leaf modules; only import util/helpers |
| `util.*` (whole package object) | HA keeps util pure by design |
| `helpers.typing`, `helpers.deprecation` | leaf modules |
| `helpers.json` | pure; only util |
| `helpers.storage`, `.dispatcher`, `.start`, `.instance_id` | import `homeassistant.core` for types/callbacks only; imported after `shim.core` is installed |
| `helpers.issue_registry`, `.floor_registry`, `.label_registry`, `.category_registry`, `.area_registry` | same, plus `helpers.{storage,registry,singleton}` |
| `helpers.network` | real internal/external URL resolution; `helpers.http`/`hassio` come along |
| `helpers.debounce`, `.ratelimit`, `.location`, `.sun`, `.trace`, `.field_visibility` | pure leaves; never needed the model layer |
| `helpers.frame` | *not* pure: it imports `homeassistant.loader`. Adopted since 2026.12 anyway, because `helpers.issue_registry` imports it at module scope; the loader it needs is a stub |
| `components.marketplace.utils.*` | leaf utilities loaded by path from `shim/marketplace.py`; the package `__init__` does not qualify (see "Known blockers") |

`homeassistant.util` is handed to integrations as the **real package object**, so a
`util` submodule nobody listed still resolves from the wheel. `components` stays
synthetic: an unstubbed name there must fail loudly rather than half-load the real
model layer.

`homeassistant.helpers` stays synthetic too, but it gets a `__path__` pointing at
the wheel's `helpers/` directory, so an adopted helper can be loaded as a real module
*behind* the stubs the shim still owns. Consequence to know about: any helper the
shim does not stub is now importable and half-loads (failing inside upstream)
instead of raising `ModuleNotFoundError`.

Adopted helper modules import `homeassistant.core`, which the shim replaces — so the
patcher imports them **last**, after `sys.modules["homeassistant.core"] = shim.core`.
`shim/core.py` re-exports the names they need (`CoreState`, `HassJob`,
`HassJobType`, `ReleaseChannel`, `get_release_channel`,
`get_hassjob_callable_job_type`, `split_entity_id`, `valid_entity_id`, `DOMAIN`,
`async_get_hass(_or_none)`, `EventState*Data`, `async_noop`,
`verify_event_loop_thread`) from the wheel; `shim/hass.py` imports
`CoreState`/`HassJob` from it too. Get the order wrong and you get two
`HassJobType` enums, and `hass.async_run_hass_job` (which compares `job_type` by
identity) silently stops running jobs. `tests/test_upstream_modules.py` asserts
the identity.

## Adding a module to the upstream tier

1. Prove it is model-layer-free *in a fresh process*: importing it must not pull in
   `homeassistant.core`'s model layer (its names are fine — adopted helpers use
   them), `config_entries`, `loader`, `setup`, `data_entry_flow`, or any
   entity/device registry. Already-imported modules hide the dependency, so a scan
   in a warm interpreter will lie to you. Measure with
   `scripts/scan_upstream.py <module>` — it reports both `core` (fine, means
   "import it late") and `blockers` (not fine).
2. Add it to the appropriate `UPSTREAM_*` tuple in `shim/import_patch.py`. A
   helper module is imported *after* the patch is installed (see above), and it
   needs `hass`-side support: if it calls a method `shim/hass.py` does not have,
   add it there (`async_run_hass_job`, `async_create_task_internal`,
   `verify_event_loop_thread` and friends already are).
3. Add every helper module it imports *transitively* to `KEEP_IN_HELPERS` in
   `scripts/prune_homeassistant.py`, and any new top-level module to
   `KEEP_TOP_LEVEL`. `tests/test_upstream_modules.py` measures the closure in a
   fresh subprocess and fails if the keep-list misses one.
4. Delete the stub it replaces — from `create_helpers_stubs()` *and*
   `sys.modules`. Leaving it is not a no-op: `sys.modules` wins, so the upstream
   import silently returns the stub.
5. Run the suite, then the pruned-image check in [`image-size.md`](image-size.md).

`shim/marketplace.py` is the exception: for a `components.*` leaf that has no
relative imports, load the wheel file by path (`spec_from_file_location`) instead
of adding it to a slot. `utils/version.py` (`is_newer_version`,
`is_same_or_newer_version`) is adopted that way and used by the integration manager.

## Known blockers

So nobody re-derives them: `helpers.config_validation` (+84 modules)
and `helpers.selector` (+86) pull `entity_registry` and `loader`; `helpers.event`
pulls `helpers.template` plus the real device/entity registries and `loader`;
`helpers.translation` and `.script_variables` need more of `homeassistant.loader`
than the stub below provides;
`helpers.update_coordinator` and `helpers.restore_state` pull the full model
layer; every `components.<domain>` pulls the full model layer. Those need a
booted `hass` (or a real registry), not a bigger keep-list.

`components.marketplace` is the same story: its `__init__.py` pulls
`homeassistant.auth`, `components.frontend`, `components.http`, `config_entries`
and `loader`. Only relative-import-free `utils/*` files qualify.

`homeassistant.loader` itself is a **stub**, not a wheel module: upstream's
imports `homeassistant.core`'s model layer and resolves `Integration` objects
from `hass.data`, which does not exist here. The stub carries only what
`helpers.frame` touches — `Integration`, `async_get_issue_integration`,
`async_get_issue_tracker`, `async_suggest_report_issue` — and answers like
upstream does for a custom integration without an issue tracker
("report it to the author of the '<domain>' custom integration"). `frame`'s
`async_setup(hass)` is called by the patcher (upstream does it in
`bootstrap.async_setup_hass`); without it every `report_usage` raises
`RuntimeError("Frame helper not set up")` into the integration.

Note what `helpers.area_registry` shows: a module that imports `device_registry`
*can* still be adopted, because inside the shim that import binds the shim's stub.
Adoption only needs the stub to carry the module-level API the upstream helper
actually calls — here `dr.async_get()` plus `async_clear_area_id()`. Expect the
same shape for `helpers.event`: it needs `frame`, `template` and real registries,
so it needs the model layer, not a bigger keep-list.

## Adoption runs both ways

The dependency runs both ways, and that is the trap: an adopted helper calls *back
into* a stub, and the stub has to match upstream's *behaviour*, not just its
signatures. Upstream's `device_registry.async_get_or_create` maps a
`suggested_area` name to an `area_id` through `area_registry.async_get_or_create()`
while creating the row; the shim's registry carried the hint as an inert string
until it was made to do the same (see [`device-registry.md`](device-registry.md)).

## What the pin exposes to integrations

The shim re-implements HA's integration-facing API, so anything the pin *added*
has to exist here with upstream's semantics or an integration written against
2026.12 breaks. This is the surface that only exists in the pinned wheel — check
it before assuming an attribute or keyword is a shim invention:

| surface | since | notes |
|---|---|---|
| `helpers.update_coordinator.UpdateFailedUnreachable` | 2026.12 | `UpdateFailed` subclass, logged at *info* on the first failure |
| `UpdateFailed.retry_after` | 2026.12 | float, seconds |
| `exceptions.ConfigEntryNotReady.retry_after` | 2026.11 | same idea for setup failures |
| `components.event` `ButtonEventType` | 2026.12 | `SINGLE_PRESS`, `MULTI_PRESS`, `PRESS_END` narrowed to a release; `MULTI_PRESS_ONGOING`/`MULTI_PRESS_END` deprecated; `ATTR_PRESS_COUNT` replaces `ATTR_MULTI_PRESS_COUNT` (deprecated for 2027.5) |
| update entities' `has_update` | 2026.11 | overridable property; upstream derives state from it (`STATE_ON`/`STATE_OFF`) instead of comparing `latest_version != installed_version` |
| `RestoreStateData.async_get_stored_state(s)` | 2026.11 | replaces `last_states`; see [`state-restore.md`](state-restore.md) |
| climate/water-heater `native_*` temperature + `temperature_unit` | 2026.11 | `shim/platforms/{climate,water_heater}.py` |
| `DeviceInfo`/`ChildDeviceInfo` as dataclasses, child devices | 2026.11 | see [`device-registry.md`](device-registry.md) |
| `helpers.selector.UnitOfMeasurementSelector` | 2026.11 | `shim/selectors.py`; it validates against `components/sensor/const.py`, which is kept by path — see [`image-size.md`](image-size.md) |
| `helpers.typing`'s `VolSchemaType` accepts `probatio.Union` | 2026.11 | comes from the wheel with the module; see [`probatio.md`](probatio.md) |

`components/event/const.py` and `components/sensor/const.py` are lifted from the
wheel **by path**, so their enums and values are upstream's; `KEEP_IN_COMPONENTS`
carries `event` and `sensor` for that reason.

## Deprecated in the pin

Each of these still works, is reported the way upstream reports it, and is due for
removal — so new shim code should not use them and old code should not be
"fixed" by keeping them alive past the date:

| deprecated | removal | shim behaviour |
|---|---|---|
| `DeviceInfo` / `ChildDeviceInfo` mapping surface; `const.ATTR_*` device-info names | 2027.12 | logs upstream's warning once per call site; stays lenient (`update()` does not raise on unknown keys, `__iter__` is not `None`) because leniency is what keeps the integrations it runs working — see [`device-registry.md`](device-registry.md) |
| `helpers.typing.UNDEFINED` / `UndefinedType` as aliases of `Undefined` | 2027.12 | same object, so `is` comparisons hold; shim code imports `Undefined` |
| `event` multi-press attributes (`ATTR_MULTI_PRESS_COUNT`) and `MULTI_PRESS_ONGOING`/`MULTI_PRESS_END` | 2027.5 | from the wheel |

`StateVacuumEntity.async_delete_segments_issue()` is *not* implemented: it is on
`dev` only, 2026.12.1 still has just `async_create_segments_issue()`. Check the
wheel, not a release post, before mirroring an announced API. Cover tilt
(`open_tilt_position` and friends) is likewise not mirrored — `components.cover`
is a bare stub, covers are not a bridged platform.

## Bumping the pin

The upstream tier is internal API and moves every release — that is why the pin is
exact. To bump: edit the version in `pyproject.toml`, `uv lock`, `uv sync`, run the
suite, and check `tests/test_platforms.py` / `tests/test_upstream_modules.py` for
behaviour deltas. Expect them: the old stubs were approximations, and moving to the
real module is how those approximations get corrected.

What a bump actually costs, every time (verify against the installed wheel, not the
release notes):

- **New module-scope imports in adopted modules.** 2026.12 was `issue_registry` →
  `frame` → `loader`. An added import either joins `KEEP_IN_HELPERS` or turns into
  a stub; `tests/test_upstream_modules.py` catches a keep-list miss, nothing catches
  a stub that is now too thin until an integration trips on it.
- **Deprecation shims** (renamed sentinels, deprecated attributes): they load extra
  modules through the deprecation reporter, which can pull `frame`/`loader` into
  places that were previously pure.
- **Integration-facing API additions** (new properties, exceptions, selectors) —
  add a row to "What the pin exposes" and mirror it in the shim.
- **Component const files** lifted by path — re-check the enums by hand; nothing
  regenerates them.

Then move anything newly deprecated into "Deprecated in the pin" with upstream's
removal date. Per-release cost logs do not belong in this file: the wheel diff
(`git diff <old> <new>` in the HA checkout) and the commit message are the record,
and a note that only describes how a past bump went is stale the moment it is
written.

Do not float the pin or `uv lock --upgrade` it casually: a bump also drags in HA's
own transitive dependency tree (~80 packages, including a bluetooth and a cloud
stack this app never uses).
