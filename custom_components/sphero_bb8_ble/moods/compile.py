"""Compile a mood into a concrete plan: one variant, every range drawn, every limit applied.

Pure and deterministic for a given seed, so the preview and the real run see the same draw.
Order (spec section 9, step 1): pick variant, unroll repeat sections, draw ranges, shift later
clips by drawn-minus-minimum durations, mirror, intensity, colour override, movement scale,
then the movement mode's limits. Every cut or refusal is reported as a warning.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Literal

from ..motion import DisplacementTracker, ModeLimits, MovementMode, plan_roll
from .model import (
    RGB,
    AimClip,
    Clip,
    MainClip,
    MoodError,
    MotionClip,
    MotionKind,
    Mood,
    RepeatSection,
    Value,
    Variant,
    lowest,
)

Track = Literal["motion", "main", "aim"]

GESTURE_LIMIT_DEGREES = 90
TABLE_TOP_WIGGLE_DEGREES = 30
_COUNTED = ("flash", "pulse")


class Intensity(StrEnum):
    SUBTLE = "subtle"
    NORMAL = "normal"
    BIG = "big"


INTENSITY_FACTOR: Mapping[Intensity, float] = MappingProxyType(
    {Intensity.SUBTLE: 0.6, Intensity.NORMAL: 1.0, Intensity.BIG: 1.3}
)


@dataclass(frozen=True, slots=True)
class PlannedMotion:
    """``heading`` is relative to the mood's start heading; ``speed``/``power`` in BB-8 units."""

    start: int
    end: int
    kind: MotionKind
    speed: int
    heading: int
    power: int


@dataclass(frozen=True, slots=True)
class PlannedLight:
    """A light clip; the aim LED uses ``color=(b, b, b)``."""

    track: Literal["main", "aim"]
    start: int
    end: int
    transition: str
    color: RGB
    from_color: RGB | None
    count: int


@dataclass(frozen=True, slots=True)
class PlanWarning:
    time_ms: int
    track: str
    clip: int
    message: str


@dataclass(frozen=True, slots=True)
class Placement:
    """Where one copy of a clip plays this run, in mood time (before movement scale and
    any limit cuts): random lengths push later clips on the same track along."""

    track: Track
    clip: int
    start: int
    duration: int


@dataclass(frozen=True, slots=True)
class Plan:
    variant: int
    seed: int
    duration_ms: int
    motion: tuple[PlannedMotion, ...]
    lights: tuple[PlannedLight, ...]
    warnings: tuple[PlanWarning, ...]
    # How many times each repeat section of the chosen variant plays this run.
    repeat_passes: tuple[int, ...] = ()
    placements: tuple[Placement, ...] = ()


@dataclass(slots=True)
class _Placed:
    """A clip copy on its way to the plan: times in ms, ranges drawn."""

    track: Track
    index: int
    clip: Clip
    start: float
    section: int | None
    pass_index: int = 0
    duration: float = 0.0
    turn: float = 0.0
    speed: float = 0.0
    power: float = 0.0
    brightness: float = 0.0
    count: float = 1.0
    sign: int = 1
    color: RGB | None = None
    begin: int = 0
    end: int = 0


def scaled_turn(turn: float, factor: float) -> float:
    """Intensity enlarges gestures (up to 90 degrees); larger offsets are directions."""
    if abs(turn) > GESTURE_LIMIT_DEGREES:
        return turn
    return max(-GESTURE_LIMIT_DEGREES, min(GESTURE_LIMIT_DEGREES, turn * factor))


def _draw(value: Value, rng: random.Random) -> float:
    if isinstance(value, tuple):
        return rng.uniform(value[0], value[1])
    return value


def _scaled_count(count: float, factor: float) -> int:
    return max(1, round(count * factor))


def _containing(sections: Sequence[RepeatSection], start: int) -> int | None:
    for index, section in enumerate(sections):
        if section.start <= start < section.end:
            return index
    return None


def _unroll(
    variant: Variant, passes: Sequence[int]
) -> dict[Track, list[_Placed]]:
    """Copy each clip inside a repeat section once per pass; shift everything after."""
    sections = variant.repeats
    added = [(n - 1) * (s.end - s.start) for n, s in zip(passes, sections, strict=True)]
    tracks: dict[Track, tuple[Clip, ...]] = {
        "motion": variant.motion, "main": variant.main, "aim": variant.aim,
    }
    result: dict[Track, list[_Placed]] = {}
    for track, clips in tracks.items():
        placed: list[_Placed] = []
        for index, clip in enumerate(clips):
            inside = _containing(sections, clip.start)
            if inside is None:
                shift = sum(a for a, s in zip(added, sections) if s.end <= clip.start)
                placed.append(_Placed(track, index, clip, clip.start + shift, None))
                continue
            base = clip.start + sum(added[:inside])
            length = sections[inside].end - sections[inside].start
            placed.extend(
                _Placed(track, index, clip, base + k * length, inside, k)
                for k in range(passes[inside])
            )
        placed.sort(key=lambda p: p.start)
        result[track] = placed
    return result


def _draw_ranges(placed: Sequence[_Placed], rng: random.Random) -> None:
    for item in placed:
        clip = item.clip
        item.duration = _draw(clip.duration, rng)
        if isinstance(clip, MotionClip):
            item.turn = _draw(clip.turn, rng)
            item.speed = _draw(clip.speed, rng)
            item.power = _draw(clip.power, rng)
        elif isinstance(clip, MainClip):
            item.count = _draw(clip.count, rng)
        else:
            item.brightness = _draw(clip.brightness, rng)
            item.count = _draw(clip.count, rng)


def _link_depth(item: _Placed, anchors: Mapping[str, Clip]) -> int:
    depth, clip = 0, item.clip
    while clip.after is not None:
        depth, clip = depth + 1, anchors[clip.after]
    return depth


def _place_for_draws(tracks: Mapping[Track, list[_Placed]]) -> None:
    """Move clips to where this run's random lengths put them.

    A drawn length pushes every later clip on its track along by its excess over the
    shortest. A linked clip also waits for its anchor (the copy in the same repeat pass) to
    end, plus its gap; whatever comes after it on its track moves with it.
    """
    every = [item for placed in tracks.values() for item in placed]
    anchors = {item.clip.id: item.clip for item in every if item.clip.id is not None}
    push: dict[Track, float] = dict.fromkeys(tracks, 0.0)
    ends: dict[tuple[str, int | None, int], float] = {}
    for item in sorted(every, key=lambda i: (i.start, _link_depth(i, anchors))):
        earliest = item.start
        start = earliest + push[item.track]
        clip = item.clip
        if clip.after is not None:
            start = max(start, ends[(clip.after, item.section, item.pass_index)] + clip.gap)
        item.start = start
        push[item.track] = start - earliest + item.duration - lowest(clip.duration)
        if clip.id is not None:
            ends[(clip.id, item.section, item.pass_index)] = start + item.duration
    for placed in tracks.values():
        placed.sort(key=lambda i: i.start)


class _Limiter:
    """Applies the run-time cap and records warnings."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.warnings: list[PlanWarning] = []
        self._seen: set[tuple[str, int, str]] = set()

    def warn(self, item: _Placed, message: str, time_ms: int | None = None) -> None:
        """Warn once per clip and kind of cut: a repeated clip would otherwise warn for every
        pass, flooding an agent's preview with thousands of identical lines."""
        key = (item.track, item.index, re.sub(r"\d+", "N", message))
        if key in self._seen:
            return
        self._seen.add(key)
        when = item.begin if time_ms is None else time_ms
        self.warnings.append(PlanWarning(when, item.track, item.index, message))

    def within_cap(self, item: _Placed) -> bool:
        if item.begin >= self.cap:
            self.warn(item, "cut by run-time limit")
            return False
        if item.end > self.cap:
            self.warn(item, "cut by run-time limit", self.cap)
            item.end = self.cap
        return True


def _plan_motion(
    items: Sequence[_Placed],
    limits: ModeLimits,
    factor: float,
    limiter: _Limiter,
) -> list[PlannedMotion]:
    tracker = DisplacementTracker()
    planned: list[PlannedMotion] = []
    for item in items:
        if not limiter.within_cap(item):
            continue
        clip = item.clip
        assert isinstance(clip, MotionClip)
        offset = round(scaled_turn(item.turn, factor)) * item.sign
        if clip.kind == "roll":
            heading = (offset + (180 if clip.reverse else 0)) % 360
            speed = round(min(1.0, item.speed * factor) * limits.speed_cap)
            planned.extend(_plan_roll(item, speed, heading, limits, tracker, limiter))
        elif clip.kind == "turn":
            planned.append(PlannedMotion(item.begin, item.end, "turn", 0, offset % 360, 0))
        elif clip.kind == "wiggle":
            planned.extend(_plan_wiggle(item, min(1.0, item.power * factor), limits))
        else:
            planned.append(PlannedMotion(item.begin, item.end, "center_head", 0, 0, 0))
    return planned


def _plan_roll(
    item: _Placed,
    speed: int,
    heading: int,
    limits: ModeLimits,
    tracker: DisplacementTracker,
    limiter: _Limiter,
) -> list[PlannedMotion]:
    if speed <= 0:
        return [PlannedMotion(item.begin, item.end, "turn", 0, heading, 0)]
    length = item.end - item.begin
    allowed = plan_roll(limits, tracker, speed, heading, length)
    if allowed is None:
        limiter.warn(item, "refused: distance budget")
        return []
    if allowed.ms < length:
        limiter.warn(item, f"cut to {allowed.ms} ms by Longest roll")
    tracker.commit(allowed.speed, allowed.heading, allowed.ms)
    return [PlannedMotion(item.begin, item.begin + allowed.ms, "roll", allowed.speed,
                          allowed.heading, 0)]


def _plan_wiggle(item: _Placed, power: float, limits: ModeLimits) -> list[PlannedMotion]:
    if limits.raw_motor_power_cap is not None:
        raw = round(power * limits.raw_motor_power_cap)
        return [PlannedMotion(item.begin, item.end, "wiggle", 0, 0, raw)]
    angle = round(power * TABLE_TOP_WIGGLE_DEGREES) * item.sign
    half = item.begin + (item.end - item.begin) // 2
    return [
        PlannedMotion(item.begin, half, "turn", 0, angle % 360, 0),
        PlannedMotion(half, item.end, "turn", 0, -angle % 360, 0),
        PlannedMotion(item.end, item.end, "turn", 0, 0, 0),
    ]


def _plan_light(item: _Placed, factor: float) -> PlannedLight:
    clip = item.clip
    if isinstance(clip, MainClip):
        count = _scaled_count(item.count, factor) if clip.transition in _COUNTED else 1
        return PlannedLight("main", item.begin, item.end, clip.transition,
                            item.color or clip.color, clip.from_color, count)
    assert isinstance(clip, AimClip)
    count = _scaled_count(item.count, factor) if clip.transition in _COUNTED else 1
    level = max(0, min(255, round(item.brightness)))
    return PlannedLight("aim", item.begin, item.end, clip.transition, (level, level, level),
                        None, count)


def _pick_variant(mood: Mood, variant: int | None, rng: random.Random) -> int:
    if variant is None:
        return rng.choice(range(len(mood.variants)))
    if not 0 <= variant < len(mood.variants):
        raise MoodError("variant", f"must be between 0 and {len(mood.variants) - 1}")
    return variant


def compile_mood(
    mood: Mood,
    *,
    limits: ModeLimits,
    mode: MovementMode,
    intensity: Intensity,
    seed: int,
    variant: int | None = None,
    color: RGB | None = None,
) -> Plan:
    """Turn ``mood`` into a plan for one run under ``limits``; same seed, same plan."""
    rng = random.Random(seed)
    index = _pick_variant(mood, variant, rng)
    chosen = mood.variants[index]
    factor = INTENSITY_FACTOR[intensity]
    passes = [_scaled_count(_draw(s.count, rng), factor) for s in chosen.repeats]
    tracks = _unroll(chosen, passes)
    for placed in tracks.values():
        _draw_ranges(placed, rng)
    _place_for_draws(tracks)
    variant_sign = rng.choice((1, -1)) if chosen.mirror else 1
    section_signs = [rng.choice((1, -1)) if s.mirror else 1 for s in chosen.repeats]
    for item in tracks["motion"]:
        section = 1 if item.section is None else section_signs[item.section]
        item.sign = variant_sign * section
    if color is not None and tracks["main"]:
        tracks["main"][0].color = color

    scale = limits.movement_scale
    every = [item for placed in tracks.values() for item in placed]
    for item in every:
        item.begin = round(item.start * scale)
        item.end = round((item.start + item.duration) * scale)
    cap = math.floor(limits.max_behaviour_ms * scale)
    duration = min(cap, max((item.end for item in every), default=0))
    limiter = _Limiter(cap)

    motion: list[PlannedMotion] = []
    if mode is MovementMode.LIGHTS_ONLY:
        if tracks["motion"]:
            limiter.warn(tracks["motion"][0], "lights only: motion skipped")
    else:
        motion = _plan_motion(tracks["motion"], limits, factor, limiter)
    lights = [
        _plan_light(item, factor)
        for item in (*tracks["main"], *tracks["aim"])
        if limiter.within_cap(item)
    ]
    if color is not None and not tracks["main"]:
        lights.insert(0, PlannedLight("main", 0, duration, "none", color, None, 1))
    return Plan(
        variant=index,
        seed=seed,
        duration_ms=duration,
        motion=tuple(motion),
        lights=tuple(lights),
        warnings=tuple(sorted(limiter.warnings, key=lambda w: w.time_ms)),
        repeat_passes=tuple(passes),
        placements=tuple(
            Placement(item.track, item.index, round(item.start), round(item.duration))
            for placed in tracks.values() for item in placed
        ),
    )
