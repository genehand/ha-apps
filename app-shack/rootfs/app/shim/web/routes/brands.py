"""Integration brand image routes.

A custom integration may ship a ``brand/`` directory next to its
``manifest.json`` (``icon.png``, ``logo.png`` plus dark and ``@2x`` variants).
Home Assistant serves those local files first and only then reaches for the
brands CDN (``homeassistant/components/brands``); this route mirrors that
order, so the UI shows the same image the Marketplace would.

Images are read from the installed integration directory only. The requested
image name is checked against an allow-list, so a request can never reach
anything but ``<integration>/brand/<allowed image name>``.
"""

import logging
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from ..const import BRAND_IMAGE_FALLBACKS, BRAND_IMAGES, BRANDS_CDN_URL

_LOGGER = logging.getLogger(__name__)

# Same shape as homeassistant.core.valid_domain, which the HA brands view uses.
_DOMAIN_RE = re.compile(r"^[a-z0-9_]+$")

# Brand files only change when the integration is updated, so a short browser
# cache is safe and keeps the list from re-requesting an icon per row.
_CACHE_CONTROL = "public, max-age=3600"


def resolve_brand_image(brand_dir: Path, image: str) -> Path | None:
    """Return the brand file to serve for ``image``, or None.

    Tries the requested name first, then the CDN's fallback chain (a brand dir
    with only ``icon.png`` still answers ``logo.png`` and ``dark_logo.png``).
    """
    for candidate in (image, *BRAND_IMAGE_FALLBACKS.get(image, ())):
        path = brand_dir / candidate
        if path.is_file():
            return path
    return None


def register_routes(app: FastAPI, shim_manager, template_dir: Path) -> None:
    """Register brand image routes."""

    @app.get("/brands/{domain}/{image}")
    async def brand_image(domain: str, image: str):
        """Serve an integration's brand image, local file first, CDN second."""
        if not _DOMAIN_RE.match(domain) or image not in BRAND_IMAGES:
            raise HTTPException(status_code=404, detail="Unknown brand image")

        integration_path = shim_manager.get_integration_manager().get_integration_path(
            domain
        )
        if integration_path is not None:
            path = resolve_brand_image(integration_path / "brand", image)
            if path is not None:
                return FileResponse(
                    path,
                    media_type="image/png",
                    headers={"Cache-Control": _CACHE_CONTROL},
                )

        # Not shipped locally (or not installed at all): let the browser ask the
        # CDN directly. It answers 404 for unknown domains, and the template's
        # onerror handler falls back to a letter mark. The redirect is never
        # cached, so installing an integration switches its icon to the local
        # file on the next page load.
        return RedirectResponse(
            url=f"{BRANDS_CDN_URL}/brands/{domain}/{image}",
            status_code=302,
            headers={"Cache-Control": "no-store"},
        )
