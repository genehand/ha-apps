"""Tests for Shack's logging level policy for detected issues.

An issue reported against an installed integration (a deprecation, an upstream
``report_usage``) is ``DEBUG``: the integration is third-party and nothing here
can forward the report to its author. An issue reported against Shack's own code
stays ``WARNING``, because that one is a bug in this repo.
"""

import logging
from pathlib import Path

import pytest

from shim.logging import (
    IntegrationIssueFilter,
    detected_issue_level,
    is_integration_code,
)

# What upstream's reporters have as ``record.pathname``.
DEPRECATION_REPORTER = (
    '/usr/local/lib/python3.14/site-packages/homeassistant/helpers/deprecation.py'
)
FRAME_REPORTER = '/usr/local/lib/python3.14/site-packages/homeassistant/helpers/frame.py'
# Where the integration's own code lives, in the add-on and in a checkout.
ADDON_INTEGRATION_FILE = '/data/shim/custom_components/dyson_local/sensor.py'
DEV_INTEGRATION_FILE = 'data/shim/custom_components/dyson_local/sensor.py'
# A file of this app that is not logging.
APP_FILE = 'shim/entity.py'

LOGGER_NAME = 'homeassistant.const'


def _call_from(filename, func, *args):
    """Run ``func(*args)`` in a frame whose ``__file__`` is *filename*.

    The reporters walk the stack, so a test has to stand in for the code that
    tripped them; ``compile`` is the only way to give a frame a chosen filename.
    """
    namespace = {'_func': func, '_args': args}
    return eval(compile('_func(*_args)', filename, 'eval'), namespace)


def _record(level=logging.WARNING, pathname=DEPRECATION_REPORTER, name=LOGGER_NAME):
    """Return the record upstream's deprecation reporter would log."""
    return logging.LogRecord(
        name, level, pathname, 1, 'The deprecated constant X was used', (), None
    )


def _repo_file(relative: str):
    """Return *relative* resolved against the app directory (``rootfs/app``)."""
    return Path(__file__).resolve().parents[1] / relative


class TestIntegrationCodeDetection:
    """``is_integration_code`` / ``detected_issue_level``."""

    @pytest.mark.parametrize(
        'filename',
        [
            ADDON_INTEGRATION_FILE,
            DEV_INTEGRATION_FILE,
            'C:\\data\\shim\\custom_components\\x\\s.py',
        ],
    )
    def test_integration_paths(self, filename):
        """Both separators and both layouts are recognised."""
        assert is_integration_code(filename)

    @pytest.mark.parametrize(
        'filename', ['shim/entity.py', '/app/shim/manager.py', '', '/usr/lib/python3.14/os.py']
    )
    def test_other_paths(self, filename):
        """Shack's code, stdlib and unknown files are not integrations."""
        assert not is_integration_code(filename)

    def test_levels(self):
        """Integrations are DEBUG, everything else stays WARNING."""
        assert detected_issue_level(ADDON_INTEGRATION_FILE) == logging.DEBUG
        assert detected_issue_level(str(_repo_file(APP_FILE))) == logging.WARNING
        assert detected_issue_level('') == logging.WARNING


class TestIntegrationIssueFilter:
    """The handler filter that demotes upstream's integration reports."""

    def test_integration_report_becomes_debug(self, caplog):
        """A deprecation from integration code is demoted, not warned."""
        record = _record()
        with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
            keep = _call_from(ADDON_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == logging.DEBUG
        assert record.levelname == 'DEBUG'

    def test_integration_report_dropped_without_debug(self, caplog):
        """At INFO it is dropped, which is what moving it to DEBUG means."""
        record = _record()
        with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
            keep = _call_from(ADDON_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is False
        assert record.levelno == logging.DEBUG

    def test_dev_layout_integration_report_becomes_debug(self, caplog):
        """A checkout keeps integrations inside the app dir; the marker wins."""
        record = _record()
        with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
            keep = _call_from(DEV_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == logging.DEBUG

    def test_report_against_shim_code_stays_warning(self, caplog):
        """The shim tripping a deprecation is a bug here: keep the warning."""
        record = _record()
        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            keep = _call_from(str(_repo_file(APP_FILE)), IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == logging.WARNING
        assert record.levelname == 'WARNING'

    def test_report_without_integration_stays_warning(self, caplog):
        """Upstream's "no integration found" branch is not demoted."""
        record = _record()
        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            keep = _call_from(
                '/usr/lib/python3.14/threading.py', IntegrationIssueFilter().filter, record
            )
        assert keep is True
        assert record.levelno == logging.WARNING

    def test_frame_reporter_is_filtered_too(self, caplog):
        """``report_usage`` reports are the same family of message."""
        record = _record(pathname=FRAME_REPORTER)
        with caplog.at_level(logging.DEBUG, logger=LOGGER_NAME):
            keep = _call_from(ADDON_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == logging.DEBUG

    @pytest.mark.parametrize(
        'pathname', ['/app/shim/integrations/loader.py', '/app/shim/registries.py']
    )
    def test_other_warnings_are_untouched(self, pathname, caplog):
        """Shack's own warnings about an integration are not deprecation reports."""
        record = _record(pathname=pathname)
        with caplog.at_level(logging.WARNING, logger=LOGGER_NAME):
            keep = _call_from(ADDON_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == logging.WARNING

    @pytest.mark.parametrize('level', [logging.INFO, logging.ERROR, logging.CRITICAL])
    def test_non_warnings_are_untouched(self, level):
        """Only WARNING is demoted; errors from an integration still surface."""
        record = _record(level=level)
        keep = _call_from(ADDON_INTEGRATION_FILE, IntegrationIssueFilter().filter, record)
        assert keep is True
        assert record.levelno == level


class TestDeviceInfoMappingReportLevel:
    """The shim's own "deprecated mapping" report follows the same policy."""

    def _report(self, caplog, caller_file):
        """Trip the dict surface of ``DeviceInfo`` from *caller_file*."""
        from shim.stubs import helpers as helpers_stub

        helpers_stub._deprecated_mapping_reports.clear()
        info = helpers_stub.DeviceInfo(name='Kitchen')
        with caplog.at_level(logging.DEBUG, logger='shim.stubs.helpers'):
            _call_from(caller_file, info.get, 'name')
        return [r for r in caplog.records if 'deprecated as device infos' in r.getMessage()]

    def test_integration_use_is_debug(self, caplog):
        """An integration still on the dict surface is not warned about."""
        records = self._report(caplog, ADDON_INTEGRATION_FILE)
        assert [r.levelno for r in records] == [logging.DEBUG]

    def test_shim_use_is_warning(self, caplog):
        """A use from this app is a regression and stays a warning."""
        records = self._report(caplog, str(_repo_file(APP_FILE)))
        assert [r.levelno for r in records] == [logging.WARNING]
