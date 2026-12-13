"""What the owner does in the designer panel: everything the agent can, plus saving,
approving and deleting live moods.

Handlers take validated WebSocket data and raise MoodError for anything the caller can fix.
They are free of Home Assistant so they can be tested directly; websocket.py registers
them as admin-only commands.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any, Protocol

from ..motion import LIMITS, ModeLimits, MovementMode
from .actions import DEFAULT_MODE, MoodTarget, color_from, mode_from
from .compile import Intensity
from .library import MoodLibrary
from .model import Mood, MoodError, mood_to_dict, parse_mood
from .simulate import preview

# Modes a BB-8 can be tuned for; Lights only has nothing to tune.
TUNABLE_MODES = (MovementMode.TABLE_TOP, MovementMode.FLOOR)


class DeviceApi(Protocol):
    name: str

    @property
    def is_connected(self) -> bool: ...


class DeviceMotion(Protocol):
    selected_mode: MovementMode

    @property
    def effective_mode(self) -> MovementMode: ...

    def limits_for(self, mode: MovementMode) -> ModeLimits: ...


class Device(MoodTarget, Protocol):
    """The parts of BB8Controller the designer uses."""

    @property
    def api(self) -> DeviceApi: ...

    @property
    def motion(self) -> DeviceMotion: ...

    def why_still(self) -> str: ...


Devices = Callable[[], Mapping[str, Device]]


def _new_seed() -> int:
    return random.getrandbits(32)


class MoodDesigner:
    def __init__(
        self,
        library: MoodLibrary,
        devices: Devices,
        *,
        seed_factory: Callable[[], int] = _new_seed,
    ) -> None:
        self._library = library
        self._devices = devices
        self._seed_factory = seed_factory

    def _device(self, entry_id: str) -> Device:
        device = self._devices().get(entry_id)
        if device is None:
            raise MoodError("entry_id", "that BB-8 isn't set up (or is still starting)")
        return device

    def _reason(self, device: Device, mode: MovementMode) -> str | None:
        return device.why_still() if mode is MovementMode.LIGHTS_ONLY else None

    # --- the library -------------------------------------------------------

    def list_moods(self, data: Mapping[str, Any]) -> dict[str, Any]:
        moods = []
        for name in self._library.names():
            mood = self._library.get(name)
            if mood is None:
                continue
            moods.append({
                "name": name,
                "kind": self._library.kind(name),
                "description": mood.description,
                "tags": list(mood.tags),
                "floor_only": mood.floor_only,
            })
        return {"moods": moods, "drafts": self._library.drafts()}

    def get_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """A live mood (or else a draft), its kind, and the draft if one exists."""
        name = str(data["name"])
        live = self._library.get(name)
        draft = self._library.get_draft(name)
        mood = live or draft
        if mood is None:
            raise MoodError("name", f"there is no mood or draft called '{name}'")
        result: dict[str, Any] = {
            "name": name, "kind": self._library.kind(name), "mood": mood_to_dict(mood)
        }
        if live is not None and draft is not None:
            result["draft"] = mood_to_dict(draft)
        return result

    def _refuse_overwrite(self, name: str, replace: bool) -> None:
        if not replace and self._library.get(name) is not None:
            raise MoodError(
                "name", f"a mood called '{name}' already exists; choose replace to overwrite it"
            )

    def save_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        mood = parse_mood(data["mood"])
        self._refuse_overwrite(mood.name, bool(data.get("replace", False)))
        return {"name": mood.name, "change": self._library.save(mood)}

    def approve_draft(self, data: Mapping[str, Any]) -> dict[str, Any]:
        name = str(data["name"])
        if self._library.get_draft(name) is None:
            raise MoodError("name", f"there is no draft called '{name}'")
        self._refuse_overwrite(name, bool(data.get("replace", False)))
        return {"name": name, "change": self._library.approve(name)}

    def delete_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Delete a custom mood, or reset an edited built-in to the original."""
        name = str(data["name"])
        return {"name": name, "change": self._library.delete(name)}

    def discard_draft(self, data: Mapping[str, Any]) -> None:
        self._library.discard(str(data["name"]))

    # --- trying moods ------------------------------------------------------

    def preview(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate a mood with a BB-8's limits (or default ones), frames included.

        The result says which mode was simulated and, for Lights only on a BB-8, why.
        """
        mood: Mood = parse_mood(data["mood"])
        intensity = Intensity(data.get("intensity", Intensity.NORMAL))
        seed = data.get("seed")
        seed = self._seed_factory() if seed is None else int(seed)
        variant = data.get("variant")
        chosen = mode_from(data)
        entry_id = data.get("entry_id")
        if entry_id is not None:
            device = self._device(str(entry_id))
            mode = chosen or device.motion.effective_mode
            result = device.preview(mood, intensity=intensity, seed=seed, variant=variant,
                                    color=color_from(data), frames=True, mode=mode)
            reason = None if chosen else self._reason(device, mode)
        else:
            mode = chosen or DEFAULT_MODE
            result = preview(mood, limits=LIMITS[mode], mode=mode, intensity=intensity,
                             seed=seed, variant=variant, color=color_from(data), frames=True)
            reason = None
        return {**result, "mode": mode.value, "reason": reason}

    async def play(self, data: Mapping[str, Any]) -> None:
        """Play a mood once on a BB-8 without saving it."""
        mood = parse_mood(data["mood"])
        device = self._device(str(data["entry_id"]))
        await device.play_mood(
            mood,
            Intensity(data.get("intensity", Intensity.NORMAL)),
            color_from(data),
            data.get("seed"),
            data.get("variant"),
        )

    def devices(self, data: Mapping[str, Any]) -> list[dict[str, Any]]:
        result = []
        for entry_id, device in self._devices().items():
            effective = device.motion.effective_mode
            result.append({
                "entry_id": entry_id,
                "name": device.api.name,
                "connected": device.api.is_connected,
                "selected_mode": device.motion.selected_mode.value,
                "effective_mode": effective.value,
                "reason": self._reason(device, effective),
                "limits": {
                    mode.value: asdict(device.motion.limits_for(mode)) for mode in TUNABLE_MODES
                },
            })
        return result
