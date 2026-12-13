"""Expand a plan into timed commands and merge the three tracks into one BLE queue.

BB-8 takes one command at a time and needs about 50 ms between them, so the tracks share
one queue. Motion keeps its timing; light frames fill the gaps and, when the queue is
behind, a track's pending frames collapse to its newest one.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .compile import Plan, PlannedLight, PlannedMotion
from .model import RGB

OpTrack = Literal["motion", "main", "aim"]
OpKind = Literal["roll", "stop", "turn", "raw", "level", "stabilise", "rgb", "aim"]

FRAME_MS = 60
SPACING_MS = 50
# A roll followed this soon by another motion clip skips its stop: the next command replaces it.
CONTINUE_WITHIN_MS = 50
BLACK: RGB = (0, 0, 0)


@dataclass(frozen=True, slots=True)
class Op:
    """One command due at ``due`` ms; headings are relative to the mood's start heading."""

    due: int
    track: OpTrack
    kind: OpKind
    speed: int = 0
    heading: int = 0
    left: int = 0
    right: int = 0
    rgb: RGB = BLACK
    level: int = 0


@dataclass(frozen=True, slots=True)
class Sent:
    at: int
    op: Op


def _motion_ops(motion: Sequence[PlannedMotion]) -> list[Op]:
    ops: list[Op] = []
    heading = 0
    for index, clip in enumerate(motion):
        if clip.kind == "roll":
            ops.append(Op(clip.start, "motion", "roll", speed=clip.speed, heading=clip.heading))
            heading = clip.heading
            # Only a roll or turn replaces a roll; anything else needs BB-8 stopped first.
            following = motion[index + 1] if index + 1 < len(motion) else None
            if (following is None or following.kind not in ("roll", "turn")
                    or following.start - clip.end >= CONTINUE_WITHIN_MS):
                ops.append(Op(clip.end, "motion", "stop", heading=heading))
        elif clip.kind == "turn":
            ops.append(Op(clip.start, "motion", "turn", heading=clip.heading))
            heading = clip.heading
        elif clip.kind == "wiggle":
            half = clip.start + (clip.end - clip.start) // 2
            ops += [
                Op(clip.start, "motion", "raw", left=-clip.power, right=clip.power),
                Op(half, "motion", "raw", left=clip.power, right=-clip.power),
                Op(clip.end, "motion", "stop", heading=heading),
                Op(clip.end, "motion", "stabilise"),
            ]
        else:
            ops.append(Op(clip.start, "motion", "level"))
    return ops


def _mix(start: RGB, end: RGB, amount: float) -> RGB:
    red, green, blue = (round(a + (b - a) * amount) for a, b in zip(start, end, strict=True))
    return (red, green, blue)


def _fade(begin: int, length: int, start: RGB, end: RGB) -> list[tuple[int, RGB]]:
    """Frames every 60 ms, the last one exactly ``end`` (as the 0.1.0 engine faded)."""
    steps = length // FRAME_MS
    if steps <= 1:
        return [(begin, end)]
    return [(begin + (i - 1) * FRAME_MS, _mix(start, end, i / steps)) for i in range(1, steps + 1)]


def _flash(clip: PlannedLight) -> list[tuple[int, RGB]]:
    period = (clip.end - clip.start) / clip.count
    frames: list[tuple[int, RGB]] = []
    for index in range(clip.count):
        on = clip.start + index * period
        frames += [(round(on), clip.color), (round(on + period / 2), BLACK)]
    return frames


def _pulse(clip: PlannedLight) -> list[tuple[int, RGB]]:
    period = (clip.end - clip.start) / clip.count
    frames: list[tuple[int, RGB]] = []
    for due in range(clip.start, clip.end, FRAME_MS):
        phase = ((due - clip.start) / period) % 1.0
        frames.append((due, _mix(BLACK, clip.color, 1 - abs(2 * phase - 1))))
    frames.append((clip.end, BLACK))
    return frames


def _light_frames(clips: Sequence[PlannedLight], start: RGB) -> list[tuple[int, RGB]]:
    shown = start
    frames: list[tuple[int, RGB]] = []
    for clip in clips:
        length = clip.end - clip.start
        if clip.transition == "fade":
            new = _fade(clip.start, length, shown, clip.color)
        elif clip.transition == "crossfade":
            new = _fade(clip.start, length, clip.from_color or shown, clip.color)
        elif clip.transition == "flash":
            new = _flash(clip)
        elif clip.transition == "pulse":
            new = _pulse(clip)
        else:
            new = [(clip.start, clip.color)]
        frames += new
        shown = new[-1][1]
    return frames


def expand(plan: Plan, *, start_rgb: RGB, start_aim: int) -> list[Op]:
    """Timed commands for every track, ordered by due time (stable within a track)."""
    main = [clip for clip in plan.lights if clip.track == "main"]
    aim = [clip for clip in plan.lights if clip.track == "aim"]
    ops = _motion_ops(plan.motion)
    ops += [Op(due, "main", "rgb", rgb=rgb) for due, rgb in _light_frames(main, start_rgb)]
    level = (start_aim, start_aim, start_aim)
    ops += [Op(due, "aim", "aim", level=rgb[0]) for due, rgb in _light_frames(aim, level)]
    ops.sort(key=lambda op: op.due)
    return ops


def schedule(ops: Sequence[Op], spacing_ms: int = SPACING_MS) -> list[Sent]:
    """Merge ``ops`` into one queue with at least ``spacing_ms`` between sends.

    Motion goes first and is only ever delayed by other motion: a light frame is sent only
    if no motion command falls due before the next free slot.
    """
    ordered = sorted(ops, key=lambda op: op.due)
    motion = deque(op for op in ordered if op.track == "motion")
    lights = {
        track: deque(op for op in ordered if op.track == track) for track in ("main", "aim")
    }
    sent: list[Sent] = []
    free = 0
    while motion or any(lights.values()):
        heads = [queue[0].due for queue in (motion, *lights.values()) if queue]
        now = max(free, min(heads))
        if motion and motion[0].due <= now:
            sent.append(Sent(now, motion.popleft()))
            free = now + spacing_ms
            continue
        if motion and motion[0].due < now + spacing_ms:
            free = motion[0].due  # leave the slot for the motion command
            continue
        waiting = [q for q in lights.values() if q and q[0].due <= now]
        queue = min(waiting, key=lambda q: q[0].due)
        newest = queue.popleft()
        while queue and queue[0].due <= now:
            newest = queue.popleft()
        sent.append(Sent(now, newest))
        free = now + spacing_ms
    return sent
