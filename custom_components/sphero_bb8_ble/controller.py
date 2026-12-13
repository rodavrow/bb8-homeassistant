"""One facade over the connection, motion, lights and mood player.

Every Home Assistant entity and service goes through BB8Controller, so manual
commands always cancel a running mood and movement always passes the
motion safety layer. "Behaviour" is the user-facing word for playing a mood.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from time import monotonic
from typing import Any, Literal

from .api import BB8Api, BB8Error
from .const import POWER_WAIT_S
from .lights import RGB, LightController
from .moods.builtin import BUILTIN, BUILTIN_NAMES
from .moods.compile import Intensity
from .moods.model import Mood
from .moods.player import BehaviourStatus, MoodPlayer
from .moods.simulate import preview as preview_mood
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


def _moves(mood: Mood) -> bool:
    return any(variant.motion for variant in mood.variants)


def _new_seed() -> int:
    return random.getrandbits(32)


class BB8Controller:
    def __init__(
        self,
        api: BB8Api,
        *,
        moods: Callable[[str], Mood | None] = BUILTIN.get,
        mood_names: Callable[[], Sequence[str]] = lambda: BUILTIN_NAMES,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = monotonic,
        seed_factory: Callable[[], int] = _new_seed,
        experimental: bool = False,
    ) -> None:
        self.api = api
        self.experimental = experimental
        self._moods = moods
        self._mood_names = mood_names
        self._seed_factory = seed_factory
        self._sleep = sleep
        self._clock = clock
        self._listener: Listener | None = None
        self._tasks: set[asyncio.Task[Any]] = set()
        self.motion = MotionController(api, sleep)
        self.lights = LightController(api)
        self.player = MoodPlayer(
            self.motion,
            self.lights,
            sleep=sleep,
            clock=clock,
            on_status=self._on_status,
            seed_factory=seed_factory,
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
        if self.player.running:
            self._spawn(
                self.player.cancel(state="failed", detail="disconnected", restore=False)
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
        return self.player.status

    # --- behaviours --------------------------------------------------------

    def list_behaviours(self) -> list[dict[str, Any]]:
        floor = self.motion.selected_mode is MovementMode.FLOOR
        listed = []
        for name in self._mood_names():
            mood = self._moods(name)
            if mood is None or (mood.floor_only and not floor):
                continue
            listed.append({
                "name": mood.name,
                "description": mood.description,
                "tags": list(mood.tags),
                "moves": _moves(mood),
                "floor_only": mood.floor_only,
            })
        return listed

    def _mood(self, name: str) -> Mood:
        mood = self._moods(name)
        if mood is None:
            raise BB8Error(
                f"Unknown behaviour '{name}'. Call list_behaviours to see the options."
            )
        return mood

    def _check_playable(self, mood: Mood, variant: int | None) -> None:
        selected = self.motion.selected_mode
        if mood.floor_only and selected is not MovementMode.FLOOR:
            raise BB8Error(
                f"'{mood.name}' needs Floor mode; BB-8 is in {MODE_LABELS[selected]} mode."
            )
        if variant is not None and not 0 <= variant < len(mood.variants):
            raise BB8Error(
                f"'{mood.name}' has no variant {variant}; "
                f"use 0 to {len(mood.variants) - 1}."
            )

    async def _ready(self) -> None:
        """Connect, then give BB-8 a moment to report its power state."""
        await self.api.async_connect()
        deadline = self._clock() + POWER_WAIT_S
        while not self.api.power_fresh and self._clock() < deadline:
            await self._sleep(_POWER_POLL_STEP_S)

    async def play_behaviour(
        self,
        name: str,
        intensity: Intensity = Intensity.NORMAL,
        color: RGB | None = None,
        seed: int | None = None,
        variant: int | None = None,
    ) -> None:
        """Play a saved mood (built-in, edited or custom) by name."""
        await self.play_mood(self._mood(name), intensity, color, seed, variant)

    async def play_mood(
        self,
        mood: Mood,
        intensity: Intensity = Intensity.NORMAL,
        color: RGB | None = None,
        seed: int | None = None,
        variant: int | None = None,
    ) -> None:
        """Play ``mood`` once, saved or not, under BB-8's current mode."""
        self._check_playable(mood, variant)
        try:
            await self._ready()
        except BB8Error as err:
            self.player.report_failure(mood.name, str(err))
            raise
        await self.player.start(mood, intensity, color, seed, variant)

    def preview(
        self,
        mood: Mood,
        *,
        intensity: Intensity = Intensity.NORMAL,
        seed: int | None = None,
        variant: int | None = None,
        color: RGB | None = None,
        frames: bool = False,
        mode: MovementMode | None = None,
    ) -> dict[str, Any]:
        """Simulate ``mood`` with this BB-8's limits (its effective mode unless ``mode``).

        Raises MoodError for a variant the mood doesn't have.
        """
        chosen = self.motion.effective_mode if mode is None else mode
        return preview_mood(
            mood,
            limits=self.motion.limits_for(chosen),
            mode=chosen,
            intensity=intensity,
            seed=self._seed_factory() if seed is None else seed,
            variant=variant,
            color=color,
            start_rgb=self.lights.shown,
            start_aim=self.lights.aim,
            frames=frames,
        )

    # --- manual control ----------------------------------------------------

    async def _interrupt(self, *, restore_lights: bool = True) -> None:
        """Manual commands cancel a running behaviour first, putting the lights back
        so entity state stays true; only a new main-light setting skips the restore."""
        await self.player.cancel(restore=restore_lights)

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
        await self.player.cancel(restore=False)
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
        await self.player.cancel(restore=False)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.api.async_shutdown()
