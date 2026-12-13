"""Built-in moods: well-formed, agent-friendly and safe in every mode they can play in."""

from __future__ import annotations

import re
import unittest

from fakes import FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")
lights = load("lights")
compiler = load("moods.compile")
player_module = load("moods.player")
builtin = load("moods.builtin")

OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
SPEC_EMOTIONS = (
    "happy", "excited", "curious", "confused", "thinking", "agree", "disagree", "sad",
    "scared", "angry", "shy", "proud", "love", "surprised", "sleepy", "greeting",
    "goodbye", "alert", "celebrate",
)
FLOOR_ONLY = {"panic_spin", "figure_eight", "patrol_circle", "droid_charge", "motor_wiggle"}


class BuiltinShapeTests(unittest.TestCase):
    def test_twenty_seven_unique_names(self) -> None:
        self.assertEqual(len(builtin.BUILTIN_NAMES), 27)
        self.assertEqual(len(set(builtin.BUILTIN_NAMES)), 27)

    def test_every_description_is_one_sentence_under_100_chars(self) -> None:
        for name, mood in builtin.BUILTIN.items():
            with self.subTest(name):
                self.assertLess(len(mood.description), 100)
                self.assertEqual(len(re.findall(r"[.!?](\s|$)", mood.description)), 1)

    def test_spec_emotions_present_and_table_safe(self) -> None:
        for name in SPEC_EMOTIONS:
            with self.subTest(name):
                self.assertFalse(builtin.BUILTIN[name].floor_only)

    def test_floor_only_set(self) -> None:
        self.assertEqual({n for n, m in builtin.BUILTIN.items() if m.floor_only}, FLOOR_ONLY)


class BuiltinSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def run_all(self, mode: object, names: list[str], intensity: object) -> None:
        for name in names:
            for seed in range(10):
                with self.subTest(name, seed=seed):
                    clock = FakeClock()
                    transport = FakeTransport(OK)
                    controller = motion.MotionController(transport, clock.sleep)
                    controller.set_mode(mode)
                    player = player_module.MoodPlayer(
                        controller, lights.LightController(transport), sleep=clock.sleep,
                        clock=clock, on_status=lambda status: None,
                        seed_factory=lambda seed=seed: seed,
                    )
                    start = clock.now
                    await player.start(builtin.BUILTIN[name], intensity)
                    await player.wait()
                    limits = controller.limits
                    # Rolls cut to the longest-roll limit are fine (0.1.0 cut them too);
                    # nothing may be refused or cut by the run-time limit.
                    serious = [w.message for w in player.last_plan.warnings
                               if "Longest roll" not in w.message]
                    self.assertEqual(serious, [])
                    self.assertEqual(player.refusals, 0)
                    self.assertEqual((player.status.state, player.status.detail),
                                     ("finished", None))
                    seconds = limits.max_behaviour_ms * limits.movement_scale / 1000
                    self.assertLessEqual(clock.now - start, seconds + 0.2)

    async def test_table_top_safe_at_big_intensity_across_seeds(self) -> None:
        names = [n for n, m in builtin.BUILTIN.items() if not m.floor_only]
        await self.run_all(motion.MovementMode.TABLE_TOP, names, compiler.Intensity.BIG)

    async def test_floor_moods_fit_floor_limits(self) -> None:
        await self.run_all(motion.MovementMode.FLOOR, list(builtin.BUILTIN_NAMES),
                           compiler.Intensity.BIG)


if __name__ == "__main__":
    unittest.main()
