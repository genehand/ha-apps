"""Tests for the integration brand asset route.

A custom integration can ship a ``brand/`` directory next to its
``manifest.json``. The route serves that file first and only then redirects to
the brands CDN, mirroring ``homeassistant/components/brands``. These tests pin
that order, the CDN fallback chains, and the allow-list that keeps a request
from reaching any file outside ``<integration>/brand``.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from shim.web.const import BRANDS_CDN_URL
from shim.web.renderers import render_template
from shim.web.routes.brands import register_routes, resolve_brand_image

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "shim" / "web" / "templates"

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24


def _write_brand_file(
    integration_dir: Path, name: str, data: bytes = PNG_BYTES
) -> Path:
    """Create ``integration_dir/brand/<name>`` with PNG-ish content."""
    brand_dir = integration_dir / "brand"
    brand_dir.mkdir(parents=True, exist_ok=True)
    path = brand_dir / name
    path.write_bytes(data)
    return path


def _build_client(integration_dir):
    """Register the brands routes against a mocked shim_manager."""
    app = FastAPI()
    shim_manager = MagicMock()
    shim_manager.get_integration_manager.return_value.get_integration_path.return_value = integration_dir
    register_routes(app, shim_manager, TEMPLATE_DIR)
    return TestClient(app)


class TestResolveBrandImage:
    """The requested name is tried first, then the CDN fallback chain."""

    def test_serves_requested_file(self, tmp_path):
        expected = _write_brand_file(tmp_path, "icon.png")
        assert resolve_brand_image(tmp_path / "brand", "icon.png") == expected

    @pytest.mark.parametrize(
        "requested",
        [
            "logo.png",
            "logo@2x.png",
            "icon@2x.png",
            "dark_icon.png",
            "dark_logo.png",
            "dark_icon@2x.png",
            "dark_logo@2x.png",
        ],
    )
    def test_icon_only_brand_dir_answers_every_variant(self, tmp_path, requested):
        expected = _write_brand_file(tmp_path, "icon.png")
        assert resolve_brand_image(tmp_path / "brand", requested) == expected

    def test_exact_match_wins_over_fallback(self, tmp_path):
        _write_brand_file(tmp_path, "icon.png")
        dark = _write_brand_file(tmp_path, "dark_icon.png")
        assert resolve_brand_image(tmp_path / "brand", "dark_icon.png") == dark

    def test_unknown_image_returns_none(self, tmp_path):
        _write_brand_file(tmp_path, "icon.png")
        assert resolve_brand_image(tmp_path / "brand", "screenshot.png") is None

    def test_missing_brand_dir_returns_none(self, tmp_path):
        assert resolve_brand_image(tmp_path / "brand", "icon.png") is None


class TestBrandRoute:
    """Route behaviour: local file, CDN redirect, and input validation."""

    def test_serves_local_brand_file(self, tmp_path):
        _write_brand_file(tmp_path, "icon.png")
        response = _build_client(tmp_path).get("/brands/dreo/icon.png")
        assert response.status_code == 200
        assert response.content == PNG_BYTES
        assert response.headers["content-type"] == "image/png"
        assert "max-age" in response.headers["cache-control"]

    def test_logo_falls_back_to_icon(self, tmp_path):
        _write_brand_file(tmp_path, "icon.png")
        response = _build_client(tmp_path).get("/brands/dreo/logo.png")
        assert response.status_code == 200
        assert response.content == PNG_BYTES

    def test_integration_without_brand_dir_redirects_to_cdn(self, tmp_path):
        (tmp_path / "brand").mkdir()  # manifest exists, no assets shipped
        response = _build_client(tmp_path).get(
            "/brands/dreo/icon.png", follow_redirects=False
        )
        assert response.status_code == 302
        assert response.headers["location"] == f"{BRANDS_CDN_URL}/brands/dreo/icon.png"

    def test_uninstalled_domain_redirects_to_cdn(self):
        response = _build_client(None).get(
            "/brands/moonraker/icon.png", follow_redirects=False
        )
        assert response.status_code == 302
        assert response.headers["location"] == (
            f"{BRANDS_CDN_URL}/brands/moonraker/icon.png"
        )

    @pytest.mark.parametrize(
        "path",
        [
            "/brands/dreo/evil.png",  # not an allowed image name
            "/brands/dreo/../manifest.json",  # traversal attempt
            "/brands/Dreo/icon.png",  # domain must be lowercase
            "/brands/dreo/ICON.png",
        ],
    )
    def test_rejects_names_outside_the_allow_list(self, tmp_path, path):
        (tmp_path / "brand").mkdir()
        _write_brand_file(tmp_path, "icon.png")
        assert _build_client(tmp_path).get(path).status_code == 404


class TestBrandMarksInTemplates:
    """The list shows icon.png, the Manage page shows logo.png."""

    def _integration(self) -> dict:
        return {
            "domain": "dreo",
            "name": "Dreo",
            "version": "1.0.0",
            "description": "Dreo integration",
            "source": "hacs_default",
            "repository_url": "https://github.com/owner/dreo",
            "enabled": True,
            "update_available": False,
            "latest_version": None,
        }

    def test_index_renders_icon_for_each_installed_integration(self):
        html = render_template(
            TEMPLATE_DIR,
            "index.html",
            request=MagicMock(),
            integrations=[self._integration()],
            available=[],
            custom_repos=[],
            is_loading=False,
            github_authenticated=False,
        )
        assert 'src="brands/dreo/icon.png"' in html
        assert 'src="brands/dreo/dark_icon.png"' in html
        assert "brand-initials" in html

    def test_manage_page_renders_logo(self):
        html = render_template(
            TEMPLATE_DIR,
            "integration_detail.html",
            request=MagicMock(),
            integration=self._integration(),
            entries=[],
            entities=[],
            devices=[],
        )
        assert 'src="../brands/dreo/logo.png"' in html
        assert 'src="../brands/dreo/dark_logo.png"' in html
