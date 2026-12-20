"""Entity names resolve from the integration's translated templates.

Moonraker 1.16.0 builds its descriptions with ``translation_key`` +
``translation_placeholders`` (e.g. ``named_temperature`` -> ``"{name}
Temperature"`` with ``{"name": "Nozzle"}``). The shim used to reject the
``translation_placeholders`` kwarg outright ("Failed to setup platform sensor
for moonraker: MoonrakerSensorDescription.__init__() got an unexpected keyword
argument 'translation_placeholders'"), and even with the field accepted, names
were title-cased keys ("Named Temperature") instead of the translated templates.
"""

import json
import logging
import sys
from dataclasses import dataclass

import pytest

from shim import entity_translations as et
from shim.block_async_io import disable, enable
from shim.entity import Entity, EntityDescription, ShimEntityPlatform
from shim.platforms.button import ButtonEntityDescription, ButtonEntity
from shim.platforms.number import NumberEntityDescription
from shim.platforms.sensor import SensorEntityDescription, SensorEntity

DOMAIN = "fake_entity_translations"


@pytest.fixture(autouse=True)
def _cleanup():
    et.clear_entity_translations()
    yield
    et.clear_entity_translations()
    sys.modules.pop(f"custom_components.{DOMAIN}", None)


def _write_integration(tmp_path, entity_section):
    integration_dir = tmp_path / "custom_components" / DOMAIN
    (integration_dir / "translations").mkdir(parents=True, exist_ok=True)
    (integration_dir / "__init__.py").write_text("# fake integration\n")
    (integration_dir / "translations" / "en.json").write_text(
        json.dumps({"entity": entity_section})
    )
    module = type(sys)(f"custom_components.{DOMAIN}")
    module.__file__ = str(integration_dir / "__init__.py")
    sys.modules[f"custom_components.{DOMAIN}"] = module


def _moonraker_like_entity(entity_cls, description):
    entity = entity_cls()
    entity.entity_description = description
    entity._attr_integration_domain = DOMAIN
    entity.platform = ShimEntityPlatform(None, "sensor")
    return entity


class TestDescriptionAcceptsPlaceholders:
    """The regression: moonraker's frozen @dataclass descriptions."""

    def test_frozen_dataclass_subclass_accepts_translation_placeholders(self):
        @dataclass(frozen=True)
        class MoonrakerSensorDescription(SensorEntityDescription):
            value_fn: object = None
            status_key: object = None

        desc = MoonrakerSensorDescription(
            key="nozzle_temperature",
            translation_key="named_temperature",
            translation_placeholders={"name": "Nozzle"},
            value_fn=lambda sensor: 1,
            status_key="temperature",
        )
        assert desc.translation_placeholders == {"name": "Nozzle"}
        assert desc.value_fn(desc) == 1

    def test_button_and_number_descriptions_accept_placeholders(self):
        button = ButtonEntityDescription(
            key="restart_service",
            translation_key="restart_service",
            translation_placeholders={"service": "Klipper"},
        )
        number = NumberEntityDescription(
            key="heater_target",
            translation_key="named_heater_target",
            translation_placeholders={"name": "Extruder"},
        )
        assert button.translation_placeholders == {"service": "Klipper"}
        assert number.translation_placeholders == {"name": "Extruder"}

    def test_description_defaults(self):
        desc = EntityDescription(key="plain")
        assert desc.translation_placeholders is None
        assert desc.force_update is False


class TestEntityTranslationProperties:
    def test_translation_key_and_placeholders_come_from_description(self):
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )
        assert entity.translation_key == "named_temperature"
        assert entity.translation_placeholders == {"name": "Nozzle"}

    def test_attr_values_shadow_description(self):
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(key="k", translation_key="from_description"),
        )
        entity._attr_translation_key = "from_entity"
        entity._attr_translation_placeholders = {"name": "Bed"}
        assert entity.translation_key == "from_entity"
        assert entity.translation_placeholders == {"name": "Bed"}

    def test_defaults_without_translation(self):
        entity = Entity()
        assert entity.translation_key is None
        assert entity.translation_placeholders == {}


class TestTranslatedEntityNames:
    def test_placeholder_template_renders_name(self, tmp_path):
        _write_integration(
            tmp_path,
            {
                "sensor": {
                    "named_temperature": {"name": "{name} Temperature"},
                }
            },
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                has_entity_name=True,
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )
        assert entity.name == "Nozzle Temperature"

    def test_plain_translation_renders_name(self, tmp_path):
        _write_integration(
            tmp_path,
            {"button": {"cancel_print": {"name": "Cancel Print"}}},
        )
        entity = ButtonEntity()
        entity.entity_description = ButtonEntityDescription(
            key="cancel_print", has_entity_name=True, translation_key="cancel_print"
        )
        entity._attr_integration_domain = DOMAIN
        entity.platform = ShimEntityPlatform(None, "button")
        assert entity.name == "Cancel Print"

    def test_explicit_name_wins_over_translation(self, tmp_path):
        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "{name} Temperature"}}},
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                name="Custom Name",
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )
        assert entity.name == "Custom Name"

    def test_missing_placeholder_returns_template(self, tmp_path):
        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "{name} Temperature"}}},
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature", translation_key="named_temperature"
            ),
        )
        assert entity.name == "{name} Temperature"

    def test_unknown_translation_key_falls_back_to_title_case(self, tmp_path):
        _write_integration(tmp_path, {"sensor": {}})
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="fan_speed", translation_key="outlet_temperature"
            ),
        )
        assert entity.name == "Outlet Temperature"

    def test_non_sensor_entity_uses_translation(self, tmp_path):
        _write_integration(
            tmp_path,
            {"button": {"restart_service": {"name": "Restart {service}"}}},
        )
        entity = ButtonEntity()
        entity.entity_description = ButtonEntityDescription(
            key="restart_service",
            translation_key="restart_service",
            translation_placeholders={"service": "Klipper"},
        )
        entity._attr_integration_domain = DOMAIN
        entity.platform = ShimEntityPlatform(None, "button")
        assert entity.name == "Restart Klipper"


class TestTranslationLoading:
    async def test_translate_on_event_loop_does_not_block(self, tmp_path, caplog):
        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "{name} Temperature"}}},
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )

        enable()
        try:
            with caplog.at_level(logging.WARNING):
                # Cold cache on the loop: no file read here, the key fallback
                # is used for this call and the cache warms in a worker thread.
                assert entity.name == "Named Temperature"
                await et.async_load_entity_translations(DOMAIN)
                assert entity.name == "Nozzle Temperature"
        finally:
            disable()

        assert not [
            r for r in caplog.records if "blocking call" in r.getMessage().lower()
        ]

    def test_sync_lookup_loads_without_loop(self, tmp_path):
        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "{name} Temperature"}}},
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )
        assert entity.name == "Nozzle Temperature"

    def test_clear_entity_translations_rereads_file(self, tmp_path):
        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "Old {name}"}}},
        )
        entity = _moonraker_like_entity(
            SensorEntity,
            SensorEntityDescription(
                key="nozzle_temperature",
                translation_key="named_temperature",
                translation_placeholders={"name": "Nozzle"},
            ),
        )
        assert entity.name == "Old Nozzle"

        _write_integration(
            tmp_path,
            {"sensor": {"named_temperature": {"name": "New {name}"}}},
        )
        et.clear_entity_translations(DOMAIN)
        assert entity.name == "New Nozzle"
