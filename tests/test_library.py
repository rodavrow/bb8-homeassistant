"""Built-in behaviour library: every behaviour valid, safe and agent-friendly."""

from __future__ import annotations

import random
import re
import unittest

from fakes import FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")
lights = load("lights")
steps = load("behaviours.steps")
engine_module = load("behaviours.engine")
library = load("behaviours.library")

OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
SPEC_EMOTIONS = (
    "happy", "excited", "curious", "confused", "thinking", "agree", "disagree", "sad",
    "scared", "angry", "shy", "proud", "love", "surprised", "sleepy", "greeting",
    "goodbye", "alert", "celebrate",
)
FLOOR_ONLY = {"panic_spin", "figure_eight", "patrol_circle", "droid_charge", "motor_wiggle"}


class LibraryShapeTests(unittest.TestCase):
    def test_all_behaviours_validate(self) -> None:
        for item in library.BEHAVIOURS:
            with self.subTest(item.name):
                steps.validate(item)

    def test_names_unique_and_snake_case(self) -> None:
        names = [item.name for item in library.BEHAVIOURS]
        self.assertEqual(len(names), len(set(names)))
        for name in names:
            self.assertRegex(name, r"^[a-z][a-z_]*$")

    def test_every_description_is_one_sentence_under_100_chars(self) -> None:
        for item in library.BEHAVIOURS:
            with self.subTest(item.name):
                self.assertLess(len(item.description), 100)
                self.assertEqual(len(re.findall(r"[.!?](\s|$)", item.description)), 1)

    def test_spec_emotions_present_and_table_safe(self) -> None:
        for name in SPEC_EMOTIONS:
            with self.subTest(name):
                self.assertIn(name, library.BY_NAME)
                self.assertFalse(library.BY_NAME[name].floor_only)

    def test_floor_only_set_matches_spec(self) -> None:
        self.assertEqual({b.name for b in library.BEHAVIOURS if b.floor_only}, FLOOR_ONLY)
        self.assertTrue(FLOOR_ONLY.isdisjoint(library.TABLE_TOP_NAMES))


class LibrarySafetyTests(unittest.IsolatedAsyncioTestCase):
    async def run_all(self, mode: object, items: list[object], seconds: float) -> None:
        for item in items:
            for seed in range(10):
                with self.subTest(item.name, seed=seed):
                    clock = FakeClock()
                    transport = FakeTransport(OK)
                    controller = motion.MotionController(transport, clock.sleep)
                    controller.set_mode(mode)
                    engine = engine_module.BehaviourEngine(
                        controller,
                        lights.LightController(transport),
                        sleep=clock.sleep,
                        clock=clock,
                        rng_factory=lambda seed=seed: random.Random(seed),
                        on_status=lambda status: None,
                    )
                    start = clock.now
                    await engine.start(item, steps.Intensity.BIG)
                    await engine.wait()
                    self.assertEqual(engine.refusals, 0)
                    self.assertEqual(engine.status.state, "finished")
                    self.assertIsNone(engine.status.detail)
                    self.assertLessEqual(clock.now - start, seconds)

    async def test_table_top_behaviours_never_refused(self) -> None:
        items = [b for b in library.BEHAVIOURS if not b.floor_only]
        await self.run_all(motion.MovementMode.TABLE_TOP, items, 15.0)

    async def test_floor_behaviours_fit_floor_limits(self) -> None:
        await self.run_all(motion.MovementMode.FLOOR, list(library.BEHAVIOURS), 60.0)


if __name__ == "__main__":
    unittest.main()
