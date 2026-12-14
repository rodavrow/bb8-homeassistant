"""What the agent may do with moods: read, preview, draft and play. Never save or delete.

Handlers take validated service data and raise MoodError for anything the caller can fix.
They are free of Home Assistant so they can be tested directly; mood_services.py registers
them as services.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from ..motion import LIMITS, MovementMode
from .compile import Intensity
from .library import MoodLibrary
from .model import RGB, Mood, MoodError, mood_to_dict, parse_mood
from .simulate import preview

AGENT_SERVICES = ("get_mood", "preview_mood", "draft_mood", "discard_draft", "play_mood")
# With no BB-8 to borrow limits from, previews use the safest moving mode.
DEFAULT_MODE = MovementMode.TABLE_TOP


class MoodTarget(Protocol):
    """The parts of BB8Controller the actions use."""

    def preview(
        self,
        mood: Mood,
        *,
        intensity: Intensity,
        seed: int | None,
        variant: int | None,
        color: RGB | None,
        frames: bool,
        mode: MovementMode | None,
    ) -> dict[str, Any]: ...

    async def play_mood(
        self,
        mood: Mood,
        intensity: Intensity,
        color: RGB | None,
        seed: int | None,
        variant: int | None,
    ) -> None: ...


Resolver = Callable[[Mapping[str, Any]], MoodTarget | None]


def _new_seed() -> int:
    return random.getrandbits(32)


def color_from(data: Mapping[str, Any]) -> RGB | None:
    value = data.get("color")
    if value is None:
        return None
    red, green, blue = (int(channel) for channel in value)
    return (red, green, blue)


def mode_from(data: Mapping[str, Any]) -> MovementMode | None:
    value = data.get("mode")
    return None if value is None else MovementMode(value)


class MoodActions:
    def __init__(
        self,
        library: MoodLibrary,
        resolve: Resolver,
        *,
        seed_factory: Callable[[], int] = _new_seed,
    ) -> None:
        self._library = library
        self._resolve = resolve
        self._seed_factory = seed_factory

    # Any Home Assistant user can call these actions, so they touch only the agent's own
    # drafts: people's submissions wait for an admin in the panel.
    def _agent_draft(self, name: str) -> Mood | None:
        if self._library.draft_author(name) != "agent":
            return None
        return self._library.get_draft(name)

    def _by_name(self, name: str) -> Mood:
        """The agent's draft of ``name`` if it has one, else the live mood."""
        mood = self._agent_draft(name) or self._library.get(name)
        if mood is None:
            raise MoodError("name", f"there is no mood or draft called '{name}'")
        return mood

    def _mood(self, data: Mapping[str, Any]) -> Mood:
        if "mood" in data:
            return parse_mood(data["mood"])
        if "name" in data:
            return self._by_name(str(data["name"]))
        raise MoodError("mood", "give either a mood or the name of one")

    def get_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """A live mood (or else a draft), its kind, and the draft if one exists."""
        name = str(data["name"])
        live = self._library.get(name)
        draft = self._library.get_draft(name)
        mood = live or draft
        if mood is None:
            raise MoodError("name", f"there is no mood or draft called '{name}'")
        result: dict[str, Any] = {
            "name": name,
            "kind": self._library.kind(name),
            "mood": mood_to_dict(mood),
        }
        if live is not None and draft is not None:
            result["draft"] = mood_to_dict(draft)
        return result

    def _preview(self, mood: Mood, data: Mapping[str, Any], frames: bool) -> dict[str, Any]:
        intensity = Intensity(data.get("intensity", Intensity.NORMAL))
        seed = data.get("seed")
        variant = data.get("variant")
        target = self._resolve(data)
        if target is not None:
            return target.preview(mood, intensity=intensity, seed=seed, variant=variant,
                                  color=color_from(data), frames=frames, mode=mode_from(data))
        mode = mode_from(data) or DEFAULT_MODE
        return preview(
            mood,
            limits=LIMITS[mode],
            mode=mode,
            intensity=intensity,
            seed=self._seed_factory() if seed is None else int(seed),
            variant=variant,
            color=color_from(data),
            frames=frames,
        )

    def preview_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Simulate a mood (JSON, or a draft or live name) without moving BB-8."""
        return self._preview(self._mood(data), data, bool(data.get("frames", False)))

    def draft_mood(self, data: Mapping[str, Any]) -> dict[str, Any]:
        """Store the agent's mood as a draft for the owner to approve; returns a preview."""
        mood = parse_mood(data["mood"])
        summary = self._preview(mood, data, frames=False)
        self._library.draft(mood, "agent")
        return {"name": mood.name, **summary}

    def discard_draft(self, data: Mapping[str, Any]) -> None:
        """Discard one of the agent's drafts; a person's submission is an admin's to judge."""
        name = str(data["name"])
        if self._library.get_draft(name) is not None and self._agent_draft(name) is None:
            raise MoodError(
                "name", f"'{name}' was submitted by a person; only an admin can discard it"
            )
        self._library.discard(name)

    async def play_mood(self, data: Mapping[str, Any]) -> None:
        """Play a mood once on the target BB-8 without saving it."""
        mood = self._mood(data)
        target = self._resolve(data)
        if target is None:
            raise MoodError("device_id", "pick the BB-8 to play on")
        await target.play_mood(
            mood,
            Intensity(data.get("intensity", Intensity.NORMAL)),
            color_from(data),
            data.get("seed"),
            data.get("variant"),
        )
