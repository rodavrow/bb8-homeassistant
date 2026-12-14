"""Virtual BB-8: replay the scheduled commands through a simple kinematic model.

The preview is an estimate: position is speed x time using the motion layer's
0.8 cm per speed-unit-second, with no acceleration, slip or collisions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..motion import CM_PER_SPEED_UNIT_SECOND, ModeLimits, MovementMode
from .compile import Intensity, compile_mood
from .model import RGB, Mood
from .schedule import Sent, expand, schedule

STEP_MS = 50


@dataclass(frozen=True, slots=True)
class Frame:
    """Heading 0 is +y and grows clockwise; positions are relative to the mood's start."""

    t: int
    x_cm: float
    y_cm: float
    heading: int
    main_rgb: RGB
    aim: int


@dataclass(slots=True)
class _State:
    x: float = 0.0
    y: float = 0.0
    heading: int = 0
    speed: int = 0
    main: RGB = (0, 0, 0)
    aim: int = 0

    def advance(self, ms: float) -> None:
        distance = self.speed * CM_PER_SPEED_UNIT_SECOND * ms / 1000
        radians = math.radians(self.heading)
        self.x += distance * math.sin(radians)
        self.y += distance * math.cos(radians)

    def apply(self, item: Sent) -> None:
        op = item.op
        if op.kind == "roll":
            self.speed, self.heading = op.speed, op.heading
        elif op.kind in ("stop", "turn"):
            self.speed, self.heading = 0, op.heading
        elif op.kind == "raw":
            self.speed = 0
        elif op.kind == "rgb":
            self.main = op.rgb
        elif op.kind == "aim":
            self.aim = op.level


def simulate(
    sent: Sequence[Sent],
    *,
    duration_ms: int,
    start_rgb: RGB,
    start_aim: int,
    step_ms: int = STEP_MS,
) -> list[Frame]:
    """Sample the virtual BB-8 every ``step_ms`` from 0 to ``duration_ms`` inclusive."""
    state = _State(main=start_rgb, aim=start_aim)
    pending = sorted(sent, key=lambda item: item.at)
    frames: list[Frame] = []
    clock = 0
    cursor = 0
    for t in [*range(0, duration_ms, step_ms), duration_ms]:
        while cursor < len(pending) and pending[cursor].at <= t:
            state.advance(pending[cursor].at - clock)
            clock = pending[cursor].at
            state.apply(pending[cursor])
            cursor += 1
        state.advance(t - clock)
        clock = t
        frames.append(Frame(t, round(state.x, 2), round(state.y, 2), state.heading,
                            state.main, state.aim))
    return frames


def _peak_per_second(sent: Sequence[Sent]) -> int:
    times = sorted(item.at for item in sent)
    peak = 0
    first = 0
    for last, at in enumerate(times):
        while at - times[first] >= 1000:
            first += 1
        peak = max(peak, last - first + 1)
    return peak


def preview(
    mood: Mood,
    *,
    limits: ModeLimits,
    mode: MovementMode,
    intensity: Intensity,
    seed: int,
    variant: int | None = None,
    color: RGB | None = None,
    start_rgb: RGB = (0, 0, 0),
    start_aim: int = 0,
    frames: bool = False,
) -> dict[str, Any]:
    """Compile, schedule and simulate ``mood``: the summary the panel and the agent see."""
    plan = compile_mood(mood, limits=limits, mode=mode, intensity=intensity, seed=seed,
                        variant=variant, color=color)
    sent = schedule(expand(plan, start_rgb=start_rgb, start_aim=start_aim))
    end = max([plan.duration_ms, *(item.at for item in sent)])
    sampled = simulate(sent, duration_ms=end, start_rgb=start_rgb, start_aim=start_aim)
    path = sum(
        math.hypot(b.x_cm - a.x_cm, b.y_cm - a.y_cm) for a, b in zip(sampled, sampled[1:])
    )
    result: dict[str, Any] = {
        "duration_ms": plan.duration_ms,
        "variant": plan.variant,
        "seed": plan.seed,
        "path_length_cm": round(path, 1),
        "max_distance_cm": round(max(math.hypot(f.x_cm, f.y_cm) for f in sampled), 1),
        "warnings": [
            {"time_ms": w.time_ms, "track": w.track, "clip": w.clip, "message": w.message}
            for w in plan.warnings
        ],
        "commands_per_second_peak": _peak_per_second(sent),
        # For drawing the timeline as played: passes per repeat section, and the stretch
        # the BB-8's movement scale puts on every time.
        "repeat_passes": list(plan.repeat_passes),
        "time_scale": limits.movement_scale,
    }
    if frames:
        # Only the panel asks for frames; it also draws each clip where it played.
        result["clips"] = [
            {"track": p.track, "clip": p.clip, "start": p.start, "duration": p.duration}
            for p in plan.placements
        ]
        result["frames"] = [
            {"t": f.t, "x_cm": f.x_cm, "y_cm": f.y_cm, "heading": f.heading,
             "main_rgb": list(f.main_rgb), "aim": f.aim}
            for f in sampled
        ]
    return result
