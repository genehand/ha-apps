# Code Style, Errors and Logging

## Style

- **Indentation**: 4 spaces (no tabs)
- **Line length**: 100 characters maximum
- **Quotes**: Use single quotes for strings unless double quotes are needed
- **Docstrings**: Use triple quotes for function/class documentation
- **Type hints**: Encouraged for new code

## Naming Conventions

- **Variables**: `snake_case` (e.g., `client_entities`, `ha_host`)
- **Constants**: `UPPER_SNAKE_CASE` (e.g., `HA_HOST`, `PROXY_PORT`)
- **Functions**: `snake_case` (e.g., `proxy_handler`, `get_client_ip`)
- **Classes**: `PascalCase`
- **Private functions**: `_leading_underscore` (e.g., `_check_attribute_match`)

## Error Handling

Use try-except blocks for I/O operations:

```python
try:
    with open(CONFIG_FILE_PATH, 'r') as f:
        config = json.load(f)
except FileNotFoundError:
    logger.error("Configuration file not found: /data/options.json")
```

Integration code is untrusted: a broken integration must fail its own setup, not the
app. Anything that runs per-integration (platform setup, device registration, config
flows) logs and skips the offending unit rather than propagating — see
[`device-registry.md`](device-registry.md) for the pattern.

## Logging

Use the pre-configured colorlog logger:

```python
logger.debug("Detailed debugging info")
logger.info("General information")
logger.warning("Warning messages")
logger.error("Error messages with exception info")
```

### Levels for issues detected in someone else's code

An issue detected *in an integration* is `DEBUG`; an issue detected *in this app*
is `WARNING`. Nothing an installed integration does is actionable here — it is
third-party, and Shack has no issue tracker to forward a report to — so a
`WARNING` in the log is a claim about `shim/`, and that is the only reading that
stays useful.

`shim.logging.detected_issue_level(filename)` implements that split for a report
that names a calling file (`shim/stubs/helpers.py` uses it for the deprecated
device-info mapping surface). For upstream Home Assistant reports —
`helpers/deprecation.py` ("The deprecated constant X was used from dyson_local…")
and `helpers/frame.py` ("Detected that custom integration 'x'…") — the level is
decided in `IntegrationIssueFilter`, installed on the log handler in `main.py`:
it demotes the record to `DEBUG` when the innermost frame that is neither
logging plumbing nor upstream HA belongs to an integration, and drops it unless
debug logging is on for the reporting logger. A record that cannot be traced to
an integration (upstream's "no integration found" branch, i.e. the shim tripped
it) is left at `WARNING`.

To see the demoted reports, enable debug for the reporting logger rather than
the whole app:

```yaml
integration_log_levels:
  homeassistant.const: DEBUG
  homeassistant.helpers.deprecation: DEBUG
```
