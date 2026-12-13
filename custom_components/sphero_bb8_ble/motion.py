"""Motion safety layer: the only path from the integration to BB-8's motors.

The pure core here decides what a requested movement is allowed to become in the
active mode. ``MotionController`` (below) is the thin async shell that sends it.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Protocol

from . import protocol
from .protocol import Command, CollisionReport, PowerReport, PowerState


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
    # Collisions at or above this magnitude abort the behaviour; None never aborts.
    # Any collision still cuts the current roll short.
    collision_abort_magnitude: float | None
    # Stretches the whole mood in time (all tracks together).
    movement_scale: float = 1.0


# Collision magnitudes use the accelerometer units BB-8 reports; detection is configured
# at 100 (protocol.configure_collision), so 2.5x that counts as a hard hit. Tune on hardware.
FLOOR_HARD_COLLISION = 250.0

LIMITS: Mapping[MovementMode, ModeLimits] = MappingProxyType(
    {
        MovementMode.TABLE_TOP: ModeLimits(30, 500, 15_000, 15.0, None, 0.0),
        MovementMode.FLOOR: ModeLimits(180, 2_000, 60_000, 300.0, 120, FLOOR_HARD_COLLISION),
        MovementMode.LIGHTS_ONLY: ModeLimits(0, 0, 60_000, 0.0, None, None),
    }
)

# What a user or agent may tune, per mode, and the hard bounds that keep it safe.
# Table top stays slow and short so BB-8 can't be driven off a table edge.
LIMIT_BOUNDS: Mapping[MovementMode, Mapping[str, tuple[float, float]]] = MappingProxyType(
    {
        MovementMode.TABLE_TOP: MappingProxyType({
            "speed_cap": (5, 102),  # up to 40% of full speed
            "max_roll_ms": (100, 1_500),
            "displacement_budget_cm": (5, 50),
            "movement_scale": (0.5, 4.0),
        }),
        MovementMode.FLOOR: MappingProxyType({
            "speed_cap": (20, 255),
            "max_roll_ms": (250, 4_000),
            "displacement_budget_cm": (50, 1_000),
            "movement_scale": (0.5, 4.0),
        }),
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


# --- Controller shell ------------------------------------------------------

_COLLISION_POLL_S = 0.05


class CollisionAbort(Exception):
    """A collision stopped a roll in a mode that aborts on collision."""


class MotionTransport(Protocol):
    power: PowerReport | None
    power_fresh: bool

    async def send(
        self,
        command: Command,
        *,
        want_reply: bool = False,
        connect: bool = True,
        urgent: bool = False,
    ) -> object: ...


class MotionController:
    """Sends movement only after applying the active mode's limits."""

    def __init__(
        self, transport: MotionTransport, sleep: Callable[[float], Awaitable[None]]
    ) -> None:
        self._transport = transport
        self._sleep = sleep
        self._tracker = DisplacementTracker()
        self._bumped = False  # cuts the current roll short
        self._active: RollPlan | None = None  # roll started by start_roll, not yet ended
        self._abort = False  # ends the behaviour at the next step
        self.selected_mode = MovementMode.TABLE_TOP
        self.heading = 0
        self._limits: dict[MovementMode, ModeLimits] = dict(LIMITS)

    def set_mode(self, mode: MovementMode) -> None:
        self.selected_mode = mode

    async def _send(self, command: Command, *, urgent: bool = False) -> None:
        # Motion never opens a session: callers connect first. After a drop these sends
        # are dropped, so a cancelled behaviour's final stop can't wake BB-8 again.
        await self._transport.send(command, connect=False, urgent=urgent)

    @property
    def effective_mode(self) -> MovementMode:
        return effective_mode(
            self.selected_mode, self._transport.power, self._transport.power_fresh
        )

    @property
    def limits(self) -> ModeLimits:
        return self._limits[self.effective_mode]

    def limits_for(self, mode: MovementMode) -> ModeLimits:
        return self._limits[mode]

    def set_limit(self, mode: MovementMode, name: str, value: float) -> None:
        """Tune one limit of a mode within LIMIT_BOUNDS. Raises ValueError otherwise."""
        bounds = LIMIT_BOUNDS.get(mode)
        if bounds is None or name not in bounds:
            raise ValueError(f"{name} can't be tuned for {mode} mode")
        low, high = bounds[name]
        if not low <= value <= high:
            raise ValueError(f"{name} for {mode} mode must be between {low} and {high}")
        current = self._limits[mode]
        if name == "speed_cap":
            current = replace(current, speed_cap=round(value))
        elif name == "max_roll_ms":
            current = replace(current, max_roll_ms=round(value))
        elif name == "displacement_budget_cm":
            current = replace(current, displacement_budget_cm=float(value))
        else:
            current = replace(current, movement_scale=float(value))
        self._limits[mode] = current

    def begin_behaviour(self) -> None:
        self._tracker.reset()
        self._active = None
        self._bumped = self._abort = False

    def reset_session(self) -> None:
        """Forget per-connection state: BB-8's heading frame restarts with a new session."""
        self.heading = 0
        self._active = None
        self._bumped = self._abort = False

    def notify_collision(self, report: CollisionReport) -> None:
        self._bumped = True
        threshold = self.limits.collision_abort_magnitude
        if threshold is not None and report.magnitude >= threshold:
            self._abort = True

    def check_collision(self) -> None:
        """Raise CollisionAbort if a collision since the behaviour began calls for it."""
        if self._abort:
            raise CollisionAbort

    async def _hold(self, ms: int) -> int:
        """Wait ``ms``, returning early on a collision; returns the time spent."""
        remaining = ms / 1000
        spent = 0.0
        while remaining > 0 and not (self._bumped or self._abort):
            step = min(_COLLISION_POLL_S, remaining)
            await self._sleep(step)
            remaining -= step
            spent += step
        return round(spent * 1000)

    async def roll(self, speed: int, heading: int, ms: int) -> bool:
        """Roll for ``ms`` then stop. False if the active mode refuses it."""
        limits = self.limits
        plan = plan_roll(limits, self._tracker, speed, heading, ms)
        if plan is None:
            return False
        self._bumped = False
        await self._send(protocol.roll(plan.speed, plan.heading))
        self.heading = plan.heading
        try:
            spent = await self._hold(plan.ms)
        finally:
            if plan.speed > 0:
                await self._send(protocol.stop(plan.heading))
        self._tracker.commit(plan.speed, plan.heading, spent)
        self.check_collision()
        return True

    async def start_roll(self, speed: int, heading: int, ms: int) -> bool:
        """Start a roll without waiting; the caller ends it with :meth:`end_roll`.

        ``ms`` is how long the caller means to roll: the mode's limits are applied to it,
        and :attr:`roll_ms` says how long the roll may actually last. False if refused.
        """
        plan = plan_roll(self.limits, self._tracker, speed, heading, ms)
        if plan is None:
            return False
        self._bumped = False
        await self._send(protocol.roll(plan.speed, plan.heading))
        self.heading = plan.heading
        self._active = plan if plan.speed > 0 else None
        return True

    @property
    def roll_ms(self) -> int | None:
        """The longest the active roll may last, or None if no roll is active."""
        return None if self._active is None else self._active.ms

    async def end_roll(self, spent_ms: int, *, stop: bool = True) -> None:
        """End the active roll after ``spent_ms`` and count its distance.

        ``stop=False`` when the next motion command replaces the roll straight away.
        """
        active, self._active = self._active, None
        if stop:
            await self._send(protocol.stop(self.heading))
        if active is not None:
            self._tracker.commit(active.speed, active.heading, max(0, min(spent_ms, active.ms)))

    async def turn_to(self, heading: int) -> bool:
        """Turn in place to ``heading`` and hold it; False in Lights only."""
        if self.limits.max_roll_ms <= 0:
            return False
        self.heading = heading % 360
        await self._send(protocol.roll(0, self.heading))
        return True

    async def raw(self, left: int, right: int) -> bool:
        """Drive the motors directly (Floor only), capped at the mode's raw power."""
        cap = self.limits.raw_motor_power_cap
        if cap is None:
            return False
        await self._send(protocol.raw_motors(max(-cap, min(cap, left)), max(-cap, min(cap, right))))
        return True

    async def stabilise(self) -> None:
        """Switch self-balancing back on (raw motor commands switch it off)."""
        await self._send(protocol.set_stabilisation(True))

    async def level(self) -> bool:
        return await self.center_head()

    @property
    def bumped(self) -> bool:
        """A collision happened since the last roll started or :meth:`clear_bump`."""
        return self._bumped

    def clear_bump(self) -> None:
        self._bumped = False

    async def turn(self, heading: int, ms: int) -> bool:
        """Turn in place to ``heading`` and hold for ``ms``."""
        return await self.roll(0, heading, ms)

    async def wiggle(self, power_fraction: float, ms: int) -> bool:
        """Pivot left then right on the raw motors (Floor only), then stop."""
        cap = self.limits.raw_motor_power_cap
        if cap is None:
            return False
        power = max(0, min(cap, round(power_fraction * cap)))
        half = max(0, min(ms, self.limits.max_roll_ms)) // 2
        try:
            await self._send(protocol.raw_motors(-power, power))
            await self._sleep(half / 1000)
            await self._send(protocol.raw_motors(power, -power))
            await self._sleep(half / 1000)
        finally:
            await self._send(protocol.stop(self.heading))
            # Raw motor commands switch self-balancing off; switch it back on.
            await self._send(protocol.set_stabilisation(True))
        return True

    async def center_head(self) -> bool:
        if self.effective_mode is MovementMode.LIGHTS_ONLY:
            return False
        await self._send(protocol.self_level())
        return True

    async def set_heading_zero(self) -> None:
        """Adopt the current orientation as heading 0 (unverified on BB-8)."""
        await self._send(protocol.set_heading(0))
        self.heading = 0

    async def stop(self) -> None:
        """Always allowed, in every mode; keeps BB-8 facing its current heading."""
        await self._send(protocol.stop(self.heading), urgent=True)
