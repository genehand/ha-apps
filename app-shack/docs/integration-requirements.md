# Integration Requirements

Integration Python requirements (`manifest.json` → `requirements`) are installed
into the shim's venv at runtime, because HACS integrations are downloaded after
the image is built. In the app container that venv is `/data/.venv`
(`UV_PROJECT_ENVIRONMENT`), so installed packages survive app restarts and app
updates.

`ShimManager._load_enabled_integrations()` calls
`IntegrationManager.install_requirements()` for **every** integration on **every**
start (disabled ones too, so their config flows work). That is why the
"is this already installed?" check has to be exact: anything it gets wrong is
re-installed on every boot.

## What an Integration Sees in the Venv

The real `homeassistant/__init__.py` calls `httpx2.alias_httpx()` and probatio's
`install_as_voluptuous()` at import time, so it owns those `sys.modules` entries
before any integration code runs (the patcher imports a wheel module, so this
happens at startup):

| `import …` | resolves to |
|---|---|
| `httpx`, `httpcore` | `httpx2`, `httpcore2` |
| `voluptuous` | `probatio`'s compatibility shim |

That is deliberate — HA's own code and third-party libraries have to share one set
of transport classes and exceptions. The corollary bites when reading a manifest:
`httpx`/`httpcore` are **not distributions here** (`importlib.metadata.version("httpx")`
raises; `pyproject.toml` pins neither, the wheel pins `httpx2==2.14.0`). So an
integration requiring `httpx>=0.27` is judged unsatisfied and uv installs the real
`httpx` once — whereupon it is never imported, because the alias already put
`httpx2` in `sys.modules`. Check `httpx2`/`httpcore2` when debugging a version
conflict, not what the integration's manifest names.

## Evicting Upgraded Modules From `sys.modules`

`importlib.invalidate_caches()` is **not** enough after an install. It drops the
import machinery's directory listings; a module that is already imported keeps
serving the file it was loaded from, which pip has just replaced on disk. So an
integration update could install the new library and still run new integration
code against the old one:

```
Installing requirements for findpop: aiofindpop==0.5.0
Successfully installed aiofindpop==0.5.0
Invalidated import cache after installing requirements for findpop
...
ERROR: 'FindPopDevice' object has no attribute 'async_set_layers'
  custom_components/findpop/light.py, line 158
```

The reload re-imported findpop 0.4.0's `light.py` (correctly — the loader purged
`custom_components.findpop`), but its `import aiofindpop` returned the 0.4.x
module object still cached from the previous generation. Restarting the app
"fixed" the update because a fresh process had nothing cached.

After a successful `uv pip install`, `install_requirements()` therefore calls
`_purge_installed_modules(pending)`, which:

1. resolves the top-level import names each requirement ships, from the installed
   distribution's `dist.files` (`top_level.txt` is absent for uv/hatchling-built
   wheels);
2. deletes every `sys.modules` entry under those names **whose `__file__` lives
   in the venv's package directories** — a name match against a stdlib module or
   a `shim` module is left alone, and `shim` / `custom_components` /
   `homeassistant` are never evicted by name;
3. re-runs `importlib.invalidate_caches()`.

Dropping a module never disturbs objects that were already created from it; it
only changes what the *next* `import` returns, which is exactly what the reload
that follows needs. Only the names in the manifest are purged, not their
transitive dependencies.

The same eviction runs on `uninstall_requirements()`, resolving the names
*before* uv removes the dist-info (afterwards there is no metadata left to read).

## How Satisfaction Is Decided

`IntegrationManager._requirement_satisfied()` parses each requirement with
`packaging.requirements.Requirement` and checks:

| Requirement kind | Check |
|---|---|
| `pkg==1.2.3`, `pkg>=1.0,<2`, `pkg[extra]==1.0` | installed version of `pkg` from `importlib.metadata` satisfies the specifier |
| `pkg; python_version<"3.9"` (marker) | skipped entirely when the marker does not match this environment |
| `pkg @ git+https://…`, `pkg @ https://…/x.whl` (direct URL / VCS) | the exact requirement string is in `IntegrationInfo.installed_requirements` |
| anything `packaging` cannot parse (`-e .`) | same record |
| nothing installed | not satisfied |

Only the outstanding requirements are handed to a **single** `uv pip install`
call; when nothing is outstanding, uv is not invoked at all and the import cache
is not invalidated. `installed_requirements` is persisted with the integration
record, so direct-URL requirements (e.g. flightid's
`opensky-api @ git+https://github.com/openskynetwork/opensky-api.git#subdirectory=python`)
are cloned once instead of on every start. If the package disappears from the
venv, the presence check still forces a reinstall.

`install_requirements(domain, force=True)` bypasses the check (repair path).
`uninstall_requirements()` clears the record.

## Why the Version Lookup Is In-Process

The app runs `uv run python main.py` with `UV_PROJECT_ENVIRONMENT=/data/.venv`,
i.e. the very venv requirements are installed into, so `importlib.metadata`
sees them. The previous implementation shelled out to `uv pip show` per
requirement per integration per start; the in-process lookup is what keeps the
startup pass cheap.

It is blocking though — `importlib.metadata.version()` reads the dist-info
`METADATA` file — so `install_requirements()` resolves every version in **one**
`asyncio.to_thread(self._installed_versions, requirements)` hop before the
satisfaction loop. Reading it inline made `shim.block_async_io` warn with
`Detected blocking call to open ... METADATA` during startup.
`tests/test_requirement_install.py::test_version_lookup_runs_off_the_event_loop`
pins the thread hop.

## Known Gap

A requirement that `packaging` cannot parse and that is *not* in the record is
installed on every start until the first successful install records it (after
which it is skipped). Empty-dependency manifests (`requirements: []`) short-
circuit before any check.

## Tests

`tests/test_requirement_install.py` — satisfied specifiers skip uv, direct-URL
requirements install once then skip, URL changes reinstall, one batched install
command, unparsable requirements, `force=True`, failures, uninstall record
clearance, `to_dict()` round-trip, and the post-install `sys.modules` eviction
(upgraded requirement re-imported from disk, venv-only path guard, protected
names, uninstall resolving names before the metadata is gone).
