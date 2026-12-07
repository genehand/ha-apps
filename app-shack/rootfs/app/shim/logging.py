"""Logging shim for Home Assistant integrations.

Provides logger instances that prefix messages with integration name, and the
level policy for issues that are detected in someone else's code: a problem
reported against a third-party integration is ``DEBUG`` (it is not Shack's to
fix and nothing here can forward a report to its author), a problem reported
against Shack's own code stays ``WARNING``.
"""

import logging
import sys
from pathlib import Path
from typing import Optional

# Shack installs integrations into ``<config dir>/shim/custom_components/<domain>/``.
_CUSTOM_INTEGRATION_MARKER = '/custom_components/'

# The shim package itself: anything reported against this is a bug here, and is
# logged at WARNING. Deliberately not the app directory - in a checkout the app
# directory also holds ``.venv``, i.e. upstream Home Assistant and every other
# dependency, which are exactly what must be walked past.
_APP_DIR = str(Path(__file__).resolve().parent)
_THIS_FILE = str(Path(__file__).resolve())

# Upstream modules that log a detected-issue report naming the code that tripped
# them: the deprecation reporter (deprecated constants/classes/functions) and
# the usage reporter (``frame.report_usage``).
_UPSTREAM_REPORTERS = ('helpers/deprecation.py', 'helpers/frame.py')


class IntegrationLogger:
    """Logger wrapper that adds integration context."""

    def __init__(self, name: str, integration: Optional[str] = None):
        self._logger = logging.getLogger(name)
        self._integration = integration
        self._name = name

    def _format_message(self, msg: str) -> str:
        """Format message with integration prefix."""
        if self._integration:
            return f"[{self._integration}] {msg}"
        return msg

    def debug(self, msg: str, *args, **kwargs):
        """Log debug message."""
        self._logger.debug(self._format_message(msg), *args, **kwargs)

    def info(self, msg: str, *args, **kwargs):
        """Log info message."""
        self._logger.info(self._format_message(msg), *args, **kwargs)

    def warning(self, msg: str, *args, **kwargs):
        """Log warning message."""
        self._logger.warning(self._format_message(msg), *args, **kwargs)

    def log(self, level: int, msg: str, *args, **kwargs):
        """Log at an explicit level (see ``detected_issue_level``)."""
        self._logger.log(level, self._format_message(msg), *args, **kwargs)

    def error(self, msg: str, *args, **kwargs):
        """Log error message."""
        self._logger.error(self._format_message(msg), *args, **kwargs)

    def critical(self, msg: str, *args, **kwargs):
        """Log critical message."""
        self._logger.critical(self._format_message(msg), *args, **kwargs)

    def exception(self, msg: str, *args, **kwargs):
        """Log exception with traceback."""
        self._logger.exception(self._format_message(msg), *args, **kwargs)

    def setLevel(self, level):
        """Set logging level."""
        self._logger.setLevel(level)

    def isEnabledFor(self, level):
        """Check if level is enabled."""
        return self._logger.isEnabledFor(level)

    def getEffectiveLevel(self):
        """Get effective logging level."""
        return self._logger.getEffectiveLevel()


# Global integration context
_current_integration: Optional[str] = None


def set_current_integration(integration: Optional[str]) -> None:
    """Set the current integration context for logging."""
    global _current_integration
    _current_integration = integration


def get_current_integration() -> Optional[str]:
    """Get the current integration context."""
    return _current_integration


def get_logger(name: str, integration: Optional[str] = None) -> IntegrationLogger:
    """Get a logger with optional integration context.

    Args:
        name: Logger name (usually __name__)
        integration: Optional integration name to prefix messages

    Returns:
        IntegrationLogger instance
    """
    # If no integration specified, use global context
    if integration is None:
        integration = _current_integration

    return IntegrationLogger(name, integration)


# For homeassistant.core.logging compatibility
class HALogger:
    """Compatibility class for homeassistant.core.logging."""

    @staticmethod
    def getLogger(name: str):
        """Get logger - matches HA's API."""
        return get_logger(name)


def is_integration_code(filename: str) -> bool:
    """Return whether *filename* is code of an integration Shack installed.

    Integrations live outside the shim, in ``<config dir>/shim/custom_components``
    (``data/shim/custom_components`` in a checkout, ``/data/shim/...`` in the
    add-on), so the marker is checked before the app directory: the dev layout
    puts the integrations inside the app directory tree.
    """
    return _CUSTOM_INTEGRATION_MARKER in _normalize(filename)


def detected_issue_level(filename: str) -> int:
    """Return the level to report a detected issue in *filename* at.

    ``DEBUG`` for a third-party integration, ``WARNING`` for Shack's own code.
    An unattributable filename (``""``) stays ``WARNING``: a report that cannot
    be pinned on an integration is more likely a bug here.
    """
    return logging.DEBUG if is_integration_code(filename) else logging.WARNING


def _normalize(filename: str) -> str:
    """Return *filename* with forward slashes, for marker checks."""
    return filename.replace('\\', '/')


def _is_upstream_issue_report(record: logging.LogRecord) -> bool:
    """Return whether *record* was logged by HA's issue reporters.

    The reporters log from their own module, so the record's path names the
    reporter, not the offender; the offender is found on the stack.
    """
    pathname = _normalize(record.pathname)
    return any(pathname.endswith(reporter) for reporter in _UPSTREAM_REPORTERS)


def _blames_integration() -> bool:
    """Return whether the innermost relevant frame belongs to an integration.

    Walks out from the logging call, skipping logging plumbing and upstream Home
    Assistant, and answers with the first frame that is either an installed
    integration (``custom_components/<domain>/``, the code upstream's reporters
    name) or the shim (a regression here, whatever called it).
    """
    frame = sys._getframe(1)
    while frame is not None:
        filename = _normalize(frame.f_code.co_filename)
        if filename == _THIS_FILE:
            # This module: the filter (or a caller of it) is not the offender.
            frame = frame.f_back
            continue
        if _CUSTOM_INTEGRATION_MARKER in filename:
            return True
        if filename.startswith(_APP_DIR):
            return False
        frame = frame.f_back
    return False


class IntegrationIssueFilter(logging.Filter):
    """Report upstream's detected-issue warnings about integrations at DEBUG.

    Home Assistant's reporters name the code that tripped them, once per call
    site::

        The deprecated constant CONCENTRATION_MICROGRAMS_PER_CUBIC_METER was
        used from dyson_local. It will be removed in HA Core 2027.8. Use
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER instead, please report it to
        the author of the 'dyson_local' custom integration

        Detected that custom integration 'x' does something at ...

    Nothing in that is actionable here: the integration is third-party, and
    Shack has no issue tracker to forward the report to. Such a record is
    demoted to ``DEBUG`` and dropped unless debug logging is enabled for the
    reporting logger (``integration_log_levels: {homeassistant.const: DEBUG}``,
    or a global ``DEBUG``). A report that cannot be traced to a custom
    integration - the shim's own code tripped it - stays at ``WARNING``.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Demote *record* if it blames an integration; return whether to emit."""
        if record.levelno != logging.WARNING:
            return True
        if not (_is_upstream_issue_report(record) and _blames_integration()):
            return True
        record.levelno = logging.DEBUG
        record.levelname = logging.getLevelName(logging.DEBUG)
        # The caller asked for WARNING, so the logger's own level let the record
        # through; honour DEBUG semantics by requiring debug logging for it.
        return logging.getLogger(record.name).isEnabledFor(logging.DEBUG)


def setup_logging(level: int = logging.INFO) -> None:
    """Setup logging configuration.

    This should be called once during startup.
    """
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
