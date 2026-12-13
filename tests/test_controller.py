"""Controller facade tests with a fake connection layer."""

from __future__ import annotations

import asyncio
import sys
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fakes import FakeClock, load, module, unload_all

OK_STATE = 2


class FakeApi:
    def __init__(self, protocol: Any, errors: Any) -> None:
        self.protocol = protocol
        self.errors = errors
        self.sent: list[Any] = []
        self.power = protocol.PowerReport(protocol.PowerState.OK, 8.0)
        self.power_fresh = True
        self.connected = True
        self.reachable = True
        self.stay_awake = False
        self.linger = 180
        self.slept = False
        self.connects = 0
        self.disconnect_listeners: list[Any] = []
        self.collision_listeners: list[Any] = []

    @property
    def charging(self) -> bool:
        return self.power.state is self.protocol.PowerState.CHARGING

    async def send(
        self, command: Any, *, want_reply: bool = False, connect: bool = True, urgent: bool = False
    ) -> None:
        if not self.connected:
            if not connect:
                return
            await self.async_connect()
        self.sent.append(command)

    async def async_connect(self) -> None:
        if not self.reachable:
            raise self.errors.BB8NotFoundError("BB-8 AA is not reachable")
        if not self.connected:
            self.connects += 1
        self.connected = True

    async def async_wake(self) -> None:
        await self.async_connect()

    async def async_sleep(self) -> None:
        self.slept = True
        self.stay_awake = False
        self.drop()

    async def async_set_stay_awake(self, on: bool) -> None:
        self.stay_awake = on

    def set_linger_seconds(self, seconds: int) -> None:
        self.linger = seconds

    async def async_shutdown(self) -> None:
        self.connected = False

    def add_disconnect_listener(self, listener: Any) -> Any:
        self.disconnect_listeners.append(listener)
        return lambda: None

    def add_collision_listener(self, listener: Any) -> Any:
        self.collision_listeners.append(listener)
        return lambda: None

    def drop(self) -> None:
        self.connected = False
        self.power_fresh = False
        for listener in self.disconnect_listeners:
            listener()


class ControllerTests(unittest.IsolatedAsyncioTestCase):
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
        self.api_module = load("api")
        self.motion_module = load("motion")
        self.model = load("moods.model")
        self.compiler = load("moods.compile")
        builtin = load("moods.builtin")
        self.custom: dict[str, Any] = {}
        self.moods = {**builtin.BUILTIN}
        controller_module = load("controller")
        self.clock = FakeClock()
        self.api = FakeApi(self.protocol, self.api_module)
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.controller = controller_module.BB8Controller(
            self.api, moods=self.moods.get, mood_names=lambda: list(self.moods),
            sleep=self.clock.sleep, clock=self.clock, seed_factory=lambda: 3,
        )
        self.controller.set_listener(lambda kind, payload: self.events.append((kind, payload)))

    async def test_play_behaviour_when_unreachable_fails_cleanly(self) -> None:
        self.api.connected = False
        self.api.reachable = False
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.play_behaviour("happy")
        self.assertIn("not reachable", str(caught.exception))
        self.assertEqual(self.controller.status.state, "failed")
        self.assertEqual(self.controller.status.behaviour, "happy")

    async def test_disconnect_mid_behaviour_resets_mode_and_fails(self) -> None:
        self.controller.set_mode(self.motion_module.MovementMode.FLOOR)
        await self.controller.play_behaviour("sad")
        await self.clock.sleep(0)
        self.api.drop()
        await self.controller.async_wait_idle()
        self.assertEqual(self.controller.status.state, "failed")
        self.assertEqual(self.controller.status.detail, "disconnected")
        self.assertEqual(self.controller.motion.selected_mode, self.motion_module.MovementMode.TABLE_TOP)

    async def test_regression_drop_mid_behaviour_does_not_reconnect(self) -> None:
        await self.controller.play_behaviour("greeting")
        await self.clock.sleep(0)
        self.api.drop()
        await self.controller.async_wait_idle()
        await self.controller.player.wait()
        self.assertEqual((self.api.connects, self.api.connected), (0, False))

    async def test_disconnect_forgets_heading(self) -> None:
        await self.controller.roll(heading=90, speed_percent=50, duration_s=0.2)
        self.api.drop()
        self.assertEqual(self.controller.motion.heading, 0)

    async def test_shutdown_detaches_listener_and_cancels_tasks(self) -> None:
        self.controller._spawn(asyncio.Event().wait())
        task = next(iter(self.controller._tasks))
        await self.controller.async_shutdown()
        self.events.clear()
        self.api.drop()
        self.assertEqual((task.cancelled(), self.events), (True, []))

    async def test_set_movement_limit_updates_motion_and_refreshes_entities(self) -> None:
        floor = self.motion_module.MovementMode.FLOOR
        self.controller.set_movement_limit(floor, "displacement_budget_cm", 600)
        self.assertEqual(self.controller.motion.limits_for(floor).displacement_budget_cm, 600)
        self.assertIn(("state", {}), self.events)

    async def test_stop_while_disconnected_does_not_wake_bb8(self) -> None:
        self.api.connected = False
        await self.controller.stop()
        self.assertEqual((self.api.connects, self.api.sent), (0, []))

    async def test_stop_during_behaviour_restores_lights(self) -> None:
        await self.controller.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        await self.controller.play_behaviour("angry")
        await self.clock.sleep(0)
        await self.controller.stop()
        rgb = [c for c in self.api.sent if c.cid == self.protocol.set_rgb(0, 0, 0).cid]
        self.assertEqual(rgb[-1], self.protocol.set_rgb(0, 0, 255))

    async def test_floor_only_behaviour_rejected_in_table_top(self) -> None:
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.play_behaviour("panic_spin")
        self.assertIn("Floor mode", str(caught.exception))
        self.assertIn("Table top", str(caught.exception))

    async def test_unknown_behaviour_raises(self) -> None:
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.play_behaviour("moonwalk")
        self.assertIn("list_behaviours", str(caught.exception))

    async def test_manual_light_cancels_behaviour(self) -> None:
        await self.controller.play_behaviour("thinking")
        await self.clock.sleep(0)
        await self.controller.set_main_light(rgb=(1, 2, 3), brightness=255, on=True)
        self.assertEqual(self.controller.status.state, "cancelled")
        self.assertEqual(self.api.sent[-1], self.protocol.set_rgb(1, 2, 3))

    async def test_roll_clamped_and_stopped(self) -> None:
        await self.controller.roll(heading=90, speed_percent=100, duration_s=5)
        rolls = [c for c in self.api.sent if c.cid == 0x30]
        self.assertEqual(rolls, [self.protocol.roll(30, 90), self.protocol.stop(90)])

    async def test_roll_before_power_report_says_so(self) -> None:
        self.api.power_fresh = False
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.roll(heading=0, speed_percent=50, duration_s=1)
        self.assertIn("hasn't reported its power state yet", str(caught.exception))

    async def test_roll_refused_while_charging_explains_why(self) -> None:
        self.api.power = self.protocol.PowerReport(self.protocol.PowerState.CHARGING, 8.3)
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.roll(heading=0, speed_percent=50, duration_s=1)
        self.assertIn("charging", str(caught.exception).lower())

    async def test_calibrate_sends_set_heading_only_when_experimental(self) -> None:
        await self.controller.calibrate_heading()
        self.assertNotIn(0x01, [c.cid for c in self.api.sent if c.did == 0x02])
        self.controller.experimental = True
        await self.controller.calibrate_heading()
        self.assertEqual(self.api.sent[-1], self.protocol.set_heading(0))

    async def test_list_behaviours_hides_floor_only_in_table_top(self) -> None:
        names = {item["name"] for item in self.controller.list_behaviours()}
        self.assertNotIn("panic_spin", names)
        self.assertIn("happy", names)
        self.controller.set_mode(self.motion_module.MovementMode.FLOOR)
        names = {item["name"] for item in self.controller.list_behaviours()}
        self.assertIn("panic_spin", names)
        entry = next(i for i in self.controller.list_behaviours() if i["name"] == "happy")
        self.assertEqual(set(entry), {"name", "description", "tags", "moves", "floor_only"})

    async def test_mode_resets_to_table_top_on_disconnect(self) -> None:
        self.controller.set_mode(self.motion_module.MovementMode.FLOOR)
        self.api.drop()
        self.assertEqual(self.controller.motion.selected_mode, self.motion_module.MovementMode.TABLE_TOP)

    async def test_behaviour_events_emitted(self) -> None:
        await self.controller.play_behaviour("agree")
        await self.controller.player.wait()
        states = [p["state"] for kind, p in self.events if kind == "behaviour"]
        self.assertEqual(states[0], "running")
        self.assertEqual(states[-1], "finished")

    async def test_collision_emits_event(self) -> None:
        for listener in self.api.collision_listeners:
            listener(self.protocol.CollisionReport(12.5, 7))
        self.assertIn(("collision", {"magnitude": 12.5, "speed": 7}), self.events)

    async def test_sleep_cancels_behaviour_and_sleeps(self) -> None:
        await self.controller.play_behaviour("thinking")
        await self.clock.sleep(0)
        await self.controller.sleep()
        self.assertTrue(self.api.slept)
        self.assertFalse(self.controller.player.running)

    async def test_waits_for_fresh_power_before_starting(self) -> None:
        self.api.power_fresh = False
        await self.controller.play_behaviour("agree")
        self.assertGreaterEqual(sum(self.clock.sleeps), 1.0)


    def custom_mood(self, name: str = "wave", **variant: Any) -> Any:
        return self.model.parse_mood({
            "schema": 1, "name": name, "description": "A custom wave.",
            "variants": [variant or {"main": [{"start": 0, "duration": 300, "type": "color",
                                               "color": "red", "transition": "fade"}]}],
        })

    async def test_play_unknown_mood_points_to_list_behaviours(self) -> None:
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.play_behaviour("moonwalk")
        self.assertIn("Unknown behaviour 'moonwalk'", str(caught.exception))
        self.assertIn("list_behaviours", str(caught.exception))

    async def test_play_behaviour_accepts_custom_name(self) -> None:
        self.moods["wave"] = self.custom_mood()
        self.assertIn("wave", [i["name"] for i in self.controller.list_behaviours()])
        await self.controller.play_behaviour("wave")
        await self.controller.player.wait()
        self.assertEqual((self.controller.status.behaviour, self.controller.status.state),
                         ("wave", "finished"))

    async def test_color_option_still_applies(self) -> None:
        self.moods["wave"] = self.custom_mood()
        await self.controller.play_behaviour("wave", color=(1, 2, 3))
        await self.controller.player.wait()
        self.assertIn(self.protocol.set_rgb(1, 2, 3), self.api.sent)
        self.assertNotIn(self.protocol.set_rgb(255, 0, 0), self.api.sent)

    async def test_list_behaviours_moves_flag_comes_from_motion_clips(self) -> None:
        self.moods["wave"] = self.custom_mood()
        flags = {i["name"]: i["moves"] for i in self.controller.list_behaviours()}
        self.assertEqual((flags["wave"], flags["happy"]), (False, True))

    async def test_play_mood_plays_unsaved_mood_with_seed_and_variant(self) -> None:
        await self.controller.play_mood(self.custom_mood("draft"), seed=9, variant=0)
        await self.controller.player.wait()
        self.assertEqual(self.controller.player.last_plan.seed, 9)
        self.assertEqual(self.controller.status.behaviour, "draft")

    async def test_play_mood_rejects_missing_variant_before_connecting(self) -> None:
        self.api.connected = False
        with self.assertRaises(self.api_module.BB8Error) as caught:
            await self.controller.play_mood(self.custom_mood(), variant=4)
        self.assertIn("variant", str(caught.exception))
        self.assertEqual(self.api.connects, 0)

    async def test_floor_only_mood_rejected_by_play_mood_in_table_top(self) -> None:
        mood = self.model.parse_mood({**self.model.mood_to_dict(self.custom_mood()),
                                      "floor_only": True})
        with self.assertRaises(self.api_module.BB8Error):
            await self.controller.play_mood(mood)

    async def test_preview_uses_this_bb8s_limits(self) -> None:
        mood = self.custom_mood(motion=[{"start": 0, "duration": 300, "type": "roll",
                                         "speed": 1.0}])
        result = self.controller.preview(mood, seed=1, frames=True)
        self.assertEqual(result["seed"], 1)
        top = max(f["y_cm"] for f in result["frames"])
        self.assertAlmostEqual(top, 30 * 0.8 * 0.3, delta=0.5)  # Table top cap 30
        floor = self.controller.preview(mood, seed=1, frames=True,
                                        mode=self.motion_module.MovementMode.FLOOR)
        self.assertGreater(max(f["y_cm"] for f in floor["frames"]), top)


if __name__ == "__main__":
    unittest.main()
