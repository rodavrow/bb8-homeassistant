"""Run one behaviour at a time; every movement goes through MotionController.

The engine design (one script at a time, manual commands cancel it) follows the
script executor in Stephen Cross's bb8-esphome (MIT).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from ..lights import RGB, LightController
from ..motion import CollisionAbort, MotionController, MovementMode
from .steps import (
    INTENSITY_FACTOR,
    Aim,
    Behaviour,
    CenterHead,
    Choose,
    Intensity,
    Light,
    Repeat,
    Roll,
    Step,
    Stop,
    Wait,
    Wiggle,
    colour,
    resolve,
)

_LOGGER = logging.getLogger(__name__)

FADE_STEP_MS = 60
TABLE_TOP_WIGGLE_DEGREES = 30
GESTURE_LIMIT_DEGREES = 90

State = Literal["idle", "running", "finished", "cancelled", "failed"]


def _scaled_turn(turn: float, factor: float) -> float:
    """Intensity enlarges gestures (up to 90 degrees); larger offsets are directions."""
    if abs(turn) > GESTURE_LIMIT_DEGREES:
        return turn
    return max(-GESTURE_LIMIT_DEGREES, min(GESTURE_LIMIT_DEGREES, turn * factor))


@dataclass(frozen=True, slots=True)
class BehaviourStatus:
    state: State
    behaviour: str | None
    detail: str | None


IDLE = BehaviourStatus("idle", None, None)


class _TimeLimit(Exception):
    pass


@dataclass(slots=True)
class _Run:
    behaviour: Behaviour
    factor: float
    rng: random.Random
    base_heading: int
    deadline: float
    color_override: RGB | None
    # Decided once: power arriving mid-run must not start motion part-way (spec 6.4).
    motion_allowed: bool
    shown: RGB = (0, 0, 0)


class BehaviourEngine:
    def __init__(
        self,
        motion: MotionController,
        lights: LightController,
        *,
        sleep: Callable[[float], Awaitable[None]],
        clock: Callable[[], float],
        rng_factory: Callable[[], random.Random],
        on_status: Callable[[BehaviourStatus], None],
    ) -> None:
        self._motion = motion
        self._lights = lights
        self._sleep = sleep
        self._clock = clock
        self._rng_factory = rng_factory
        self._on_status = on_status
        self._task: asyncio.Task[None] | None = None
        # Serialises start/cancel so overlapping calls can't orphan an untracked run.
        self._control = asyncio.Lock()
        self.status = IDLE
        self.refusals = 0

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _publish(self, status: BehaviourStatus) -> None:
        self.status = status
        self._on_status(status)

    async def start(
        self,
        behaviour: Behaviour,
        intensity: Intensity,
        color_override: RGB | None = None,
    ) -> None:
        """Start ``behaviour``, cancelling any running one; returns once it runs."""
        async with self._control:
            if self.running:
                await self._cancel(state="cancelled", detail="superseded", restore=False)
                await self._motion.stop()
            self._launch(behaviour, intensity, color_override)

    def _launch(
        self, behaviour: Behaviour, intensity: Intensity, color_override: RGB | None
    ) -> None:
        self._motion.begin_behaviour()
        run = _Run(
            behaviour=behaviour,
            factor=INTENSITY_FACTOR[intensity],
            rng=self._rng_factory(),
            base_heading=self._motion.heading,
            deadline=self._clock() + self._motion.limits.max_behaviour_ms / 1000,
            color_override=color_override,
            motion_allowed=self._motion.effective_mode is not MovementMode.LIGHTS_ONLY,
            shown=self._lights.shown,
        )
        self.refusals = 0
        self._publish(BehaviourStatus("running", behaviour.name, None))
        self._task = asyncio.create_task(self._execute(run), name=f"bb8 {behaviour.name}")

    def report_failure(self, behaviour: str, detail: str) -> None:
        """Record a behaviour that could not start (for example, BB-8 unreachable)."""
        self._publish(BehaviourStatus("failed", behaviour, detail))

    async def wait(self) -> None:
        """Wait for the running behaviour, if any, to end."""
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def cancel(
        self,
        *,
        state: Literal["cancelled", "failed"] = "cancelled",
        detail: str | None = None,
        restore: bool = True,
    ) -> None:
        """Stop the running behaviour. ``restore`` stops motion and restores lights."""
        async with self._control:
            await self._cancel(state=state, detail=detail, restore=restore)

    async def _cancel(
        self, *, state: Literal["cancelled", "failed"], detail: str | None, restore: bool
    ) -> None:
        task = self._task
        if task is None or task.done():
            return
        name = self.status.behaviour
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        self._publish(BehaviourStatus(state, name, detail))
        if restore:
            await self._motion.stop()
            await self._lights.restore()

    async def _execute(self, run: _Run) -> None:
        name = run.behaviour.name
        try:
            await self._steps(run.behaviour.steps, run, sign=1)
        except _TimeLimit:
            await self._finish(BehaviourStatus("finished", name, "time limit"))
        except CollisionAbort:
            await self._finish(BehaviourStatus("failed", name, "collision"))
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - any send failure ends the run cleanly
            _LOGGER.warning("Behaviour %s failed: %s", name, err)
            # The link is likely gone; sending stop/restore would only reconnect.
            self._publish(BehaviourStatus("failed", name, str(err) or type(err).__name__))
        else:
            await self._finish(BehaviourStatus("finished", name, None))

    async def _finish(self, status: BehaviourStatus) -> None:
        self._publish(status)
        try:
            await self._motion.stop()
            await self._lights.restore()
        except Exception as err:  # noqa: BLE001 - status already reported
            _LOGGER.warning("Could not restore BB-8 after %s: %s", status.behaviour, err)

    async def _steps(self, steps: Sequence[Step], run: _Run, sign: int) -> None:
        for step in steps:
            if self._clock() >= run.deadline:
                raise _TimeLimit
            await self._step(step, run, sign)
            self._motion.check_collision()

    async def _wait_ms(self, ms: float) -> None:
        await self._sleep(max(0.0, ms) / 1000)

    async def _step(self, step: Step, run: _Run, sign: int) -> None:
        lights_only = (
            not run.motion_allowed or self._motion.effective_mode is MovementMode.LIGHTS_ONLY
        )
        match step:
            case Roll(turn=turn, speed=speed, ms=ms, reverse=reverse):
                duration = round(resolve(ms, run.rng))
                offset = round(_scaled_turn(resolve(turn, run.rng), run.factor)) * sign
                fraction = min(1.0, resolve(speed, run.rng) * run.factor)
                if lights_only:
                    await self._wait_ms(duration)
                    return
                heading = (run.base_heading + offset + (180 if reverse else 0)) % 360
                limits = self._motion.limits
                roll_speed = round(fraction * limits.speed_cap)
                if roll_speed > 0:
                    duration = round(duration * limits.movement_scale)
                if not await self._motion.roll(roll_speed, heading, duration):
                    self.refusals += 1
                    await self._wait_ms(duration)
            case Wiggle(power=power, ms=ms):
                await self._wiggle(resolve(power, run.rng) * run.factor, round(resolve(ms, run.rng)),
                                   run, sign, lights_only)
            case Stop():
                if not lights_only:
                    await self._motion.stop()
            case Light(color=value, fade_ms=fade_ms):
                target = colour(value)
                if run.color_override is not None:
                    target, run.color_override = run.color_override, None
                await self._fade(run, target, resolve(fade_ms, run.rng))
            case Aim(brightness=brightness):
                await self._lights.show_aim(max(0, min(255, round(resolve(brightness, run.rng)))))
            case CenterHead():
                if not lights_only:
                    await self._motion.center_head()
            case Wait(ms=ms):
                await self._wait_ms(resolve(ms, run.rng))
            case Repeat(count=count, steps=body, mirror=mirror):
                times = max(1, round(resolve(count, run.rng) * run.factor))
                block_sign = sign * (run.rng.choice((1, -1)) if mirror else 1)
                for _ in range(times):
                    await self._steps(body, run, block_sign)
            case Choose(options=options):
                await self._steps(run.rng.choice(options), run, sign)

    async def _wiggle(
        self, power: float, ms: int, run: _Run, sign: int, lights_only: bool
    ) -> None:
        if lights_only:
            await self._wait_ms(ms)
            return
        if await self._motion.wiggle(min(1.0, power), ms):
            return
        angle = round(min(1.0, power) * TABLE_TOP_WIGGLE_DEGREES) * sign
        for offset in (angle, -angle):
            await self._motion.turn((run.base_heading + offset) % 360, ms // 2)
        await self._motion.turn(run.base_heading, 0)

    async def _fade(self, run: _Run, target: RGB, fade_ms: float) -> None:
        steps = int(fade_ms // FADE_STEP_MS)
        start = run.shown
        for index in range(1, steps):
            mix = index / steps
            await self._lights.show(
                tuple(round(a + (b - a) * mix) for a, b in zip(start, target))  # type: ignore[arg-type]
            )
            await self._wait_ms(FADE_STEP_MS)
        await self._lights.show(target)
        run.shown = target
        if steps:
            await self._wait_ms(FADE_STEP_MS)
