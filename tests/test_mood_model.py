"""Mood timeline model: JSON round trip and every validation rule with its error path."""

from __future__ import annotations

import copy
import unittest
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from fakes import load

model = load("moods.model")


def valid_mood(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema": 1,
        "name": "happy",
        "description": "Pleased and bouncy.",
        "tags": ["positive"],
        "floor_only": False,
        "variants": [
            {
                "motion": [{"start": 0, "duration": 400, "type": "roll", "turn": 0, "speed": 0.6}],
                "main": [
                    {"start": 0, "duration": 600, "type": "color", "color": "yellow",
                     "transition": "fade"}
                ],
                "aim": [
                    {"start": 200, "duration": 300, "type": "level", "brightness": 255,
                     "transition": "flash", "count": 2}
                ],
            }
        ],
    }
    data.update(overrides)
    return data


def variant(data: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = data["variants"][0]
    return result


class RejectsMixin(unittest.TestCase):
    def assertRejected(self, data: dict[str, Any], path: str) -> Any:
        with self.assertRaises(model.MoodError) as caught:
            model.parse_mood(data)
        self.assertEqual(caught.exception.path, path)
        return caught.exception


# --- generated valid moods for the round trip ---------------------------------------------

def _value(low: float, high: float) -> st.SearchStrategy[Any]:
    number = st.floats(low, high, allow_nan=False, width=32).map(float)
    pair = st.tuples(number, number).map(lambda p: (min(p), max(p)))
    return st.one_of(number, pair)


_RGB = st.tuples(*(st.integers(0, 255),) * 3)


@st.composite
def _track(draw: st.DrawFn, build: Any) -> tuple[Any, ...]:
    clips = []
    start = 0
    for _ in range(draw(st.integers(0, 4))):
        start += draw(st.integers(0, 500))
        clip = draw(build(start))
        clips.append(clip)
        duration = clip.duration
        start += int(max(duration) if isinstance(duration, tuple) else duration) + 1
    return tuple(clips)


def _motion(start: int) -> st.SearchStrategy[Any]:
    roll = st.builds(model.MotionClip, st.just(start), _value(1, 2000), st.just("roll"),
                     turn=_value(-360, 360), speed=_value(0, 1), reverse=st.booleans())
    turn = st.builds(model.MotionClip, st.just(start), _value(1, 2000), st.just("turn"),
                     turn=_value(-360, 360))
    wiggle = st.builds(model.MotionClip, st.just(start), _value(1, 2000), st.just("wiggle"),
                       power=_value(0, 1))
    head = st.builds(model.MotionClip, st.just(start), _value(0, 2000), st.just("center_head"))
    return st.one_of(roll, turn, wiggle, head)


def _main(start: int) -> st.SearchStrategy[Any]:
    plain = st.builds(model.MainClip, st.just(start), _value(0, 2000), _RGB,
                      transition=st.just("none"))
    fade = st.builds(model.MainClip, st.just(start), _value(1, 2000), _RGB,
                     transition=st.just("fade"))
    cross = st.builds(model.MainClip, st.just(start), _value(1, 2000), _RGB,
                      transition=st.just("crossfade"), from_color=_RGB)
    blink = st.builds(model.MainClip, st.just(start), _value(1, 2000), _RGB,
                      transition=st.sampled_from(["flash", "pulse"]), count=_value(1, 20))
    return st.one_of(plain, fade, cross, blink)


def _aim(start: int) -> st.SearchStrategy[Any]:
    plain = st.builds(model.AimClip, st.just(start), _value(0, 2000), _value(0, 255),
                      transition=st.just("none"))
    fade = st.builds(model.AimClip, st.just(start), _value(1, 2000), _value(0, 255),
                     transition=st.just("fade"))
    blink = st.builds(model.AimClip, st.just(start), _value(1, 2000), _value(0, 255),
                      transition=st.sampled_from(["flash", "pulse"]), count=_value(1, 20))
    return st.one_of(plain, fade, blink)


_VARIANT = st.builds(
    model.Variant, _track(_motion), _track(_main), _track(_aim), mirror=st.booleans()
)
_MOODS = st.builds(
    model.Mood,
    st.from_regex(r"[a-z0-9_]{1,40}", fullmatch=True),
    st.text(min_size=1, max_size=300).filter(str.strip),
    st.lists(st.text(min_size=1, max_size=30), max_size=10).map(tuple),
    st.lists(_VARIANT, min_size=1, max_size=5).map(tuple),
    floor_only=st.booleans(),
)


class RoundTripTests(unittest.TestCase):
    @settings(max_examples=150, deadline=None)
    @given(_MOODS)
    def test_round_trip_preserves_mood(self, mood: Any) -> None:
        self.assertEqual(model.parse_mood(model.mood_to_dict(mood)), mood)

    def test_colour_forms_accepted(self) -> None:
        for form, expected in (
            ("yellow", model.MOOD_COLOURS["yellow"]),
            ("#ff8000", (255, 128, 0)),
            ([255, 128, 0], (255, 128, 0)),
        ):
            with self.subTest(form=form):
                data = valid_mood()
                variant(data)["main"][0]["color"] = form
                mood = model.parse_mood(data)
                self.assertEqual(mood.variants[0].main[0].color, expected)

    def test_output_uses_rgb_lists(self) -> None:
        out = model.mood_to_dict(model.parse_mood(valid_mood()))
        self.assertEqual(out["variants"][0]["main"][0]["color"], [255, 230, 0])

    def test_parse_reads_spec_example(self) -> None:
        mood = model.parse_mood(valid_mood())
        self.assertEqual(
            mood.variants[0].motion[0],
            model.MotionClip(0, 400.0, "roll", turn=0.0, speed=0.6),
        )
        self.assertEqual(mood.variants[0].aim[0].count, 2.0)

    def test_ranges_parse_to_tuples(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["speed"] = {"min": 0.2, "max": 0.5}
        self.assertEqual(model.parse_mood(data).variants[0].motion[0].speed, (0.2, 0.5))

    def test_repeat_section_round_trips(self) -> None:
        data = valid_mood()
        variant(data)["repeats"] = [{"from": 0, "to": 600, "count": 2, "mirror": True}]
        mood = model.parse_mood(data)
        self.assertEqual(mood.variants[0].repeats, (model.RepeatSection(0, 600, 2.0, True),))
        self.assertEqual(model.parse_mood(model.mood_to_dict(mood)), mood)


class ValidationTests(RejectsMixin):
    def test_rejects_bad_name(self) -> None:
        self.assertRejected(valid_mood(name="Happy!"), "name")

    def test_rejects_long_description(self) -> None:
        self.assertRejected(valid_mood(description="x" * 301), "description")

    def test_rejects_too_many_tags(self) -> None:
        self.assertRejected(valid_mood(tags=[f"t{i}" for i in range(11)]), "tags")

    def test_rejects_six_variants(self) -> None:
        data = valid_mood()
        data["variants"] = [copy.deepcopy(variant(data)) for _ in range(6)]
        self.assertRejected(data, "variants")

    def test_rejects_101_clips(self) -> None:
        data = valid_mood()
        variant(data)["main"] = [
            {"start": i * 10, "duration": 10, "type": "color", "color": "red"} for i in range(101)
        ]
        self.assertRejected(data, "variants[0].main")

    def test_rejects_clip_past_60s(self) -> None:
        data = valid_mood()
        variant(data)["motion"] = [{"start": 59_900, "duration": 200, "type": "turn", "turn": 10}]
        self.assertRejected(data, "variants[0].motion[0].duration")

    def test_rejects_overlap_at_min_duration(self) -> None:
        data = valid_mood()
        variant(data)["motion"] = [
            {"start": 0, "duration": {"min": 100, "max": 400}, "type": "roll", "speed": 0.5},
            {"start": 50, "duration": 100, "type": "turn", "turn": 90},
        ]
        self.assertRejected(data, "variants[0].motion[1].start")

    def test_later_clip_may_start_at_previous_minimum_end(self) -> None:
        # A longer draw shifts the later clip (spec 7: clips keep their order and gaps).
        data = valid_mood()
        variant(data)["motion"] = [
            {"start": 0, "duration": {"min": 100, "max": 400}, "type": "roll", "speed": 0.5},
            {"start": 100, "duration": 100, "type": "turn", "turn": 90},
        ]
        self.assertEqual(model.parse_mood(data).variants[0].motion[1].start, 100)

    def test_repeat_may_end_at_a_ranged_clip_minimum_end(self) -> None:
        data = valid_mood()
        variant(data)["main"] = []
        variant(data)["aim"] = []
        variant(data)["motion"] = [
            {"start": 0, "duration": {"min": 130, "max": 170}, "type": "turn", "turn": 25},
            {"start": 130, "duration": {"min": 130, "max": 170}, "type": "turn", "turn": -25},
        ]
        variant(data)["repeats"] = [{"from": 0, "to": 260, "count": 2, "mirror": True}]
        self.assertEqual(len(model.parse_mood(data).variants[0].repeats), 1)

    def test_rejects_range_min_above_max(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["speed"] = {"min": 0.8, "max": 0.2}
        self.assertRejected(data, "variants[0].motion[0].speed")

    def test_rejects_speed_above_1(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["speed"] = 1.5
        self.assertRejected(data, "variants[0].motion[0].speed")

    def test_rejects_unknown_key(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["sped"] = 0.5
        self.assertRejected(data, "variants[0].motion[0].sped")

    def test_rejects_repeat_cutting_a_clip(self) -> None:
        data = valid_mood()
        variant(data)["repeats"] = [{"from": 0, "to": 300, "count": 2}]
        self.assertRejected(data, "variants[0].repeats[0].to")

    def test_rejects_crossfade_without_from_color(self) -> None:
        data = valid_mood()
        variant(data)["main"][0]["transition"] = "crossfade"
        self.assertRejected(data, "variants[0].main[0].from_color")

    def test_error_message_says_what_to_change(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["speed"] = 1.5
        error = self.assertRejected(data, "variants[0].motion[0].speed")
        self.assertIn("between 0 and 1", str(error))

    def test_rejects_zero_duration_roll(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["duration"] = 0
        self.assertRejected(data, "variants[0].motion[0].duration")

    def test_rejects_wrong_schema(self) -> None:
        self.assertRejected(valid_mood(schema=2), "schema")

    def test_rejects_unknown_colour_name(self) -> None:
        data = valid_mood()
        variant(data)["main"][0]["color"] = "chartreuse"
        self.assertRejected(data, "variants[0].main[0].color")

    def test_rejects_boolean_as_number(self) -> None:
        data = valid_mood()
        variant(data)["motion"][0]["speed"] = True
        self.assertRejected(data, "variants[0].motion[0].speed")

    def test_rejects_overlapping_repeat_sections(self) -> None:
        data = valid_mood()
        variant(data)["motion"] = []
        variant(data)["main"] = []
        variant(data)["aim"] = []
        variant(data)["repeats"] = [
            {"from": 0, "to": 500, "count": 2},
            {"from": 400, "to": 900, "count": 2},
        ]
        self.assertRejected(data, "variants[0].repeats[1].from")


if __name__ == "__main__":
    unittest.main()


def linked(**variant: Any) -> dict[str, Any]:
    """A mood whose only variant is ``variant``."""
    return valid_mood(variants=[variant])


SPIN = {"id": "spin", "start": 0, "duration": {"min": 400, "max": 800}, "type": "roll",
        "turn": 0, "speed": 0.5}


def light_after(anchor: str = "spin", gap: int = 100, **more: Any) -> dict[str, Any]:
    return {"after": anchor, "start": gap, "duration": 300, "type": "color", "color": "green",
            **more}


class LinkTests(unittest.TestCase):
    """A clip can start after another clip (on any track) ends, plus a gap."""

    def test_linked_clip_starts_after_its_anchors_shortest_end(self) -> None:
        variant = model.parse_mood(linked(motion=[SPIN], main=[light_after()])).variants[0]
        light = variant.main[0]
        self.assertEqual((light.start, light.after, light.gap), (500, "spin", 100))
        self.assertEqual(variant.motion[0].id, "spin")

    def test_links_round_trip_with_the_gap_as_start(self) -> None:
        data = linked(motion=[SPIN], main=[light_after()])
        out = model.mood_to_dict(model.parse_mood(data))["variants"][0]
        self.assertEqual((out["motion"][0]["id"], out["main"][0]["after"], out["main"][0]["start"]),
                         ("spin", "spin", 100))
        self.assertNotIn("after", out["motion"][0])
        self.assertNotIn("id", out["main"][0])
        self.assertEqual(model.parse_mood(model.mood_to_dict(model.parse_mood(data))),
                         model.parse_mood(data))

    def test_links_chain_across_tracks(self) -> None:
        aim = {"after": "glow", "start": 0, "duration": 100, "type": "level", "brightness": 255}
        variant = model.parse_mood(linked(
            motion=[SPIN], main=[light_after(id="glow")], aim=[aim])).variants[0]
        self.assertEqual(variant.aim[0].start, 800)  # 0 + 400 + 100 + 300

    def assert_refused(self, data: dict[str, Any], path: str, words: str) -> None:
        with self.assertRaises(model.MoodError) as caught:
            model.parse_mood(data)
        self.assertEqual(caught.exception.path, path)
        self.assertIn(words, str(caught.exception))

    def test_unknown_anchor_is_refused(self) -> None:
        self.assert_refused(linked(motion=[SPIN], main=[light_after("nope")]),
                            "variants[0].main[0].after", "no clip called 'nope'")

    def test_duplicate_ids_are_refused(self) -> None:
        self.assert_refused(linked(motion=[SPIN], main=[light_after(id="spin")]),
                            "variants[0].main[0].id", "already used")

    def test_bad_id_is_refused(self) -> None:
        self.assert_refused(linked(motion=[{**SPIN, "id": "Big Spin"}]),
                            "variants[0].motion[0].id", "lowercase")

    def test_a_clip_cannot_follow_itself_or_loop(self) -> None:
        self.assert_refused(linked(main=[light_after("glow", id="glow")]),
                            "variants[0].main[0].after", "loop")
        other = {"id": "b", "after": "a", "start": 0, "duration": 100, "type": "turn", "turn": 5}
        self.assert_refused(linked(motion=[other], main=[light_after("b", id="a")]),
                            "variants[0].motion[0].after", "loop")

    def test_gap_cannot_be_negative(self) -> None:
        self.assert_refused(linked(motion=[SPIN], main=[light_after(gap=-50)]),
                            "variants[0].main[0].start", "between 0 and 60000")

    def test_linked_clip_overlapping_its_track_says_how_to_fix_it(self) -> None:
        early = {"start": 400, "duration": 300, "type": "color", "color": "red"}
        self.assert_refused(linked(motion=[SPIN], main=[early, light_after()]),
                            "variants[0].main[1].start", "gap")

    def test_link_into_or_out_of_a_repeat_is_refused(self) -> None:
        repeat = [{"from": 0, "to": 400, "count": 2}]
        self.assert_refused(linked(motion=[SPIN], main=[light_after()], repeats=repeat),
                            "variants[0].main[0].after", "same repeat section")

    def test_link_inside_one_repeat_section_is_fine(self) -> None:
        spin = {**SPIN, "duration": 400}
        variant = model.parse_mood(linked(motion=[spin], main=[light_after(gap=0)],
                                          repeats=[{"from": 0, "to": 800, "count": 2}]))
        self.assertEqual(variant.variants[0].main[0].start, 400)
