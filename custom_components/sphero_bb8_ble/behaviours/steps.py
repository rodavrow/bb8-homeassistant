"""Behaviour step model: data, not code, so behaviours stay reviewable and safe.

Numbers may be a fixed value or an inclusive ``(low, high)`` range drawn per run,
which keeps repeated behaviours from looking identical. The step vocabulary is
adapted from the motion-script design in Stephen Cross's bb8-esphome (MIT).
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

Num = int | float | tuple[float, float]
RGB = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Roll:
    """Roll towards ``turn`` degrees from the starting heading.

    ``speed`` is a fraction of the active mode's speed cap; 0 turns in place.
    ``reverse`` adds an unscaled 180 degrees, so out-and-back pairs return home
    whatever the intensity.
    """

    turn: Num
    speed: Num
    ms: Num
    reverse: bool = False


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class Wiggle:
    """Pivot on the spot with the raw motors (Floor); small turns elsewhere."""

    power: Num
    ms: Num


@dataclass(frozen=True, slots=True)
class Light:
    color: str | RGB
    fade_ms: Num = 0


@dataclass(frozen=True, slots=True)
class Aim:
    brightness: Num


@dataclass(frozen=True, slots=True)
class CenterHead:
    pass


@dataclass(frozen=True, slots=True)
class Wait:
    ms: Num


@dataclass(frozen=True, slots=True)
class Repeat:
    """Repeat ``steps``; with ``mirror`` the block's turns flip sign at random."""

    count: Num
    steps: tuple[Step, ...]
    mirror: bool = False


@dataclass(frozen=True, slots=True)
class Choose:
    """Run one of ``options``, picked at random."""

    options: tuple[tuple[Step, ...], ...]


Step = Roll | Stop | Wiggle | Light | Aim | CenterHead | Wait | Repeat | Choose


@dataclass(frozen=True, slots=True)
class Behaviour:
    name: str
    description: str
    tags: tuple[str, ...]
    steps: tuple[Step, ...]
    floor_only: bool = False


class Intensity(StrEnum):
    SUBTLE = "subtle"
    NORMAL = "normal"
    BIG = "big"


INTENSITY_FACTOR: Mapping[Intensity, float] = MappingProxyType(
    {Intensity.SUBTLE: 0.6, Intensity.NORMAL: 1.0, Intensity.BIG: 1.3}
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


def resolve(value: Num, rng: random.Random) -> float:
    """A fixed number, or a uniform draw from an inclusive range."""
    if isinstance(value, tuple):
        return rng.uniform(value[0], value[1])
    return float(value)


def colour(value: str | RGB) -> RGB:
    if isinstance(value, str):
        return MOOD_COLOURS[value]
    return value


def _bounds(value: Num) -> tuple[float, float]:
    if isinstance(value, tuple):
        if len(value) != 2 or value[0] > value[1]:
            raise ValueError(f"range must be (low, high), got {value!r}")
        return float(value[0]), float(value[1])
    return float(value), float(value)


def _check(name: str, value: Num, low: float, high: float) -> None:
    lowest, highest = _bounds(value)
    if lowest < low or highest > high:
        raise ValueError(f"{name} must be within {low}..{high}, got {value!r}")


def _validate_steps(items: Iterable[Step]) -> None:
    for step in items:
        match step:
            case Roll(turn=turn, speed=speed, ms=ms):
                _check("turn", turn, -360, 360)
                _check("speed", speed, 0, 1)
                _check("ms", ms, 0, 10_000)
            case Wiggle(power=power, ms=ms):
                _check("power", power, 0, 1)
                _check("ms", ms, 0, 10_000)
            case Light(color=value, fade_ms=fade_ms):
                if isinstance(value, str):
                    if value not in MOOD_COLOURS:
                        raise ValueError(f"unknown colour {value!r}")
                elif len(value) != 3 or not all(0 <= c <= 255 for c in value):
                    raise ValueError(f"colour must be three bytes, got {value!r}")
                _check("fade_ms", fade_ms, 0, 10_000)
            case Aim(brightness=brightness):
                _check("brightness", brightness, 0, 255)
            case Wait(ms=ms):
                _check("ms", ms, 0, 60_000)
            case Repeat(count=count, steps=body):
                _check("count", count, 1, 100)
                _validate_steps(body)
            case Choose(options=options):
                if not options:
                    raise ValueError("choose needs at least one option")
                for option in options:
                    _validate_steps(option)
            case Stop() | CenterHead():
                pass


def validate(behaviour: Behaviour) -> None:
    """Raise ValueError if any step is malformed or out of range."""
    if not behaviour.name or not behaviour.description:
        raise ValueError("behaviour needs a name and a description")
    _validate_steps(behaviour.steps)
