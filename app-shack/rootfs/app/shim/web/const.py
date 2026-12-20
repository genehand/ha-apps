"""Constants for the Web UI.

CDN URLs, error message translations, and other static configuration.
"""

# CDN URLs for CSS and JS libraries
# Blades is the maintained successor to Pico CSS (and a drop-in replacement:
# it keeps the --pico-* CSS variables the templates style against).
BLADES_CSS_URL = "https://cdn.jsdelivr.net/npm/@sveti/blades@3/css/blades.min.css"

# https://htmx.org/docs/#installing
HTMX_URL = "https://cdn.jsdelivr.net/npm/htmx.org@2.0.11/dist/htmx.min.js"
HTMX_SRI = "sha384-2OatzQy1H+Zd/IIrjr1TcuDGqLXeHhbooAyJY1KdQMKnr4LZ22k31GBLdYKHmVjg"

# Integration brand assets, mirroring homeassistant/components/brands/const.py.
# Custom integrations may ship a ``brand/`` directory; when they do not, the
# CDN serves the logo Home Assistant knows for that domain (and 404s for the
# rest, which the UI turns into a letter mark).
BRANDS_CDN_URL = "https://brands.home-assistant.io"
BRAND_IMAGES = frozenset(
    {
        "icon.png",
        "logo.png",
        "icon@2x.png",
        "logo@2x.png",
        "dark_icon.png",
        "dark_logo.png",
        "dark_icon@2x.png",
        "dark_logo@2x.png",
    }
)

# Fallback chains from the same module: the CDN build tries these in order, so
# a brand dir that only ships ``icon.png`` still answers ``logo.png`` and
# ``dark_*`` requests.
BRAND_IMAGE_FALLBACKS = {
    "logo.png": ("icon.png",),
    "icon@2x.png": ("icon.png",),
    "logo@2x.png": ("logo.png", "icon.png"),
    "dark_icon.png": ("icon.png",),
    "dark_logo.png": ("dark_icon.png", "logo.png", "icon.png"),
    "dark_icon@2x.png": ("icon@2x.png", "icon.png"),
    "dark_logo@2x.png": (
        "dark_icon@2x.png",
        "logo@2x.png",
        "logo.png",
        "icon.png",
    ),
}

# Error message translations for config flow errors
ERROR_TRANSLATIONS = {
    "invalid_auth": "Invalid credentials. Please check your username/password.",
    "cannot_connect": "Cannot connect to device. Please check the IP address and ensure the device is online.",
    "cannot_find": "Cannot find device. Please check your network connection.",
    "invalid_host": "Invalid host address. Please check the IP address.",
    "unknown": "An unknown error occurred. Please try again.",
    "cannot_parse_wifi_info": "Failed to parse WiFi information. Please check your SSID and password.",
}
