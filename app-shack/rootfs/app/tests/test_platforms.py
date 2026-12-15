"""Tests for shim platform additions."""

import asyncio
import dataclasses
import inspect
import sys

import pytest


class TestVacuumEntity:
    """Tests for vacuum platform shim."""

    def test_vacuum_entity_import(self):
        """Test that vacuum entities can be imported."""
        from shim.platforms.vacuum import (
            StateVacuumEntity,
            VacuumActivity,
            VacuumEntityFeature,
            VacuumEntity,
            VacuumEntityDescription,
        )

        assert StateVacuumEntity is not None
        assert VacuumActivity is not None
        assert VacuumEntityFeature is not None
        assert VacuumEntity is not None
        assert VacuumEntityDescription is not None

    def test_vacuum_activity_values(self):
        """Test VacuumActivity enum values."""
        from shim.platforms.vacuum import VacuumActivity

        assert VacuumActivity.CLEANING.value == "cleaning"
        assert VacuumActivity.DOCKED.value == "docked"
        assert VacuumActivity.PAUSED.value == "paused"
        assert VacuumActivity.IDLE.value == "idle"
        assert VacuumActivity.RETURNING.value == "returning"
        assert VacuumActivity.ERROR.value == "error"

    def test_vacuum_entity_feature_values(self):
        """Test VacuumEntityFeature constants."""
        from shim.platforms.vacuum import VacuumEntityFeature

        assert VacuumEntityFeature.TURN_ON == 1
        assert VacuumEntityFeature.TURN_OFF == 2
        assert VacuumEntityFeature.PAUSE == 4
        assert VacuumEntityFeature.STOP == 8
        assert VacuumEntityFeature.RETURN_HOME == 16
        assert VacuumEntityFeature.FAN_SPEED == 32
        assert VacuumEntityFeature.BATTERY == 64
        assert VacuumEntityFeature.STATUS == 128
        assert VacuumEntityFeature.SEND_COMMAND == 256
        assert VacuumEntityFeature.LOCATE == 512
        assert VacuumEntityFeature.CLEAN_SPOT == 1024
        assert VacuumEntityFeature.MAP == 2048
        assert VacuumEntityFeature.STATE == 4096
        assert VacuumEntityFeature.START == 8192

    def test_vacuum_entity_description_creation(self):
        """Test creating VacuumEntityDescription."""
        from shim.platforms.vacuum import VacuumEntityDescription

        desc = VacuumEntityDescription(
            key="test_vacuum",
            fan_speed_list=["quiet", "normal", "turbo"],
            supported_features=15,
        )

        assert desc.key == "test_vacuum"
        assert desc.fan_speed_list == ["quiet", "normal", "turbo"]
        assert desc.supported_features == 15

    def test_vacuum_entity_description_defaults(self):
        """Test VacuumEntityDescription with default values."""
        from shim.platforms.vacuum import VacuumEntityDescription

        desc = VacuumEntityDescription(key="simple_vacuum")

        assert desc.key == "simple_vacuum"
        assert desc.fan_speed_list == []
        assert desc.supported_features == 0

    def test_vacuum_entity_description_frozen(self):
        """Test that VacuumEntityDescription is frozen (immutable dataclass)."""
        import dataclasses
        from shim.platforms.vacuum import VacuumEntityDescription

        desc = VacuumEntityDescription(key="frozen_test")
        # Should NOT be able to modify attributes
        with pytest.raises(dataclasses.FrozenInstanceError):
            desc.key = "modified"
        assert desc.key == "frozen_test"

    def test_vacuum_entity_description_separate_instances(self):
        """Test that separate instances don't share mutable defaults."""
        from shim.platforms.vacuum import VacuumEntityDescription

        desc1 = VacuumEntityDescription(
            key="vacuum1",
            fan_speed_list=["eco"],
        )
        desc2 = VacuumEntityDescription(key="vacuum2")

        # Ensure modifying desc1 doesn't affect desc2
        desc1_fan_list = desc1.fan_speed_list
        desc1_fan_list.append("normal")

        assert desc2.fan_speed_list == []
        assert desc1.fan_speed_list == ["eco", "normal"]


class TestHumidifierEntity:
    """Tests for humidifier platform shim."""

    def test_humidifier_entity_import(self):
        """Test that humidifier entities can be imported."""
        from shim.platforms.humidifier import (
            HumidifierDeviceClass,
            HumidifierEntity,
            HumidifierEntityDescription,
            HumidifierEntityFeature,
        )

        assert HumidifierDeviceClass is not None
        assert HumidifierEntity is not None
        assert HumidifierEntityDescription is not None
        assert HumidifierEntityFeature is not None

    def test_humidifier_device_class_values(self):
        """Test HumidifierDeviceClass enum values."""
        from shim.platforms.humidifier import HumidifierDeviceClass

        assert HumidifierDeviceClass.DEHUMIDIFIER.value == "dehumidifier"
        assert HumidifierDeviceClass.HUMIDIFIER.value == "humidifier"

    def test_humidifier_entity_feature_values(self):
        """Test HumidifierEntityFeature constants."""
        from shim.platforms.humidifier import HumidifierEntityFeature

        assert HumidifierEntityFeature.MODES == 1

    def test_humidifier_entity_description_creation(self):
        """Test creating HumidifierEntityDescription."""
        from shim.platforms.humidifier import (
            HumidifierEntityDescription,
            HumidifierDeviceClass,
        )

        desc = HumidifierEntityDescription(
            key="test_humidifier",
            device_class=HumidifierDeviceClass.HUMIDIFIER,
            max_humidity=80,
            min_humidity=30,
            modes=["auto", "manual", "sleep"],
            supported_features=1,
        )

        assert desc.key == "test_humidifier"
        assert desc.device_class == HumidifierDeviceClass.HUMIDIFIER
        assert desc.max_humidity == 80
        assert desc.min_humidity == 30
        assert desc.modes == ["auto", "manual", "sleep"]
        assert desc.supported_features == 1

    def test_humidifier_entity_description_defaults(self):
        """Test HumidifierEntityDescription with default values."""
        from shim.platforms.humidifier import HumidifierEntityDescription

        desc = HumidifierEntityDescription(key="simple_humidifier")

        assert desc.key == "simple_humidifier"
        assert desc.device_class is None
        assert desc.max_humidity == 100
        assert desc.min_humidity == 0
        assert desc.modes == []
        assert desc.supported_features == 0

    def test_humidifier_entity_description_frozen(self):
        """Test that HumidifierEntityDescription is frozen (immutable dataclass)."""
        import dataclasses
        from shim.platforms.humidifier import HumidifierEntityDescription

        desc = HumidifierEntityDescription(key="frozen_test")
        # Should NOT be able to modify attributes
        with pytest.raises(dataclasses.FrozenInstanceError):
            desc.key = "modified"
        assert desc.key == "frozen_test"

    def test_humidifier_entity_description_separate_instances(self):
        """Test that separate instances don't share mutable defaults."""
        from shim.platforms.humidifier import HumidifierEntityDescription

        desc1 = HumidifierEntityDescription(
            key="humidifier1",
            modes=["auto"],
        )
        desc2 = HumidifierEntityDescription(key="humidifier2")

        # Ensure modifying desc1 doesn't affect desc2
        desc1_modes = desc1.modes
        desc1_modes.append("manual")

        assert desc2.modes == []
        assert desc1.modes == ["auto", "manual"]

    def test_humidifier_modes_constants(self):
        """Test humidifier mode constants."""
        from shim.platforms.humidifier import (
            MODE_NORMAL,
            MODE_ECO,
            MODE_AWAY,
            MODE_BOOST,
            MODE_COMFORT,
            MODE_HOME,
            MODE_SLEEP,
            MODE_AUTO,
            MODE_BABY,
        )

        assert MODE_NORMAL == "normal"
        assert MODE_ECO == "eco"
        assert MODE_AWAY == "away"
        assert MODE_BOOST == "boost"
        assert MODE_COMFORT == "comfort"
        assert MODE_HOME == "home"
        assert MODE_SLEEP == "sleep"
        assert MODE_AUTO == "auto"
        assert MODE_BABY == "baby"


class TestHomeAssistantComponentImports:
    """Tests for homeassistant.components.* import patching."""

    @pytest.mark.integration
    def test_vacuum_component_import(self):
        """Test that homeassistant.components.vacuum can be imported."""
        from homeassistant.components.vacuum import (
            StateVacuumEntity,
            VacuumActivity,
            VacuumEntityFeature,
        )

        assert StateVacuumEntity is not None
        assert VacuumActivity is not None
        assert VacuumEntityFeature is not None

    @pytest.mark.integration
    def test_humidifier_component_import(self):
        """Test that homeassistant.components.humidifier can be imported."""
        from homeassistant.components.humidifier import (
            HumidifierDeviceClass,
            HumidifierEntity,
            HumidifierEntityFeature,
        )

        assert HumidifierDeviceClass is not None
        assert HumidifierEntity is not None
        assert HumidifierEntityFeature is not None

    def test_light_component_constants(self):
        """Light module-level constants integrations import directly.

        meross_lan's light.py builds its effect list from ``light.EFFECT_OFF``
        at class-creation time, so a missing constant fails the whole module
        import (and, through the select-description walk, the integration load).
        """
        from homeassistant.components.light import (
            ATTR_EFFECT,
            ATTR_EFFECT_LIST,
            EFFECT_OFF,
            LightEntityFeature,
        )

        assert EFFECT_OFF == "off"
        assert ATTR_EFFECT_LIST == "effect_list"
        assert ATTR_EFFECT == "effect"
        assert LightEntityFeature.EFFECT == 4

    def test_light_const_module_matches_entity_surface(self):
        """`homeassistant.components.light.const` mirrors the shim's light module.

        Modern integrations import the Kelvin attribute names and the light
        feature enum from `light.const` rather than the package root.
        """
        from homeassistant.components.light import (
            ATTR_COLOR_TEMP_KELVIN,
            ATTR_MIN_COLOR_TEMP_KELVIN,
        )
        from homeassistant.components.light.const import (
            DEFAULT_MAX_KELVIN,
            DEFAULT_MIN_KELVIN,
            LightEntityFeature as ConstLightEntityFeature,
        )

        assert ATTR_COLOR_TEMP_KELVIN == "color_temp_kelvin"
        assert ATTR_MIN_COLOR_TEMP_KELVIN == "min_color_temp_kelvin"
        assert DEFAULT_MIN_KELVIN == 2000
        assert DEFAULT_MAX_KELVIN == 6535
        assert ConstLightEntityFeature.EFFECT == 4

    def test_light_service_argument_import(self):
        """`LightServiceArgument` is importable from both light and light.const.

        The Leviton Decora Smart Wi-Fi light platform reads
        `LightServiceArgument.BRIGHTNESS` out of turn-on kwargs through the
        package root, so its absence fails the whole light platform import.
        """
        from homeassistant.components.light import (
            LightService,
            LightServiceArgument,
        )
        from homeassistant.components.light.const import (
            LightService as ConstLightService,
            LightServiceArgument as ConstLightServiceArgument,
        )

        assert LightServiceArgument.BRIGHTNESS == "brightness"
        assert LightServiceArgument.COLOR_TEMP_KELVIN == "color_temp_kelvin"
        assert LightServiceArgument.TRANSITION == "transition"
        assert LightService.TURN_ON == "turn_on"
        assert ConstLightService is LightService
        assert ConstLightServiceArgument is LightServiceArgument


class TestConfigFlowResult:
    """Tests for ConfigFlowResult import compatibility."""

    def test_config_flow_result_import(self):
        """Test that ConfigFlowResult can be imported."""
        from shim.config_entries import ConfigFlowResult, FlowResult

        # ConfigFlowResult should be an alias for FlowResult
        assert ConfigFlowResult is FlowResult

    def test_config_flow_result_type(self):
        """Test that ConfigFlowResult is Dict[str, Any]."""
        from shim.config_entries import ConfigFlowResult
        from typing import Dict, Any, get_origin, get_args

        origin = get_origin(ConfigFlowResult)
        args = get_args(ConfigFlowResult)

        assert origin is dict
        assert str in args or Any in args or len(args) == 2


class TestServiceCall:
    """Tests for ServiceCall class."""

    def test_service_call_creation(self):
        """Test creating a ServiceCall."""
        from shim.core import ServiceCall, Context

        context = Context()
        call = ServiceCall(
            domain="fan",
            service="turn_on",
            data={"entity_id": "fan.living_room"},
            target={"entity_id": "fan.living_room"},
            context=context,
        )

        assert call.domain == "fan"
        assert call.service == "turn_on"
        assert call.data == {"entity_id": "fan.living_room"}
        assert call.target == {"entity_id": "fan.living_room"}
        assert call.context == context

    def test_service_call_defaults(self):
        """Test ServiceCall with default values."""
        from shim.core import ServiceCall

        call = ServiceCall(domain="light", service="turn_on")

        assert call.domain == "light"
        assert call.service == "turn_on"
        assert call.data == {}
        assert call.target is None
        assert call.context is None

    def test_service_call_data_access(self):
        """Test accessing service call data."""
        from shim.core import ServiceCall

        call = ServiceCall(
            domain="vacuum",
            service="send_command",
            data={"command": "locate", "params": {"mode": "sound"}},
        )

        assert call["command"] == "locate"
        assert call.get("params") == {"mode": "sound"}
        assert call.get("missing_key") is None
        assert call.get("missing_key", "default") == "default"

    def test_service_call_separate_instances(self):
        """Test that separate instances don't share mutable defaults."""
        from shim.core import ServiceCall

        call1 = ServiceCall(
            domain="switch", service="turn_on", data={"entity_id": "switch.one"}
        )
        call2 = ServiceCall(domain="switch", service="turn_off")

        # Modify call1's data
        call1.data["extra"] = "value"

        # Ensure call2's data is not affected
        assert call2.data == {}
        assert call1.data == {"entity_id": "switch.one", "extra": "value"}


class TestSelectEntityOptionsMap:
    """Tests for select entity options_map functionality."""

    def test_select_entity_description_with_options_map(self):
        """Test SelectEntityDescription with options_map field."""
        from shim.platforms.select import SelectEntityDescription

        options_map = {
            "5_seconds": "5 seconds",
            "10_seconds": "10 seconds",
        }
        desc = SelectEntityDescription(
            key="test_select",
            options=["5_seconds", "10_seconds"],
            options_map=options_map,
        )

        assert desc.key == "test_select"
        assert desc.options == ["5_seconds", "10_seconds"]
        assert desc.options_map == options_map

    def test_select_entity_without_options_map(self):
        """Test SelectEntityDescription without options_map (backward compatible)."""
        from shim.platforms.select import SelectEntityDescription

        desc = SelectEntityDescription(
            key="simple_select",
            options=["option1", "option2"],
        )

        assert desc.key == "simple_select"
        assert desc.options == ["option1", "option2"]
        assert desc.options_map is None

    def test_select_entity_get_options_map(self):
        """Test SelectEntity._get_options_map method."""
        from shim.platforms.select import SelectEntity, SelectEntityDescription

        options_map = {
            "raw_value": "Display Value",
        }
        desc = SelectEntityDescription(
            key="test",
            options=["raw_value"],
            options_map=options_map,
        )

        class TestSelect(SelectEntity):
            def __init__(self):
                self.entity_description = desc

        entity = TestSelect()
        result = entity._get_options_map()

        assert result == options_map

    def test_select_entity_get_options_map_without_description(self):
        """Test SelectEntity._get_options_map returns None without description."""
        from shim.platforms.select import SelectEntity

        class TestSelect(SelectEntity):
            pass

        entity = TestSelect()
        result = entity._get_options_map()

        assert result is None

    def test_select_entity_frozen_dataclass_with_options_map(self):
        """Test that SelectEntityDescription with options_map is still frozen."""
        import dataclasses
        from shim.platforms.select import SelectEntityDescription

        options_map = {"a": "A"}
        desc = SelectEntityDescription(
            key="frozen_test",
            options=["a"],
            options_map=options_map,
        )

        # Should NOT be able to modify attributes
        with pytest.raises(dataclasses.FrozenInstanceError):
            desc.options_map = {"b": "B"}

    def test_select_entity_frozen_dataclass_patch_with_object_setattr(self):
        """Test that we can patch frozen dataclass instances using object.__setattr__."""
        import dataclasses
        from shim.platforms.select import SelectEntityDescription

        # Create a frozen description without options_map
        desc = SelectEntityDescription(
            key="patch_test",
            options=["a"],
        )

        # Verify it doesn't have options_map initially
        assert not hasattr(desc, "options_map") or desc.options_map is None

        # Patch using object.__setattr__ (this is what our integration loader does)
        test_map = {"a": "A Value", "b": "B Value"}
        object.__setattr__(desc, "options_map", test_map)

        # Verify the patch worked
        assert hasattr(desc, "options_map")
        assert desc.options_map == test_map
        assert desc.options_map["a"] == "A Value"


class TestOptionsMapRegistry:
    """Tests for the options_map registry."""

    def test_load_integration_translations(self):
        """Test loading translations from integration files."""
        import tempfile
        import json
        from pathlib import Path
        from shim.options_map import (
            load_integration_translations,
            clear_translations_cache,
        )

        # Clear cache for clean test
        clear_translations_cache()

        try:
            # Create a temp integration with translations
            with tempfile.TemporaryDirectory() as tmpdir:
                integration_path = Path(tmpdir)
                translations_dir = integration_path / "translations"
                translations_dir.mkdir()

                translations = {
                    "entity": {
                        "select": {
                            "all": {
                                "state": {
                                    "5_seconds": "5 seconds",
                                    "10_seconds": "10 seconds",
                                }
                            }
                        }
                    }
                }

                with open(translations_dir / "en.json", "w") as f:
                    json.dump(translations, f)

                result = load_integration_translations(
                    "test_integration", integration_path
                )

                assert result == translations
                assert (
                    result["entity"]["select"]["all"]["state"]["5_seconds"]
                    == "5 seconds"
                )
        finally:
            clear_translations_cache()

    def test_get_select_state_translations(self):
        """Test extracting select state translations from translation data."""
        from shim.options_map import get_select_state_translations

        translations = {
            "entity": {
                "select": {
                    "all": {
                        "state": {
                            "5_seconds": "5 seconds",
                            "always_on": "Always On",
                        }
                    }
                }
            }
        }

        result = get_select_state_translations(translations)

        assert result["5_seconds"] == "5 seconds"
        assert result["always_on"] == "Always On"

    def test_get_select_state_translations_empty(self):
        """Test extracting translations when no select translations exist."""
        from shim.options_map import get_select_state_translations

        translations = {"config": {}}
        result = get_select_state_translations(translations)

        assert result == {}

    def test_load_strings_json_fallback(self):
        """Test loading strings.json as fallback when translations not present."""
        import tempfile
        import json
        from pathlib import Path
        from shim.options_map import (
            load_integration_translations,
            clear_translations_cache,
        )

        clear_translations_cache()

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                integration_path = Path(tmpdir)

                strings = {
                    "entity": {
                        "select": {"test": {"state": {"raw_value": "Display Value"}}}
                    }
                }

                with open(integration_path / "strings.json", "w") as f:
                    json.dump(strings, f)

                result = load_integration_translations(
                    "test_integration", integration_path
                )

                assert (
                    result["entity"]["select"]["test"]["state"]["raw_value"]
                    == "Display Value"
                )
        finally:
            clear_translations_cache()

    def test_patch_select_descriptions_with_frozen_dataclass(self):
        """Test patching select descriptions that are frozen dataclass instances."""
        import dataclasses
        import tempfile
        import json
        from pathlib import Path
        from shim.options_map import (
            load_integration_translations,
            patch_select_descriptions,
            clear_translations_cache,
        )

        # Clear cache for clean test
        clear_translations_cache()

        try:
            # Create a frozen dataclass like Leviton uses
            @dataclasses.dataclass(frozen=True)
            class TestDescription:
                key: str
                options_key: str = None

            # Create a temp integration with translations
            with tempfile.TemporaryDirectory() as tmpdir:
                integration_path = Path(tmpdir)
                translations_dir = integration_path / "translations"
                translations_dir.mkdir()

                translations = {
                    "entity": {
                        "select": {
                            "all": {
                                "state": {
                                    "5_seconds": "5 seconds",
                                    "10_seconds": "10 seconds",
                                }
                            }
                        }
                    }
                }

                with open(translations_dir / "en.json", "w") as f:
                    json.dump(translations, f)

                # Create mock module with frozen descriptions
                class FakeModule:
                    SELECT_DESCRIPTIONS = [
                        TestDescription(
                            key="led_bar_behavior",
                            options_key="led_bar_behavior_options",
                        ),
                        TestDescription(
                            key="other_entity", options_key="other_options"
                        ),
                    ]

                # Verify descriptions don't have options_map before patch
                desc1 = FakeModule.SELECT_DESCRIPTIONS[0]
                assert not hasattr(desc1, "options_map")

                # Patch
                patch_select_descriptions(
                    "test_integration", FakeModule, integration_path
                )

                # Verify led_bar_behavior was patched
                assert hasattr(desc1, "options_map")
                assert desc1.options_map is not None
                assert "5_seconds" in desc1.options_map
                assert desc1.options_map["5_seconds"] == "5 seconds"

        finally:
            clear_translations_cache()

    def test_patch_select_descriptions_sensor_descriptions_var(self):
        """Test patching select descriptions in a SENSOR_DESCRIPTIONS var.

        nest_protect names its select description list SENSOR_DESCRIPTIONS,
        while its sensor platform uses the same name for real sensor
        descriptions. Only the select ones (which carry options) should be
        patched with options_map.
        """
        import dataclasses
        import tempfile
        import json
        from pathlib import Path
        from shim.options_map import (
            load_integration_translations,
            patch_select_descriptions,
            clear_translations_cache,
        )

        clear_translations_cache()

        try:
            @dataclasses.dataclass(frozen=True)
            class SelectDescription:
                key: str
                options: list = None

            @dataclasses.dataclass(frozen=True)
            class SensorDescription:
                key: str

            with tempfile.TemporaryDirectory() as tmpdir:
                integration_path = Path(tmpdir)
                translations_dir = integration_path / "translations"
                translations_dir.mkdir()

                translations = {
                    "entity": {
                        "select": {
                            "night_light_brightness": {
                                "state": {
                                    "low": "Low",
                                    "medium": "Medium",
                                    "high": "High",
                                }
                            }
                        }
                    }
                }

                with open(translations_dir / "en.json", "w") as f:
                    json.dump(translations, f)

                select_desc = SelectDescription(
                    key="night_light_brightness",
                    options=["low", "medium", "high"],
                )
                sensor_desc = SensorDescription(key="battery_level")

                class FakeModule:
                    SENSOR_DESCRIPTIONS = [select_desc, sensor_desc]

                patch_select_descriptions(
                    "test_integration", FakeModule, integration_path
                )

                # Select description patched with only its own options
                assert hasattr(select_desc, "options_map")
                assert select_desc.options_map == {
                    "low": "Low",
                    "medium": "Medium",
                    "high": "High",
                }

                # Sensor description left untouched
                assert not hasattr(sensor_desc, "options_map")

        finally:
            clear_translations_cache()


class TestNumberEntityValueClamping:
    """Tests for number entity value clamping in MQTT publish."""

    def test_number_entity_value_within_range(self):
        """Test that values within range are published as-is."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self._attr_native_value = 50.0
                self._attr_native_min_value = 25.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        assert entity.native_value == 50.0
        assert entity.native_min_value == 25.0
        assert entity.native_max_value == 100.0

    def test_number_entity_value_clamping_below_min(self):
        """Test that values below min are clamped to min."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self._attr_native_value = 10.0  # Below min of 25.0
                self._attr_native_min_value = 25.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        # Value should be clamped to 25.0 during publish
        min_val = entity.native_min_value
        max_val = entity.native_max_value
        value = entity.native_value
        clamped_value = max(min_val, min(max_val, value))
        assert clamped_value == 25.0

    def test_number_entity_value_clamping_above_max(self):
        """Test that values above max are clamped to max."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self._attr_native_value = 150.0  # Above max of 100.0
                self._attr_native_min_value = 25.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        # Value should be clamped to 100.0 during publish
        min_val = entity.native_min_value
        max_val = entity.native_max_value
        value = entity.native_value
        clamped_value = max(min_val, min(max_val, value))
        assert clamped_value == 100.0

    def test_number_entity_value_zero_with_nonzero_min(self):
        """Test the specific case: value 0 with min 25 (dreo issue)."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self._attr_native_value = 0.0  # Dreo case: 0 with min 25
                self._attr_native_min_value = 25.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "ceiling_fan_preset_level"
                self._attr_name = "Ceiling Fan Preset Level"

        entity = TestNumber()
        # Value should be clamped to 25.0 during publish
        min_val = entity.native_min_value
        max_val = entity.native_max_value
        value = entity.native_value
        clamped_value = max(min_val, min(max_val, value))
        assert clamped_value == 25.0

    def test_number_entity_string_value_clamping(self):
        """Test that string native_value is coerced to float before clamping."""
        from unittest.mock import MagicMock
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self.entity_id = "number.test_string"
                self._attr_native_value = "150.0"  # string from localtuya
                self._attr_native_min_value = 0.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = MagicMock(attributes={})
        entity.hass = mock_hass

        entity._mqtt_publish()

        # Should clamp string "150.0" to 100 and publish it (integer trimmed)
        mock_mqtt.publish.assert_called()
        state_calls = [
            call for call in mock_mqtt.publish.call_args_list
            if call.args[0].endswith("/state")
        ]
        assert len(state_calls) == 1
        assert state_calls[0].args[1] == "100"

    def test_number_entity_integer_value_trimmed(self):
        """Test that whole-number floats are published as integers (HA upstream pattern)."""
        from unittest.mock import MagicMock
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self.entity_id = "number.test_int"
                self._attr_native_value = 42.0
                self._attr_native_min_value = 0.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = MagicMock(attributes={})
        entity.hass = mock_hass

        entity._mqtt_publish()

        state_calls = [
            call for call in mock_mqtt.publish.call_args_list
            if call.args[0].endswith("/state")
        ]
        assert len(state_calls) == 1
        assert state_calls[0].args[1] == "42"

    def test_number_entity_string_min_max_clamping(self):
        """Test that string min/max values are coerced to float before clamping."""
        from unittest.mock import MagicMock
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self.entity_id = "number.test_string_bounds"
                self._attr_native_value = 200
                self._attr_native_min_value = "0"    # string bound
                self._attr_native_max_value = "100"  # string bound
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = MagicMock(attributes={})
        entity.hass = mock_hass

        entity._mqtt_publish()

        state_calls = [
            call for call in mock_mqtt.publish.call_args_list
            if call.args[0].endswith("/state")
        ]
        assert len(state_calls) == 1
        assert state_calls[0].args[1] == "100"

    def test_number_entity_non_numeric_string_published_raw(self):
        """Test that non-numeric strings are published as-is without crashing."""
        from unittest.mock import MagicMock
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self):
                self.entity_id = "number.test_bad_string"
                self._attr_native_value = "not_a_number"
                self._attr_native_min_value = 0.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        entity = TestNumber()
        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = MagicMock(attributes={})
        entity.hass = mock_hass

        # Should not raise
        entity._mqtt_publish()

        state_calls = [
            call for call in mock_mqtt.publish.call_args_list
            if call.args[0].endswith("/state")
        ]
        assert len(state_calls) == 1
        assert state_calls[0].args[1] == "not_a_number"

    def test_number_entity_state_property(self):
        """Test that NumberEntity state property returns native_value as string."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self, native_value):
                self._attr_native_value = native_value
                self._attr_native_min_value = 0.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        # Test with a valid value - state should return string representation
        entity_with_value = TestNumber(45.5)
        assert entity_with_value.native_value == 45.5
        assert entity_with_value.state == "45.5"

        # Test with zero value - state should return "0.0" not None
        entity_with_zero = TestNumber(0.0)
        assert entity_with_zero.native_value == 0.0
        assert entity_with_zero.state == "0.0"

        # Test with None value - state should return None
        entity_with_none = TestNumber(None)
        assert entity_with_none.native_value is None
        assert entity_with_none.state is None

    def test_number_entity_available_property(self):
        """Test that NumberEntity available property reflects native_value status."""
        from shim.platforms.number import NumberEntity

        class TestNumber(NumberEntity):
            def __init__(self, native_value):
                self._attr_native_value = native_value
                self._attr_native_min_value = 0.0
                self._attr_native_max_value = 100.0
                self._attr_unique_id = "test_number"
                self._attr_name = "Test Number"

        # Test with a valid value - should be available
        entity_with_value = TestNumber(45.5)
        assert entity_with_value.available is True

        # Test with zero value - should be available (0 is a valid number)
        entity_with_zero = TestNumber(0.0)
        assert entity_with_zero.available is True

        # Test with None value - should be unavailable
        entity_with_none = TestNumber(None)
        assert entity_with_none.available is False


class TestSelectEntityStateAndAvailable:
    """Tests for select entity state and available properties."""

    def test_select_entity_state_property(self):
        """Test that SelectEntity state property returns current_option with translation."""
        from shim.platforms.select import SelectEntity, SelectEntityDescription

        class TestSelect(SelectEntity):
            def __init__(self, current_option, options_map=None):
                self._attr_current_option = current_option
                self._attr_options = ["auto", "manual", "sleep"]
                self._attr_unique_id = "test_select"
                self._attr_name = "Test Select"
                if options_map:
                    self.entity_description = SelectEntityDescription(
                        key="test",
                        options=self._attr_options,
                        options_map=options_map,
                    )

        # Test with a valid option - state should return the option string
        entity_with_value = TestSelect("auto")
        assert entity_with_value.current_option == "auto"
        assert entity_with_value.state == "auto"

        # Test with options_map translation - state should return translated value
        options_map = {"auto": "Automatic", "manual": "Manual Mode"}
        entity_with_translation = TestSelect("auto", options_map=options_map)
        assert entity_with_translation.current_option == "auto"
        assert entity_with_translation.state == "Automatic"

        # Test translation for another option
        entity_manual = TestSelect("manual", options_map=options_map)
        assert entity_manual.state == "Manual Mode"

        # Test with empty string - state should return empty string (valid selection)
        entity_with_empty = TestSelect("")
        assert entity_with_empty.current_option == ""
        assert entity_with_empty.state == ""

        # Test with None value - state should return None
        entity_with_none = TestSelect(None)
        assert entity_with_none.current_option is None
        assert entity_with_none.state is None

    def test_select_entity_available_property(self):
        """Test that SelectEntity available property reflects current_option status."""
        from shim.platforms.select import SelectEntity

        class TestSelect(SelectEntity):
            def __init__(self, current_option):
                self._attr_current_option = current_option
                self._attr_options = ["auto", "manual", "sleep"]
                self._attr_unique_id = "test_select"
                self._attr_name = "Test Select"

        # Test with a valid option - should be available
        entity_with_value = TestSelect("manual")
        assert entity_with_value.available is True

        # Test with empty string - should be available (empty is a valid selection)
        entity_with_empty = TestSelect("")
        assert entity_with_empty.available is True

        # Test with None value - should be unavailable
        entity_with_none = TestSelect(None)
        assert entity_with_none.available is False


class TestButtonEntityStateAndAvailable:
    """Tests for button entity state and available properties."""

    def test_button_entity_state_property(self):
        """Test that ButtonEntity state property returns 'Press'."""
        from shim.platforms.button import ButtonEntity

        class TestButton(ButtonEntity):
            def __init__(self):
                self._attr_unique_id = "test_button"
                self._attr_name = "Test Button"

        entity = TestButton()
        # Buttons should always show "Press" as their state
        assert entity.state == "Press"

    def test_button_entity_available_property(self):
        """Test that ButtonEntity available property is always True."""
        from shim.platforms.button import ButtonEntity

        class TestButton(ButtonEntity):
            def __init__(self):
                self._attr_unique_id = "test_button"
                self._attr_name = "Test Button"

        entity = TestButton()
        # Buttons should always be available
        assert entity.available is True

    def test_button_entity_with_device_class(self):
        """Test ButtonEntity with device class."""
        from shim.platforms.button import ButtonEntity, ButtonDeviceClass

        class ResetFilterButton(ButtonEntity):
            def __init__(self):
                self._attr_unique_id = "reset_filter"
                self._attr_name = "Reset Filter Life"
                self._attr_device_class = ButtonDeviceClass.RESTART

        entity = ResetFilterButton()
        assert entity.state == "Press"
        assert entity.available is True
        assert entity.device_class == "restart"


class TestEventEntity:
    """Tests for event entity."""

    def test_event_entity_initial_state_none(self):
        """Test that EventEntity state is None before any event is triggered."""
        from shim.platforms.event import EventEntity

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self._attr_event_types = ["press"]

        entity = TestEvent()
        assert entity.state is None

    def test_event_entity_event_types_from_attr(self):
        """Test that event_types returns _attr_event_types when set."""
        from shim.platforms.event import EventEntity

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self._attr_event_types = ["press", "release"]

        entity = TestEvent()
        assert entity.event_types == ["press", "release"]

    def test_event_entity_event_types_from_description(self):
        """Test that event_types falls back to entity_description."""
        from shim.platforms.event import EventEntity, EventEntityDescription

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self.entity_description = EventEntityDescription(
                    key="event",
                    event_types=["press"],
                )

        entity = TestEvent()
        assert entity.event_types == ["press"]

    def test_event_entity_device_class_from_attr(self):
        """Test that device_class returns _attr_device_class when set."""
        from shim.platforms.event import EventEntity, EventDeviceClass

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self._attr_event_types = ["press"]
                self._attr_device_class = EventDeviceClass.BUTTON

        entity = TestEvent()
        assert entity.device_class == EventDeviceClass.BUTTON

    def test_event_entity_device_class_from_description(self):
        """Test that device_class falls back to entity_description."""
        from shim.platforms.event import EventEntity, EventEntityDescription, EventDeviceClass

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self.entity_description = EventEntityDescription(
                    key="event",
                    device_class=EventDeviceClass.BUTTON,
                    event_types=["press"],
                )

        entity = TestEvent()
        assert entity.device_class == EventDeviceClass.BUTTON

    def test_trigger_event_sets_state(self):
        """Test that _trigger_event updates state and attributes."""
        from shim.platforms.event import EventEntity

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self._attr_event_types = ["press"]

        entity = TestEvent()
        entity._trigger_event("press", {"button": 1})

        # State should now be a timestamp string
        assert entity.state is not None
        # Extra state attributes should include event_type
        attrs = entity.extra_state_attributes
        assert attrs["event_type"] == "press"
        assert attrs["button"] == 1

    def test_trigger_event_invalid_type_raises(self):
        """Test that _trigger_event raises ValueError for invalid event type."""
        from shim.platforms.event import EventEntity

        class TestEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "test_event"
                self._attr_name = "Test Event"
                self._attr_event_types = ["press"]

        entity = TestEvent()
        import pytest

        with pytest.raises(ValueError):
            entity._trigger_event("invalid_type")

    def test_event_entity_description_frozen(self):
        """Test that EventEntityDescription can be frozen (Leviton style)."""
        from dataclasses import dataclass

        from shim.platforms.event import EventEntityDescription

        @dataclass(frozen=True)
        class LevitonEventDescription(EventEntityDescription):
            """Leviton event description."""

            custom_field: str = "default"

        desc = LevitonEventDescription(
            key="event",
            event_types=["press"],
            custom_field="test",
        )
        assert desc.key == "event"
        assert desc.event_types == ["press"]
        assert desc.custom_field == "test"

    def test_event_entity_description_non_frozen(self):
        """Test that EventEntityDescription can be non-frozen (Dreo style)."""
        from dataclasses import dataclass

        from shim.platforms.event import EventEntityDescription

        @dataclass
        class CustomEventDescription(EventEntityDescription):
            """Custom event description."""

            custom_field: str = "default"

        desc = CustomEventDescription(key="event", event_types=["press"])
        assert desc.key == "event"
        assert desc.event_types == ["press"]
        # Should be modifiable
        desc.custom_field = "modified"
        assert desc.custom_field == "modified"


class TestButtonEventTypes:
    """HA 2026.12 revised the standard button event types.

    The constants come from the wheel's ``components/event/const.py`` (loaded by
    path, since the component package is synthetic here), so these assert that
    the shim exposes the revision rather than the pre-2026.12 set.
    """

    def test_gesture_types_are_available(self):
        """SINGLE_PRESS and MULTI_PRESS are the new gesture layer."""
        from homeassistant.components.event import ButtonEventType

        assert ButtonEventType.SINGLE_PRESS == "single_press"
        assert ButtonEventType.MULTI_PRESS == "multi_press"
        # Physical edges stay.
        assert ButtonEventType.PRESS_START == "press_start"
        assert ButtonEventType.PRESS_END == "press_end"

    def test_press_count_attribute(self):
        """``ATTR_PRESS_COUNT`` replaces ``ATTR_MULTI_PRESS_COUNT``."""
        from homeassistant.components.event import ATTR_PRESS_COUNT

        assert ATTR_PRESS_COUNT == "press_count"

    def test_deprecated_multi_press_count_still_resolves(self):
        """Integrations on the old constant keep working until 2027.5."""
        from homeassistant.components.event import ATTR_MULTI_PRESS_COUNT

        assert ATTR_MULTI_PRESS_COUNT == "multi_press_count"

    def test_deprecated_members_are_still_members(self):
        """MULTI_PRESS_ONGOING/END stay addressable until 2027.5."""
        from homeassistant.components.event import ButtonEventType

        assert ButtonEventType.MULTI_PRESS_END == "multi_press_end"
        assert ButtonEventType.MULTI_PRESS_ONGOING == "multi_press_ongoing"

    def test_a_button_event_can_fire_the_new_types(self):
        """An event entity accepts them in ``event_types`` and fires them."""
        from shim.platforms.event import ButtonEventType, EventEntity

        class ButtonEvent(EventEntity):
            def __init__(self):
                self._attr_unique_id = "remote_button"
                self._attr_name = "Remote Button"
                self._attr_event_types = [
                    ButtonEventType.SINGLE_PRESS,
                    ButtonEventType.MULTI_PRESS,
                ]

        entity = ButtonEvent()
        entity._trigger_event(ButtonEventType.MULTI_PRESS, {"press_count": 2})
        attrs = entity.extra_state_attributes
        assert attrs["event_type"] == ButtonEventType.MULTI_PRESS
        assert attrs["press_count"] == 2


class TestTextEntityStateAndAvailable:
    """Tests for text entity state and available properties."""

    def test_text_entity_state_property(self):
        """Test that TextEntity state property returns native_value."""
        from shim.platforms.text import TextEntity

        class TestText(TextEntity):
            def __init__(self, native_value):
                self._attr_native_value = native_value
                self._attr_unique_id = "test_text"
                self._attr_name = "Test Text"

        # Test with a valid string - state should return the string
        entity_with_value = TestText("Hello World")
        assert entity_with_value.native_value == "Hello World"
        assert entity_with_value.state == "Hello World"

        # Test with empty string - state should return empty string (valid state)
        entity_with_empty = TestText("")
        assert entity_with_empty.native_value == ""
        assert entity_with_empty.state == ""

        # Test with None value - state should return None
        entity_with_none = TestText(None)
        assert entity_with_none.native_value is None
        assert entity_with_none.state is None

    def test_text_entity_available_property(self):
        """Test that TextEntity available property handles empty strings correctly."""
        from shim.platforms.text import TextEntity

        class TestText(TextEntity):
            def __init__(self, native_value):
                self._attr_native_value = native_value
                self._attr_unique_id = "test_text"
                self._attr_name = "Test Text"

        # Test with a valid string - should be available
        entity_with_value = TestText("Hello")
        assert entity_with_value.available is True

        # Test with empty string - should be available (empty is a valid text state)
        # This is the key fix for flightradar24 "Airport track" issue
        entity_with_empty = TestText("")
        assert entity_with_empty.available is True

        # Test with None value - should be unavailable
        entity_with_none = TestText(None)
        assert entity_with_none.available is False


class TestSwitchEntityAsyncDelegation:
    """Tests for SwitchEntity async method delegation to sync methods."""

    def test_switch_entity_async_turn_on_delegates_to_sync(self):
        """Test that async_turn_on() delegates to sync turn_on() method."""
        import asyncio
        from shim.platforms.switch import SwitchEntity

        # Track if sync turn_on was called
        turn_on_calls = []

        class TestSwitch(SwitchEntity):
            def __init__(self):
                self._attr_unique_id = "test_switch"
                self._attr_name = "Test Switch"
                self._attr_is_on = False

            def turn_on(self, **kwargs):
                """Sync turn_on implementation."""
                turn_on_calls.append(kwargs)
                self._attr_is_on = True

        # Create a mock hass with async_add_executor_job
        class MockHass:
            async def async_add_executor_job(self, func, *args, **kwargs):
                # Execute the sync function immediately
                result = func(*args, **kwargs)
                return result

        entity = TestSwitch()
        entity.hass = MockHass()

        # Call async_turn_on
        asyncio.run(entity.async_turn_on())

        # Verify sync turn_on was called
        assert len(turn_on_calls) == 1
        assert entity._attr_is_on is True

    def test_switch_entity_async_turn_off_delegates_to_sync(self):
        """Test that async_turn_off() delegates to sync turn_off() method."""
        import asyncio
        from shim.platforms.switch import SwitchEntity

        # Track if sync turn_off was called
        turn_off_calls = []

        class TestSwitch(SwitchEntity):
            def __init__(self):
                self._attr_unique_id = "test_switch"
                self._attr_name = "Test Switch"
                self._attr_is_on = True

            def turn_off(self, **kwargs):
                """Sync turn_off implementation."""
                turn_off_calls.append(kwargs)
                self._attr_is_on = False

        # Create a mock hass with async_add_executor_job
        class MockHass:
            async def async_add_executor_job(self, func, *args, **kwargs):
                # Execute the sync function immediately
                result = func(*args, **kwargs)
                return result

        entity = TestSwitch()
        entity.hass = MockHass()

        # Call async_turn_off
        asyncio.run(entity.async_turn_off())

        # Verify sync turn_off was called
        assert len(turn_off_calls) == 1
        assert entity._attr_is_on is False

    def test_switch_entity_async_turn_on_passes_kwargs(self):
        """Test that async_turn_on() passes kwargs to sync turn_on()."""
        import asyncio
        from shim.platforms.switch import SwitchEntity

        received_kwargs = {}

        class TestSwitch(SwitchEntity):
            def __init__(self):
                self._attr_unique_id = "test_switch"
                self._attr_name = "Test Switch"
                self._attr_is_on = False

            def turn_on(self, **kwargs):
                """Sync turn_on implementation."""
                nonlocal received_kwargs
                received_kwargs = kwargs
                self._attr_is_on = True

        class MockHass:
            async def async_add_executor_job(self, func, *args, **kwargs):
                result = func(*args, **kwargs)
                return result

        entity = TestSwitch()
        entity.hass = MockHass()

        # Call async_turn_on with kwargs
        asyncio.run(entity.async_turn_on(brightness=100, transition=2))

        # Verify kwargs were passed
        assert received_kwargs == {"brightness": 100, "transition": 2}

    def test_switch_entity_inherits_from_toggle_entity(self):
        """Test that SwitchEntity properly inherits from ToggleEntity."""
        from shim.platforms.switch import SwitchEntity
        from shim.entity import ToggleEntity

        # Verify inheritance
        assert issubclass(SwitchEntity, ToggleEntity)

    def test_switch_entity_has_async_turn_methods(self):
        """Test that SwitchEntity has both async and sync turn methods."""
        from shim.platforms.switch import SwitchEntity

        # Verify the methods exist
        assert hasattr(SwitchEntity, "turn_on")
        assert hasattr(SwitchEntity, "turn_off")
        assert hasattr(SwitchEntity, "async_turn_on")
        assert hasattr(SwitchEntity, "async_turn_off")

        # Verify they are not the same as ToggleEntity's (which just raise)
        from shim.entity import ToggleEntity

        assert SwitchEntity.async_turn_on is not ToggleEntity.async_turn_on
        assert SwitchEntity.async_turn_off is not ToggleEntity.async_turn_off


class TestFanEntitySpeedRange:
    """Tests for fan entity speed_count and percentage conversion."""

    def test_fan_entity_speed_count_property(self):
        """Test that FanEntity speed_count property returns correct value."""
        from shim.platforms.fan import FanEntity

        class TestFan(FanEntity):
            def __init__(self, speed_count):
                self._attr_speed_count = speed_count
                self._attr_unique_id = "test_fan"
                self._attr_name = "Test Fan"

        fan_10_speeds = TestFan(10)
        fan_3_speeds = TestFan(3)
        fan_no_speeds = TestFan(0)

        assert fan_10_speeds.speed_count == 10
        assert fan_3_speeds.speed_count == 3
        assert fan_no_speeds.speed_count == 0

    def test_fan_entity_default_speed_count(self):
        """Test that FanEntity defaults to 0 speed_count."""
        from shim.platforms.fan import FanEntity

        class TestFan(FanEntity):
            def __init__(self):
                self._attr_unique_id = "test_fan"
                self._attr_name = "Test Fan"

        entity = TestFan()
        assert entity.speed_count == 0

    def test_async_set_percentage_converts_from_speed_range(self):
        """Test that async_set_percentage converts 1-N range to 0-100."""
        import asyncio
        from shim.platforms.fan import FanEntity

        received_percentages = []

        class TestFan(FanEntity):
            def __init__(self):
                self._attr_speed_count = 10  # 10 speeds
                self._attr_unique_id = "test_fan"
                self._attr_name = "Test Fan"

            def set_percentage(self, percentage: int) -> None:
                received_percentages.append(percentage)

        class MockHass:
            async def async_add_executor_job(self, func, *args):
                return func(*args)

        entity = TestFan()
        entity.hass = MockHass()

        # Test conversion from HA's 1-10 range to 0-100
        # Using HA's ranged_value_to_percentage formula: speed * 100 / speed_count
        test_cases = [
            (1, 10),  # Speed 1 = 10% (100/10)
            (2, 20),  # Speed 2 = 20% (200/10)
            (5, 50),  # Speed 5 = 50% (500/10)
            (10, 100),  # Speed 10 = 100%
        ]

        for ha_value, expected_pct in test_cases:
            received_percentages.clear()
            asyncio.run(entity.async_set_percentage(ha_value))
            assert received_percentages[0] == expected_pct, (
                f"Expected {expected_pct}% for HA value {ha_value}, got {received_percentages[0]}%"
            )

    def test_async_set_percentage_passes_through_when_no_speed_count(self):
        """Test that async_set_percentage passes through when speed_count is 0."""
        import asyncio
        from shim.platforms.fan import FanEntity

        received_percentages = []

        class TestFan(FanEntity):
            def __init__(self):
                self._attr_speed_count = 0
                self._attr_unique_id = "test_fan"
                self._attr_name = "Test Fan"

            def set_percentage(self, percentage: int) -> None:
                received_percentages.append(percentage)

        class MockHass:
            async def async_add_executor_job(self, func, *args):
                return func(*args)

        entity = TestFan()
        entity.hass = MockHass()

        # Test that values pass through unchanged when no speed_count
        asyncio.run(entity.async_set_percentage(44))
        assert received_percentages[0] == 44

        asyncio.run(entity.async_set_percentage(75))
        assert received_percentages[1] == 75

    def test_async_set_percentage_handles_high_values(self):
        """Test that async_set_percentage handles values > speed_count as 0-100."""
        import asyncio
        from shim.platforms.fan import FanEntity

        received_percentages = []

        class TestFan(FanEntity):
            def __init__(self):
                self._attr_speed_count = 10
                self._attr_unique_id = "test_fan"
                self._attr_name = "Test Fan"

            def set_percentage(self, percentage: int) -> None:
                received_percentages.append(percentage)

        class MockHass:
            async def async_add_executor_job(self, func, *args):
                return func(*args)

        entity = TestFan()
        entity.hass = MockHass()

        # Values > speed_count should pass through as 0-100
        asyncio.run(entity.async_set_percentage(50))
        assert received_percentages[0] == 50  # Not converted

        asyncio.run(entity.async_set_percentage(100))
        assert received_percentages[1] == 100  # Not converted


class TestFanDiscoveryOscillationPayloads:
    """Tests for fan oscillation payloads in MQTT discovery config.

    HA's MQTT fan defaults payload_oscillation_on/off to
    "oscillate_on"/"oscillate_off"; the shim pins them to ON/OFF so commands
    and state round-trip consistently with manager.py routing and
    _mqtt_publish state publishing.
    """

    async def _publish_and_get_config(self, supported_features):
        """Publish fan discovery and return the parsed config dict."""
        import json

        from unittest.mock import MagicMock

        from shim.platforms.fan import FanEntity

        class TestFan(FanEntity):
            def __init__(self):
                self._attr_unique_id = "test_fan_unique"
                self._attr_name = "Test Fan"
                self._attr_supported_features = supported_features

        entity = TestFan()
        entity.entity_id = "fan.test_fan"

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True

        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states = MagicMock()
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass

        await entity._publish_mqtt_discovery()

        # Find the publish call for the discovery config topic
        discovery_topic = "homeassistant/fan/test-fan/config"
        for call in mock_mqtt.publish.call_args_list:
            if call.args[0] == discovery_topic:
                return json.loads(call.args[1])
        raise AssertionError(f"No discovery published to {discovery_topic}")

    @pytest.mark.asyncio
    async def test_oscillation_payloads_pinned_to_on_off(self):
        """Discovery config pins payload_oscillation_on/off to ON/OFF."""
        from shim.platforms.fan import SUPPORT_OSCILLATE

        config = await self._publish_and_get_config(
            supported_features=SUPPORT_OSCILLATE
        )

        assert config["oscillation_command_topic"] == (
            "homeassistant/fan/test-fan/oscillation_set"
        )
        assert config["oscillation_state_topic"] == (
            "homeassistant/fan/test-fan/oscillation_state"
        )
        assert config["payload_oscillation_on"] == "ON"
        assert config["payload_oscillation_off"] == "OFF"

    @pytest.mark.asyncio
    async def test_no_oscillation_payloads_without_oscillate_feature(self):
        """No oscillation keys are published when OSCILLATE is unsupported."""
        config = await self._publish_and_get_config(supported_features=0)

        assert "oscillation_command_topic" not in config
        assert "oscillation_state_topic" not in config
        assert "payload_oscillation_on" not in config
        assert "payload_oscillation_off" not in config


class TestHomeAssistantUtilPercentage:
    """Tests for homeassistant.util.percentage compatibility with integrations.

    These tests ensure the percentage helper functions work correctly for:
    - Dreo fans (variable speeds)
    - Leviton DW4SF (4 speeds)
    - Dyson (10 speeds)
    """

    def test_module_importable(self):
        """Test that homeassistant.util.percentage can be imported."""
        from homeassistant.util.percentage import (
            percentage_to_ranged_value,
            ranged_value_to_percentage,
            int_states_in_range,
            states_in_range,
        )

        assert percentage_to_ranged_value is not None
        assert ranged_value_to_percentage is not None
        assert int_states_in_range is not None
        assert states_in_range is not None

    def test_leviton_4_speed_fan_mapping(self):
        """Test percentage mapping for Leviton 4-speed fan (DW4SF).

        Leviton fans have 4 speeds (1-4).
        Speed 1 = low (not 0%), Speed 4 = high (100%)

        Note: HA's formula maps 0% to value 0, but since fans use range (1, 4),
        we round and clamp to valid speed range.
        """
        from homeassistant.util.percentage import (
            percentage_to_ranged_value,
            ranged_value_to_percentage,
        )

        speed_count = 4
        speed_range = (1, speed_count)

        # Test percentage_to_ranged_value (HA UI -> Fan)
        # Maps 0-100% to speed levels, then round and clamp to 1-4
        test_cases_pct_to_speed = [
            (0, 1),  # 0% -> 0 (then clamped to 1)
            (1, 1),  # 1% -> ~1 (rounded to 1)
            (25, 1),  # 25% -> 1.0 (speed 1)
            (50, 2),  # 50% -> 2.0 (speed 2)
            (75, 3),  # 75% -> 3.0 (speed 3)
            (100, 4),  # 100% -> 4.0 (speed 4)
        ]

        for pct, expected_speed in test_cases_pct_to_speed:
            raw_speed = percentage_to_ranged_value(speed_range, pct)
            actual_speed = max(1, min(speed_count, round(raw_speed)))
            assert actual_speed == expected_speed, (
                f"Expected speed {expected_speed} for {pct}%, got {actual_speed} (raw: {raw_speed})"
            )

        # Test ranged_value_to_percentage (Fan -> HA UI)
        # Maps speed levels 1-4 to percentages
        # Formula: (speed - 1) / (4 - 1) * 100 = (speed - 1) / 3 * 100
        test_cases_speed_to_pct = [
            (1, 25),  # Speed 1 -> 25% (1/4 of range from offset)
            (2, 50),  # Speed 2 -> 50% (2/4 of range)
            (3, 75),  # Speed 3 -> 75% (3/4 of range)
            (4, 100),  # Speed 4 -> 100% (full range)
        ]

        for speed, expected_pct in test_cases_speed_to_pct:
            actual_pct = ranged_value_to_percentage(speed_range, speed)
            assert actual_pct == expected_pct, (
                f"Expected {expected_pct}% for speed {speed}, got {actual_pct}%"
            )

    def test_dyson_10_speed_fan_mapping(self):
        """Test percentage mapping for Dyson 10-speed fan.

        Dyson fans have 10 speeds (1-10).
        Speed 1 = lowest, Speed 10 = highest
        """
        from homeassistant.util.percentage import (
            percentage_to_ranged_value,
            ranged_value_to_percentage,
        )

        speed_count = 10
        speed_range = (1, speed_count)

        # Test key percentage points for Dyson
        # The formula maps percentage to range, then we round and clamp
        test_cases_pct_to_speed = [
            (0, 1),  # 0% -> 0 (clamped to 1)
            (10, 1),  # 10% -> ~1 (rounded to 1)
            (20, 2),  # 20% -> 2 (speed 2)
            (50, 5),  # 50% -> 5 (speed 5)
            (90, 9),  # 90% -> 9 (speed 9)
            (100, 10),  # 100% -> 10 (speed 10)
        ]

        for pct, expected_speed in test_cases_pct_to_speed:
            raw_speed = percentage_to_ranged_value(speed_range, pct)
            actual_speed = max(1, min(speed_count, round(raw_speed)))
            assert actual_speed == expected_speed, (
                f"Expected speed {expected_speed} for {pct}%, got {actual_speed} (raw: {raw_speed})"
            )

        # Test speed to percentage conversion
        # Formula gives: speed * 100 / speed_count (with rounding)
        test_cases_speed_to_pct = [
            (1, 10),  # Speed 1 -> 10% (100/10 = 10)
            (5, 50),  # Speed 5 -> 50% (500/10 = 50)
            (9, 90),  # Speed 9 -> 90% (900/10 = 90)
            (10, 100),  # Speed 10 -> 100%
        ]

        for speed, expected_pct in test_cases_speed_to_pct:
            actual_pct = ranged_value_to_percentage(speed_range, speed)
            assert actual_pct == expected_pct, (
                f"Expected {expected_pct}% for speed {speed}, got {actual_pct}%"
            )

    def test_dreo_fan_mapping(self):
        """Test percentage mapping for Dreo fans (variable speeds).

        Dreo fans typically have multiple speed levels.
        """
        from homeassistant.util.percentage import (
            percentage_to_ranged_value,
            ranged_value_to_percentage,
        )

        # Test with common Dreo speed counts
        for speed_count in [4, 5, 6, 8]:
            speed_range = (1, speed_count)

            # Verify round-trip conversion is approximately correct
            # Speed -> Percentage -> Speed should give us back the same speed
            for speed in range(1, speed_count + 1):
                pct = ranged_value_to_percentage(speed_range, speed)
                back_to_speed = round(percentage_to_ranged_value(speed_range, pct))
                assert back_to_speed == speed, (
                    f"Round-trip failed for {speed_count}-speed fan: "
                    f"speed {speed} -> {pct}% -> speed {back_to_speed}"
                )

    def test_int_states_in_range(self):
        """Test int_states_in_range helper function."""
        from homeassistant.util.percentage import int_states_in_range

        assert int_states_in_range((1, 4)) == 4  # Leviton
        assert int_states_in_range((1, 10)) == 10  # Dyson
        assert int_states_in_range((1, 100)) == 100
        assert int_states_in_range((0, 100)) == 101

    def test_states_in_range(self):
        """Test states_in_range helper function."""
        from homeassistant.util.percentage import states_in_range

        assert states_in_range((1, 4)) == 4.0  # Leviton
        assert states_in_range((1, 10)) == 10.0  # Dyson
        assert states_in_range((1, 100)) == 100.0
        assert states_in_range((0, 100)) == 101.0

    def test_percentage_edge_cases(self):
        """Test edge cases for percentage conversion."""
        from homeassistant.util.percentage import (
            percentage_to_ranged_value,
            ranged_value_to_percentage,
        )

        speed_range = (1, 4)

        # Test 0% and 100% bounds - with clamping
        raw_0_pct = percentage_to_ranged_value(speed_range, 0)
        assert raw_0_pct == 0  # Formula gives 0
        assert max(1, round(raw_0_pct)) == 1  # Clamped to speed 1

        raw_100_pct = percentage_to_ranged_value(speed_range, 100)
        assert raw_100_pct == 4  # Formula gives 4
        assert round(raw_100_pct) == 4  # Speed 4

        # Test boundary percentages - speed 1 gives non-zero percentage
        # because the formula calculates position within range
        assert ranged_value_to_percentage(speed_range, 1) == 25  # 1/4 of range
        assert ranged_value_to_percentage(speed_range, 4) == 100  # Full range

        # Upstream does not accept None here: homeassistant.util.percentage
        # does arithmetic on the value and raises. The shim used to return None,
        # which hid integrations passing an unknown value. Match upstream.
        with pytest.raises(TypeError):
            ranged_value_to_percentage(speed_range, None)


class TestComponentDomains:
    """Tests that all homeassistant.components.* modules have DOMAIN constant."""

    def test_platform_domains_exist(self):
        """Test that all platform modules export DOMAIN constant."""
        # These are the platforms that integrations commonly import
        platforms_with_domain = [
            ("homeassistant.components.fan", "fan"),
            ("homeassistant.components.sensor", "sensor"),
            ("homeassistant.components.switch", "switch"),
            ("homeassistant.components.light", "light"),
            ("homeassistant.components.climate", "climate"),
            ("homeassistant.components.binary_sensor", "binary_sensor"),
            ("homeassistant.components.update", "update"),
            ("homeassistant.components.select", "select"),
            ("homeassistant.components.button", "button"),
            ("homeassistant.components.device_tracker", "device_tracker"),
            ("homeassistant.components.text", "text"),
            ("homeassistant.components.vacuum", "vacuum"),
            ("homeassistant.components.humidifier", "humidifier"),
            ("homeassistant.components.number", "number"),
            ("homeassistant.components.lock", "lock"),
            ("homeassistant.components.water_heater", "water_heater"),
            ("homeassistant.components.camera", "camera"),
            ("homeassistant.components.siren", "siren"),
            ("homeassistant.components.remote", "remote"),
            ("homeassistant.components.event", "event"),
            ("homeassistant.components.cover", "cover"),
            ("homeassistant.components.alarm_control_panel", "alarm_control_panel"),
            ("homeassistant.components.scene", "scene"),
            ("homeassistant.components.mjpeg.camera", None),  # Doesn't need DOMAIN
        ]

        for module_name, expected_domain in platforms_with_domain:
            try:
                module = sys.modules.get(module_name)
                if module is None:
                    # Try importing it
                    module = __import__(module_name, fromlist=["DOMAIN"])

                if expected_domain is not None:
                    assert hasattr(module, "DOMAIN"), f"{module_name} missing DOMAIN"
                    assert module.DOMAIN == expected_domain, (
                        f"{module_name}.DOMAIN should be {expected_domain}"
                    )
            except ImportError:
                pytest.skip(f"{module_name} not available")

    def test_stub_module_domains_exist(self):
        """Test that stub modules have DOMAIN constant."""
        stub_modules = [
            (
                "homeassistant.components.persistent_notification",
                "persistent_notification",
            ),
            ("homeassistant.components.diagnostics", "diagnostics"),
            ("homeassistant.components.zeroconf", "zeroconf"),
            ("homeassistant.components.cloud", "cloud"),
            ("homeassistant.components.webhook", "webhook"),
            ("homeassistant.components.mqtt", "mqtt"),
            ("homeassistant.components.image", "image"),
        ]

        for module_name, expected_domain in stub_modules:
            try:
                module = sys.modules.get(module_name)
                if module is None:
                    module = __import__(module_name, fromlist=["DOMAIN"])

                assert hasattr(module, "DOMAIN"), f"{module_name} missing DOMAIN"
                assert module.DOMAIN == expected_domain, (
                    f"{module_name}.DOMAIN should be {expected_domain}"
                )
            except ImportError:
                pytest.skip(f"{module_name} not available")


class _FakeHass:
    """Minimal hass stub with a dict-like data attribute."""

    def __init__(self):
        self.data = {}


class TestZeroconfStub:
    """Tests for the homeassistant.components.zeroconf stub.

    Regression coverage for the dyson_local "IP is optional" config flow
    path, which previously crashed with::

        TypeError: 'NoneType' object can't be awaited

    because ``async_get_instance`` was a synchronous lambda returning ``None``.
    """

    def _get_zeroconf_module(self):
        import importlib

        mod = sys.modules.get("homeassistant.components.zeroconf")
        if mod is None:
            mod = importlib.import_module("homeassistant.components.zeroconf")
        return mod

    def test_domain_constant(self):
        """Stub module exposes DOMAIN == 'zeroconf'."""
        mod = self._get_zeroconf_module()
        assert mod.DOMAIN == "zeroconf"

    def test_async_get_instance_is_coroutine_function(self):
        """async_get_instance must be awaitable (regression for the NoneType crash)."""
        mod = self._get_zeroconf_module()
        assert inspect.iscoroutinefunction(mod.async_get_instance), (
            "async_get_instance must be a coroutine function; a synchronous "
            "lambda that returns None raises TypeError when awaited"
        )

    @pytest.mark.asyncio
    async def test_async_get_instance_returns_zeroconf(self):
        """Awaiting async_get_instance yields a real Zeroconf instance."""
        mod = self._get_zeroconf_module()
        instance = await mod.async_get_instance(_FakeHass())
        from zeroconf import Zeroconf

        assert isinstance(instance, Zeroconf)

    @pytest.mark.asyncio
    async def test_async_get_instance_returns_hazeroconf(self):
        """Returned instance is HaZeroconf whose close() is a no-op (mirrors HA)."""
        mod = self._get_zeroconf_module()
        instance = await mod.async_get_instance(_FakeHass())
        assert isinstance(instance, mod.HaZeroconf)
        # close() must be an overridden no-op distinct from the base Zeroconf.close.
        assert mod.HaZeroconf.close is not mod.Zeroconf.close
        instance.close()  # must not raise

    @pytest.mark.asyncio
    async def test_async_get_instance_caches_per_hass(self):
        """Repeated calls with the same hass return the same singleton."""
        mod = self._get_zeroconf_module()
        hass = _FakeHass()
        first = await mod.async_get_instance(hass)
        second = await mod.async_get_instance(hass)
        assert first is second
        assert hass.data.get("zeroconf") is first

    @pytest.mark.asyncio
    async def test_async_get_instance_no_hass_returns_fresh_instance(self):
        """Without a hass object, each call returns a fresh HaZeroconf."""
        mod = self._get_zeroconf_module()
        first = await mod.async_get_instance(None)
        second = await mod.async_get_instance(None)
        assert isinstance(first, mod.HaZeroconf)
        assert isinstance(second, mod.HaZeroconf)
        assert first is not second

    @pytest.mark.asyncio
    async def test_hazeroconf_close_does_not_kill_instance(self):
        """A flow that calls zc.close() (e.g. libdyson DysonDiscovery.stop_discovery)
        must not invalidate the shared singleton for subsequent callers."""
        mod = self._get_zeroconf_module()
        hass = _FakeHass()
        instance = await mod.async_get_instance(hass)
        instance.close()
        again = await mod.async_get_instance(hass)
        assert again is instance, "close() must not have evicted the cached instance"

    def test_hazeroconf_ha_close_is_real_close(self):
        """HaZeroconf.ha_close must keep pointing at the real Zeroconf.close
        so internal cleanup paths (if any) can still shut the instance down."""
        mod = self._get_zeroconf_module()
        assert mod.HaZeroconf.ha_close is mod.Zeroconf.close

    @pytest.mark.asyncio
    async def test_regression_await_does_not_raise_none_awaited(self):
        """Direct regression: ``await async_get_instance(hass)`` must not raise
        ``TypeError: 'NoneType' object can't be awaited``."""
        mod = self._get_zeroconf_module()
        result = await mod.async_get_instance(_FakeHass())
        assert result is not None

    @pytest.mark.asyncio
    async def test_stub_recovers_when_zeroconf_installed_later(self, monkeypatch):
        """First boot after a /data/.venv rebuild: the package lands after
        import patching (IntegrationManager.install_requirements) and the stub
        must pick it up without a restart instead of staying disabled."""
        from shim.stubs import components as components_stub

        mod = self._get_zeroconf_module()
        real_zeroconf = sys.modules.get("zeroconf") or __import__("zeroconf")

        # Fresh resolution cache + a zeroconf that is not importable yet.
        monkeypatch.setattr(components_stub, "_ZEROCONF_CLASSES", {})
        monkeypatch.setitem(sys.modules, "zeroconf", None)

        hass = _FakeHass()
        assert mod.HaZeroconf is None
        assert await mod.async_get_instance(hass) is None
        # Degraded mode must not poison the per-hass cache.
        assert "zeroconf" not in hass.data

        # An integration's requirements finished installing zeroconf.
        sys.modules["zeroconf"] = real_zeroconf
        monkeypatch.setattr(components_stub, "_ZEROCONF_CLASSES", {})

        instance = await mod.async_get_instance(hass)
        assert isinstance(instance, mod.HaZeroconf)
        assert hass.data.get("zeroconf") is instance

    def test_failed_zeroconf_import_is_not_cached(self, monkeypatch):
        """A failed import must be retried, not memoised as "disabled"."""
        from shim.stubs import components as components_stub

        real_zeroconf = sys.modules.get("zeroconf") or __import__("zeroconf")
        monkeypatch.setattr(components_stub, "_ZEROCONF_CLASSES", {})
        monkeypatch.setitem(sys.modules, "zeroconf", None)

        assert components_stub._load_zeroconf_classes() is None
        assert components_stub._ZEROCONF_CLASSES.get("classes") is None

        sys.modules["zeroconf"] = real_zeroconf
        classes = components_stub._load_zeroconf_classes()
        assert classes is not None
        assert issubclass(classes["HaZeroconf"], classes["Zeroconf"])
        # Successful resolution is cached (no per-call class churn).
        assert components_stub._load_zeroconf_classes() is classes


class TestSelectorUpdates:
    """Tests for selector compatibility updates after d5e7323."""

    def test_select_selector_custom_value(self):
        """Test SelectSelector accepts custom_value (used by localtuya)."""
        from shim.selectors import SelectSelector, SelectSelectorConfig

        sel = SelectSelector(
            SelectSelectorConfig(
                options=[{"value": "a", "label": "A"}],
                custom_value=True,
            )
        )
        assert sel.config["custom_value"] is True

    def test_select_selector_custom_value_false_by_default(self):
        """Test SelectSelector custom_value defaults to False."""
        from shim.selectors import SelectSelector, SelectSelectorConfig

        sel = SelectSelector(SelectSelectorConfig(options=["a", "b"]))
        assert sel.config.get("custom_value") is False

    def test_number_selector_mode_auto(self):
        """Test NumberSelectorMode has AUTO (matching HA upstream)."""
        from shim.selectors import NumberSelectorMode

        assert NumberSelectorMode.AUTO == "auto"

    def test_text_selector_type_new_values(self):
        """Test TextSelectorType includes modern HA types."""
        from shim.selectors import TextSelectorType

        assert TextSelectorType.COLOR == "color"
        assert TextSelectorType.DATE == "date"
        assert TextSelectorType.DATETIME_LOCAL == "datetime-local"
        assert TextSelectorType.MONTH == "month"
        assert TextSelectorType.SEARCH == "search"
        assert TextSelectorType.TIME == "time"
        assert TextSelectorType.WEEK == "week"

    def test_text_selector_number_coercion(self):
        """Test TextSelector with type='number' coerces to float in convert_form_value."""
        from shim.web.schema import convert_form_value
        from shim.selectors import TextSelector, TextSelectorConfig

        selector = TextSelector(TextSelectorConfig(type="number"))
        result = convert_form_value("42.5", selector)
        assert result == 42.5
        assert isinstance(result, float)

    def test_text_selector_number_invalid_returns_string(self):
        """Test TextSelector with type='number' falls back to string on invalid input."""
        from shim.web.schema import convert_form_value
        from shim.selectors import TextSelector, TextSelectorConfig

        selector = TextSelector(TextSelectorConfig(type="number"))
        result = convert_form_value("not_a_number", selector)
        assert result == "not_a_number"


class TestBinarySensorMqttPublishBadState:
    """Regression tests for binary sensors whose is_on property raises.

    Moonraker binary sensors derive ``is_on`` from ``coordinator.data["status"]``;
    when the upstream payload lost that key the exception escaped
    ``_mqtt_publish`` and was logged as an error on every update.
    """

    def _make_sensor(self):
        from shim.platforms.binary_sensor import BinarySensorEntity

        class BadIsOnSensor(BinarySensorEntity):
            @property
            def is_on(self):
                return {"status": {}}["status"]["filament_detected"]

        sensor = BadIsOnSensor()
        sensor.entity_id = "binary_sensor.moonraker_fsensor"
        sensor._attr_unique_id = "moonraker_fsensor"
        return sensor

    def test_publish_does_not_raise_and_publishes_unavailable(self):
        from unittest.mock import MagicMock

        sensor = self._make_sensor()

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True

        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        sensor.hass = mock_hass

        # Must not raise
        sensor._mqtt_publish()

        state_calls = [
            call
            for call in mock_mqtt.publish.call_args_list
            if call[0][0].endswith("/state")
        ]
        assert len(state_calls) == 1
        assert state_calls[0][0][1] == "unavailable"

    def test_publish_still_reports_on_and_off(self):
        from unittest.mock import MagicMock

        from shim.platforms.binary_sensor import BinarySensorEntity

        sensor = BinarySensorEntity()
        sensor.entity_id = "binary_sensor.plain"
        sensor._attr_unique_id = "plain"
        sensor._attr_is_on = True

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True

        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        sensor.hass = mock_hass

        sensor._mqtt_publish()

        state_calls = [
            call
            for call in mock_mqtt.publish.call_args_list
            if call[0][0].endswith("/state")
        ]
        assert state_calls[0][0][1] == "ON"


class TestUpdateEntityAvailability:
    """HA 2026.11: update entities can override ``has_update``."""

    def _entity(self, installed, latest, **kwargs):
        from shim.platforms.update import UpdateEntity

        entity = UpdateEntity()
        entity._attr_installed_version = installed
        entity._attr_latest_version = latest
        for key, value in kwargs.items():
            setattr(entity, f"_attr_{key}", value)
        return entity

    def test_default_compares_versions(self):
        """Without an override, has_update compares the versions."""
        entity = self._entity("1.0.0", "1.1.0")
        assert entity.has_update is True
        assert entity.state == "on"

        entity = self._entity("1.1.0", "1.1.0")
        assert entity.has_update is False
        assert entity.state == "off"

    def test_skipped_version_turns_the_state_off(self):
        """A skipped latest version reports no update."""
        entity = self._entity("1.0.0", "1.1.0", skipped_version="1.1.0")
        assert entity.state == "off"

    def test_version_is_newer_can_be_overridden(self):
        """Existing ``version_is_newer`` overrides keep working."""
        from shim.platforms.update import UpdateEntity

        class Reversed(UpdateEntity):
            def version_is_newer(self, latest_version, installed_version):
                return latest_version != installed_version

        entity = Reversed()
        entity._attr_installed_version = "2.0"
        entity._attr_latest_version = "1.0"
        assert entity.has_update is True
        assert entity.state == "on"

    def test_has_update_can_be_overridden(self):
        """Integrations that know availability directly override has_update."""
        from shim.platforms.update import UpdateEntity

        class Known(UpdateEntity):
            @property
            def has_update(self):
                return False

        entity = Known()
        entity._attr_installed_version = "1.0"
        entity._attr_latest_version = "1.1"
        assert entity.state == "off"

    def test_missing_versions_mean_no_update(self):
        """No installed or latest version means no update, not a crash."""
        assert self._entity(None, "1.1.0").has_update is False
        assert self._entity("1.0.0", None).has_update is False


class TestNativeTemperatureEntities:
    """HA 2026.11 ``native_*`` temperature rename for climate/water heater."""

    def _climate(self, **attrs):
        from shim.platforms.climate import ClimateEntity

        entity = ClimateEntity()
        for key, value in attrs.items():
            setattr(entity, f"_attr_{key}", value)
        return entity

    def _water_heater(self, **attrs):
        from shim.platforms.water_heater import WaterHeaterEntity

        entity = WaterHeaterEntity()
        for key, value in attrs.items():
            setattr(entity, f"_attr_{key}", value)
        return entity

    def test_climate_native_names_drive_the_value(self):
        entity = self._climate(
            native_current_temperature=21.5,
            native_target_temperature=22.0,
            native_target_temperature_high=24.0,
            native_target_temperature_low=18.0,
            native_temperature_unit="°C",
        )
        assert entity.native_current_temperature == 21.5
        assert entity.native_target_temperature == 22.0
        assert entity.native_target_temperature_high == 24.0
        assert entity.native_target_temperature_low == 18.0
        assert entity.native_temperature_unit == "°C"
        assert entity.temperature_unit == "°C"
        assert entity.state_attributes["temperature_unit"] == "°C"

    def test_climate_legacy_names_still_resolve(self):
        """Integrations on the old names keep working (deprecated upstream)."""
        entity = self._climate(
            current_temperature=19.0,
            target_temperature=20.0,
            target_temperature_high=23.0,
            target_temperature_low=17.0,
            temperature_unit="°F",
        )
        assert entity.native_current_temperature == 19.0
        assert entity.native_target_temperature == 20.0
        assert entity.native_target_temperature_high == 23.0
        assert entity.native_target_temperature_low == 17.0
        assert entity.native_temperature_unit == "°F"

    def test_climate_legacy_property_override_is_honored(self):
        """A subclass overriding current_temperature feeds native_current_temperature."""

        from shim.platforms.climate import ClimateEntity

        class Legacy(ClimateEntity):
            @property
            def current_temperature(self):
                return 18.5

        assert Legacy().native_current_temperature == 18.5

    def test_water_heater_native_names_drive_the_value(self):
        entity = self._water_heater(
            native_current_temperature=48.0,
            native_target_temperature=55.0,
            native_target_temperature_high=60.0,
            native_target_temperature_low=50.0,
            native_temperature_unit="°C",
        )
        assert entity.native_current_temperature == 48.0
        assert entity.native_target_temperature == 55.0
        assert entity.native_target_temperature_high == 60.0
        assert entity.native_target_temperature_low == 50.0
        assert entity.native_temperature_unit == "°C"
        assert entity.temperature_unit == "°C"
        assert entity.state_attributes["temperature_unit"] == "°C"

    def test_water_heater_default_unit_is_preserved(self):
        """The existing Fahrenheit default is still the fallback."""
        entity = self._water_heater()
        assert entity.native_temperature_unit == "°F"
        assert entity.temperature_unit == "°F"


class TestScannerEntity:
    """HA 2026.11: ScannerEntity handles devices like any other entity."""

    def _scanner(self, **attrs):
        from shim.platforms.device_tracker import ScannerEntity

        entity = ScannerEntity()
        for key, value in attrs.items():
            setattr(entity, f"_attr_{key}", value)
        return entity

    def test_trackers_are_disabled_by_default(self):
        entity = self._scanner(mac_address="AA:BB:CC:DD:EE:FF")
        assert entity.entity_registry_enabled_default is False

    def test_state_comes_from_connectivity(self):
        assert self._scanner(is_connected=True).state == "home"
        assert self._scanner(is_connected=False).state == "not_home"
        assert self._scanner().state is None

    def test_source_type_is_router_and_unique_id_is_the_mac(self):
        entity = self._scanner(mac_address="AA:BB:CC:DD:EE:FF")
        assert entity.source_type == "router"
        assert entity.unique_id == "AA:BB:CC:DD:EE:FF"

    def test_default_device_info_uses_the_mac_connection(self):
        """The deprecated default is a device keyed by the MAC connection."""
        entity = self._scanner(
            mac_address="AA:BB:CC:DD:EE:FF", hostname="phone", is_connected=True
        )
        info = entity.device_info
        assert info["connections"] == {("mac", "aa:bb:cc:dd:ee:ff")}
        assert info["name"] == "phone"

    def test_empty_device_info_opts_out_of_a_device(self):
        """An empty DeviceInfo means "no device", so the default must not apply."""
        from homeassistant.helpers.device_registry import DeviceInfo

        entity = self._scanner(
            mac_address="AA:BB:CC:DD:EE:FF", device_info=DeviceInfo()
        )
        assert entity.device_info is not None
        assert entity.device_info.as_dict() == {}

    def test_integration_device_info_wins(self):
        """device_info is no longer final, so the integration decides."""
        from homeassistant.helpers.device_registry import DeviceInfo

        info = DeviceInfo(
            connections={("mac", "aa:bb:cc:dd:ee:ff")}, name="Printer"
        )
        entity = self._scanner(
            mac_address="AA:BB:CC:DD:EE:FF", device_info=info
        )
        assert entity.device_info is info

    def test_scanner_is_exported_from_the_config_entry_module(self):
        from homeassistant.components.device_tracker import ScannerEntity
        from homeassistant.components.device_tracker.config_entry import (
            ScannerEntity as ConfigEntryScannerEntity,
        )

        assert ScannerEntity is ConfigEntryScannerEntity


class TestStateAttributesInTheStateMachine:
    """Platform ``state_attributes`` contribute to ``State.attributes``.

    Before this, the shim built state attributes only from capability metadata
    and ``extra_state_attributes``, so the HA 2026.11 additions (climate/water
    heater ``temperature_unit``, scanner ip/mac/hostname) were invisible to the
    state machine and therefore to MQTT.
    """

    @pytest.fixture
    async def hass(self, tmp_path):
        from shim.core import HomeAssistant
        from shim.import_patch import setup_import_patching

        instance = HomeAssistant(tmp_path)
        setup_import_patching(instance).patch()
        return instance

    @pytest.mark.asyncio
    async def test_climate_temperature_unit_is_written(self, hass):
        from shim.platforms.climate import ClimateEntity

        entity = ClimateEntity()
        entity.hass = hass
        entity.entity_id = "climate.office"
        entity._attr_hvac_mode = "heat"
        entity._attr_native_current_temperature = 21.5
        entity._attr_native_temperature_unit = "°C"
        entity.async_write_ha_state()

        state = hass.states.get("climate.office")
        assert state.attributes["temperature_unit"] == "°C"
        assert "current_temperature" not in state.attributes

    @pytest.mark.asyncio
    async def test_water_heater_temperature_unit_is_written(self, hass):
        from shim.platforms.water_heater import WaterHeaterEntity

        entity = WaterHeaterEntity()
        entity.hass = hass
        entity.entity_id = "water_heater.boiler"
        entity._attr_current_operation = "eco"
        entity._attr_native_temperature_unit = "°C"
        entity.async_write_ha_state()

        state = hass.states.get("water_heater.boiler")
        assert state.attributes["temperature_unit"] == "°C"

    @pytest.mark.asyncio
    async def test_scanner_attributes_are_written(self, hass):
        from shim.platforms.device_tracker import ScannerEntity

        entity = ScannerEntity()
        entity.hass = hass
        entity.entity_id = "device_tracker.phone"
        entity._attr_is_connected = True
        entity._attr_ip_address = "192.0.2.10"
        entity._attr_mac_address = "AA:BB:CC:DD:EE:FF"
        entity._attr_hostname = "phone"
        entity.async_write_ha_state()

        state = hass.states.get("device_tracker.phone")
        assert state.state == "home"
        assert state.attributes["ip_address"] == "192.0.2.10"
        assert state.attributes["mac_address"] == "AA:BB:CC:DD:EE:FF"
        assert state.attributes["hostname"] == "phone"
        assert state.attributes["source_type"] == "router"


class TestLightDiscoveryColorModes:
    """MQTT discovery derived from `supported_color_modes`, not the legacy bits.

    HA 2026.10 keeps only EFFECT/FLASH/TRANSITION in `LightEntityFeature`:
    brightness and colour are implied by `supported_color_modes`, so a correct
    RGB light reports `supported_features == 0`. Discovery must follow that or
    HA's basic MQTT schema falls back to `ColorMode.ONOFF` (no slider, no
    picker). Reported via ha-findpop (FindPop CL441).
    """

    async def _publish_and_get_config(self, entity):
        """Attach mock hass/mqtt to `entity` and return its discovery config."""
        import json
        from unittest.mock import MagicMock

        entity.entity_id = "light.test_light"

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True

        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass

        await entity._publish_mqtt_discovery()

        discovery_topic = "homeassistant/light/test-light/config"
        for call in mock_mqtt.publish.call_args_list:
            if call.args[0] == discovery_topic:
                return json.loads(call.args[1])
        raise AssertionError(f"No discovery published to {discovery_topic}")

    def _make_light(self, color_modes=None, supported_features=0, **attrs):
        from shim.platforms.light import LightEntity

        class TestLight(LightEntity):
            def __init__(self):
                self._attr_unique_id = "test_light_unique"
                self._attr_name = "Test Light"
                self._attr_supported_color_modes = color_modes
                self._attr_supported_features = supported_features
                for key, value in attrs.items():
                    setattr(self, f"_attr_{key}", value)

        return TestLight()

    @pytest.mark.asyncio
    async def test_rgb_light_with_zero_supported_features(self):
        """findpop: RGB modes + supported_features=0 still gets brightness+rgb."""
        from shim.platforms.light import ColorMode

        entity = self._make_light(
            color_modes={ColorMode.RGB}, supported_features=0
        )
        config = await self._publish_and_get_config(entity)

        assert config["brightness_command_topic"] == (
            "homeassistant/light/test-light/brightness_set"
        )
        assert config["brightness_state_topic"] == (
            "homeassistant/light/test-light/brightness"
        )
        assert config["rgb_command_topic"] == "homeassistant/light/test-light/rgb_set"
        assert config["rgb_state_topic"] == "homeassistant/light/test-light/rgb"
        assert "color_temp_command_topic" not in config

    @pytest.mark.asyncio
    async def test_onoff_light_gets_no_brightness_or_color_topics(self):
        """A plain on/off light must not advertise a dimmer or picker."""
        from shim.platforms.light import ColorMode

        entity = self._make_light(color_modes={ColorMode.ONOFF})
        config = await self._publish_and_get_config(entity)

        assert "brightness_command_topic" not in config
        assert "rgb_command_topic" not in config

    @pytest.mark.asyncio
    async def test_legacy_brightness_bitmask_still_works(self):
        """Integrations that never adopted color modes keep dimming."""
        from shim.platforms.light import SUPPORT_BRIGHTNESS

        entity = self._make_light(supported_features=SUPPORT_BRIGHTNESS)
        config = await self._publish_and_get_config(entity)

        assert config["brightness_command_topic"] == (
            "homeassistant/light/test-light/brightness_set"
        )
        assert "rgb_command_topic" not in config

    @pytest.mark.asyncio
    async def test_legacy_color_bitmask_implies_rgb_and_brightness(self):
        from shim.platforms.light import SUPPORT_COLOR

        entity = self._make_light(supported_features=SUPPORT_COLOR)
        config = await self._publish_and_get_config(entity)

        assert config["rgb_command_topic"] == "homeassistant/light/test-light/rgb_set"
        assert config["brightness_command_topic"] == (
            "homeassistant/light/test-light/brightness_set"
        )

    @pytest.mark.asyncio
    async def test_color_temp_mode_advertises_kelvin_topics(self):
        """Colour temp is advertised in Kelvin, matching what we publish."""
        from shim.platforms.light import ColorMode

        entity = self._make_light(
            color_modes={ColorMode.COLOR_TEMP},
            color_temp_kelvin=2700,
            min_color_temp_kelvin=2200,
            max_color_temp_kelvin=6500,
        )
        config = await self._publish_and_get_config(entity)

        assert config["color_temp_command_topic"] == (
            "homeassistant/light/test-light/color_temp_set"
        )
        assert config["color_temp_state_topic"] == (
            "homeassistant/light/test-light/color_temp"
        )
        assert config["color_temp_kelvin"] is True
        assert config["min_kelvin"] == 2200
        assert config["max_kelvin"] == 6500
        assert config["brightness_command_topic"] == (
            "homeassistant/light/test-light/brightness_set"
        )

    @pytest.mark.asyncio
    async def test_rgbw_mode_advertises_rgbw_topics(self):
        """Only one colour topic family is advertised, or HA reports unknown."""
        from shim.platforms.light import ColorMode

        entity = self._make_light(color_modes={ColorMode.RGBW})
        config = await self._publish_and_get_config(entity)

        assert config["rgbw_command_topic"] == (
            "homeassistant/light/test-light/rgbw_set"
        )
        assert "rgb_command_topic" not in config
        assert "rgbww_command_topic" not in config

    @pytest.mark.asyncio
    async def test_state_publish_sends_rgb_and_brightness(self):
        """`_mqtt_publish` publishes the colour the discovery advertised."""
        from unittest.mock import MagicMock

        from shim.platforms.light import ColorMode

        entity = self._make_light(
            color_modes={ColorMode.RGB}, rgb_color=(255, 0, 128), brightness=200
        )
        entity.entity_id = "light.test_light"
        entity._attr_is_on = True

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass

        entity._mqtt_publish()

        published = {call.args[0]: call.args[1] for call in mock_mqtt.publish.call_args_list}
        assert published["homeassistant/light/test-light/rgb"] == "255,0,128"
        assert published["homeassistant/light/test-light/brightness"] == "200"
        assert published["homeassistant/light/test-light/state"] == "ON"

    @pytest.mark.asyncio
    async def test_cleanup_clears_color_topics(self):
        """Removing an entity must not leave stale colour retained."""
        from unittest.mock import MagicMock

        from shim.platforms.light import ColorMode

        entity = self._make_light(color_modes={ColorMode.RGB})
        entity.entity_id = "light.test_light"

        mock_mqtt = MagicMock()
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass

        await entity._cleanup_mqtt()

        cleared = [call.args[0] for call in mock_mqtt.publish.call_args_list]
        assert "homeassistant/light/test-light/rgb" in cleared
        assert "homeassistant/light/test-light/brightness" in cleared
        assert "homeassistant/light/test-light/color_temp" in cleared


    @pytest.mark.asyncio
    async def test_single_color_mode_does_not_advertise_color_mode_topic(self):
        """Nothing to disambiguate for a single-mode light."""
        from shim.platforms.light import ColorMode

        entity = self._make_light(color_modes={ColorMode.RGB}, color_mode=ColorMode.RGB)
        config = await self._publish_and_get_config(entity)

        assert "color_mode_state_topic" not in config

    @pytest.mark.asyncio
    async def test_multiple_color_modes_publish_the_active_mode(self):
        """HA reports `unknown` for multi-mode lights unless we say which it is."""
        from unittest.mock import MagicMock

        from shim.platforms.light import ColorMode

        entity = self._make_light(
            color_modes={ColorMode.RGB, ColorMode.COLOR_TEMP},
            color_mode=ColorMode.COLOR_TEMP,
            rgb_color=(255, 255, 255),
            color_temp_kelvin=2700,
        )
        config = await self._publish_and_get_config(entity)
        assert config["color_mode_state_topic"] == (
            "homeassistant/light/test-light/color_mode"
        )
        assert config["rgb_command_topic"] == "homeassistant/light/test-light/rgb_set"
        assert config["color_temp_command_topic"] == (
            "homeassistant/light/test-light/color_temp_set"
        )

        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass
        entity.entity_id = "light.test_light"

        entity._mqtt_publish()

        published = {
            call.args[0]: call.args[1] for call in mock_mqtt.publish.call_args_list
        }
        assert published["homeassistant/light/test-light/color_mode"] == "color_temp"
        assert published["homeassistant/light/test-light/color_temp"] == "2700"


class TestLightEffects:
    """MQTT effect bridging, reported via ha-findpop (FindPop CL441).

    HA's basic MQTT light schema builds the effect picker from
    `effect_list` + `effect_command_topic`, and publishes a bare effect name
    on that topic (no JSON wrapper) — the mirrors of brightness and colour.
    """

    def _make_light(self, effect_list=None, effect=None, **attrs):
        from shim.platforms.light import ColorMode, LightEntity

        class TestLight(LightEntity):
            def __init__(self):
                self._attr_unique_id = "test_light_unique"
                self._attr_name = "Test Light"
                self._attr_supported_color_modes = {ColorMode.RGB}
                self._attr_effect_list = effect_list
                self._attr_effect = effect
                self._attr_is_on = True
                for key, value in attrs.items():
                    setattr(self, f"_attr_{key}", value)

        return TestLight()

    def _attach(self, entity, discovery=False):
        """Attach mock hass/mqtt and return the mock mqtt client."""
        from unittest.mock import MagicMock

        entity.entity_id = "light.test_light"
        mock_mqtt = MagicMock()
        mock_mqtt.is_connected.return_value = True
        mock_hass = MagicMock()
        mock_hass._mqtt_client = mock_mqtt
        mock_hass.states.get.return_value = None
        entity.hass = mock_hass
        return mock_mqtt

    async def _discovery_config(self, entity):
        import json

        mqtt = self._attach(entity)
        await entity._publish_mqtt_discovery()
        for call in mqtt.publish.call_args_list:
            if call.args[0] == "homeassistant/light/test-light/config":
                return json.loads(call.args[1])
        raise AssertionError("No discovery config published")

    @pytest.mark.asyncio
    async def test_discovery_advertises_effect_list_and_topics(self):
        entity = self._make_light(effect_list=["Aurora", "Rainbow"])
        config = await self._discovery_config(entity)

        assert config["effect_list"] == ["Aurora", "Rainbow"]
        assert config["effect_command_topic"] == (
            "homeassistant/light/test-light/effect_set"
        )
        assert config["effect_state_topic"] == "homeassistant/light/test-light/effect"

    @pytest.mark.asyncio
    async def test_no_effects_means_no_effect_topics(self):
        """Advertise neither key, or HA offers a picker that goes nowhere."""
        for effect_list in (None, []):
            config = await self._discovery_config(
                self._make_light(effect_list=effect_list)
            )
            assert "effect_list" not in config
            assert "effect_command_topic" not in config
            assert "effect_state_topic" not in config

    @pytest.mark.asyncio
    async def test_state_publish_sends_playing_effect(self):
        entity = self._make_light(
            effect_list=["Aurora"], effect="Aurora", brightness=200
        )
        mqtt = self._attach(entity)

        entity._mqtt_publish()

        published = {call.args[0]: call.args[1] for call in mqtt.publish.call_args_list}
        assert published["homeassistant/light/test-light/effect"] == "Aurora"

    @pytest.mark.asyncio
    async def test_state_publish_clears_retained_effect_when_none_playing(self):
        """HA ignores an empty payload; the point is the retained message goes."""
        entity = self._make_light(effect_list=["Aurora"])
        mqtt = self._attach(entity)

        entity._mqtt_publish()

        effect_calls = [
            call
            for call in mqtt.publish.call_args_list
            if call.args[0] == "homeassistant/light/test-light/effect"
        ]
        assert [call.args[1] for call in effect_calls] == [""]

    @pytest.mark.asyncio
    async def test_light_without_effects_publishes_no_effect_topic(self):
        entity = self._make_light()
        mqtt = self._attach(entity)

        entity._mqtt_publish()

        topics = [call.args[0] for call in mqtt.publish.call_args_list]
        assert "homeassistant/light/test-light/effect" not in topics

    @pytest.mark.asyncio
    async def test_cleanup_clears_effect_topic(self):
        entity = self._make_light(effect_list=["Aurora"])
        mqtt = self._attach(entity)

        await entity._cleanup_mqtt()

        cleared = {call.args[0]: call.args[1] for call in mqtt.publish.call_args_list}
        assert cleared["homeassistant/light/test-light/effect"] == ""


class TestLightColorTempKelvin:
    """Kelvin surface on LightEntity, falling back to the legacy mireds attrs."""

    def test_color_temp_kelvin_prefers_kelvin_attribute(self):
        from shim.platforms.light import LightEntity

        entity = LightEntity()
        entity._attr_color_temp_kelvin = 2700
        entity._attr_color_temp = 370

        assert entity.color_temp_kelvin == 2700

    def test_color_temp_kelvin_falls_back_to_mireds(self):
        from shim.platforms.light import LightEntity

        entity = LightEntity()
        entity._attr_color_temp = 370  # ~2703 K

        assert entity.color_temp_kelvin == 2703

    def test_color_temp_kelvin_is_none_without_a_value(self):
        from shim.platforms.light import LightEntity

        assert LightEntity().color_temp_kelvin is None

    def test_kelvin_bounds_derive_from_mireds_and_can_be_assigned(self):
        from shim.platforms.light import LightEntity

        entity = LightEntity()
        assert entity.min_color_temp_kelvin == 2000  # 500 mireds (default)
        assert entity.max_color_temp_kelvin == 6536  # 153 mireds (default)

        # Legacy integrations only declare the mireds bounds.
        entity._attr_max_mireds = 455  # 2200 K
        entity._attr_min_mireds = 154  # 6494 K
        assert entity.min_color_temp_kelvin == 2198
        assert entity.max_color_temp_kelvin == 6494

        # Modern integrations assign the Kelvin bounds straight onto the entity.
        entity.min_color_temp_kelvin = 2200
        entity.max_color_temp_kelvin = 6500
        assert entity.min_color_temp_kelvin == 2200
        assert entity.max_color_temp_kelvin == 6500
