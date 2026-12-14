"""Mood timelines as data: three parallel tracks (motion, main LED, aim LED) per variant.

This module owns the JSON format (schema 1) and every validation rule, so the designer, the
agent's actions and storage all agree on what a valid mood is. Errors carry the path of the
offending value (``variants[0].motion[3].speed``) and say what to change.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Literal, cast

Value = float | tuple[float, float]
RGB = tuple[int, int, int]
MotionKind = Literal["roll", "turn", "wiggle", "center_head"]
MainTransition = Literal["none", "fade", "crossfade", "flash", "pulse"]
AimTransition = Literal["none", "fade", "flash", "pulse"]

SCHEMA = 1
MAX_MOOD_MS = 60_000
MAX_VARIANTS = 5
MAX_CLIPS = 100
MAX_TAGS = 10
MAX_TAG_LENGTH = 30
MAX_DESCRIPTION_LENGTH = 300
NAME_PATTERN = re.compile(r"[a-z0-9_]{1,40}")
CLIP_ID_PATTERN = re.compile(r"[a-z0-9_]{1,30}")

SPEED = (0.0, 1.0)
POWER = (0.0, 1.0)
TURN = (-360.0, 360.0)
BRIGHTNESS = (0.0, 255.0)
COUNT = (1.0, 20.0)
REPEAT_COUNT = (1.0, 10.0)
DURATION = (0.0, float(MAX_MOOD_MS))

MOTION_KINDS: tuple[MotionKind, ...] = ("roll", "turn", "wiggle", "center_head")
MAIN_TRANSITIONS: tuple[MainTransition, ...] = ("none", "fade", "crossfade", "flash", "pulse")
AIM_TRANSITIONS: tuple[AimTransition, ...] = ("none", "fade", "flash", "pulse")
_COUNTED = ("flash", "pulse")
_CLIP_KEYS = frozenset({"start", "duration", "type", "id", "after"})
_MOTION_KEYS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "roll": frozenset({"turn", "speed", "reverse"}),
        "turn": frozenset({"turn"}),
        "wiggle": frozenset({"power"}),
        "center_head": frozenset(),
    }
)

MOOD_COLOURS: Mapping[str, RGB] = MappingProxyType(
    {
        "off": (0, 0, 0),
        "white": (255, 255, 255),
        "red": (255, 0, 0),
        "red_orange": (255, 69, 0),
        "orange": (255, 120, 0),
        "amber": (255, 170, 0),
        "gold": (255, 190, 40),
        "yellow": (255, 230, 0),
        "warm_yellow": (255, 200, 60),
        "green": (0, 255, 0),
        "cyan": (0, 220, 255),
        "blue": (0, 0, 255),
        "blue_white": (150, 180, 255),
        "dim_blue": (0, 0, 60),
        "purple": (140, 0, 255),
        "pink": (255, 80, 160),
        "pink_red": (255, 30, 80),
    }
)


class MoodError(ValueError):
    """A mood failed validation; ``path`` names the value to change."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


@dataclass(frozen=True, slots=True)
class MotionClip:
    """One motion on the motion track; ``turn`` is degrees from the heading at mood start."""

    start: int
    duration: Value
    kind: MotionKind
    turn: Value = 0.0
    speed: Value = 0.0
    reverse: bool = False
    power: Value = 0.0
    # Links: ``id`` names a clip others can follow; a clip with ``after`` starts ``gap`` ms
    # after that clip ends (in the JSON its ``start`` is the gap). ``start`` is always the
    # earliest it can start, every random length at its shortest.
    id: str | None = None
    after: str | None = None
    gap: int = 0


@dataclass(frozen=True, slots=True)
class MainClip:
    start: int
    duration: Value
    color: RGB
    transition: MainTransition = "none"
    from_color: RGB | None = None
    count: Value = 1.0
    # Links: ``id`` names a clip others can follow; a clip with ``after`` starts ``gap`` ms
    # after that clip ends (in the JSON its ``start`` is the gap). ``start`` is always the
    # earliest it can start, every random length at its shortest.
    id: str | None = None
    after: str | None = None
    gap: int = 0


@dataclass(frozen=True, slots=True)
class AimClip:
    start: int
    duration: Value
    brightness: Value
    transition: AimTransition = "none"
    count: Value = 1.0
    # Links: ``id`` names a clip others can follow; a clip with ``after`` starts ``gap`` ms
    # after that clip ends (in the JSON its ``start`` is the gap). ``start`` is always the
    # earliest it can start, every random length at its shortest.
    id: str | None = None
    after: str | None = None
    gap: int = 0


@dataclass(frozen=True, slots=True)
class RepeatSection:
    """The span ``[start, end)`` on all tracks plays ``count`` times in a row."""

    start: int
    end: int
    count: Value
    mirror: bool = False


@dataclass(frozen=True, slots=True)
class Variant:
    motion: tuple[MotionClip, ...]
    main: tuple[MainClip, ...]
    aim: tuple[AimClip, ...]
    mirror: bool = False
    repeats: tuple[RepeatSection, ...] = ()


@dataclass(frozen=True, slots=True)
class Mood:
    name: str
    description: str
    tags: tuple[str, ...]
    variants: tuple[Variant, ...]
    floor_only: bool = False


Clip = MotionClip | MainClip | AimClip


def lowest(value: Value) -> float:
    """The smallest value a fixed number or range can draw."""
    return value[0] if isinstance(value, tuple) else value


def highest(value: Value) -> float:
    """The largest value a fixed number or range can draw."""
    return value[1] if isinstance(value, tuple) else value


# --- parsing primitives -------------------------------------------------------------------


def _mapping(data: Any, path: str, keys: frozenset[str]) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise MoodError(path, "must be an object")
    for key in data:
        if key not in keys:
            allowed = ", ".join(sorted(keys)) or "nothing"
            raise MoodError(_join(path, str(key)), f"unknown key; allowed here: {allowed}")
    return data


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if path else key


def _require(data: Mapping[str, Any], key: str, path: str) -> Any:
    if key not in data:
        raise MoodError(_join(path, key), "is required")
    return data[key]


def _list(data: Any, path: str, limit: int, what: str) -> Sequence[Any]:
    if not isinstance(data, list | tuple):
        raise MoodError(path, "must be a list")
    if len(data) > limit:
        raise MoodError(path, f"at most {limit} {what} allowed (got {len(data)})")
    return data


def _bool(data: Any, path: str) -> bool:
    if not isinstance(data, bool):
        raise MoodError(path, "must be true or false")
    return data


def _number(data: Any, path: str) -> float:
    if isinstance(data, bool) or not isinstance(data, int | float) or not math.isfinite(data):
        raise MoodError(path, "must be a number")
    return float(data)


def _bounds_text(bounds: tuple[float, float]) -> str:
    return f"between {_plain(bounds[0])} and {_plain(bounds[1])}"


def _value(data: Any, path: str, bounds: tuple[float, float]) -> Value:
    """A number or ``{"min": a, "max": b}`` within ``bounds``."""
    if isinstance(data, Mapping):
        _mapping(data, path, frozenset({"min", "max"}))
        low = _number(_require(data, "min", path), _join(path, "min"))
        high = _number(_require(data, "max", path), _join(path, "max"))
        if low > high:
            raise MoodError(path, f"range min ({_plain(low)}) is above max ({_plain(high)})")
        result: Value = (low, high)
    else:
        result = _number(data, path)
    if lowest(result) < bounds[0] or highest(result) > bounds[1]:
        raise MoodError(path, f"must be {_bounds_text(bounds)}")
    return result


def _start(data: Any, path: str) -> int:
    number = _number(data, path)
    if not number.is_integer():
        raise MoodError(path, "must be a whole number of milliseconds")
    if not 0 <= number <= MAX_MOOD_MS:
        raise MoodError(path, f"must be {_bounds_text(DURATION)} ms")
    return int(number)


def _colour(data: Any, path: str) -> RGB:
    if isinstance(data, str):
        if data in MOOD_COLOURS:
            return MOOD_COLOURS[data]
        if re.fullmatch(r"#[0-9a-fA-F]{6}", data):
            return (int(data[1:3], 16), int(data[3:5], 16), int(data[5:7], 16))
        names = ", ".join(MOOD_COLOURS)
        raise MoodError(path, f"use #rrggbb, [r, g, b] or one of: {names}")
    if isinstance(data, list | tuple) and len(data) == 3:
        channels = []
        for index, channel in enumerate(data):
            if isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 255:
                raise MoodError(f"{path}[{index}]", "must be a whole number between 0 and 255")
            channels.append(channel)
        return (channels[0], channels[1], channels[2])
    raise MoodError(path, "use #rrggbb, [r, g, b] or a colour name")


def _choice(data: Any, path: str, allowed: Sequence[str]) -> str:
    if data not in allowed:
        raise MoodError(path, f"must be one of: {', '.join(allowed)}")
    return cast(str, data)


def _duration(data: Mapping[str, Any], path: str, zero_allowed: bool) -> Value:
    duration = _value(_require(data, "duration", path), _join(path, "duration"), DURATION)
    if not zero_allowed and lowest(duration) < 1:
        raise MoodError(_join(path, "duration"), "must be at least 1 ms for this clip")
    return duration


def _links(data: Mapping[str, Any], path: str) -> dict[str, Any]:
    """``id`` and ``after`` as given; ``start`` stays the gap until links are resolved."""
    links: dict[str, Any] = {}
    for key in ("id", "after"):
        if key in data:
            value = data[key]
            if not isinstance(value, str) or not CLIP_ID_PATTERN.fullmatch(value):
                raise MoodError(_join(path, key),
                                "use 1-30 lowercase letters, digits or underscores")
            links[key] = value
    if "after" in links:
        links["gap"] = _start(_require(data, "start", path), _join(path, "start"))
    return links


def _only_for(data: Mapping[str, Any], key: str, path: str, ok: bool, when: str) -> None:
    if key in data and not ok:
        raise MoodError(_join(path, key), f"only applies {when}; remove it")


# --- clips --------------------------------------------------------------------------------


def _motion_clip(data: Any, path: str) -> MotionClip:
    kind = cast(
        MotionKind,
        _choice(_require(_any_mapping(data, path), "type", path), _join(path, "type"),
                MOTION_KINDS),
    )
    data = _mapping(data, path, _CLIP_KEYS | _MOTION_KEYS[kind])
    return MotionClip(
        start=_start(_require(data, "start", path), _join(path, "start")),
        duration=_duration(data, path, zero_allowed=kind == "center_head"),
        kind=kind,
        turn=_value(data.get("turn", 0.0), _join(path, "turn"), TURN),
        speed=_value(data.get("speed", 0.0), _join(path, "speed"), SPEED),
        reverse=_bool(data.get("reverse", False), _join(path, "reverse")),
        power=_value(data.get("power", 0.0), _join(path, "power"), POWER),
        **_links(data, path),
    )


def _any_mapping(data: Any, path: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise MoodError(path, "must be an object")
    return data


def _main_clip(data: Any, path: str) -> MainClip:
    data = _mapping(data, path, _CLIP_KEYS | {"color", "transition", "from_color", "count"})
    _choice(_require(data, "type", path), _join(path, "type"), ("color",))
    transition = cast(
        MainTransition,
        _choice(data.get("transition", "none"), _join(path, "transition"), MAIN_TRANSITIONS),
    )
    _only_for(data, "count", path, transition in _COUNTED, "to flash and pulse")
    _only_for(data, "from_color", path, transition == "crossfade", "to crossfade")
    from_color = None
    if transition == "crossfade":
        from_color = _colour(_require(data, "from_color", path), _join(path, "from_color"))
    return MainClip(
        start=_start(_require(data, "start", path), _join(path, "start")),
        duration=_duration(data, path, zero_allowed=transition == "none"),
        color=_colour(_require(data, "color", path), _join(path, "color")),
        transition=transition,
        from_color=from_color,
        count=_value(data.get("count", 1.0), _join(path, "count"), COUNT),
        **_links(data, path),
    )


def _aim_clip(data: Any, path: str) -> AimClip:
    data = _mapping(data, path, _CLIP_KEYS | {"brightness", "transition", "count"})
    _choice(_require(data, "type", path), _join(path, "type"), ("level",))
    transition = cast(
        AimTransition,
        _choice(data.get("transition", "none"), _join(path, "transition"), AIM_TRANSITIONS),
    )
    _only_for(data, "count", path, transition in _COUNTED, "to flash and pulse")
    return AimClip(
        start=_start(_require(data, "start", path), _join(path, "start")),
        duration=_duration(data, path, zero_allowed=transition == "none"),
        brightness=_value(_require(data, "brightness", path), _join(path, "brightness"),
                          BRIGHTNESS),
        transition=transition,
        count=_value(data.get("count", 1.0), _join(path, "count"), COUNT),
        **_links(data, path),
    )


def _repeat(data: Any, path: str) -> RepeatSection:
    data = _mapping(data, path, frozenset({"from", "to", "count", "mirror"}))
    start = _start(_require(data, "from", path), _join(path, "from"))
    end = _start(_require(data, "to", path), _join(path, "to"))
    if end <= start:
        raise MoodError(_join(path, "to"), "must be after from")
    return RepeatSection(
        start=start,
        end=end,
        count=_value(_require(data, "count", path), _join(path, "count"), REPEAT_COUNT),
        mirror=_bool(data.get("mirror", False), _join(path, "mirror")),
    )


# --- structural rules ---------------------------------------------------------------------

TRACK_NAMES = ("motion", "main", "aim")


def _resolve_links(
    tracks: Mapping[str, tuple[Clip, ...]], path: str
) -> dict[str, tuple[Clip, ...]]:
    """Give every linked clip its earliest start: its anchor's earliest end plus the gap."""
    where: dict[str, tuple[str, int]] = {}
    for track in TRACK_NAMES:
        for index, clip in enumerate(tracks[track]):
            if clip.id is None:
                continue
            if clip.id in where:
                raise MoodError(f"{_join(path, track)}[{index}].id",
                                f"'{clip.id}' is already used by another clip; pick another")
            where[clip.id] = (track, index)
    resolved = {track: list(tracks[track]) for track in TRACK_NAMES}
    done: set[tuple[str, int]] = set()

    def resolve(track: str, index: int, chain: tuple[tuple[str, int], ...]) -> Clip:
        clip = resolved[track][index]
        if clip.after is None or (track, index) in done:
            return clip
        clip_path = f"{_join(path, track)}[{index}].after"
        if clip.after not in where:
            raise MoodError(clip_path, f"there is no clip called '{clip.after}' in this variant")
        anchor_at = where[clip.after]
        if anchor_at in chain or anchor_at == (track, index):
            first_track, first_index = chain[0] if chain else (track, index)
            raise MoodError(f"{_join(path, first_track)}[{first_index}].after",
                            "these clips follow each other in a loop; break one link")
        anchor = resolve(*anchor_at, (*chain, (track, index)))
        start = anchor.start + lowest(anchor.duration) + clip.gap
        if start > MAX_MOOD_MS:
            raise MoodError(clip_path, f"would start at {_plain(start)} ms; a mood ends by "
                                       f"{MAX_MOOD_MS} ms")
        resolved[track][index] = replace(clip, start=int(start))
        done.add((track, index))
        return resolved[track][index]

    for track in TRACK_NAMES:
        for index in range(len(resolved[track])):
            resolve(track, index, ())
    return {track: tuple(clips) for track, clips in resolved.items()}


def _check_track(clips: Sequence[Clip], path: str) -> None:
    """Clips in order and not overlapping, ending by 60 s at the latest.

    A drawn duration shifts every later clip on the track by its excess over the minimum
    (clips keep their order and gaps), so overlaps are checked at the minimum and the
    latest possible end includes those shifts.
    """
    previous_end = 0.0
    shift = 0.0
    for index, clip in enumerate(clips):
        clip_path = f"{path}[{index}]"
        if index and clip.start < previous_end:
            if clip.after is not None:
                raise MoodError(
                    f"{clip_path}.start",
                    f"starts at {clip.start} ms (after '{clip.after}') and overlaps the "
                    f"previous clip; make its gap at least "
                    f"{_plain(clip.gap + previous_end - clip.start)} ms",
                )
            raise MoodError(
                f"{clip_path}.start",
                f"overlaps the previous clip; start at {_plain(previous_end)} or later",
            )
        latest_end = clip.start + shift + highest(clip.duration)
        if latest_end > MAX_MOOD_MS:
            raise MoodError(
                f"{clip_path}.duration",
                f"can end at {_plain(latest_end)} ms; a mood ends by {MAX_MOOD_MS} ms",
            )
        previous_end = clip.start + lowest(clip.duration)
        shift += highest(clip.duration) - lowest(clip.duration)


def _section_of(variant: Variant, start: int) -> int | None:
    for index, section in enumerate(variant.repeats):
        if section.start <= start < section.end:
            return index
    return None


def _check_link_sections(variant: Variant, path: str) -> None:
    """A link stays inside one repeat section (or outside them all), so each pass's copy
    follows the same pass's anchor."""
    tracks: dict[str, tuple[Clip, ...]] = {
        "motion": variant.motion, "main": variant.main, "aim": variant.aim,
    }
    anchors = {clip.id: clip for clips in tracks.values() for clip in clips if clip.id}
    for track, clips in tracks.items():
        for index, clip in enumerate(clips):
            if clip.after is None:
                continue
            anchor = anchors[clip.after]
            if _section_of(variant, clip.start) != _section_of(variant, anchor.start):
                raise MoodError(
                    f"{_join(path, track)}[{index}].after",
                    f"'{clip.after}' and this clip must be in the same repeat section "
                    "(or both outside every section)",
                )


def _check_repeats(variant: Variant, path: str) -> None:
    clips: list[Clip] = [*variant.motion, *variant.main, *variant.aim]
    previous_end = 0
    for index, section in enumerate(variant.repeats):
        section_path = f"{path}.repeats[{index}]"
        if section.start < previous_end:
            raise MoodError(
                f"{section_path}.from",
                f"overlaps the previous section; start at {previous_end} or later",
            )
        previous_end = section.end
        for key, boundary in (("from", section.start), ("to", section.end)):
            for clip in clips:
                if clip.start < boundary < clip.start + lowest(clip.duration):
                    raise MoodError(
                        f"{section_path}.{key}",
                        f"cuts through a clip at {clip.start} ms; move it to a clip edge",
                    )


def _variant(data: Any, path: str) -> Variant:
    data = _mapping(data, path, frozenset({"motion", "main", "aim", "mirror", "repeats"}))
    tracks: dict[str, tuple[Any, ...]] = {}
    for track, build in (("motion", _motion_clip), ("main", _main_clip), ("aim", _aim_clip)):
        track_path = _join(path, track)
        items = _list(data.get(track, []), track_path, MAX_CLIPS, "clips per track")
        tracks[track] = tuple(build(item, f"{track_path}[{i}]") for i, item in enumerate(items))
    resolved = _resolve_links(tracks, path)
    for track in TRACK_NAMES:
        _check_track(resolved[track], _join(path, track))
    repeats_path = _join(path, "repeats")
    sections = _list(data.get("repeats", []), repeats_path, MAX_CLIPS, "repeat sections")
    # Resolving only replaces each clip's start, so every track keeps its own clip class.
    variant = Variant(
        motion=cast(tuple[MotionClip, ...], resolved["motion"]),
        main=cast(tuple[MainClip, ...], resolved["main"]),
        aim=cast(tuple[AimClip, ...], resolved["aim"]),
        mirror=_bool(data.get("mirror", False), _join(path, "mirror")),
        repeats=tuple(_repeat(item, f"{repeats_path}[{i}]") for i, item in enumerate(sections)),
    )
    _check_repeats(variant, path)
    _check_link_sections(variant, path)
    return variant


_MOOD_KEYS = frozenset({"schema", "name", "description", "tags", "floor_only", "variants"})


def parse_mood(data: Mapping[str, Any]) -> Mood:
    """Validate schema-1 mood JSON and build a :class:`Mood`; raises :class:`MoodError`."""
    data = _mapping(data, "", _MOOD_KEYS)
    if _require(data, "schema", "") != SCHEMA:
        raise MoodError("schema", f"must be {SCHEMA}")
    name = _require(data, "name", "")
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise MoodError("name", "use 1-40 lowercase letters, digits or underscores")
    description = _require(data, "description", "")
    if not isinstance(description, str) or not 1 <= len(description) <= MAX_DESCRIPTION_LENGTH:
        raise MoodError("description", f"must be 1-{MAX_DESCRIPTION_LENGTH} characters")
    tags = _list(data.get("tags", []), "tags", MAX_TAGS, "tags")
    for index, tag in enumerate(tags):
        if not isinstance(tag, str) or not 1 <= len(tag) <= MAX_TAG_LENGTH:
            raise MoodError(f"tags[{index}]", f"must be 1-{MAX_TAG_LENGTH} characters")
    variants = _list(_require(data, "variants", ""), "variants", MAX_VARIANTS, "variants")
    if not variants:
        raise MoodError("variants", "a mood needs at least one variant")
    return Mood(
        name=name,
        description=description,
        tags=tuple(tags),
        variants=tuple(_variant(item, f"variants[{i}]") for i, item in enumerate(variants)),
        floor_only=_bool(data.get("floor_only", False), "floor_only"),
    )


# --- output -------------------------------------------------------------------------------


def _plain(number: float) -> int | float:
    return int(number) if float(number).is_integer() else number


def _out(value: Value) -> int | float | dict[str, int | float]:
    if isinstance(value, tuple):
        return {"min": _plain(value[0]), "max": _plain(value[1])}
    return _plain(value)


def _timing(clip: Clip) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if clip.id is not None:
        out["id"] = clip.id
    if clip.after is not None:
        out["after"] = clip.after
    out["start"] = clip.gap if clip.after is not None else clip.start
    out["duration"] = _out(clip.duration)
    return out


def _motion_dict(clip: MotionClip) -> dict[str, Any]:
    out: dict[str, Any] = {**_timing(clip), "type": clip.kind}
    if clip.kind in ("roll", "turn"):
        out["turn"] = _out(clip.turn)
    if clip.kind == "roll":
        out["speed"] = _out(clip.speed)
        if clip.reverse:
            out["reverse"] = True
    if clip.kind == "wiggle":
        out["power"] = _out(clip.power)
    return out


def _main_dict(clip: MainClip) -> dict[str, Any]:
    out: dict[str, Any] = {**_timing(clip), "type": "color", "color": list(clip.color),
                           "transition": clip.transition}
    if clip.transition == "crossfade" and clip.from_color is not None:
        out["from_color"] = list(clip.from_color)
    if clip.transition in _COUNTED:
        out["count"] = _out(clip.count)
    return out


def _aim_dict(clip: AimClip) -> dict[str, Any]:
    out: dict[str, Any] = {**_timing(clip), "type": "level",
                           "brightness": _out(clip.brightness), "transition": clip.transition}
    if clip.transition in _COUNTED:
        out["count"] = _out(clip.count)
    return out


def mood_to_dict(mood: Mood) -> dict[str, Any]:
    """Schema-1 JSON for ``mood``; colours are written as ``[r, g, b]``."""
    return {
        "schema": SCHEMA,
        "name": mood.name,
        "description": mood.description,
        "tags": list(mood.tags),
        "floor_only": mood.floor_only,
        "variants": [
            {
                "motion": [_motion_dict(clip) for clip in variant.motion],
                "main": [_main_dict(clip) for clip in variant.main],
                "aim": [_aim_dict(clip) for clip in variant.aim],
                "mirror": variant.mirror,
                "repeats": [
                    {"from": s.start, "to": s.end, "count": _out(s.count), "mirror": s.mirror}
                    for s in variant.repeats
                ],
            }
            for variant in mood.variants
        ],
    }
