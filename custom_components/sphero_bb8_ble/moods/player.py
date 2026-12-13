"""Play a mood on the real BB-8: the same scheduled queue the preview simulates.

Keeps the 0.1.0 engine's rules: one run at a time (start and cancel serialised), whether
motion is allowed is decided at start, cleanup sends never reconnect, and the user's lights
are restored at the end. Limits are applied at compile time and again by MotionController.
The one-run-at-a-time design (manual commands cancel it) follows the script executor in
Stephen Cross's bb8-esphome (MIT); the timelines grew out of its motion-script design.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from ..lights import LightController
from ..motion import CollisionAbort, MotionController, MovementMode
from .compile import Intensity, Plan, compile_mood
from .model import RGB, Mood
from .schedule import CONTINUE_WITHIN_MS, Op, Sent, expand, schedule

_LOGGER = logging.getLogger(__name__)

POLL_S = 0.05
RUNTIME_CUT = "cut by run-time limit"

State = Literal["idle", "running", "finished", "cancelled", "failed"]


@dataclass(frozen=True, slots=True)
class BehaviourStatus:
    state: State
    behaviour: str | None
    detail: str | None


IDLE = BehaviourStatus("idle", None, None)


@dataclass(slots=True)
class _Run:
    name: str
    plan: Plan
    sent: Sequence[Sent]
    base_heading: int
    started: float
    # How long each roll (by index in ``sent``) is scheduled to last.
    roll_ms: dict[int, int] = field(default_factory=dict)
    roll_started: float | None = None
    # Set when the motion layer allows less than the scheduled roll (mode changed mid-run).
    roll_deadline: float | None = None


def _roll_lengths(sent: Sequence[Sent], duration_ms: int) -> dict[int, int]:
    lengths: dict[int, int] = {}
    for index, item in enumerate(sent):
        if item.op.kind != "roll":
            continue
        following = next(
            (later.at for later in sent[index + 1:] if later.op.track == "motion"), duration_ms
        )
        lengths[index] = max(0, following - item.at)
    return lengths


class MoodPlayer:
    def __init__(
        self,
        motion: MotionController,
        lights: LightController,
        *,
        sleep: Callable[[float], Awaitable[None]],
        clock: Callable[[], float],
        on_status: Callable[[BehaviourStatus], None],
        seed_factory: Callable[[], int],
    ) -> None:
        self._motion = motion
        self._lights = lights
        self._sleep = sleep
        self._clock = clock
        self._on_status = on_status
        self._seed_factory = seed_factory
        self._task: asyncio.Task[None] | None = None
        # Serialises start/cancel so overlapping calls can't orphan an untracked run.
        self._control = asyncio.Lock()
        self.status = IDLE
        self.refusals = 0
        self.last_plan: Plan | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _publish(self, status: BehaviourStatus) -> None:
        self.status = status
        self._on_status(status)

    async def start(
        self,
        mood: Mood,
        intensity: Intensity,
        color: RGB | None = None,
        seed: int | None = None,
        variant: int | None = None,
    ) -> None:
        """Start ``mood``, cancelling any running one; returns once it runs.

        Raises MoodError for a variant the mood doesn't have.
        """
        async with self._control:
            if self.running:
                await self._cancel(state="cancelled", detail="superseded", restore=False)
                await self._motion.stop()
            self._launch(mood, intensity, color, seed, variant)

    def _launch(
        self,
        mood: Mood,
        intensity: Intensity,
        color: RGB | None,
        seed: int | None,
        variant: int | None,
    ) -> None:
        plan = compile_mood(
            mood,
            limits=self._motion.limits,
            mode=self._motion.effective_mode,
            intensity=intensity,
            seed=self._seed_factory() if seed is None else seed,
            variant=variant,
            color=color,
        )
        sent = schedule(expand(plan, start_rgb=self._lights.shown, start_aim=self._lights.aim))
        self._motion.begin_behaviour()
        run = _Run(
            name=mood.name,
            plan=plan,
            sent=sent,
            base_heading=self._motion.heading,
            started=self._clock(),
            roll_ms=_roll_lengths(sent, plan.duration_ms),
        )
        self.last_plan = plan
        self.refusals = 0
        self._publish(BehaviourStatus("running", mood.name, None))
        self._task = asyncio.create_task(self._execute(run), name=f"bb8 {mood.name}")

    def report_failure(self, behaviour: str, detail: str) -> None:
        """Record a mood that could not start (for example, BB-8 unreachable)."""
        self._publish(BehaviourStatus("failed", behaviour, detail))

    async def wait(self) -> None:
        """Wait for the running mood, if any, to end."""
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
        """Stop the running mood. ``restore`` stops motion and restores lights."""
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
        try:
            for index, item in enumerate(run.sent):
                await self._until(run, run.started + item.at / 1000)
                await self._dispatch(run, index, item.op)
                self._motion.check_collision()
            await self._until(run, run.started + run.plan.duration_ms / 1000)
        except CollisionAbort:
            await self._finish(BehaviourStatus("failed", run.name, "collision"))
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - any send failure ends the run cleanly
            _LOGGER.warning("Mood %s failed: %s", run.name, err)
            # The link is likely gone; sending stop/restore would only reconnect.
            self._publish(BehaviourStatus("failed", run.name, str(err) or type(err).__name__))
        else:
            await self._finish(BehaviourStatus("finished", run.name, self._detail(run)))

    def _detail(self, run: _Run) -> str | None:
        if self.refusals:
            return f"refused: {self.refusals} move(s) outside the movement limits"
        if any(warning.message == RUNTIME_CUT for warning in run.plan.warnings):
            return "time limit"
        return None

    async def _finish(self, status: BehaviourStatus) -> None:
        self._publish(status)
        try:
            await self._motion.stop()
            await self._lights.restore()
        except Exception as err:  # noqa: BLE001 - status already reported
            _LOGGER.warning("Could not restore BB-8 after %s: %s", status.behaviour, err)

    async def _until(self, run: _Run, target: float) -> None:
        """Wait for ``target``, ending the active roll early on a bump or its limit."""
        while True:
            self._motion.check_collision()
            now = self._clock()
            if run.roll_started is not None and (
                self._motion.bumped
                or (run.roll_deadline is not None and now >= run.roll_deadline)
            ):
                await self._end_roll(run, stop=True)
            elif self._motion.bumped:
                self._motion.clear_bump()
            remaining = target - now
            if remaining <= 0:
                return
            step = min(POLL_S, remaining)
            if run.roll_deadline is not None:
                step = min(step, max(0.0, run.roll_deadline - now))
            await self._sleep(step)

    async def _end_roll(self, run: _Run, *, stop: bool) -> None:
        spent = 0
        if run.roll_started is not None:
            spent = round((self._clock() - run.roll_started) * 1000)
        run.roll_started = run.roll_deadline = None
        await self._motion.end_roll(spent, stop=stop)

    def _lights_only(self) -> bool:
        return self._motion.effective_mode is MovementMode.LIGHTS_ONLY

    async def _dispatch(self, run: _Run, index: int, op: Op) -> None:
        heading = (run.base_heading + op.heading) % 360
        if op.kind == "rgb":
            await self._lights.show(op.rgb)
        elif op.kind == "aim":
            await self._lights.show_aim(op.level)
        elif op.kind == "stop":
            await self._end_roll(run, stop=True)
        elif op.kind == "stabilise":
            await self._motion.stabilise()
        elif self._lights_only():
            return
        elif op.kind == "roll":
            await self._start_roll(run, index, op.speed, heading)
        elif op.kind == "turn":
            if run.roll_started is not None:
                await self._end_roll(run, stop=False)
            await self._motion.turn_to(heading)
        elif op.kind == "raw":
            if not await self._motion.raw(op.left, op.right):
                self.refusals += 1
        else:
            await self._motion.level()

    async def _start_roll(self, run: _Run, index: int, speed: int, heading: int) -> None:
        if run.roll_started is not None:
            await self._end_roll(run, stop=False)
        scheduled = run.roll_ms[index]
        if not await self._motion.start_roll(speed, heading, scheduled):
            self.refusals += 1
            return
        allowed = self._motion.roll_ms
        if allowed is None:  # the mode cut the speed to 0: BB-8 just turned
            return
        run.roll_started = self._clock()
        # Always end the roll by its planned end (plus the margin in which a following roll
        # takes over), however far behind the command queue has fallen.
        limit = allowed if allowed < scheduled else scheduled + CONTINUE_WITHIN_MS
        run.roll_deadline = run.roll_started + limit / 1000
