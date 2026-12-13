"""Designer WebSocket handlers: the owner's view of the mood library and its BB-8s."""

from __future__ import annotations

import ast
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fakes import COMPONENT, FakeClock, load, module, unload_all
from test_controller import FakeApi

WAVE = {
    "schema": 1, "name": "wave", "description": "A friendly wave.", "tags": ["greeting"],
    "variants": [
        {"motion": [{"start": 0, "duration": 300, "type": "turn", "turn": 30}],
         "main": [{"start": 0, "duration": 300, "type": "color", "color": "green"}]},
        {"main": [{"start": 0, "duration": 200, "type": "color", "color": "blue"}]},
    ],
}


class DeviceApi(FakeApi):
    name = "BB-ED27"

    @property
    def is_connected(self) -> bool:
        return self.connected


class DesignerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        stubs = {
            "bleak": module("bleak", BleakClient=object),
            "bleak.exc": module("bleak.exc", BleakError=type("BleakError", (Exception,), {})),
            "bleak_retry_connector": module(
                "bleak_retry_connector", establish_connection=None,
                BleakClientWithServiceCache=object,
            ),
            "homeassistant": module("homeassistant"),
            "homeassistant.components": module(
                "homeassistant.components", bluetooth=SimpleNamespace()
            ),
            "homeassistant.core": module("homeassistant.core", HomeAssistant=object),
        }
        patcher = patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unload_all)
        unload_all()
        self.protocol = load("protocol")
        api_module = load("api")
        self.model = load("moods.model")
        builtin = load("moods.builtin")
        self.library = load("moods.library").MoodLibrary(builtin.BUILTIN)
        self.clock = FakeClock()
        self.api = DeviceApi(self.protocol, api_module)
        self.controller = load("controller").BB8Controller(
            self.api, moods=self.library.get, mood_names=self.library.names,
            sleep=self.clock.sleep, clock=self.clock, seed_factory=lambda: 3,
        )
        self.designer = load("moods.designer").MoodDesigner(
            self.library, lambda: {"entry1": self.controller}, seed_factory=lambda: 5
        )

    def test_list_reports_kinds_and_drafts(self) -> None:
        self.library.draft(self.model.parse_mood(WAVE), "agent")
        result = self.designer.list_moods({})
        happy = next(m for m in result["moods"] if m["name"] == "happy")
        self.assertEqual(set(happy), {"name", "kind", "description", "tags", "floor_only"})
        self.assertEqual(happy["kind"], "builtin")
        self.assertNotIn("wave", [m["name"] for m in result["moods"]])
        self.assertEqual([d["name"] for d in result["drafts"]], ["wave"])

    def test_ws_save_refuses_overwrite_without_replace(self) -> None:
        self.assertEqual(self.designer.save_mood({"mood": WAVE})["change"], "custom")
        with self.assertRaises(self.model.MoodError):
            self.designer.save_mood({"mood": WAVE})
        happy = self.model.mood_to_dict(self.library.get("happy"))
        with self.assertRaises(self.model.MoodError):
            self.designer.save_mood({"mood": happy})
        result = self.designer.save_mood({"mood": happy, "replace": True})
        self.assertEqual(result, {"name": "happy", "change": "override"})

    def test_approve_refuses_overwrite_without_replace(self) -> None:
        self.designer.save_mood({"mood": WAVE})
        self.library.draft(self.model.parse_mood(WAVE), "agent")
        with self.assertRaises(self.model.MoodError):
            self.designer.approve_draft({"name": "wave"})
        self.assertEqual(self.designer.approve_draft({"name": "wave", "replace": True}),
                         {"name": "wave", "change": "custom"})
        self.assertEqual(self.library.drafts(), [])

    def test_delete_resets_an_edit_and_discard_drops_a_draft(self) -> None:
        happy = self.model.mood_to_dict(self.library.get("happy"))
        self.designer.save_mood({"mood": {**happy, "description": "Edited."}, "replace": True})
        self.assertEqual(self.designer.delete_mood({"name": "happy"})["change"], "reset")
        self.library.draft(self.model.parse_mood(WAVE), "agent")
        self.designer.discard_draft({"name": "wave"})
        self.assertIsNone(self.library.get_draft("wave"))

    def test_get_mood_returns_live_and_draft(self) -> None:
        self.designer.save_mood({"mood": WAVE})
        self.library.draft(self.model.parse_mood({**WAVE, "description": "New."}), "agent")
        result = self.designer.get_mood({"name": "wave"})
        self.assertEqual((result["kind"], result["draft"]["description"]), ("custom", "New."))
        with self.assertRaises(self.model.MoodError):
            self.designer.get_mood({"name": "nothing"})

    def test_ws_preview_uses_device_effective_mode(self) -> None:
        self.api.power = self.protocol.PowerReport(self.protocol.PowerState.CHARGING, 8.3)
        result = self.designer.preview({"mood": WAVE, "entry_id": "entry1", "seed": 1})
        self.assertEqual(result["mode"], "lights_only")
        self.assertEqual(result["reason"], "it is charging")
        self.assertGreater(len(result["frames"]), 1)
        self.assertEqual(result["path_length_cm"], 0)

    def test_preview_with_mode_ignores_device_state(self) -> None:
        self.api.power = self.protocol.PowerReport(self.protocol.PowerState.CHARGING, 8.3)
        result = self.designer.preview(
            {"mood": WAVE, "entry_id": "entry1", "mode": "floor", "seed": 1}
        )
        self.assertEqual((result["mode"], result["reason"]), ("floor", None))

    def test_preview_without_device_defaults_to_table_top(self) -> None:
        result = self.designer.preview({"mood": WAVE})
        self.assertEqual((result["mode"], result["seed"], result["reason"]),
                         ("table_top", 5, None))

    async def test_ws_play_uses_given_seed_and_variant(self) -> None:
        await self.designer.play({"mood": WAVE, "entry_id": "entry1", "seed": 7, "variant": 1})
        plan = self.controller.player.last_plan
        self.assertEqual((plan.seed, plan.variant), (7, 1))
        await self.controller.async_shutdown()

    async def test_play_on_unknown_device_is_refused(self) -> None:
        with self.assertRaises(self.model.MoodError):
            await self.designer.play({"mood": WAVE, "entry_id": "nope"})

    def test_devices_report_modes_reason_and_limits(self) -> None:
        self.api.power = self.protocol.PowerReport(self.protocol.PowerState.CHARGING, 8.3)
        (device,) = self.designer.devices({})
        self.assertEqual(
            {k: device[k] for k in ("entry_id", "name", "connected", "selected_mode",
                                    "effective_mode", "reason")},
            {"entry_id": "entry1", "name": "BB-ED27", "connected": True,
             "selected_mode": "table_top", "effective_mode": "lights_only",
             "reason": "it is charging"},
        )
        self.assertEqual(device["limits"]["table_top"]["speed_cap"], 30)
        self.assertEqual(device["limits"]["floor"]["max_roll_ms"], 2000)


class AdminOnlyTests(unittest.TestCase):
    def test_ws_commands_require_admin(self) -> None:
        tree = ast.parse((COMPONENT / "websocket.py").read_text(encoding="utf-8"))
        commands = [
            node for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any("websocket_command" in ast.unparse(d) for d in node.decorator_list)
        ]
        self.assertTrue(commands)
        for command in commands:
            decorators = [ast.unparse(d) for d in command.decorator_list]
            self.assertIn("websocket_api.require_admin", decorators, command.name)


if __name__ == "__main__":
    unittest.main()
