"""One facade over the connection, motion, lights and behaviour engine.

Every Home Assistant entity and service goes through BB8Controller, so manual
commands always cancel a running behaviour and movement always passes the
motion safety layer.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Coroutine
from time import monotonic
from typing import Any, Literal

from .api import BB8Api, BB8Error
from .behaviours.engine import BehaviourEngine, BehaviourStatus
from .behaviours.library import BEHAVIOURS, BY_NAME
from .behaviours.steps import Behaviour, Choose, Intensity, Repeat, Roll, Step, Wiggle
from .const import POWER_WAIT_S
from .lights import RGB, LightController
from .motion import MotionController, MovementMode
from .protocol import CollisionReport

_LOGGER = logging.getLogger(__name__)

EventKind = Literal["behaviour", "collision", "state"]  # "state": refresh entities only
Listener = Callable[[EventKind, dict[str, Any]], None]

_POWER_POLL_STEP_S = 0.05

MODE_LABELS = {
    MovementMode.TABLE_TOP: "Table top",
    MovementMode.FLOOR: "Floor",
    MovementMode.LIGHTS_ONLY: "Lights only",
}


def _moves(steps: tuple[Step, ...]) -> bool:
    for step in steps:
        if isinstance(step, (Roll, Wiggle)):
            return True
        if isinstance(step, Repeat) and _moves(step.steps):
            return True
        if isinstance(step, Choose) and any(_moves(option) for option in step.options):
            return True
    return False


class BB8Controller:
    def __init__(
        self,
        api: BB8Api,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = monotonic,
        rng_factory: Callable[[], random.Random] = random.Random,
        experimental: bool = False,
    ) -> None:
        self.api = api
        self.experimental = experimental
        self._sleep = sleep
        self._clock = clock
        self._listener: Listener | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self.motion = MotionController(api, sleep)
        self.lights = LightController(api)
        self.engine = BehaviourEngine(
            self.motion,
            self.lights,
            sleep=sleep,
            clock=clock,
            rng_factory=rng_factory,
            on_status=self._on_status,
        )
        self._unsubscribe = [
            api.add_disconnect_listener(self._on_disconnect),
            api.add_collision_listener(self._on_collision),
        ]

    # --- events ------------------------------------------------------------

    def set_listener(self, listener: Listener | None) -> None:
        self._listener = listener

    def _emit(self, kind: EventKind, payload: dict[str, Any]) -> None:
        if self._listener is not None:
            self._listener(kind, payload)

    def _on_status(self, status: BehaviourStatus) -> None:
        self._emit(
            "behaviour",
            {"behaviour": status.behaviour, "state": status.state, "detail": status.detail},
        )

    def _on_collision(self, report: CollisionReport) -> None:
        self.motion.notify_collision(report)
        self._emit("collision", {"magnitude": report.magnitude, "speed": report.speed})

    def _on_disconnect(self) -> None:
        # Fail safe: a new session always starts in Table top mode.
        self.motion.set_mode(MovementMode.TABLE_TOP)
        self.motion.reset_session()
        if self.engine.running:
            self._spawn(
                self.engine.cancel(state="failed", detail="disconnected", restore=False)
            )
        self._emit("state", {})

    def _spawn(self, coro: Coroutine[Any, Any, Any]) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def async_wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    @property
    def status(self) -> BehaviourStatus:
        return self.engine.status

    # --- behaviours --------------------------------------------------------

    def list_behaviours(self) -> list[dict[str, Any]]:
        floor = self.motion.selected_mode is MovementMode.FLOOR
        return [
            {
                "name": item.name,
                "description": item.description,
                "tags": list(item.tags),
                "moves": _moves(item.steps),
                "floor_only": item.floor_only,
            }
            for item in BEHAVIOURS
            if floor or not item.floor_only
        ]

    def _behaviour(self, name: str) -> Behaviour:
        behaviour = BY_NAME.get(name)
        if behaviour is None:
            raise BB8Error(
                f"Unknown behaviour '{name}'. Call list_behaviours to see the options."
            )
        selected = self.motion.selected_mode
        if behaviour.floor_only and selected is not MovementMode.FLOOR:
            raise BB8Error(
                f"'{name}' needs Floor mode; BB-8 is in {MODE_LABELS[selected]} mode."
            )
        return behaviour

    async def _ready(self) -> None:
        """Connect, then give BB-8 a moment to report its power state."""
        await self.api.async_connect()
        deadline = self._clock() + POWER_WAIT_S
        while not self.api.power_fresh and self._clock() < deadline:
            await self._sleep(_POWER_POLL_STEP_S)

    async def play_behaviour(
        self, name: str, intensity: Intensity = Intensity.NORMAL, color: RGB | None = None
    ) -> None:
        behaviour = self._behaviour(name)
        try:
            await self._ready()
        except BB8Error as err:
            self.engine.report_failure(name, str(err))
            raise
        await self.engine.start(behaviour, intensity, color)

    # --- manual control ----------------------------------------------------

    async def _interrupt(self, *, restore_lights: bool = True) -> None:
        """Manual commands cancel a running behaviour first, putting the lights back
        so entity state stays true; only a new main-light setting skips the restore."""
        await self.engine.cancel(restore=restore_lights)

    def _why_still(self) -> str:
        """Why the effective mode is Lights only, in words a user can act on."""
        if self.api.charging:
            return "it is charging"
        if not self.api.power_fresh:
            return "it hasn't reported its power state yet; try again in a moment"
        return "it is in Lights only mode"

    async def stop(self) -> None:
        await self._interrupt()
        await self.motion.stop()

    async def roll(self, heading: int, speed_percent: float, duration_s: float) -> None:
        await self._interrupt()
        await self._ready()
        limits = self.motion.limits
        mode = self.motion.effective_mode
        if mode is MovementMode.LIGHTS_ONLY:
            raise BB8Error(f"BB-8 can't move right now: {self._why_still()}.")
        self.motion.begin_behaviour()
        speed = round(max(0.0, min(100.0, speed_percent)) / 100 * limits.speed_cap)
        ms = round(max(0.0, duration_s) * 1000)
        if not await self.motion.roll(speed, heading % 360, ms):
            raise BB8Error(f"That roll is outside the {MODE_LABELS[mode]} limits.")

    async def set_main_light(
        self, rgb: RGB | None = None, brightness: int | None = None, on: bool = True
    ) -> None:
        await self._interrupt(restore_lights=False)
        await self.lights.set_main_light(rgb=rgb, brightness=brightness, on=on)

    async def set_aim(self, brightness: int) -> None:
        await self._interrupt()
        await self.lights.set_aim(brightness)

    async def center_head(self) -> None:
        await self._interrupt()
        await self._ready()
        if not await self.motion.center_head():
            raise BB8Error(f"BB-8 can't level its head right now: {self._why_still()}.")

    async def calibrate_heading(self) -> None:
        """Aim aid: aim LED on, main LED off; adopt heading 0 if experimental."""
        await self._interrupt()
        await self.motion.stop()
        await self.lights.set_main_light(on=False)
        await self.lights.set_aim(255)
        if self.experimental:
            await self.motion.set_heading_zero()

    async def wake(self) -> None:
        await self.api.async_wake()

    async def sleep(self) -> None:
        await self.engine.cancel(restore=False)
        await self.api.async_sleep()

    def set_mode(self, mode: MovementMode) -> None:
        self.motion.set_mode(mode)

    def set_movement_limit(self, mode: MovementMode, name: str, value: float) -> None:
        """Tune a mode's speed, roll time, distance budget or movement scale."""
        self.motion.set_limit(mode, name, value)
        self._emit("state", {})

    async def set_stay_awake(self, on: bool) -> None:
        await self.api.async_set_stay_awake(on)

    def set_linger_seconds(self, seconds: int) -> None:
        self.api.set_linger_seconds(seconds)

    async def async_shutdown(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self.set_listener(None)  # nothing reaches HA after unload
        await self.engine.cancel(restore=False)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.api.async_shutdown()
