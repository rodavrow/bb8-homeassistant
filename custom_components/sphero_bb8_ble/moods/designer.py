"""What people do in the designer panel: any user tries moods and submits drafts; admins
also save, approve and delete live moods (websocket.py keeps those three to admins).

Handlers take validated WebSocket data and raise MoodError for anything the caller can fix,
or NotAllowed for what only someone else may do. They are free of Home Assistant so they
can be tested directly.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from ..motion import LIMITS, ModeLimits, MovementMode
from .actions import DEFAULT_MODE, MoodTarget, color_from, mode_from
from .compile import Intensity
from .library import MoodLibrary, Submitter
from .model import Mood, MoodError, mood_to_dict, parse_mood
from .simulate import preview

@dataclass(frozen=True, slots=True)
class Caller:
    """The Home Assistant user behind a panel request."""

    user_id: str
    name: str
    is_admin: bool


class NotAllowed(Exception):
    """The caller may not do this; the message says who can."""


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

    def list_moods(self, data: Mapping[str, Any], caller: Caller) -> dict[str, Any]:
        """Live moods and drafts; ``mine`` marks the caller's own submissions."""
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
        drafts = []
        for draft in self._library.drafts():
            submitter = draft.pop("submitter")
            drafts.append({**draft, "mine": submitter is not None
                           and submitter.user_id == caller.user_id})
        return {"moods": moods, "drafts": drafts}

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

    def submit_mood(self, data: Mapping[str, Any], caller: Caller) -> dict[str, Any]:
        """Store the caller's version as a draft for an admin to approve; the live mood
        (if any) is untouched until then."""
        mood = parse_mood(data["mood"])
        self._library.draft(mood, "user", Submitter(caller.user_id, caller.name))
        return {"name": mood.name, "change": "draft"}

    def discard_draft(self, data: Mapping[str, Any], caller: Caller) -> None:
        """Admins discard any draft; anyone else only withdraws their own."""
        name = str(data["name"])
        if not caller.is_admin and self._library.get_draft(name) is not None:
            submitter = self._library.draft_submitter(name)
            if submitter is None or submitter.user_id != caller.user_id:
                raise NotAllowed(
                    f"Only an admin, or whoever submitted it, can withdraw the draft '{name}'."
                )
        self._library.discard(name)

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
