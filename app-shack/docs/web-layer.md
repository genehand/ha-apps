# Web Layer Architecture

The web UI (`shim/web/`) is built with FastAPI and Jinja2 templates using a modular
route structure. Styling comes from Blades CSS via CDN (`BLADES_CSS_URL`), the
maintained successor to Pico CSS; it keeps the `--pico-*` custom properties the
templates depend on. The small set of color utilities (`.text-muted`, `.text-jade`,
…) is defined in `templates/base.html`, since Blades does not ship Pico's optional
color-utility plugin.

```
shim/web/
├── app.py              # WebUI class, FastAPI setup, route registration
├── const.py            # Web-specific constants
├── schema.py           # Pydantic models for API request/response validation
├── renderers.py        # Template rendering helpers
├── supervisor.py       # Supervisor API client wrapper
├── translations.py     # Translation string utilities
└── routes/             # Route handlers by domain
    ├── __init__.py
    ├── api.py          # REST API endpoints (states, services, events)
    ├── auth.py         # Authentication routes
    ├── brands.py       # Integration brand images (brand/ dir, then brands CDN)
    ├── config_flows.py # Config flow UI (wizard steps, forms)
    ├── credentials.py  # Application credentials management
    ├── fragments.py    # HTMX fragment endpoints
    └── integrations.py # Integration list, detail, enable/disable/remove
```

## Adding New Routes

When adding new web endpoints:

1. **Pick the right module**: Add to an existing route file by domain, or create a new one under `routes/`
2. **Use `register_routes(app, shim_manager, template_dir)`**: Each module exposes this function signature
3. **Register in `WebUI._register_routes()`**: Import and call the module's `register_routes` in `app.py`
4. **Keep `app.py` thin**: Only FastAPI setup and route registration belong in `app.py`

## Brand Images

A custom integration may ship a `brand/` directory next to its `manifest.json`
(`icon.png`, `logo.png`, `icon@2x.png`, plus `dark_*` variants). `GET
/brands/{domain}/{image}` mirrors `homeassistant/components/brands`:

1. Serve the file the integration ships, applying the same fallback chain the
   brands CDN build uses (`logo.png` → `icon.png`, `dark_logo.png` →
   `dark_icon.png` → `logo.png` → `icon.png`, …) — see `web/const.py`.
2. Otherwise `302` to `https://brands.home-assistant.io/brands/{domain}/{image}`,
   which also covers integrations that are not installed yet.

`{image}` is checked against `BRAND_IMAGES`, so the route can only ever read
`<integration>/brand/<allowed name>`; `{domain}` must match `^[a-z0-9_]+$`.

Templates use the `brand_mark` macro in `templates/_brand.html`: the installed
list passes `icon.png` / `dark_icon.png`, the detail page `logo.png` /
`dark_logo.png`. Both images are emitted and CSS on `[data-theme="dark"]`
picks one, so the manual theme toggle needs no round trip; if neither loads the
macro's letter mark shows instead. URL prefixes stay relative (`brands/` from
the index, `../brands/` from the detail page) for HA ingress.

## Related

- Redirect paths and HA ingress → [`web-ingress.md`](web-ingress.md)
- Config flow wizard steps → [`config-flows.md`](config-flows.md)
- Schema markers (`vol.Required` / `vol.UNDEFINED`) → [`probatio.md`](probatio.md)
