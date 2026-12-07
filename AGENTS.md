# AGENTS.md - Home Assistant Apps Repository

This repository contains Home Assistant apps (formerly 'add-ons').

## Repository Structure

| App | Description | Location |
|-----|-------------|----------|
| **app-dasher** | WebSocket proxy for dashboard entities | `app-dasher/` |
| **app-shack** | Marketplace compatibility layer for running integrations outside HA | `app-shack/` |
| **app-soloist** | Spotify Soloist bridge with track info + playback controls | `app-soloist/` |

## Conventions (all apps)

- **An s6 `run` script's shebang IS the bashio loader: `#!/command/with-contenv bashio`,
  never `#!/command/with-contenv bash`.** Nothing else sources `/usr/lib/bashio`, so with a
  plain `bash` shebang every `bashio::*` call fails at runtime with `command not found` —
  and the script keeps running, so the app appears to start while its logging and config
  reading silently do nothing. Bashio also enables `set -e -o pipefail -o nounset` for the
  whole script, so guard any parse of untrusted output (e.g. `jq`/`bashio::jq` on a
  Supervisor API response) with `|| true`, or an error page aborts startup.
- Each app is supervised by s6-overlay, so a service needs
  `rootfs/etc/s6-overlay/s6-rc.d/<service>/{run,type,notification-fd,finish,dependencies}`
  (service names here: `dasher`, `shack`, `soloist` — note these are *not* the
  `app-` prefixed slugs) **plus** an entry named after the service in
  `rootfs/etc/s6-overlay/user-bundles.d/user/contents.d/`. A new app that is missing the
  `contents.d` entry is never started.
- **The user bundle goes in `user-bundles.d`, never in `s6-rc.d/user`.** s6-overlay
  3.2.3.2 (both `base-python` and `base-debian` ship it now) reads `user` from
  `/etc/s6-overlay/user-bundles.d` and only accepts `s6-rc.d/user` as a deprecated
  fallback that logs a warning on every start. They are mutually exclusive: while
  `s6-rc.d/user` exists, `rc.init` ignores `user-bundles.d` entirely, so leaving both
  behind means one of them silently does nothing. Service definitions still stay in
  `s6-rc.d/<service>/`; only the `contents.d` entry moves.

## Per-App Documentation

Each app has its own `AGENTS.md` file with specific build instructions, testing commands, and coding guidelines:

- **Dasher**: See `app-dasher/AGENTS.md`
- **Shack**: See `app-shack/AGENTS.md`
- **Soloist**: See `app-soloist/AGENTS.md`