"""Motion safety layer tests (pure core and controller shell)."""

from __future__ import annotations

import unittest

from fakes import load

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


if __name__ == "__main__":
    unittest.main()
