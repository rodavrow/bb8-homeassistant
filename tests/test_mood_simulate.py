"""Virtual BB-8: kinematics from the scheduled commands, and the preview summary."""

from __future__ import annotations

import unittest
from dataclasses import replace
from typing import Any

from fakes import load

model = load("moods.model")
compiler = load("moods.compile")
schedule_module = load("moods.schedule")
simulate_module = load("moods.simulate")
motion = load("motion")

Op = schedule_module.Op
Sent = schedule_module.Sent
Mode = motion.MovementMode


def mood(*variants: dict[str, Any]) -> Any:
    return model.parse_mood({"schema": 1, "name": "test", "description": "A test mood.",
                             "variants": list(variants)})


def preview(m: Any, **more: Any) -> dict[str, Any]:
    options: dict[str, Any] = {"limits": motion.LIMITS[Mode.FLOOR], "mode": Mode.FLOOR,
                               "intensity": compiler.Intensity.NORMAL, "seed": 5}
    options.update(more)
    result: dict[str, Any] = simulate_module.preview(m, **options)
    return result


class SimulateTests(unittest.TestCase):
    def test_simulated_roll_distance(self) -> None:
        sent = [Sent(0, Op(0, "motion", "roll", speed=100, heading=90)),
                Sent(1000, Op(1000, "motion", "stop", heading=90))]
        frames = simulate_module.simulate(sent, duration_ms=1500, start_rgb=(0, 0, 0),
                                          start_aim=0)
        last = frames[-1]
        self.assertAlmostEqual(last.x_cm, 80.0, delta=1.0)
        self.assertAlmostEqual(last.y_cm, 0.0, delta=0.01)
        self.assertEqual((last.t, last.heading), (1500, 90))

    def test_frames_every_step_carry_lights(self) -> None:
        sent = [Sent(0, Op(0, "main", "rgb", rgb=(1, 2, 3))),
                Sent(50, Op(50, "aim", "aim", level=200))]
        frames = simulate_module.simulate(sent, duration_ms=100, start_rgb=(9, 9, 9),
                                          start_aim=7)
        self.assertEqual([(f.t, f.main_rgb, f.aim) for f in frames],
                         [(0, (1, 2, 3), 7), (50, (1, 2, 3), 200), (100, (1, 2, 3), 200)])

    def test_heading_zero_rolls_along_y(self) -> None:
        sent = [Sent(0, Op(0, "motion", "roll", speed=50, heading=0))]
        last = simulate_module.simulate(sent, duration_ms=1000, start_rgb=(0, 0, 0),
                                        start_aim=0)[-1]
        self.assertAlmostEqual(last.y_cm, 40.0, delta=0.5)


class PreviewTests(unittest.TestCase):
    def test_preview_reports_seed_variant_and_warnings(self) -> None:
        m = mood({"motion": [{"start": 0, "duration": 3000, "type": "roll", "speed": 0.2}]},
                 {"motion": [{"start": 0, "duration": 100, "type": "turn", "turn": 10}]})
        result = preview(m, variant=0)
        self.assertEqual((result["seed"], result["variant"], result["duration_ms"]), (5, 0, 3000))
        self.assertEqual(result["warnings"], [
            {"time_ms": 0, "track": "motion", "clip": 0,
             "message": "cut to 2000 ms by Longest roll"},
        ])
        self.assertAlmostEqual(result["path_length_cm"], 36 * 0.8 * 2, delta=1.0)
        self.assertAlmostEqual(result["max_distance_cm"], 36 * 0.8 * 2, delta=1.0)
        self.assertEqual(result["commands_per_second_peak"], 1)

    def test_preview_reports_repeat_passes_as_played(self) -> None:
        # The timeline draws the passes the preview played, so the two last as long.
        m = mood({"motion": [{"start": 0, "duration": 300, "type": "turn", "turn": 10}],
                  "repeats": [{"from": 0, "to": 300, "count": 3}]})
        self.assertEqual(preview(m)["repeat_passes"], [3])
        big = preview(m, intensity=compiler.Intensity.BIG)
        self.assertEqual(big["repeat_passes"], [4])  # round(3 * 1.3)
        self.assertEqual(big["duration_ms"], 1200)

    def test_preview_reports_where_each_clip_played(self) -> None:
        # A random-length turn pushes the next motion clip along; the light doesn't move.
        m = mood({"motion": [{"start": 0, "duration": {"min": 200, "max": 600}, "type": "turn",
                              "turn": 10},
                             {"start": 300, "duration": 100, "type": "turn", "turn": -10}],
                  "main": [{"start": 300, "duration": 100, "type": "color", "color": "red"}],
                  "repeats": [{"from": 300, "to": 400, "count": 2}]})
        clips = preview(m, frames=True)["clips"]
        motion = [c for c in clips if c["track"] == "motion"]
        drawn = motion[0]["duration"]
        self.assertTrue(200 <= drawn <= 600)
        self.assertEqual(motion, [
            {"track": "motion", "clip": 0, "start": 0, "duration": drawn},
            {"track": "motion", "clip": 1, "start": 300 + drawn - 200, "duration": 100},
            {"track": "motion", "clip": 1, "start": 400 + drawn - 200, "duration": 100},
        ])
        self.assertEqual([(c["start"], c["duration"]) for c in clips if c["track"] == "main"],
                         [(300, 100), (400, 100)])

    def test_preview_summary_leaves_clips_out(self) -> None:
        m = mood({"main": [{"start": 0, "duration": 200, "type": "color", "color": "red"}]})
        self.assertNotIn("clips", preview(m))

    def test_preview_reports_time_scale(self) -> None:
        m = mood({"motion": [{"start": 0, "duration": 300, "type": "turn", "turn": 10}]})
        self.assertEqual(preview(m)["time_scale"], 1.0)
        slower = replace(motion.LIMITS[Mode.FLOOR], movement_scale=2.0)
        self.assertEqual(preview(m, limits=slower)["time_scale"], 2.0)

    def test_preview_frames_only_when_asked(self) -> None:
        m = mood({"main": [{"start": 0, "duration": 200, "type": "color", "color": "red"}]})
        self.assertNotIn("frames", preview(m))
        frames = preview(m, frames=True)["frames"]
        self.assertEqual(frames[0], {"t": 0, "x_cm": 0.0, "y_cm": 0.0, "heading": 0,
                                     "main_rgb": [255, 0, 0], "aim": 0})


if __name__ == "__main__":
    unittest.main()
