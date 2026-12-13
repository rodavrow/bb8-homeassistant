"""Home Assistant layer tests: metadata consistency and thin entity behaviour."""

from __future__ import annotations

import json
import re
import sys
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from fakes import COMPONENT, load, unload_all
from ha_stubs import runtime, stub_modules

builtin = load("moods.builtin")


def services_yaml() -> str:
    return (COMPONENT / "services.yaml").read_text(encoding="utf-8")


def top_level_keys(text: str) -> list[str]:
    return re.findall(r"^([a-z_]+):\s*$", text, flags=re.MULTILINE)


def behaviour_options(text: str) -> list[str]:
    block = text.split("play_behaviour:", 1)[1].split("intensity:", 1)[0]
    return re.findall(r"^\s+- ([a-z_]+)\s*$", block, flags=re.MULTILINE)


class MetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.translations = json.loads(
            (COMPONENT / "translations" / "en.json").read_text(encoding="utf-8")
        )

    def test_services_yaml_behaviour_options_match_builtins(self) -> None:
        self.assertEqual(behaviour_options(services_yaml()), list(builtin.BUILTIN_NAMES))

    def test_services_yaml_behaviour_accepts_custom_moods(self) -> None:
        block = services_yaml().split("play_behaviour:", 1)[1].split("intensity:", 1)[0]
        self.assertIn("custom_value: true", block)

    def test_translations_cover_all_services(self) -> None:
        services = top_level_keys(services_yaml())
        self.assertEqual(
            set(services),
            {"play_behaviour", "list_behaviours", "stop", "roll", "set_lights",
             "get_mood", "preview_mood", "draft_mood", "discard_draft", "play_mood"},
        )
        self.assertEqual(set(self.translations["services"]), set(services))
        for service in services:
            with self.subTest(service):
                after = ("\n" + services_yaml()).split(f"\n{service}:", 1)[1]
                block = re.split(r"^[a-z_]+:\s*$", after, maxsplit=1, flags=re.MULTILINE)[0]
                fields = set(re.findall(r"^    ([a-z_]+):\s*$", block, flags=re.MULTILINE))
                self.assertEqual(fields, set(self.translations["services"][service]["fields"]))

    def test_translations_cover_all_entities(self) -> None:
        pattern = re.compile(
            r'\(runtime, "([a-z_]+)"|key="([a-z_]+)"|^    "([a-z_]+)": lambda controller',
            flags=re.MULTILINE,
        )
        platforms = ("binary_sensor", "button", "light", "number", "select", "sensor", "switch")
        found = 0
        for platform in platforms:
            source = (COMPONENT / f"{platform}.py").read_text(encoding="utf-8")
            for match in pattern.finditer(source):
                key = next(group for group in match.groups() if group)
                found += 1
                with self.subTest(platform=platform, key=key):
                    self.assertIn(key, self.translations["entity"][platform])
        with patch.dict(sys.modules, stub_modules()):
            generated = [d.key for d in load("number").MOVEMENT_LIMITS]
            unload_all()
        for key in generated:
            with self.subTest(platform="number", key=key):
                self.assertIn(key, self.translations["entity"]["number"])
        self.assertEqual(found + len(generated), 29)

    def test_regression_package_names_do_not_shadow_submodules(self) -> None:
        # Importing a submodule rebinds its name in the package namespace, so a
        # top-level import called ``bluetooth`` in __init__ breaks once
        # ``.bluetooth`` loads (found by the real-HA smoke test).
        import ast

        submodules = {path.stem for path in COMPONENT.glob("*.py")} | {"moods"}
        tree = ast.parse((COMPONENT / "__init__.py").read_text(encoding="utf-8"))
        bound = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                bound |= {alias.asname or alias.name for alias in node.names}
            elif isinstance(node, ast.Import):
                bound |= {(alias.asname or alias.name).split(".")[0] for alias in node.names}
        self.assertEqual(bound & submodules, set())

    def test_config_flow_strings_cover_manual_step_errors_and_aborts(self) -> None:
        config = self.translations["config"]
        self.assertEqual(set(config["step"]["manual"]["data"]), {"address", "name"})
        self.assertLessEqual({"invalid_address", "cannot_connect", "not_bb8"}, set(config["error"]))
        self.assertLessEqual({"already_configured", "already_in_progress"}, set(config["abort"]))

    def test_manifest_discovers_by_sphero_service_or_name(self) -> None:
        manifest = json.loads((COMPONENT / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["bluetooth"], [
            {"service_uuid": "22bb746f-2ba0-7554-2d6f-726568705327"},
            {"service_uuid": "22bb746f-2bb0-7554-2d6f-726568705327"},
            {"local_name": "BB-*"},
        ])

    def test_behaviour_select_states_translated(self) -> None:
        states = self.translations["entity"]["select"]["behaviour"]["state"]
        self.assertEqual(set(states), {"idle", *builtin.BUILTIN_NAMES})


class EntityHarness(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        patcher = patch.dict(sys.modules, stub_modules())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unload_all)
        unload_all()
        self.motion = load("motion")
        self.lights_module = load("lights")


class BluetoothHelperTests(EntityHarness):
    def test_manual_mac_validation(self) -> None:
        bluetooth = load("bluetooth")
        self.assertEqual(bluetooth.normalise_address(" aa:bb:cc:dd:ee:0f "), "AA:BB:CC:DD:EE:0F")
        self.assertEqual(bluetooth.normalise_address("aa-bb-cc-dd-ee-0f"), "AA:BB:CC:DD:EE:0F")
        for bad in ("", "AA:BB:CC:DD:EE", "GG:BB:CC:DD:EE:FF", "AABBCCDDEEFF0"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bluetooth.normalise_address(bad)

    def test_discovery_filter_matches_bb_prefix_only(self) -> None:
        bluetooth = load("bluetooth")
        self.assertTrue(bluetooth.looks_like_bb8("BB-1A2B"))
        self.assertFalse(bluetooth.looks_like_bb8("D2-1A2B"))
        self.assertFalse(bluetooth.looks_like_bb8("GB-1A2B"))
        self.assertFalse(bluetooth.looks_like_bb8(None))


class CandidateTests(EntityHarness):
    def test_candidates_include_nameless_devices_advertising_the_sphero_service(self) -> None:
        bluetooth = load("bluetooth")
        sphero = "22bb746f-2ba0-7554-2d6f-726568705327"
        infos = [
            SimpleNamespace(address="aa:00:00:00:00:01", name="AA:00:00:00:00:01", rssi=-40,
                            service_uuids=[sphero]),
            SimpleNamespace(address="aa:00:00:00:00:02", name="BB-1A2B", rssi=-70,
                            service_uuids=[]),
            SimpleNamespace(address="aa:00:00:00:00:03", name="Kettle", rssi=-30,
                            service_uuids=["0000180f-0000-1000-8000-00805f9b34fb"]),
        ]
        bluetooth.bluetooth.async_discovered_service_info = lambda hass, connectable=True: infos
        found = bluetooth.async_candidates(object())
        self.assertEqual([(c.address, c.name) for c in found],
                         [("AA:00:00:00:00:01", "Sphero"), ("AA:00:00:00:00:02", "BB-1A2B")])


class SelectTests(EntityHarness):
    def make(self, cls_name: str) -> tuple[Any, Any]:
        select = load("select")
        controller = AsyncMock()
        controller.motion = self.motion.MotionController(AsyncMock(), AsyncMock())
        controller.set_mode = controller.motion.set_mode
        controller.list_behaviours = lambda: [{"name": "happy"}, {"name": "sad"}]
        entity = getattr(select, cls_name)(runtime(controller))
        entity.async_write_ha_state = lambda: None
        return entity, controller

    async def test_movement_mode_select_starts_table_top(self) -> None:
        entity, _ = self.make("MovementModeSelect")
        self.assertEqual(entity.current_option, "table_top")
        self.assertFalse(any(base.__name__ == "RestoreEntity" for base in type(entity).__mro__))

    async def test_movement_mode_select_changes_mode(self) -> None:
        entity, controller = self.make("MovementModeSelect")
        await entity.async_select_option("floor")
        self.assertEqual(controller.motion.selected_mode, self.motion.MovementMode.FLOOR)

    async def test_behaviour_select_returns_to_idle(self) -> None:
        entity, controller = self.make("BehaviourSelect")
        await entity.async_select_option("happy")
        controller.play_behaviour.assert_awaited_once_with("happy")
        self.assertEqual(entity.current_option, "idle")
        self.assertEqual(entity.options, ["idle", "happy", "sad"])

    async def test_behaviour_select_refreshes_when_moods_change(self) -> None:
        entity, _ = self.make("BehaviourSelect")
        listened: dict[str, Any] = {}
        entity.hass = SimpleNamespace(bus=SimpleNamespace(
            async_listen=lambda event, cb: listened.setdefault(event, cb) and None or "unsub"))
        writes: list[int] = []
        entity.async_write_ha_state = lambda: writes.append(1)
        await entity.async_added_to_hass()
        listened["sphero_bb8_ble_moods_updated"](object())
        self.assertEqual((writes, entity.removers), ([1], ["unsub"]))


class SensorTests(EntityHarness):
    def test_battery_sensors_unavailable_until_first_power_report(self) -> None:
        sensor = load("sensor")
        held = runtime(AsyncMock())
        entities = [sensor.BB8Sensor(held, d) for d in sensor.SENSORS[:2]]
        before = [entity.available for entity in entities]
        held.coordinator.data = {"battery": 80, "voltage": 7.9}
        self.assertEqual((before, [entity.available for entity in entities]),
                         ([False, False], [True, True]))


class MovementLimitNumberTests(EntityHarness):
    def make(self, key: str, restored: float | None = None) -> tuple[Any, Any]:
        number = load("number")
        controller = AsyncMock()
        controller.motion = self.motion.MotionController(AsyncMock(), AsyncMock())
        controller.set_movement_limit = controller.motion.set_limit
        description = next(d for d in number.MOVEMENT_LIMITS if d.key == key)
        entity = number.MovementLimitNumber(runtime(controller), description)
        entity.restored = restored
        entity.async_write_ha_state = lambda: None
        return entity, controller

    async def test_speed_shown_and_set_as_percent_of_full_speed(self) -> None:
        entity, controller = self.make("floor_speed")
        before = entity.native_value
        await entity.async_set_native_value(100)
        floor = self.motion.MovementMode.FLOOR
        self.assertEqual((before, controller.motion.limits_for(floor).speed_cap), (71, 255))

    async def test_roll_time_in_seconds(self) -> None:
        entity, controller = self.make("table_top_roll_time")
        await entity.async_set_native_value(1.2)
        top = self.motion.MovementMode.TABLE_TOP
        self.assertEqual(controller.motion.limits_for(top).max_roll_ms, 1200)

    async def test_restored_value_is_applied_on_start(self) -> None:
        entity, controller = self.make("floor_movement_scale", restored=2.5)
        await entity.async_added_to_hass()
        floor = self.motion.MovementMode.FLOOR
        self.assertEqual(controller.motion.limits_for(floor).movement_scale, 2.5)

    async def test_out_of_range_restored_value_is_ignored(self) -> None:
        entity, controller = self.make("table_top_speed", restored=90)
        await entity.async_added_to_hass()
        top = self.motion.MovementMode.TABLE_TOP
        self.assertEqual(controller.motion.limits_for(top).speed_cap, 30)


class LightEntityTests(EntityHarness):
    async def test_light_entity_brightness_keeps_hue(self) -> None:
        light = load("light")
        transport = AsyncMock()
        controller = AsyncMock()
        controller.lights = self.lights_module.LightController(transport)

        async def set_main_light(**kwargs: Any) -> None:
            await controller.lights.set_main_light(**kwargs)

        controller.set_main_light = set_main_light
        entity = light.MainLight(runtime(controller))
        entity.async_write_ha_state = lambda: None
        await entity.async_turn_on(rgb_color=(255, 100, 0), brightness=255)
        await entity.async_turn_on(brightness=20)
        await entity.async_turn_on(brightness=255)
        self.assertEqual(entity.rgb_color, (255, 100, 0))
        self.assertEqual(entity.brightness, 255)
        await entity.async_turn_off()
        self.assertFalse(entity.is_on)


if __name__ == "__main__":
    unittest.main()
