"""Stub for ``homeassistant.loader``.

The shim does not load integrations the way Home Assistant does -- there is no
component discovery, no ``Integration`` objects in ``hass.data``, no manifest
resolution -- so this module exists only because adopted helpers import it:

- ``helpers.frame`` imports ``Integration``, ``async_get_issue_integration`` and
  ``async_suggest_report_issue`` at module scope (since HA 2026.12, through
  ``helpers.issue_registry``).
- ``helpers.deprecation`` imports ``async_suggest_report_issue`` on every
  deprecation report.

The answers are what upstream gives for a custom integration that has no known
issue tracker, which is every integration Shack installs. A real loader is not an
option: the wheel's imports ``homeassistant.core``'s model layer and looks
integrations up in ``hass.data``.
"""

import sys
import types


class Integration:
    """Placeholder for upstream's ``loader.Integration``.

    Used for annotations, and for ``is_built_in``/``domain`` when a report is
    built. The shim never constructs one: ``async_get_issue_integration`` returns
    ``None``, exactly as upstream does for an integration it cannot resolve.
    """

    domain = ""
    is_built_in = False
    manifest = None


def async_get_issue_integration(hass, integration_domain):
    """Return ``None``: there is no core loader to resolve a domain from."""
    return None


def async_get_issue_tracker(
    hass, *, integration=None, integration_domain=None, module=None
):
    """Return ``None``: a Marketplace integration ships its own tracker."""
    return None


def async_suggest_report_issue(
    hass, *, integration=None, integration_domain=None, module=None
):
    """Return upstream's blurb for an integration without an issue tracker."""
    if integration is not None:
        integration_domain = getattr(integration, "domain", None) or integration_domain
    if not integration_domain:
        return "report it to the custom integration author"
    return f"report it to the author of the '{integration_domain}' custom integration"


def create_loader_stub(homeassistant):
    """Register the ``homeassistant.loader`` stub module."""
    loader_stub = types.ModuleType("homeassistant.loader")
    loader_stub.Integration = Integration
    loader_stub.async_get_issue_integration = async_get_issue_integration
    loader_stub.async_get_issue_tracker = async_get_issue_tracker
    loader_stub.async_suggest_report_issue = async_suggest_report_issue

    homeassistant.loader = loader_stub
    sys.modules["homeassistant.loader"] = loader_stub
    return loader_stub
