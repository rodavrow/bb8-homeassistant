"""Expanding plans into timed commands and merging the tracks into one 50 ms-spaced queue."""

from __future__ import annotations

import unittest
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from fakes import load

compiler = load("moods.compile")
schedule_module = load("moods.schedule")

Op = schedule_module.Op
Sent = schedule_module.Sent
expand = schedule_module.expand
schedule = schedule_module.schedule
BLACK = (0, 0, 0)


def plan(motion: tuple[Any, ...] = (), lights: tuple[Any, ...] = (), duration: int = 1000) -> Any:
    return compiler.Plan(variant=0, seed=0, duration_ms=duration, motion=motion, lights=lights,
                         warnings=())


def moving(start: int, end: int, speed: int = 100, heading: int = 90) -> Any:
    return compiler.PlannedMotion(start, end, "roll", speed, heading, 0)


def light(start: int, end: int, transition: str, color: Any = (255, 0, 0), *, count: int = 1,
          track: str = "main", from_color: Any = None) -> Any:
    return compiler.PlannedLight(track, start, end, transition, color, from_color, count)


def ops_of(kind: str, ops: list[Any]) -> list[tuple[int, Any]]:
    return [(op.due, op.rgb) for op in ops if op.kind == kind]


class ExpandTests(unittest.TestCase):
    def test_roll_expands_to_roll_and_stop(self) -> None:
        ops = expand(plan((moving(0, 500),)), start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops, [Op(0, "motion", "roll", speed=100, heading=90),
                               Op(500, "motion", "stop", heading=90)])

    def test_back_to_back_rolls_skip_middle_stop(self) -> None:
        ops = expand(plan((moving(0, 500), moving(520, 900, heading=180))),
                     start_rgb=BLACK, start_aim=0)
        self.assertEqual([(op.due, op.kind) for op in ops],
                         [(0, "roll"), (520, "roll"), (900, "stop")])

    def test_regression_roll_stops_before_center_head_or_wiggle(self) -> None:
        for kind in ("center_head", "wiggle"):
            with self.subTest(kind=kind):
                ops = expand(plan((moving(0, 500),
                                   compiler.PlannedMotion(500, 900, kind, 0, 90, 60))),
                             start_rgb=BLACK, start_aim=0)
                self.assertEqual([(op.due, op.kind) for op in ops][:2],
                                 [(0, "roll"), (500, "stop")])

    def test_turn_and_center_head(self) -> None:
        ops = expand(plan((compiler.PlannedMotion(0, 300, "turn", 0, 45, 0),
                           compiler.PlannedMotion(300, 300, "center_head", 0, 0, 0))),
                     start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops, [Op(0, "motion", "turn", heading=45), Op(300, "motion", "level")])

    def test_fade_frames_every_60ms(self) -> None:
        ops = expand(plan(lights=(light(0, 300, "fade"),)), start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops_of("rgb", ops), [(0, (51, 0, 0)), (60, (102, 0, 0)),
                                              (120, (153, 0, 0)), (180, (204, 0, 0)),
                                              (240, (255, 0, 0))])

    def test_fade_starts_from_colour_showing_before(self) -> None:
        ops = expand(plan(lights=(light(0, 0, "none", (0, 0, 200)), light(0, 120, "fade"))),
                     start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops_of("rgb", ops), [(0, (0, 0, 200)), (0, (128, 0, 100)),
                                              (60, (255, 0, 0))])

    def test_crossfade_starts_from_from_color(self) -> None:
        ops = expand(plan(lights=(light(0, 120, "crossfade", from_color=(0, 0, 200)),)),
                     start_rgb=(9, 9, 9), start_aim=0)
        self.assertEqual(ops_of("rgb", ops)[0], (0, (128, 0, 100)))

    def test_flash_and_pulse_frames(self) -> None:
        flash = expand(plan(lights=(light(0, 400, "flash", count=2),)), start_rgb=BLACK,
                       start_aim=0)
        self.assertEqual(ops_of("rgb", flash), [(0, (255, 0, 0)), (100, BLACK),
                                                (200, (255, 0, 0)), (300, BLACK)])
        pulse = expand(plan(lights=(light(0, 240, "pulse", (200, 0, 0)),)), start_rgb=BLACK,
                       start_aim=0)
        self.assertEqual(ops_of("rgb", pulse), [(0, BLACK), (60, (100, 0, 0)), (120, (200, 0, 0)),
                                                (180, (100, 0, 0)), (240, BLACK)])

    def test_aim_track_uses_levels(self) -> None:
        ops = expand(plan(lights=(light(0, 0, "none", (90, 90, 90), track="aim"),)),
                     start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops, [Op(0, "aim", "aim", level=90)])

    def test_floor_wiggle_restores_stabilisation(self) -> None:
        ops = expand(plan((compiler.PlannedMotion(0, 400, "wiggle", 0, 0, 60),)),
                     start_rgb=BLACK, start_aim=0)
        self.assertEqual(ops, [Op(0, "motion", "raw", left=-60, right=60),
                               Op(200, "motion", "raw", left=60, right=-60),
                               Op(400, "motion", "stop"),
                               Op(400, "motion", "stabilise")])


def frames(track: str, times: list[int]) -> list[Any]:
    kind = "rgb" if track == "main" else "aim"
    return [Op(t, track, kind, rgb=(t % 256, 0, 0), level=t % 256) for t in times]


class ScheduleTests(unittest.TestCase):
    def test_schedule_spacing_never_below_50ms(self) -> None:
        ops = [Op(0, "motion", "roll", speed=50), Op(10, "motion", "stop"),
               *frames("main", list(range(0, 600, 20)))]
        sent = schedule(ops)
        gaps = [b.at - a.at for a, b in zip(sent, sent[1:])]
        self.assertTrue(all(gap >= 50 for gap in gaps), gaps)

    def test_motion_not_delayed_by_light_frames(self) -> None:
        ops = [*frames("main", list(range(0, 1000, 60))), Op(130, "motion", "roll", speed=50),
               Op(530, "motion", "stop")]
        sent = schedule(ops)
        self.assertEqual([s.at for s in sent if s.op.track == "motion"], [130, 530])

    def test_light_frames_collapse_to_newest_when_behind(self) -> None:
        sent = schedule(frames("main", [0, 10, 20, 30]))
        self.assertEqual([(s.at, s.op.due) for s in sent], [(0, 0), (50, 30)])

    def test_oldest_waiting_track_goes_first(self) -> None:
        sent = schedule([Op(0, "motion", "turn"), *frames("main", [5]), *frames("aim", [0])])
        self.assertEqual([(s.at, s.op.track) for s in sent],
                         [(0, "motion"), (50, "aim"), (100, "main")])


@st.composite
def _dense(draw: st.DrawFn) -> list[Any]:
    ops: list[Any] = []
    for track, kind in (("main", "rgb"), ("aim", "aim")):
        ops += [Op(t, track, kind, level=1) for t in range(draw(st.integers(0, 59)), 3000, 60)]
    t = 0
    for _ in range(draw(st.integers(1, 10))):
        t += draw(st.integers(0, 400))
        ops.append(Op(t, "motion", draw(st.sampled_from(["roll", "stop", "turn"]))))
    return ops


class ScheduleProperties(unittest.TestCase):
    @settings(max_examples=150, deadline=None)
    @given(_dense())
    def test_dense_lights_with_rolls_keep_spacing_and_motion_priority(self, ops: list[Any]) -> None:
        sent = schedule(ops)
        self.assertTrue(all(b.at - a.at >= 50 for a, b in zip(sent, sent[1:])))
        motion_ops = sorted((op for op in ops if op.track == "motion"), key=lambda op: op.due)
        motion_sent = [s for s in sent if s.op.track == "motion"]
        self.assertEqual([s.op for s in motion_sent], motion_ops)
        previous = -50
        for item in motion_sent:
            # Only other motion commands may delay a motion command.
            self.assertEqual(item.at, max(item.op.due, previous + 50))
            previous = item.at
        for track in ("main", "aim"):
            last = max(op.due for op in ops if op.track == track)
            self.assertIn(last, [s.op.due for s in sent if s.op.track == track])


if __name__ == "__main__":
    unittest.main()
