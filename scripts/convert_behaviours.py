"""One-off converter: 0.1.0 step behaviours -> mood timelines (moods/builtin.json).

Run from the repository root:

    python scripts/convert_behaviours.py > custom_components/sphero_bb8_ble/moods/builtin.json

Walks each behaviour's steps with a time cursor that advances by each step's minimum time
(later clips shift by drawn excess, as the old engine's sequential steps did). A ranged
wait becomes a ranged hold on every track that has later clips, so those clips still shift.
"""

from __future__ import annotations

import importlib
import importlib.machinery
import importlib.util
import itertools
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "sphero_bb8_ble"
PACKAGE = "_bb8_convert"
TRACKS = ("motion", "main", "aim")
HOLDING = {"turn", "center_head", "none"}
FRAME_MS = 60


def _load(name: str) -> ModuleType:
    if PACKAGE not in sys.modules:
        spec = importlib.machinery.ModuleSpec(PACKAGE, None, is_package=True)
        spec.submodule_search_locations = [str(COMPONENT)]
        package = importlib.util.module_from_spec(spec)
        package.__path__ = [str(COMPONENT)]
        sys.modules[PACKAGE] = package
    return importlib.import_module(f"{PACKAGE}.{name}")


steps = _load("behaviours.steps")
library = _load("behaviours.library")
model = _load("moods.model")


def _low(value: Any) -> float:
    return value[0] if isinstance(value, tuple) else value


def _json_value(value: Any) -> Any:
    if isinstance(value, tuple):
        return {"min": _number(value[0]), "max": _number(value[1])}
    return _number(value)


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def _add(value: Any, extra: Any) -> Any:
    """Sum of two fixed-or-ranged durations."""
    low = _low(value) + _low(extra)
    high = (value[1] if isinstance(value, tuple) else value) + (
        extra[1] if isinstance(extra, tuple) else extra
    )
    return (low, high) if low != high else low


class Builder:
    def __init__(self, name: str) -> None:
        self.name = name
        self.cursor = 0.0
        self.tracks: dict[str, list[dict[str, Any]]] = {track: [] for track in TRACKS}
        self.repeats: list[dict[str, Any]] = []
        self.mirror = False
        self.in_repeat = False
        self.closed: set[int] = set()  # ids of clips inside finished repeat sections
        self.mirrored_body: set[int] = set()
        self.heading = 0.0  # last turn offset, for holder clips
        self.main: Any = "off"
        self.aim = 0
        self.pending_ranges: list[tuple[float, Any]] = []  # (cursor, ranged wait)
        self.settled: dict[str, set[float]] = {track: set() for track in TRACKS}

    def fail(self, message: str) -> None:
        raise SystemExit(f"{self.name}: {message}")

    def clip(self, track: str, duration: Any, **fields: Any) -> dict[str, Any]:
        self.settle_ranges(track)
        clip = {"start": round(self.cursor), "duration": duration, **fields}
        self.tracks[track].append(clip)
        return clip

    # A ranged wait must shift every later clip, so each track that gets a later clip
    # first receives a ranged hold covering the wait.
    def settle_ranges(self, track: str) -> None:
        for at, spread in self.pending_ranges:
            if at not in self.settled[track]:
                self.hold(track, at, spread)

    def hold(self, track: str, at: float, spread: Any) -> None:
        clips = self.tracks[track]
        last = clips[-1] if clips else None
        if (
            last is not None
            and self.kind(track, last) in HOLDING
            and id(last) not in self.closed
            and last["start"] + _low(last["duration"]) == round(at)
        ):
            last["duration"] = _add(last["duration"], spread)
            self.settled[track].add(at)
            return
        holder: dict[str, Any] = {"start": round(at), "duration": spread}
        if track == "motion":
            holder.update(type="turn", turn=_number(self.heading))
        elif track == "main":
            holder.update(type="color", color=self.main)
        else:
            holder.update(type="level", brightness=self.aim)
        if self.in_repeat:
            self.fail("ranged wait inside a repeat needs a holder")
        clips.append(holder)
        self.settled[track].add(at)

    @staticmethod
    def kind(track: str, clip: dict[str, Any]) -> str:
        if track == "motion":
            return str(clip["type"])
        return str(clip.get("transition", "none"))

    def advance(self, ms: Any) -> None:
        if isinstance(ms, tuple):
            self.pending_ranges.append((self.cursor, ms))
        self.cursor += _low(ms)

    def step(self, step: Any) -> None:
        match step:
            case steps.Roll(turn=turn, speed=speed, ms=ms, reverse=reverse):
                self.motion_clip(ms, turn, speed, reverse)
            case steps.Wiggle(power=power, ms=ms):
                self.clip("motion", ms, type="wiggle", power=_json_value(power))
                self.cursor += _low(ms)
            case steps.CenterHead():
                self.clip("motion", 0, type="center_head")
            case steps.Light(color=color, fade_ms=fade_ms):
                self.light(color, fade_ms)
            case steps.Aim(brightness=brightness):
                self.clip("aim", 0, type="level", brightness=_json_value(brightness))
                self.aim = brightness
            case steps.Wait(ms=ms):
                self.advance(ms)
            case steps.Stop():
                pass
            case steps.Repeat(count=count, steps=body, mirror=mirror):
                self.repeat(count, body, mirror)
            case _:
                self.fail(f"cannot convert {step!r}")

    def motion_clip(self, ms: Any, turn: Any, speed: Any, reverse: bool) -> None:
        if speed == 0:
            clip = self.clip("motion", ms, type="turn", turn=_json_value(turn))
            self.heading = _low(turn)
        else:
            fields: dict[str, Any] = {"type": "roll", "turn": _json_value(turn),
                                      "speed": _json_value(speed)}
            if reverse:
                fields["reverse"] = True
            clip = self.clip("motion", ms, **fields)
            self.heading = _low(turn) + (180 if reverse else 0)
        if isinstance(ms, tuple):
            # Later clips on other tracks would not shift with this clip's draw.
            clip["_ranged_motion"] = True
        self.cursor += _low(ms)

    def light(self, color: Any, fade_ms: Any) -> None:
        if isinstance(fade_ms, tuple):
            self.fail("ranged fade")
        value = color if isinstance(color, str) else list(color)
        frames = int(fade_ms // FRAME_MS)
        if frames == 0:
            self.clip("main", 0, type="color", color=value)
        else:
            # The old engine faded in whole 60 ms frames; keep its exact length.
            self.clip("main", frames * FRAME_MS, type="color", color=value, transition="fade")
            self.cursor += frames * FRAME_MS
        self.main = value

    def repeat(self, count: Any, body: Any, mirror: bool) -> None:
        if self.in_repeat:
            self.fail("nested repeat")
        if isinstance(count, tuple):
            self.fail("ranged repeat count")
        if count == 1:
            before = {id(c) for clips in self.tracks.values() for c in clips}
            for item in body:
                self.step(item)
            if mirror:
                self.mirror = True
                self.mirrored_body |= {
                    id(c) for clips in self.tracks.values() for c in clips
                } - before
            return
        start = self.cursor
        before = {id(c) for clips in self.tracks.values() for c in clips}
        self.in_repeat = True
        for item in body:
            self.step(item)
        self.in_repeat = False
        inside = {id(c) for clips in self.tracks.values() for c in clips} - before
        self.closed |= inside
        self.repeats.append(
            {"from": round(start), "to": round(self.cursor), "count": count, "mirror": mirror}
        )

    def finish(self) -> dict[str, Any]:
        self.close_end()
        self.check_mirror()
        for track, clips in self.tracks.items():
            for clip in clips:
                if clip.pop("_ranged_motion", False) and track == "motion":
                    self.check_ranged_motion(clip)
        variant: dict[str, Any] = {}
        for track in TRACKS:
            variant[track] = [
                {k: _json_value(v) if k == "duration" else v for k, v in c.items()
                 if not k.startswith("_")}
                for c in self.tracks[track]
            ]
        variant["mirror"] = self.mirror
        variant["repeats"] = self.repeats
        return variant

    def close_end(self) -> None:
        """Make the mood last until the cursor, absorbing trailing waits."""
        end = round(self.cursor)
        starts = [c["start"] for clips in self.tracks.values() for c in clips]
        for at, spread in self.pending_ranges:
            if starts and at >= max(starts) and not any(at in s for s in self.settled.values()):
                # A trailing ranged wait: let one track's last clip hold for it.
                track = next((t for t in TRACKS if self.tracks[t]), "main")
                self.hold(track, at, spread)
        ends = [c["start"] + _low(c["duration"])
                for clips in self.tracks.values() for c in clips]
        latest = max(ends, default=0)
        if latest >= end:
            return
        for track in TRACKS:
            clips = self.tracks[track]
            if not clips:
                continue
            last = clips[-1]
            if (
                self.kind(track, last) in HOLDING
                and id(last) not in self.closed
                and last["start"] + _low(last["duration"]) == latest
            ):
                last["duration"] = _add(last["duration"], end - latest)
                return
        self.fail("trailing wait with no clip that can hold")

    def check_mirror(self) -> None:
        if not self.mirror:
            return
        for clip in self.tracks["motion"]:
            if id(clip) in self.mirrored_body:
                continue
            if _low_turn(clip) not in (0, 180):
                self.fail("variant mirror would flip a turn outside the mirrored repeat")
        if any(r["mirror"] for r in self.repeats):
            self.fail("mirrored repeat section alongside a variant mirror")

    def check_ranged_motion(self, clip: dict[str, Any]) -> None:
        end = clip["start"] + _low(clip["duration"])
        for track in ("main", "aim"):
            if any(c["start"] >= end for c in self.tracks[track]):
                self.fail("ranged motion duration followed by light clips")


def _low_turn(clip: dict[str, Any]) -> float:
    turn = clip.get("turn", 0)
    return float(turn["min"] if isinstance(turn, dict) else turn) % 360


def _variants(body: tuple[Any, ...]) -> list[tuple[Any, ...]]:
    """Expand every Choose into one step list per combination of options."""
    choices = [s for s in body if isinstance(s, steps.Choose)]
    if not choices:
        return [body]
    combos = list(itertools.product(*(c.options for c in choices)))
    if len(combos) > model.MAX_VARIANTS:
        raise SystemExit(f"{len(combos)} variants is more than {model.MAX_VARIANTS}")
    result = []
    for combo in combos:
        picks = iter(combo)
        flat: list[Any] = []
        for item in body:
            flat.extend(next(picks) if isinstance(item, steps.Choose) else (item,))
        result.append(tuple(flat))
    return result


def convert(behaviour: Any) -> dict[str, Any]:
    variants = []
    for body in _variants(behaviour.steps):
        builder = Builder(behaviour.name)
        for item in body:
            builder.step(item)
        variants.append(builder.finish())
    mood = {
        "schema": 1,
        "name": behaviour.name,
        "description": behaviour.description,
        "tags": list(behaviour.tags),
        "floor_only": behaviour.floor_only,
        "variants": variants,
    }
    model.parse_mood(mood)  # fail loudly on anything invalid
    return mood


def _dump(moods: list[dict[str, Any]]) -> str:
    """Readable JSON: one line per clip."""
    lines = ["["]
    for m_index, mood in enumerate(moods):
        head = {k: v for k, v in mood.items() if k != "variants"}
        lines.append("  {" + json.dumps(head)[1:-1] + ', "variants": [')
        for v_index, variant in enumerate(mood["variants"]):
            lines.append("    {")
            for t_index, track in enumerate(TRACKS):
                clips = variant[track]
                lines.append(f'      "{track}": [' + ("" if clips else "],"))
                for c_index, clip in enumerate(clips):
                    comma = "," if c_index < len(clips) - 1 else ""
                    lines.append(f"        {json.dumps(clip)}{comma}")
                if clips:
                    lines.append("      ],")
            lines.append(f'      "mirror": {json.dumps(variant["mirror"])},')
            lines.append(f'      "repeats": {json.dumps(variant["repeats"])}')
            lines.append("    }" + ("," if v_index < len(mood["variants"]) - 1 else ""))
        lines.append("  ]}" + ("," if m_index < len(moods) - 1 else ""))
    lines.append("]")
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(newline="\n")  # type: ignore[attr-defined]
    sys.stdout.write(_dump([convert(b) for b in library.BEHAVIOURS]))


if __name__ == "__main__":
    main()
