"""Motion safety layer: the only path from the integration to BB-8's motors.

The pure core here decides what a requested movement is allowed to become in the
active mode. ``MotionController`` (below) is the thin async shell that sends it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from .protocol import PowerReport, PowerState


class MovementMode(StrEnum):
    TABLE_TOP = "table_top"
    FLOOR = "floor"
    LIGHTS_ONLY = "lights_only"


@dataclass(frozen=True, slots=True)
class ModeLimits:
    speed_cap: int
    max_roll_ms: int
    max_behaviour_ms: int
    displacement_budget_cm: float
    raw_motor_power_cap: int | None
    abort_on_collision: bool


LIMITS: Mapping[MovementMode, ModeLimits] = MappingProxyType(
    {
        MovementMode.TABLE_TOP: ModeLimits(30, 500, 15_000, 15.0, None, True),
        MovementMode.FLOOR: ModeLimits(180, 2_000, 60_000, 300.0, 120, False),
        MovementMode.LIGHTS_ONLY: ModeLimits(0, 0, 60_000, 0.0, None, True),
    }
)

# Sphero rates BB-8's top speed at about 2 m/s (4.5 mph), roughly 0.78 cm/s per
# speed unit. Rounded up and treated as linear, so low speeds (which barely move
# the ball) are over-estimated and the displacement budget errs towards refusing.
CM_PER_SPEED_UNIT_SECOND = 0.8


@dataclass(frozen=True, slots=True)
class RollPlan:
    speed: int
    heading: int
    ms: int


class DisplacementTracker:
    """Open-loop estimate of how far BB-8 has moved since the last reset."""

    def __init__(self) -> None:
        self._x = 0.0
        self._y = 0.0

    def reset(self) -> None:
        self._x = 0.0
        self._y = 0.0

    @staticmethod
    def _step(speed: int, heading: int, ms: int) -> tuple[float, float]:
        distance = speed * CM_PER_SPEED_UNIT_SECOND * ms / 1000
        radians = math.radians(heading)
        return distance * math.sin(radians), distance * math.cos(radians)

    def distance_after(self, speed: int, heading: int, ms: int) -> float:
        dx, dy = self._step(speed, heading, ms)
        return math.hypot(self._x + dx, self._y + dy)

    def commit(self, speed: int, heading: int, ms: int) -> None:
        dx, dy = self._step(speed, heading, ms)
        self._x += dx
        self._y += dy

    @property
    def distance(self) -> float:
        return math.hypot(self._x, self._y)


def plan_roll(
    limits: ModeLimits, tracker: DisplacementTracker, speed: int, heading: int, ms: int
) -> RollPlan | None:
    """Clamp a roll to the mode's limits, or refuse it (None).

    Turning in place (speed 0) is allowed in every mode that allows motion.
    A moving roll is refused if it would leave the displacement budget.
    """
    if limits.max_roll_ms <= 0:
        return None
    clamped = RollPlan(
        speed=max(0, min(speed, limits.speed_cap)),
        heading=heading % 360,
        ms=max(0, min(ms, limits.max_roll_ms)),
    )
    if clamped.speed == 0:
        return clamped
    distance = tracker.distance_after(clamped.speed, clamped.heading, clamped.ms)
    if distance > limits.displacement_budget_cm:
        return None
    return clamped


def effective_mode(
    selected: MovementMode, power: PowerReport | None, power_fresh: bool
) -> MovementMode:
    """Lights only unless a fresh power report says BB-8 is off its charger."""
    if not power_fresh or power is None or power.state is PowerState.CHARGING:
        return MovementMode.LIGHTS_ONLY
    return selected
