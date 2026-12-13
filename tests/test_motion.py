"""Motion safety layer tests (pure core and controller shell)."""

from __future__ import annotations

import ast
import unittest

from fakes import COMPONENT, FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")

Mode = motion.MovementMode
OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
CHARGING = protocol.PowerReport(protocol.PowerState.CHARGING, 8.3)


class PlanRollTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tracker = motion.DisplacementTracker()

    def test_table_top_clamps_speed_and_duration(self) -> None:
        plan = motion.plan_roll(motion.LIMITS[Mode.TABLE_TOP], self.tracker, 200, 0, 5000)
        self.assertEqual(plan, motion.RollPlan(30, 0, 500))

    def test_budget_refuses_roll_past_limit(self) -> None:
        limits = motion.LIMITS[Mode.TABLE_TOP]
        refused = False
        for _ in range(20):
            plan = motion.plan_roll(limits, self.tracker, 30, 0, 500)
            if plan is None:
                refused = True
                break
            self.tracker.commit(plan.speed, plan.heading, plan.ms)
        self.assertTrue(refused)
        self.assertLessEqual(self.tracker.distance, limits.displacement_budget_cm)

    def test_out_and_back_stays_within_budget(self) -> None:
        self.tracker.commit(30, 90, 500)
        self.tracker.commit(30, 270, 500)
        self.assertAlmostEqual(self.tracker.distance, 0.0, places=6)

    def test_turn_in_place_is_always_allowed_outside_lights_only(self) -> None:
        self.tracker.commit(30, 0, 500)
        self.tracker.commit(30, 0, 500)
        plan = motion.plan_roll(motion.LIMITS[Mode.TABLE_TOP], self.tracker, 0, 180, 300)
        self.assertEqual(plan, motion.RollPlan(0, 180, 300))

    def test_lights_only_refuses_all_rolls(self) -> None:
        limits = motion.LIMITS[Mode.LIGHTS_ONLY]
        self.assertIsNone(motion.plan_roll(limits, self.tracker, 10, 0, 100))
        self.assertIsNone(motion.plan_roll(limits, self.tracker, 0, 90, 100))

    def test_reset_clears_displacement(self) -> None:
        self.tracker.commit(30, 0, 500)
        self.tracker.reset()
        self.assertEqual(self.tracker.distance, 0.0)

    def test_floor_allows_raw_motor_cap_120(self) -> None:
        self.assertEqual(motion.LIMITS[Mode.FLOOR].raw_motor_power_cap, 120)
        self.assertIsNone(motion.LIMITS[Mode.TABLE_TOP].raw_motor_power_cap)

    def test_floor_limits_match_spec(self) -> None:
        floor = motion.LIMITS[Mode.FLOOR]
        self.assertEqual(
            (floor.speed_cap, floor.max_roll_ms, floor.max_behaviour_ms),
            (180, 2000, 60000),
        )
        self.assertEqual(floor.displacement_budget_cm, 300.0)

    def test_one_max_roll_fits_each_budget(self) -> None:
        for mode in (Mode.TABLE_TOP, Mode.FLOOR):
            limits = motion.LIMITS[mode]
            with self.subTest(mode=mode):
                plan = motion.plan_roll(
                    limits, motion.DisplacementTracker(), 255, 0, 10_000
                )
                self.assertIsNotNone(plan)


class EffectiveModeTests(unittest.TestCase):
    def test_effective_mode_charging_is_lights_only(self) -> None:
        self.assertEqual(motion.effective_mode(Mode.FLOOR, CHARGING, True), Mode.LIGHTS_ONLY)

    def test_effective_mode_stale_power_is_lights_only(self) -> None:
        self.assertEqual(motion.effective_mode(Mode.FLOOR, OK, False), Mode.LIGHTS_ONLY)

    def test_effective_mode_unknown_power_is_lights_only(self) -> None:
        self.assertEqual(motion.effective_mode(Mode.TABLE_TOP, None, True), Mode.LIGHTS_ONLY)

    def test_effective_mode_fresh_ok_keeps_selection(self) -> None:
        self.assertEqual(motion.effective_mode(Mode.FLOOR, OK, True), Mode.FLOOR)



class MotionControllerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.transport = FakeTransport(OK)
        self.motion = motion.MotionController(self.transport, self.clock.sleep)

    async def test_starts_in_table_top(self) -> None:
        self.assertEqual(self.motion.selected_mode, Mode.TABLE_TOP)

    async def test_roll_sends_clamped_roll_then_stop(self) -> None:
        self.assertTrue(await self.motion.roll(200, 90, 2000))
        self.assertEqual(self.transport.sent, [protocol.roll(30, 90), protocol.stop(90)])
        self.assertAlmostEqual(sum(self.clock.sleeps), 0.5)
        self.assertEqual(self.motion.heading, 90)

    async def test_turn_sends_speed_zero_roll_without_stop(self) -> None:
        self.assertTrue(await self.motion.turn(45, 200))
        self.assertEqual(self.transport.sent, [protocol.roll(0, 45)])

    async def test_roll_refused_while_charging(self) -> None:
        self.transport.power = CHARGING
        self.assertFalse(await self.motion.roll(20, 0, 300))
        self.assertEqual(self.transport.sent, [])

    async def test_collision_during_roll_aborts_in_table_top(self) -> None:
        async def collide(seconds: float) -> None:
            self.motion.notify_collision(protocol.CollisionReport(80.0, 20))
            await self.clock.sleep(seconds)

        self.motion = motion.MotionController(self.transport, collide)
        with self.assertRaises(motion.CollisionAbort):
            await self.motion.roll(30, 0, 500)
        self.assertEqual(self.transport.sent[-1], protocol.stop())

    def colliding(self, magnitude: float) -> object:
        async def collide(seconds: float) -> None:
            self.motion.notify_collision(protocol.CollisionReport(magnitude, 20))
            await self.clock.sleep(seconds)
        return collide

    async def test_stop_keeps_current_heading(self) -> None:
        await self.motion.turn(45, 0)
        await self.motion.stop()
        self.assertEqual(self.transport.sent[-1], protocol.stop(45))

    async def test_floor_light_collision_cuts_roll_and_behaviour_continues(self) -> None:
        self.motion = motion.MotionController(self.transport, self.colliding(100.0))
        self.motion.set_mode(Mode.FLOOR)
        self.assertTrue(await self.motion.roll(100, 0, 1000))
        self.motion.check_collision()
        self.motion._sleep = self.clock.sleep
        self.clock.sleeps.clear()
        self.assertTrue(await self.motion.roll(100, 0, 1000))
        self.assertAlmostEqual(sum(self.clock.sleeps), 1.0)

    async def test_floor_hard_collision_aborts(self) -> None:
        self.motion = motion.MotionController(self.transport, self.colliding(400.0))
        self.motion.set_mode(Mode.FLOOR)
        with self.assertRaises(motion.CollisionAbort):
            await self.motion.roll(100, 0, 1000)

    async def test_bump_while_still_aborts_at_next_check_in_table_top(self) -> None:
        self.motion.notify_collision(protocol.CollisionReport(80.0, 0))
        with self.assertRaises(motion.CollisionAbort):
            self.motion.check_collision()

    async def test_reset_session_forgets_heading(self) -> None:
        await self.motion.turn(90, 0)
        self.motion.reset_session()
        self.assertEqual(self.motion.heading, 0)

    async def test_stop_jumps_the_send_queue(self) -> None:
        await self.motion.stop()
        self.assertEqual(self.transport.urgent, [protocol.stop()])

    async def test_floor_limits_can_be_tuned_and_apply_to_rolls(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        self.motion.set_limit(Mode.FLOOR, "speed_cap", 255)
        self.motion.set_limit(Mode.FLOOR, "max_roll_ms", 4000)
        self.motion.set_limit(Mode.FLOOR, "displacement_budget_cm", 1000)
        await self.motion.roll(255, 0, 4000)
        self.assertEqual(self.transport.sent[0], protocol.roll(255, 0))
        self.assertAlmostEqual(sum(self.clock.sleeps), 4.0)

    async def test_table_top_limits_cannot_exceed_hard_bounds(self) -> None:
        for name, value in (("speed_cap", 103), ("max_roll_ms", 1501),
                            ("displacement_budget_cm", 51), ("movement_scale", 4.1)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.motion.set_limit(Mode.TABLE_TOP, name, value)
        self.assertEqual(self.motion.limits_for(Mode.TABLE_TOP), motion.LIMITS[Mode.TABLE_TOP])

    async def test_lights_only_and_unknown_limits_are_not_tunable(self) -> None:
        with self.assertRaises(ValueError):
            self.motion.set_limit(Mode.LIGHTS_ONLY, "speed_cap", 10)
        with self.assertRaises(ValueError):
            self.motion.set_limit(Mode.FLOOR, "raw_motor_power_cap", 200)

    async def test_stop_always_sent_even_in_lights_only(self) -> None:
        self.transport.power_fresh = False
        await self.motion.stop()
        self.assertEqual(self.transport.sent, [protocol.stop()])

    async def test_wiggle_blocked_in_table_top(self) -> None:
        self.assertFalse(await self.motion.wiggle(1.0, 300))
        self.assertEqual(self.transport.sent, [])

    async def test_wiggle_in_floor_caps_power_and_stops(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        self.assertTrue(await self.motion.wiggle(1.0, 400))
        self.assertEqual(
            self.transport.sent,
            [
                protocol.raw_motors(-120, 120),
                protocol.raw_motors(120, -120),
                protocol.stop(),
                protocol.set_stabilisation(True),
            ],
        )

    async def test_center_head_skipped_in_lights_only(self) -> None:
        self.transport.power = CHARGING
        self.assertFalse(await self.motion.center_head())
        self.transport.power = OK
        self.assertTrue(await self.motion.center_head())
        self.assertEqual(self.transport.sent, [protocol.self_level()])

    async def test_lights_only_can_be_selected_to_keep_bb8_still(self) -> None:
        self.motion.set_mode(Mode.LIGHTS_ONLY)
        self.assertEqual(self.motion.effective_mode, Mode.LIGHTS_ONLY)
        self.assertFalse(await self.motion.turn(90, 100))


class NonBlockingMotionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.transport = FakeTransport(OK)
        self.motion = motion.MotionController(self.transport, FakeClock().sleep)

    async def test_start_and_end_roll_commit_actual_time(self) -> None:
        self.motion.begin_behaviour()
        self.assertTrue(await self.motion.start_roll(30, 90, 500))
        await self.motion.end_roll(250)
        self.assertEqual(self.transport.sent, [protocol.roll(30, 90), protocol.stop(90)])
        # 250 ms at 30 units = 6 cm used, so a further 375 ms (9 cm) still fits in 15 cm...
        self.assertTrue(await self.motion.start_roll(30, 90, 375))
        await self.motion.end_roll(375)
        # ...and the budget is now spent.
        self.assertFalse(await self.motion.start_roll(30, 90, 100))

    async def test_start_roll_refused_over_budget(self) -> None:
        self.motion.begin_behaviour()
        self.assertTrue(await self.motion.start_roll(30, 0, 500))
        await self.motion.end_roll(500)
        self.assertFalse(await self.motion.start_roll(30, 0, 500))
        self.assertEqual(self.transport.sent, [protocol.roll(30, 0), protocol.stop(0)])

    async def test_start_roll_clamps_speed_to_current_mode(self) -> None:
        self.assertTrue(await self.motion.start_roll(200, 0, 100))
        self.assertEqual(self.transport.sent, [protocol.roll(30, 0)])

    async def test_end_roll_without_stop_commits_for_back_to_back_rolls(self) -> None:
        self.motion.begin_behaviour()
        await self.motion.start_roll(30, 0, 500)
        await self.motion.end_roll(500, stop=False)
        self.assertFalse(await self.motion.start_roll(30, 0, 500))
        self.assertEqual(self.transport.sent, [protocol.roll(30, 0)])

    async def test_raw_refused_in_table_top(self) -> None:
        self.assertFalse(await self.motion.raw(-50, 50))
        self.motion.set_mode(Mode.FLOOR)
        self.assertTrue(await self.motion.raw(-500, 500))
        self.assertEqual(self.transport.sent, [protocol.raw_motors(-120, 120)])

    async def test_turn_to_and_level_skipped_in_lights_only(self) -> None:
        self.motion.set_mode(Mode.LIGHTS_ONLY)
        self.assertFalse(await self.motion.turn_to(90))
        self.assertFalse(await self.motion.level())
        self.motion.set_mode(Mode.TABLE_TOP)
        self.assertTrue(await self.motion.turn_to(90))
        self.assertEqual((self.transport.sent, self.motion.heading),
                         ([protocol.roll(0, 90)], 90))

    async def test_stabilise_and_bump_flag(self) -> None:
        await self.motion.stabilise()
        self.assertEqual(self.transport.sent, [protocol.set_stabilisation(True)])
        self.motion.set_mode(Mode.FLOOR)
        self.motion.notify_collision(protocol.CollisionReport(50.0, 0))
        self.assertTrue(self.motion.bumped)
        self.motion.clear_bump()
        self.assertFalse(self.motion.bumped)


class MotionBoundaryTests(unittest.TestCase):
    def test_only_motion_module_uses_motion_encoders(self) -> None:
        offenders = []
        for path in COMPONENT.rglob("*.py"):
            if path.name in ("protocol.py", "motion.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if (
                    isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id == "protocol"
                ):
                    names.append(node.attr)
                elif isinstance(node, ast.ImportFrom) and (node.module or "").endswith("protocol"):
                    names.extend(alias.name for alias in node.names)
                if any(name in protocol.MOTION_ENCODERS for name in names):
                    offenders.append(path.name)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
