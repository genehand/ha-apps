"""Tests for the DeviceInfo mapping compatibility layer.

Since HA 2026.11 ``DeviceInfo`` is a dataclass with ``UNDEFINED``-valued unset
fields, and ``as_dict()`` returns only the set fields. The pre-2026.11
``TypedDict`` mapping surface (item access, ``get``, ``update``, ``**info``,
``"name" in info``) still works as a compatibility layer - integrations such as
localtuya's ``device_info[ATTR_VIA_DEVICE] = ...`` still use it. These tests pin
down both surfaces.
"""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

# Add the app directory to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from shim.stubs.helpers import DeviceInfo

from homeassistant.helpers.typing import UNDEFINED


class TestDeviceInfoDictProtocol:
    """Tests for item access on the DeviceInfo dataclass."""

    def test_item_assignment_maps_to_known_field(self):
        """Item assignment on a field name updates the attribute."""
        info = DeviceInfo(identifiers={('tuya', 'local_d1')}, name='Kitchen')
        info['via_device'] = ('tuya', 'local_gw')
        assert info.via_device == ('tuya', 'local_gw')
        assert info['via_device'] == ('tuya', 'local_gw')

    def test_item_read_of_known_field(self):
        """Item reads and get() return the field value."""
        info = DeviceInfo(name='Kitchen', sw_version='3.5')
        assert info['name'] == 'Kitchen'
        assert info.get('name') == 'Kitchen'
        assert info.get('missing_key', 'fallback') == 'fallback'

    def test_item_read_of_unknown_key_raises_key_error(self):
        """Reading a key that is neither a field nor stored raises KeyError."""
        info = DeviceInfo(name='Kitchen')
        with pytest.raises(KeyError):
            info['no_such_key']

    def test_unknown_keys_kept_in_extra(self):
        """Keys that are not fields are stored and retrieved unchanged."""
        info = DeviceInfo(name='Kitchen')
        info['future_ha_key'] = 'some value'
        assert info['future_ha_key'] == 'some value'
        assert info.get('future_ha_key') == 'some value'
        assert 'future_ha_key' in info
        assert info.keys()[-1] == 'future_ha_key'

    def test_unset_fields_are_undefined_not_defaults(self):
        """Unset fields are UNDEFINED and absent from the mapping (HA 2026.11)."""
        from homeassistant.helpers.typing import UNDEFINED

        info = DeviceInfo()
        assert 'identifiers' not in info
        assert 'via_device' not in info
        assert info.identifiers is UNDEFINED
        assert info.via_device is UNDEFINED
        assert info.as_dict() == {}
        assert 'no_such_key' not in info

    def test_reading_an_unset_field_raises_key_error(self):
        """Item access to an unset field raises, like upstream's compat layer."""
        info = DeviceInfo(name='Kitchen')
        assert info['name'] == 'Kitchen'
        with pytest.raises(KeyError):
            info['manufacturer']

    def test_as_dict_returns_only_set_fields(self):
        """as_dict() drops UNDEFINED and keeps explicit None (a real value)."""
        info = DeviceInfo(name='Kitchen', via_device_id=None)
        assert info.as_dict() == {'name': 'Kitchen', 'via_device_id': None}

    def test_update_from_mapping_pairs_and_kwargs(self):
        """update() accepts mappings, iterables of pairs, and kwargs."""
        info = DeviceInfo()
        info.update({'name': 'Kitchen'})
        info.update([('model', 'Model X')])
        info.update(manufacturer='Tuya')
        assert info.name == 'Kitchen'
        assert info.model == 'Model X'
        assert info.manufacturer == 'Tuya'

    def test_items_values_keys_include_fields_and_extra(self):
        """keys()/values()/items() cover set fields and extra keys."""
        info = DeviceInfo(name='Kitchen')
        info['future_ha_key'] = 1
        assert info.keys() == ['name', 'future_ha_key']
        assert info['name'] == 'Kitchen'
        items = dict(info.items())
        assert items['name'] == 'Kitchen'
        assert items['future_ha_key'] == 1
        assert 'via_device' not in info.keys()

    def test_iteration_yields_keys(self):
        """Iterating the object yields its keys like a dict."""
        info = DeviceInfo(name='Kitchen')
        assert 'name' in list(info)

    def test_delitem_resets_field_to_default(self):
        """Deleting a field key unsets it again (HA 2026.11: assign UNDEFINED)."""
        from homeassistant.helpers.typing import UNDEFINED

        info = DeviceInfo(name='Kitchen')
        info['via_device'] = ('tuya', 'local_gw')
        del info['via_device']
        assert info.via_device is UNDEFINED
        assert 'via_device' not in info
        assert 'via_device' not in info.as_dict()

    def test_delitem_removes_extra_key(self):
        """Deleting a non-field key removes it from the extras storage."""
        info = DeviceInfo()
        info['future_ha_key'] = 1
        del info['future_ha_key']
        assert 'future_ha_key' not in info

    def test_constructor_kwargs_still_populate_fields(self):
        """Constructor kwargs and attribute access keep working."""
        info = DeviceInfo(
            identifiers={('tuya', 'local_d1')},
            name='Kitchen',
            via_device_id='abc123',
        )
        assert info.identifiers == {('tuya', 'local_d1')}
        assert info.name == 'Kitchen'
        assert info.via_device_id == 'abc123'

    def test_equality_and_repr_ignore_extra(self):
        """Equality and repr are unaffected by the extras storage."""
        info = DeviceInfo(name='Kitchen')
        info['future_ha_key'] = 1
        assert DeviceInfo(name='Kitchen') == info
        assert 'future_ha_key' not in repr(info)

    def test_get_device_info_attr_still_reads_both_styles(self):
        """The shim's attr helper reads fields set either way."""
        from shim.entity import get_device_info_attr

        info = DeviceInfo(name='Kitchen')
        info['via_device'] = ('tuya', 'local_gw')
        assert get_device_info_attr(info, 'name') == 'Kitchen'
        assert get_device_info_attr(info, 'via_device') == ('tuya', 'local_gw')


class TestDeviceInfoDeprecatedMappingWarnings:
    """HA 2026.12 deprecates the dict protocol the layer above provides.

    Upstream keeps it only until 2027.12 and reports each use with "which is
    deprecated as device infos are dataclasses". The shim logs the same warning
    (once per call site) so an integration author hears about it here rather than
    after the removal.
    """

    def _warnings(self, caplog, use):
        """Run ``use(info)`` and return the deprecation warnings logged."""
        import logging

        from shim.stubs import helpers as helpers_stub

        # The de-duplication is per call site and process-wide; clear it so a
        # repeated run of this file still logs.
        helpers_stub._deprecated_mapping_reports.clear()
        info = DeviceInfo(name='Kitchen', model='K1')
        with caplog.at_level(logging.WARNING):
            use(info)
        return [
            record.getMessage()
            for record in caplog.records
            if 'deprecated as device infos are dataclasses' in record.getMessage()
        ]

    def test_item_read_and_write_are_reported(self, caplog):
        """Item access names the use and the replacement."""
        def use(info):
            info['name']
            info['sw_version'] = '1.0'

        warnings = self._warnings(caplog, use)
        assert any("reads `DeviceInfo['name']`" in w for w in warnings)
        assert any("sets `DeviceInfo['sw_version']`" in w for w in warnings)
        assert all('2027.12' in w for w in warnings)

    def test_contains_get_keys_items_update_are_reported(self, caplog):
        """The rest of the mapping surface is reported too."""
        def use(info):
            'name' in info
            info.get('model')
            info.keys()
            info.items()
            info.update({'model': 'K2'})

        warnings = self._warnings(caplog, use)
        for expected in (
            'checks if',
            'calls `DeviceInfo.get(',
            'calls `DeviceInfo.keys()',
            'calls `DeviceInfo.items()',
            'calls `DeviceInfo.update()',
        ):
            assert any(expected in w for w in warnings), expected

    def test_as_dict_and_attributes_are_not_reported(self, caplog):
        """``as_dict()`` and attribute access are the supported surface."""
        def use(info):
            info.as_dict()
            info.name
            info.model

        assert self._warnings(caplog, use) == []

    def test_child_device_info_reports_its_own_name(self, caplog):
        """The warning names the class the integration is using."""
        from shim.stubs.helpers import ChildDeviceInfo

        child = ChildDeviceInfo(identifiers={('x', 'y')}, parent_device_id='p')
        import logging

        with caplog.at_level(logging.WARNING):
            child['name'] = 'Outlet 1'
        assert any('ChildDeviceInfo' in r.getMessage() for r in caplog.records)


class TestDeviceInfoLocaltuyaPattern:
    """Regression tests reproducing the localtuya device_info pattern.

    localtuya's entity.py builds a DeviceInfo and then, for sub-devices,
    item-assigns the legacy via-device link:

        device_info[ATTR_VIA_DEVICE] = (DOMAIN, f"local_{gateway.id}")

    Under real HA this works because DeviceInfo is a dict; it must not raise
    under the shim either.
    """

    @pytest.mark.asyncio
    async def test_subdevice_device_info_does_not_raise(self):
        """Evaluate the real localtuya property for a sub-device entity.

        localtuya 2026.10.0 switched from the legacy ``via_device`` tuple to
        ``via_device_id``, resolved through
        ``dr.async_get_device_id_by_identifier()`` (HA >= 2026.8). That helper
        raises when the gateway device is not in the registry, so the test seeds
        the gateway and then asserts whichever form this localtuya version emits.
        """
        from shim.core import HomeAssistant
        from shim.import_patch import ImportPatcher

        data_shim = Path(__file__).parent.parent / 'data' / 'shim'
        sys.path.insert(0, str(data_shim))
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                hass = HomeAssistant(Path(tmpdir))
                patcher = ImportPatcher(hass)
                patcher.patch()
                try:
                    from custom_components.localtuya.entity import LocalTuyaEntity
                    from homeassistant.const import ATTR_VIA_DEVICE
                    from homeassistant.helpers import device_registry as dr
                    from homeassistant.helpers.device_registry import DeviceInfo

                    gateway = dr.async_get(hass).async_get_or_create(
                        config_entry_id='entry1',
                        identifiers={('localtuya', 'local_gw1')},
                        name='Gateway',
                    )

                    entity = object.__new__(LocalTuyaEntity)
                    entity.hass = hass
                    entity._device_config = SimpleNamespace(
                        id='d1',
                        name='Sub device',
                        model='Model',
                        protocol_version='3.5',
                    )
                    entity._device = SimpleNamespace(
                        id='sub1',
                        is_subdevice=True,
                        gateway=SimpleNamespace(id='gw1'),
                        _entry=SimpleNamespace(entry_id='entry1'),
                    )

                    info = entity.device_info
                    assert isinstance(info, DeviceInfo)
                    assert info.identifiers == {('localtuya', 'local_d1')}
                    if hasattr(dr, 'async_get_device_id_by_identifier'):
                        # HA >= 2026.8 (localtuya >= 2026.10.0)
                        assert info.get('via_device_id') == gateway.id
                        assert info.get('via_device') is None
                    else:
                        # HA < 2026.8 (localtuya <= 2026.7.0)
                        assert info['via_device'] == ('localtuya', 'local_gw1')
                        assert info.via_device == ('localtuya', 'local_gw1')
                        assert ATTR_VIA_DEVICE == 'via_device'
                finally:
                    patcher.unpatch()
        finally:
            sys.path.remove(str(data_shim))

    @pytest.mark.asyncio
    async def test_gateway_device_info_unaffected(self):
        """Non-sub-device entities keep a plain DeviceInfo (no via link)."""
        from shim.core import HomeAssistant
        from shim.import_patch import ImportPatcher

        data_shim = Path(__file__).parent.parent / 'data' / 'shim'
        sys.path.insert(0, str(data_shim))
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                hass = HomeAssistant(Path(tmpdir))
                patcher = ImportPatcher(hass)
                patcher.patch()
                try:
                    from custom_components.localtuya.entity import LocalTuyaEntity
                    from homeassistant.helpers.device_registry import DeviceInfo

                    entity = object.__new__(LocalTuyaEntity)
                    entity._device_config = SimpleNamespace(
                        id='gw1',
                        name='Gateway',
                        model='Model',
                        protocol_version='3.5',
                    )
                    entity._device = SimpleNamespace(
                        id='gw1',
                        is_subdevice=False,
                        gateway=SimpleNamespace(id='gw1'),
                    )

                    info = entity.device_info
                    assert isinstance(info, DeviceInfo)
                    assert 'via_device' not in info
                    assert info.via_device_id is UNDEFINED
                    assert info.identifiers == {('localtuya', 'local_gw1')}
                finally:
                    patcher.unpatch()
        finally:
            sys.path.remove(str(data_shim))
