"""Behaviour engine, step model and light controller tests (no hardware)."""

from __future__ import annotations

import asyncio
import random
import unittest

from fakes import FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")
lights = load("lights")
steps = load("behaviours.steps")
engine_module = load("behaviours.engine")

S = steps
OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
CHARGING = protocol.PowerReport(protocol.PowerState.CHARGING, 8.3)
ROLL_CID = 0x30
S_FLOOR = motion.MovementMode.FLOOR
RGB_CID = 0x20


def behaviour(*body: object, name: str = "test", floor_only: bool = False) -> object:
    return S.Behaviour(name, "A test feeling.", ("test",), tuple(body), floor_only)


class EngineHarness(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.transport = FakeTransport(OK)
        self.motion = motion.MotionController(self.transport, self.clock.sleep)
        self.lights = lights.LightController(self.transport)
        self.statuses: list[object] = []
        self.seed = 1
        self.engine = engine_module.BehaviourEngine(
            self.motion,
            self.lights,
            sleep=self.clock.sleep,
            clock=self.clock,
            rng_factory=lambda: random.Random(self.seed),
            on_status=self.statuses.append,
        )

    def rolls(self) -> list[object]:
        return [c for c in self.transport.sent if c.cid == ROLL_CID and c.data[0] > 0]

    def turns(self) -> list[int]:
        return [
            (c.data[1] << 8) | c.data[2]
            for c in self.transport.sent
            if c.cid == ROLL_CID and c.data[0] == 0 and c != protocol.stop()
        ]

    async def play(self, item: object, intensity: object = None) -> None:
        await self.engine.start(item, intensity or S.Intensity.NORMAL)
        await self.engine.wait()


class EngineTests(EngineHarness):
    async def test_roll_step_scales_to_table_top_cap(self) -> None:
        await self.play(behaviour(S.Roll(turn=0, speed=1.0, ms=300), S.Roll(180, 1.0, 300)))
        self.assertEqual([c.data[0] for c in self.rolls()], [30, 30])

    async def test_big_intensity_never_exceeds_cap(self) -> None:
        await self.play(behaviour(S.Roll(0, 0.9, 300), S.Roll(180, 0.9, 300)), S.Intensity.BIG)
        self.assertTrue(all(c.data[0] <= 30 for c in self.rolls()))

    async def test_reverse_roll_returns_without_scaling(self) -> None:
        await self.play(
            behaviour(S.Roll(20, 0.5, 300), S.Roll(20, 0.5, 300, reverse=True)), S.Intensity.BIG
        )
        headings = [(c.data[1] << 8) | c.data[2] for c in self.rolls()]
        self.assertEqual(headings, [26, 206])

    async def test_directions_beyond_90_degrees_are_not_scaled(self) -> None:
        item = behaviour(S.Roll(60, 0, 100), S.Roll(120, 0, 100), S.Roll(300, 0, 100))
        await self.play(item, S.Intensity.BIG)
        # The finishing stop keeps the last heading, so it reads as a fourth turn to 300.
        self.assertEqual(self.turns(), [78, 120, 300, 300])

    async def test_subtle_intensity_scales_down(self) -> None:
        await self.play(behaviour(S.Roll(0, 1.0, 300), S.Roll(180, 1.0, 300)), S.Intensity.SUBTLE)
        self.assertEqual([c.data[0] for c in self.rolls()], [18, 18])

    async def test_lights_only_sends_no_motion_but_keeps_timing(self) -> None:
        self.transport.power = CHARGING
        await self.play(behaviour(S.Light("blue"), S.Roll(0, 1.0, 400), S.CenterHead()))
        motion_sent = [c for c in self.transport.sent if c.cid == ROLL_CID and c != protocol.stop()]
        self.assertEqual(motion_sent, [])
        self.assertNotIn(0x09, self.transport.cids())
        self.assertAlmostEqual(sum(self.clock.sleeps), 0.4)

    async def test_wiggle_becomes_turns_in_table_top(self) -> None:
        await self.play(behaviour(S.Wiggle(power=1.0, ms=400)))
        self.assertNotIn(0x33, self.transport.cids())
        # The final turn back to heading 0 has the same bytes as a stop.
        self.assertEqual(self.turns(), [30, 330])

    async def test_cancel_stops_motion_and_restores_lights(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        self.transport.sent.clear()
        await self.engine.start(behaviour(S.Light("red"), S.Wait(5000)), S.Intensity.NORMAL)
        await self.clock.sleep(0)
        await self.engine.cancel()
        self.assertEqual(
            self.transport.sent[-3:],
            [protocol.stop(), protocol.set_rgb(0, 0, 255), protocol.set_back_led(0)],
        )
        self.assertEqual(self.engine.status.state, "cancelled")

    async def test_new_behaviour_cancels_running_one_without_restoring_over_it(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        await self.engine.start(behaviour(S.Light("red"), S.Wait(5000), name="first"),
                                S.Intensity.NORMAL)
        await self.clock.sleep(0)
        await self.engine.start(behaviour(S.Light("green"), S.Wait(100), name="second"),
                                S.Intensity.NORMAL)
        await self.clock.sleep(0)
        shown = [c for c in self.transport.sent if c.cid == RGB_CID]
        self.assertEqual(shown[-1], protocol.set_rgb(*S.MOOD_COLOURS["green"]))
        states = [(s.behaviour, s.state) for s in self.statuses]
        self.assertIn(("first", "cancelled"), states)
        await self.engine.wait()
        self.assertEqual(self.engine.status, engine_module.BehaviourStatus("finished", "second", None))

    async def test_regression_overlapping_starts_leave_no_orphan_run(self) -> None:
        long = S.Repeat(count=100, steps=(S.Wait(100),))
        await self.engine.start(behaviour(long, name="x"), S.Intensity.NORMAL)
        await self.clock.sleep(0)
        await asyncio.gather(
            self.engine.start(behaviour(long, name="a"), S.Intensity.NORMAL),
            self.engine.start(behaviour(long, name="b"), S.Intensity.NORMAL),
        )
        await self.engine.cancel()
        await asyncio.sleep(0)
        live = [t.get_name() for t in asyncio.all_tasks()
                if t.get_name().startswith("bb8 ") and not t.done()]
        self.assertEqual(live, [])

    async def test_power_arriving_mid_run_keeps_that_run_lights_only(self) -> None:
        self.transport.power_fresh = False
        await self.engine.start(behaviour(S.Wait(100), S.Roll(0, 1.0, 300)), S.Intensity.NORMAL)
        self.transport.power_fresh = True
        await self.engine.wait()
        self.assertEqual(self.rolls(), [])

    async def test_mirror_flips_turns_with_seeded_rng(self) -> None:
        item = behaviour(S.Repeat(1, (S.Roll(turn=40, speed=0, ms=100),), mirror=True))
        first_turns = set()
        for seed in range(6):
            self.seed = seed
            self.motion.heading = 0
            self.transport.sent.clear()
            await self.play(item)
            first_turns.add(self.turns()[0])
        self.assertEqual(first_turns, {40, 320})

    async def test_collision_aborts_in_table_top(self) -> None:
        async def collide(seconds: float) -> None:
            self.motion.notify_collision(protocol.CollisionReport(90.0, 25))
            await self.clock.sleep(seconds)

        self.motion._sleep = collide  # simulate an impact during the roll
        await self.play(behaviour(S.Roll(0, 1.0, 400), S.Roll(180, 1.0, 400)))
        self.assertEqual(self.engine.status.state, "failed")
        self.assertEqual(self.engine.status.detail, "collision")
        self.assertEqual(len(self.rolls()), 1)

    async def test_bump_during_wait_aborts_in_table_top(self) -> None:
        await self.engine.start(behaviour(S.Wait(100), S.Roll(0, 1.0, 300)), S.Intensity.NORMAL)
        self.motion.notify_collision(protocol.CollisionReport(80.0, 0))
        await self.engine.wait()
        self.assertEqual((self.engine.status.detail, self.rolls()), ("collision", []))

    async def test_movement_scale_stretches_rolls_but_not_turns(self) -> None:
        self.motion.set_mode(S_FLOOR)
        self.motion.set_limit(S_FLOOR, "movement_scale", 2.0)
        await self.play(behaviour(S.Roll(0, 0.5, 400), S.Roll(90, 0, 300)))
        # 400 ms roll doubled to 800 ms; the 300 ms turn (speed 0) is not stretched.
        self.assertAlmostEqual(sum(self.clock.sleeps), 1.1)

    async def test_time_limit_ends_behaviour(self) -> None:
        await self.play(behaviour(S.Repeat(100, (S.Wait(1000),))))
        self.assertEqual(self.engine.status.state, "finished")
        self.assertEqual(self.engine.status.detail, "time limit")
        self.assertLessEqual(sum(self.clock.sleeps), 16.0)

    async def test_color_override_replaces_first_light(self) -> None:
        await self.engine.start(behaviour(S.Light("red"), S.Light("blue")), S.Intensity.NORMAL,
                                color_override=(1, 2, 3))
        await self.engine.wait()
        shown = [c for c in self.transport.sent if c.cid == RGB_CID]
        self.assertEqual(shown[:2], [protocol.set_rgb(1, 2, 3), protocol.set_rgb(*S.MOOD_COLOURS["blue"])])

    async def test_transport_error_fails_without_restore(self) -> None:
        self.transport.fail_with = RuntimeError("link lost")
        await self.play(behaviour(S.Light("red")))
        self.assertEqual(self.engine.status.state, "failed")
        self.assertEqual(self.engine.status.detail, "link lost")

    async def test_first_fade_starts_from_the_colour_already_showing(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        self.transport.sent.clear()
        await self.play(behaviour(S.Light((255, 0, 0), fade_ms=180)))
        first_frame = next(c for c in self.transport.sent if c.cid == RGB_CID)
        self.assertEqual(first_frame, protocol.set_rgb(85, 0, 170))

    async def test_fade_steps_every_60ms(self) -> None:
        await self.play(behaviour(S.Light((0, 0, 0)), S.Light((240, 0, 0), fade_ms=240)))
        shown = [c.data for c in self.transport.sent if c.cid == RGB_CID]
        self.assertEqual(shown[1:5], [bytes([60, 0, 0]), bytes([120, 0, 0]),
                                      bytes([180, 0, 0]), bytes([240, 0, 0])])


class LightControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_light_brightness_does_not_drift_hue(self) -> None:
        transport = FakeTransport(OK)
        controller = lights.LightController(transport)
        await controller.set_main_light(rgb=(255, 128, 0), brightness=255, on=True)
        for level in (3, 40, 255):
            await controller.set_main_light(brightness=level)
        self.assertEqual(controller.rgb, (255, 128, 0))
        self.assertEqual(transport.sent[-1], protocol.set_rgb(255, 128, 0))

    async def test_off_sends_black_but_keeps_colour(self) -> None:
        transport = FakeTransport(OK)
        controller = lights.LightController(transport)
        await controller.set_main_light(rgb=(10, 20, 30), brightness=255, on=True)
        await controller.set_main_light(on=False)
        self.assertEqual(transport.sent[-1], protocol.set_rgb(0, 0, 0))
        self.assertEqual(controller.rgb, (10, 20, 30))

    async def test_show_is_transient_and_restore_resends_state(self) -> None:
        transport = FakeTransport(OK)
        controller = lights.LightController(transport)
        await controller.set_aim(200)
        await controller.show_aim(0)
        await controller.restore()
        self.assertEqual(controller.aim, 200)
        self.assertEqual(transport.sent[-1], protocol.set_back_led(200))


class StepValidationTests(unittest.TestCase):
    def test_validate_rejects_bad_steps(self) -> None:
        bad = (
            S.Roll(0, 1.5, 100),
            S.Roll(0, 0.5, -1),
            S.Light("not-a-colour"),
            S.Light((300, 0, 0)),
            S.Aim(256),
            S.Repeat(0, (S.Wait(10),)),
            S.Wait((50, 10)),
            S.Choose(()),
        )
        for step in bad:
            with self.subTest(step=step), self.assertRaises(ValueError):
                S.validate(behaviour(step))

    def test_validate_accepts_ranges(self) -> None:
        S.validate(behaviour(S.Roll((10, 30), (0.2, 0.6), (100, 200)), S.Wait((50, 80))))


if __name__ == "__main__":
    unittest.main()
