# Build Commands

```bash
# Sync dependencies (install from lock file)
cd app-shack/rootfs/app && uv sync

# Release: config.yaml version -> pyproject.toml (+ integration versions from
# data/shim/integrations.json -> metadata/repository_status.json), then uv sync.
# It syncs the same throwaway venv run.sh uses, not the project .venv.
cd app-shack && ./sync-versions.py

# Run it the way it deploys: throwaway venv (UV_PROJECT_ENVIRONMENT), pruned with
# scripts/prune_homeassistant.py, then main.py. Pruning a throwaway venv proves the
# keep-list still matches UPSTREAM_* without disturbing the project .venv, which the
# tests and debugging need whole.
cd app-shack && ./run.sh

# Run the application against the project venv as-is
cd app-shack/rootfs/app && uv run python3 main.py
```

**Important**: Always use `uv sync` and `uv run` to ensure consistent dependencies.
The `.venv` is managed by uv.

`uv sync` **prunes extraneous packages**, and it does so silently: it once removed
`protobuf`/`googleapis-common-protos` that `tests/test_nest_protect_platform_attr.py`
needs, so the suite was green only on machines with a dirty venv. Both are now
declared in the dev group; use `uv sync --inexact` if you install anything ad hoc.

## Docker

`app-shack/Dockerfile` + `build.sh` produce the image; the build finishes by running
the import patcher and importing every `UPSTREAM_HELPER_MODULES` entry, so a stale
keep-list fails the build rather than the app. See [`image-size.md`](image-size.md)
for the prune and the checks that validate a keep-list change without a build.

### Why a dependency sometimes will not build

The base image sets `UV_EXTRA_INDEX_URL=https://wheels.home-assistant.io/musllinux-index/`,
and uv's default `first-index` strategy makes that index authoritative for any
package it carries. It carries build helpers, but old ones — `poetry-core` 1.9.1
only. So a dependency that has to be *built from source* can fail while resolving
its own `build-system.requires`, even though PyPI has the version:

```
error: Failed to download and build `habluetooth==7.2.2`
  cause: Failed to resolve requirements from `build-system.requires`
  cause: No solution found when resolving: `setuptools>=77.0`, `cython>=3`, `poetry-core>=2.0.0`
  cause: Because only poetry-core==1.9.1 is available and you require poetry-core>=2.0.0 …
```

That is what habluetooth 7.2.2 did: upstream published it sdist-only (no wheels at
all), so the image had no wheel to prefer. The fix was to pin
`habluetooth==7.2.1`, the last release with `cp314` musllinux wheels, rather than
the hint's `--index-strategy unsafe-best-match` — that both gives up uv's
dependency-confusion protection build-wide and still compiles the package on musl.

`uv lock` records only what the platform that ran it needed, so check what the
image will have to build before trusting a bump:

```bash
cd app-shack/rootfs/app && uv run python - <<'EOF'
import tomllib
for p in tomllib.load(open("uv.lock", "rb"))["package"]:
    if "sdist" in p and not p.get("wheels"):
        print(p["name"], p["version"])
EOF
```

Sdist-only is only a problem when the package needs a build backend the HA index
lacks a suitable version of; `pyric` is sdist-only today and builds fine.

## s6 service layout

The app runs under s6-overlay: the service is `rootfs/etc/s6-overlay/s6-rc.d/shack/`
(`run`, `type`, `notification-fd`, `finish`, `dependencies`) and it must be listed in
`rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/`. The `run` script's shebang is
`#!/command/with-contenv bashio` — that shebang *is* the bashio loader.

The bundle lives in `user-bundles.d`, not next to the service in `s6-rc.d`: s6-overlay
3.2.3.2 (what `base-python:3.14-alpine3.24` ships) reads `user` from
`/etc/s6-overlay/user-bundles.d` and only accepts the old `s6-rc.d/user` location as a
deprecated fallback. The two are mutually exclusive — `rc.init` blanks the bundle
directory whenever `s6-rc.d/user` exists, so a leftover old-layout directory silently
drops everything in `user-bundles.d` and the app never starts. The `type` file is not in
this repo because the base image ships an identical one at the new location; only
`contents.d` is ours.

Do not move this onto a base image older than 3.2.3.2: 3.2.3.0 (`base-debian:trixie`
before its August 2026 refresh) does not read `user-bundles.d` at all, so services listed
only there would not start.
