"""Mood compiler: variant pick, draws, repeats, mirror, intensity, scale and safety limits."""

from __future__ import annotations

import dataclasses
import re
import unittest
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from fakes import load

model = load("moods.model")
compiler = load("moods.compile")
motion = load("motion")

Mode = motion.MovementMode
TABLE = motion.LIMITS[Mode.TABLE_TOP]
FLOOR = motion.LIMITS[Mode.FLOOR]
NORMAL = compiler.Intensity.NORMAL


def mood(*variants: dict[str, Any], **extra: Any) -> Any:
    return model.parse_mood(
        {"schema": 1, "name": "test", "description": "A test mood.", "variants": list(variants),
         **extra}
    )


def roll(start: int, duration: Any, *, turn: Any = 0, speed: Any = 0.5, **more: Any) -> dict:
    return {"start": start, "duration": duration, "type": "roll", "turn": turn, "speed": speed,
            **more}


def turn(start: int, duration: Any, degrees: Any) -> dict:
    return {"start": start, "duration": duration, "type": "turn", "turn": degrees}


def colour(start: int, duration: Any, color: Any = "red", **more: Any) -> dict:
    return {"start": start, "duration": duration, "type": "color", "color": color, **more}


def compile_(m: Any, *, limits: Any = FLOOR, mode: Any = Mode.FLOOR, intensity: Any = NORMAL,
             seed: int = 1, **more: Any) -> Any:
    return compiler.compile_mood(m, limits=limits, mode=mode, intensity=intensity, seed=seed,
                                 **more)


class DrawTests(unittest.TestCase):
    def test_same_seed_same_plan(self) -> None:
        m = mood({"motion": [roll(0, {"min": 100, "max": 900}, turn={"min": -40, "max": 40})],
                  "main": [colour(0, {"min": 100, "max": 500})]},
                 {"motion": [turn(0, 300, 90)]})
        self.assertEqual(compile_(m, seed=7), compile_(m, seed=7))

    def test_variant_index_selects_variant(self) -> None:
        m = mood({"motion": [turn(0, 300, 10)]}, {"motion": [turn(0, 300, 20)]})
        plan = compile_(m, variant=1)
        self.assertEqual((plan.variant, plan.motion[0].heading), (1, 20))

    def test_unknown_variant_index_is_rejected(self) -> None:
        with self.assertRaises(model.MoodError):
            compile_(mood({"motion": [turn(0, 300, 10)]}), variant=3)

    def test_ranges_drawn_within_bounds(self) -> None:
        m = mood({"motion": [roll(0, {"min": 200, "max": 400}, speed={"min": 0.2, "max": 0.4})]})
        for seed in range(30):
            planned = compile_(m, seed=seed).motion[0]
            self.assertTrue(200 <= planned.end - planned.start <= 400)
            self.assertTrue(round(0.2 * 180) <= planned.speed <= round(0.4 * 180))

    def test_later_clips_shift_when_duration_draws_long(self) -> None:
        m = mood({"motion": [roll(0, {"min": 100, "max": 500}), turn(600, 100, 45)]})
        for seed in range(10):
            first, second = compile_(m, seed=seed).motion
            self.assertEqual(second.start, 600 + (first.end - 100))

    def test_repeat_section_unrolls_and_shifts(self) -> None:
        m = mood({"motion": [turn(0, 100, 10), turn(500, 100, 20)],
                  "main": [colour(200, 100)],
                  "repeats": [{"from": 0, "to": 300, "count": 3}]})
        plan = compile_(m)
        self.assertEqual([c.start for c in plan.motion], [0, 300, 600, 1100])
        self.assertEqual([c.start for c in plan.lights], [200, 500, 800])


class IntensityTests(unittest.TestCase):
    def test_intensity_scales_repeat_and_flash_counts(self) -> None:
        m = mood({"motion": [turn(0, 100, 10)],
                  "aim": [{"start": 200, "duration": 300, "type": "level", "brightness": 255,
                           "transition": "flash", "count": 3}],
                  "repeats": [{"from": 0, "to": 100, "count": 3}]})
        for intensity, expected in ((compiler.Intensity.SUBTLE, 2), (compiler.Intensity.BIG, 4)):
            with self.subTest(intensity):
                plan = compile_(m, intensity=intensity)
                self.assertEqual(len(plan.motion), expected)
                self.assertEqual(plan.lights[0].count, expected)

    def test_gesture_turns_scaled_directions_not(self) -> None:
        m = mood({"motion": [turn(0, 100, 60), turn(100, 100, 120)]})
        plan = compile_(m, intensity=compiler.Intensity.BIG)
        self.assertEqual([c.heading for c in plan.motion], [78, 120])

    def test_reverse_adds_180(self) -> None:
        m = mood({"motion": [roll(0, 300, turn=30, reverse=True)]})
        self.assertEqual(compile_(m).motion[0].heading, 210)

    def test_mirror_flips_all_turns_together(self) -> None:
        m = mood({"motion": [turn(0, 100, 30), turn(100, 100, 50)], "mirror": True})
        headings = {tuple(c.heading for c in compile_(m, seed=s).motion) for s in range(40)}
        self.assertEqual(headings, {(30, 50), (330, 310)})

    def test_section_mirror_uses_one_sign_for_every_pass(self) -> None:
        m = mood({"motion": [turn(0, 100, 30)],
                  "repeats": [{"from": 0, "to": 100, "count": 3, "mirror": True}]})
        headings = {tuple(c.heading for c in compile_(m, seed=s).motion) for s in range(40)}
        self.assertEqual(headings, {(30, 30, 30), (330, 330, 330)})

    def test_color_override_replaces_first_main_target(self) -> None:
        m = mood({"main": [colour(0, 300, "red", transition="fade"), colour(300, 300, "blue")]})
        plan = compile_(m, color=(1, 2, 3))
        self.assertEqual([c.color for c in plan.lights], [(1, 2, 3), (0, 0, 255)])

    def test_color_override_sets_crossfade_end_colour(self) -> None:
        m = mood({"main": [colour(0, 300, "red", transition="crossfade", from_color="blue")]})
        light = compile_(m, color=(1, 2, 3)).lights[0]
        self.assertEqual((light.from_color, light.color), ((0, 0, 255), (1, 2, 3)))

    def test_color_override_without_main_clips_covers_whole_mood(self) -> None:
        m = mood({"motion": [turn(0, 800, 10)]})
        light = compile_(m, color=(1, 2, 3)).lights[0]
        self.assertEqual((light.track, light.start, light.end, light.color),
                         ("main", 0, 800, (1, 2, 3)))


class LimitTests(unittest.TestCase):
    def test_speed_capped_by_mode(self) -> None:
        m = mood({"motion": [roll(0, 200, speed=1.0)]})
        plan = compile_(m, limits=TABLE, mode=Mode.TABLE_TOP, intensity=compiler.Intensity.BIG)
        self.assertEqual(plan.motion[0].speed, 30)

    def test_long_roll_cut_with_warning(self) -> None:
        m = mood({"motion": [roll(0, 3000, speed=0.2)]})
        plan = compile_(m)
        self.assertEqual(plan.motion[0].end, 2000)
        self.assertEqual(plan.warnings[0].message, "cut to 2000 ms by Longest roll")
        self.assertEqual((plan.warnings[0].track, plan.warnings[0].clip), ("motion", 0))

    def test_budget_refuses_with_warning(self) -> None:
        # Table top: 30 units x 0.8 cm/s x 0.5 s = 12 cm, then a second roll the same way = 24.
        m = mood({"motion": [roll(0, 500, speed=1.0), roll(500, 500, speed=1.0)]})
        plan = compile_(m, limits=TABLE, mode=Mode.TABLE_TOP)
        self.assertEqual(len(plan.motion), 1)
        self.assertEqual(plan.warnings[0].message, "refused: distance budget")
        self.assertEqual((plan.warnings[0].clip, plan.warnings[0].time_ms), (1, 500))

    def test_movement_scale_stretches_all_tracks(self) -> None:
        m = mood({"motion": [turn(0, 200, 10)], "main": [colour(500, 100)]})
        scaled = dataclasses.replace(FLOOR, movement_scale=2.0)
        plan = compile_(m, limits=scaled)
        self.assertEqual((plan.motion[0].end, plan.lights[0].start, plan.lights[0].end),
                         (400, 1000, 1200))

    def test_runtime_cap_grows_with_scale(self) -> None:
        m = mood({"main": [colour(0, 10_000), colour(10_000, 10_000)]})
        short = dataclasses.replace(TABLE, max_behaviour_ms=15_000)
        plan = compile_(m, limits=short, mode=Mode.TABLE_TOP)
        self.assertEqual(plan.duration_ms, 15_000)
        self.assertIn("cut by run-time limit", [w.message for w in plan.warnings])
        stretched = compile_(m, limits=dataclasses.replace(short, movement_scale=2.0),
                             mode=Mode.TABLE_TOP)
        self.assertEqual(stretched.duration_ms, 30_000)
        self.assertEqual(stretched.lights[1].end, 30_000)

    def test_lights_only_drops_motion_with_one_warning(self) -> None:
        m = mood({"motion": [turn(0, 100, 10), roll(100, 100)], "main": [colour(0, 300)]})
        plan = compile_(m, limits=motion.LIMITS[Mode.LIGHTS_ONLY], mode=Mode.LIGHTS_ONLY)
        self.assertEqual((plan.motion, len(plan.lights), len(plan.warnings)), ((), 1, 1))

    def test_table_top_wiggle_becomes_turns(self) -> None:
        m = mood({"motion": [{"start": 0, "duration": 400, "type": "wiggle", "power": 0.5}]})
        plan = compile_(m, limits=TABLE, mode=Mode.TABLE_TOP)
        self.assertEqual(
            [(c.kind, c.start, c.end, c.heading) for c in plan.motion],
            [("turn", 0, 200, 15), ("turn", 200, 400, 345), ("turn", 400, 400, 0)],
        )

    def test_floor_wiggle_uses_raw_power(self) -> None:
        m = mood({"motion": [{"start": 0, "duration": 400, "type": "wiggle", "power": 0.5}]})
        planned = compile_(m).motion[0]
        self.assertEqual((planned.kind, planned.power), ("wiggle", 60))


# --- property: no valid mood can get round Table top's limits ------------------------------

_SPEED = st.one_of(st.floats(0, 1), st.tuples(st.floats(0, 1), st.floats(0, 1)).map(sorted))


@st.composite
def _moods(draw: st.DrawFn) -> Any:
    clips: list[dict[str, Any]] = []
    start = 0
    for _ in range(draw(st.integers(1, 8))):
        start += draw(st.integers(0, 300))
        low = draw(st.integers(1, 2000))
        high = low + draw(st.integers(0, 2000))
        speed = draw(_SPEED)
        clips.append(roll(start, {"min": low, "max": high}, turn=draw(st.integers(-360, 360)),
                          speed=speed if isinstance(speed, float) else
                          {"min": speed[0], "max": speed[1]},
                          reverse=draw(st.booleans())))
        start += high
    count = draw(st.integers(1, 10))
    repeats = [{"from": 0, "to": clips[0]["start"] + clips[0]["duration"]["max"],
                "count": count}]
    return mood({"motion": clips, "repeats": repeats, "mirror": draw(st.booleans())})


class LimitProperties(unittest.TestCase):
    @settings(max_examples=150, deadline=None)
    @given(_moods(), st.sampled_from(list(compiler.Intensity)), st.floats(0.5, 4.0),
           st.integers(0, 2**32))
    def test_any_valid_mood_respects_table_top_limits(
        self, m: Any, intensity: Any, scale: float, seed: int
    ) -> None:
        limits = dataclasses.replace(TABLE, movement_scale=scale)
        plan = compile_(m, limits=limits, mode=Mode.TABLE_TOP, intensity=intensity, seed=seed)
        tracker = motion.DisplacementTracker()
        for planned in plan.motion:
            self.assertLessEqual(planned.speed, limits.speed_cap)
            if planned.kind == "roll":  # a speed-0 roll becomes a turn: BB-8 holds still
                self.assertLessEqual(planned.end - planned.start, limits.max_roll_ms)
            tracker.commit(planned.speed, planned.heading, planned.end - planned.start)
            self.assertLessEqual(tracker.distance, limits.displacement_budget_cm + 1e-9)
        self.assertLessEqual(plan.duration_ms, limits.max_behaviour_ms * scale)


if __name__ == "__main__":
    unittest.main()


class ExtremeMoodTests(unittest.TestCase):
    """Review Focus 1: an agent-written mood at the edges of every rule, in Table top."""

    MOOD = {
        "schema": 1, "name": "extreme", "description": "Everything at once.",
        "variants": [{
            "motion": [{"start": i * 300, "duration": 200, "type": "roll", "speed": 1,
                        "turn": {"min": -180, "max": 180}} for i in range(100)],
            "main": [{"start": i * 300, "duration": 250, "type": "color", "color": "red",
                      "transition": "fade"} for i in range(100)],
            "aim": [{"start": i * 300, "duration": 250, "type": "level", "brightness": 255,
                     "transition": "pulse", "count": 3} for i in range(100)],
            "repeats": [{"from": 0, "to": 3000, "count": 10}],
        }],
    }

    def test_regression_extreme_mood_respects_limits_warning_once_per_clip(self) -> None:
        limits = TABLE
        plan = compiler.compile_mood(model.parse_mood(self.MOOD), limits=limits,
                                     mode=Mode.TABLE_TOP,
                                     intensity=compiler.Intensity.BIG, seed=1)
        self.assertLessEqual(plan.duration_ms, limits.max_behaviour_ms)
        for planned in plan.motion:
            self.assertLessEqual(planned.speed, limits.speed_cap)
            if planned.kind == "roll":
                self.assertLessEqual(planned.end - planned.start, limits.max_roll_ms)
        keys = [(w.track, w.clip, re.sub(r"\d+", "N", w.message)) for w in plan.warnings]
        self.assertEqual(len(keys), len(set(keys)), "one warning per clip and kind of cut")
        # Clips 10-99 start after the repeated span, past the 15 s cap: each says so.
        for track in ("motion", "main", "aim"):
            cut = {w.clip for w in plan.warnings
                   if w.track == track and w.message == "cut by run-time limit"}
            self.assertTrue(set(range(10, 100)) <= cut, track)


class LinkTests(unittest.TestCase):
    """A linked clip waits for its anchor (on any track) however long the anchor runs."""

    def test_light_waits_for_a_random_roll(self) -> None:
        m = mood({"motion": [roll(0, {"min": 400, "max": 800}, id="spin")],
                  "main": [colour(100, 300, after="spin")]})
        for seed in range(20):
            plan = compile_(m, seed=seed)
            self.assertEqual(plan.lights[0].start, plan.motion[0].end + 100, seed)

    def test_clips_after_a_linked_clip_move_with_it(self) -> None:
        m = mood({"motion": [roll(0, {"min": 400, "max": 800}, id="spin")],
                  "main": [colour(0, 300, after="spin"), colour(900, 100, "blue")]})
        for seed in range(20):
            plan = compile_(m, seed=seed)
            linked_light, later = plan.lights
            self.assertEqual(later.start - linked_light.start, 900 - 400, seed)

    def test_linked_clip_never_starts_before_its_track_frees_up(self) -> None:
        # The light before it ran long too: the linked light waits for both.
        m = mood({"motion": [roll(0, {"min": 100, "max": 200}, id="spin")],
                  "main": [colour(0, {"min": 100, "max": 900}, "red"),
                           colour(0, 100, after="spin")]})
        for seed in range(20):
            first, second = compile_(m, seed=seed).lights
            self.assertGreaterEqual(second.start, first.end, seed)
            self.assertGreaterEqual(second.start, compile_(m, seed=seed).motion[0].end, seed)

    def test_link_in_a_repeat_follows_the_same_pass(self) -> None:
        m = mood({"motion": [turn(0, {"min": 100, "max": 300}, 10) | {"id": "nod"}],
                  "main": [colour(0, 100, after="nod")],
                  "repeats": [{"from": 0, "to": 400, "count": 3}]})
        for seed in range(10):
            plan = compile_(m, seed=seed)
            for nod, light in zip(plan.motion, plan.lights, strict=True):
                self.assertEqual(light.start, nod.end, seed)
