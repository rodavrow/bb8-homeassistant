"""The mood library: built-ins, the owner's edits and custom moods, and drafts.

Live moods are what BB-8 plays. Drafts never play by name and never change a live mood
until approved. Only the owner (the panel) saves, approves, deletes or resets; the agent's
actions can only draft (spec section 10).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from .model import Mood, MoodError, mood_to_dict, parse_mood

MAX_DRAFTS = 20

Kind = Literal["builtin", "edited", "custom", "draft"]
Author = Literal["agent", "user"]
# Change kinds passed to listeners (and fired as sphero_bb8_ble_moods_updated).
Change = Literal["custom", "override", "draft", "deleted", "reset"]
Listener = Callable[[str, Change], None]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MoodLibrary:
    def __init__(self, builtin: Mapping[str, Mood], *, now: Callable[[], str] = _now) -> None:
        self._builtin = builtin
        self._now = now
        self._custom: dict[str, Mood] = {}
        self._overrides: dict[str, Mood] = {}
        self._drafts: dict[str, tuple[Mood, Author, str]] = {}
        self._listeners: list[Listener] = []

    # --- persistence --------------------------------------------------------

    def load(self, data: Mapping[str, Any]) -> list[str]:
        """Replace the stored moods with ``data``; returns a warning per skipped entry."""
        warnings: list[str] = []
        self._custom = self._section(data.get("custom", {}), "custom", warnings, builtin=False)
        self._overrides = self._section(data.get("overrides", {}), "overrides", warnings,
                                        builtin=True)
        self._drafts = {}
        for name, entry in dict(data.get("drafts", {})).items():
            try:
                mood = self._named(name, entry["mood"])
                author = entry["author"]
                if author not in ("agent", "user"):
                    raise MoodError("author", "must be agent or user")
                self._drafts[name] = (mood, author, str(entry["created"]))
            except (MoodError, KeyError, TypeError) as err:
                warnings.append(f"Skipped draft '{name}': {err}")
        return warnings

    def _section(
        self, entries: Mapping[str, Any], label: str, warnings: list[str], *, builtin: bool
    ) -> dict[str, Mood]:
        result: dict[str, Mood] = {}
        for name, data in dict(entries).items():
            try:
                mood = self._named(name, data)
            except (MoodError, TypeError) as err:
                warnings.append(f"Skipped {label} mood '{name}': {err}")
                continue
            if (name in self._builtin) != builtin:
                expected = "a built-in" if builtin else "not a built-in"
                warnings.append(f"Skipped {label} mood '{name}': its name must be {expected}")
                continue
            result[name] = mood
        return result

    @staticmethod
    def _named(name: str, data: Any) -> Mood:
        mood = parse_mood(data)
        if mood.name != name:
            raise MoodError("name", f"is '{mood.name}' but it is stored as '{name}'")
        return mood

    def dump(self) -> dict[str, Any]:
        return {
            "custom": {name: mood_to_dict(mood) for name, mood in self._custom.items()},
            "overrides": {name: mood_to_dict(mood) for name, mood in self._overrides.items()},
            "drafts": {
                name: {"mood": mood_to_dict(mood), "author": author, "created": created}
                for name, (mood, author, created) in self._drafts.items()
            },
        }

    # --- reading ------------------------------------------------------------

    def get(self, name: str) -> Mood | None:
        """The live mood called ``name``: an edit, else the built-in, else a custom mood."""
        return self._overrides.get(name) or self._builtin.get(name) or self._custom.get(name)

    def kind(self, name: str) -> Kind | None:
        if name in self._overrides:
            return "edited"
        if name in self._builtin:
            return "builtin"
        if name in self._custom:
            return "custom"
        if name in self._drafts:
            return "draft"
        return None

    def names(self) -> list[str]:
        """Live mood names: built-ins in their order, then custom moods sorted."""
        return [*self._builtin, *sorted(self._custom)]

    def drafts(self) -> list[dict[str, Any]]:
        return [
            {"name": name, "author": author, "created": created, "mood": mood_to_dict(mood)}
            for name, (mood, author, created) in self._drafts.items()
        ]

    def get_draft(self, name: str) -> Mood | None:
        entry = self._drafts.get(name)
        return None if entry is None else entry[0]

    # --- changes ------------------------------------------------------------

    def add_listener(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _changed(self, name: str, change: Change) -> None:
        for listener in list(self._listeners):
            listener(name, change)

    def save(self, mood: Mood) -> Change:
        """Save a live mood (owner only): an edit for a built-in's name, else custom."""
        if mood.name in self._builtin:
            self._overrides[mood.name] = mood
            change: Change = "override"
        else:
            self._custom[mood.name] = mood
            change = "custom"
        self._changed(mood.name, change)
        return change

    def draft(self, mood: Mood, author: Author) -> None:
        """Store a draft; one with the same name is replaced."""
        if mood.name not in self._drafts and len(self._drafts) >= MAX_DRAFTS:
            raise MoodError(
                "drafts", f"at most {MAX_DRAFTS} drafts; approve or discard one first"
            )
        self._drafts[mood.name] = (mood, author, self._now())
        self._changed(mood.name, "draft")

    def approve(self, name: str) -> Change:
        """Make a draft live (owner only), replacing any live mood of that name."""
        mood = self.get_draft(name)
        if mood is None:
            raise MoodError("name", f"there is no draft called '{name}'")
        del self._drafts[name]
        return self.save(mood)

    def discard(self, name: str) -> None:
        if name not in self._drafts:
            raise MoodError("name", f"there is no draft called '{name}'")
        del self._drafts[name]
        self._changed(name, "deleted")

    def delete(self, name: str) -> Change:
        """Delete a custom mood, or reset an edited built-in (owner only)."""
        if name in self._overrides:
            del self._overrides[name]
            self._changed(name, "reset")
            return "reset"
        if name in self._custom:
            del self._custom[name]
            self._changed(name, "deleted")
            return "deleted"
        if name in self._builtin:
            raise MoodError("name", f"'{name}' is a built-in and has no edits to reset")
        raise MoodError("name", f"there is no mood called '{name}'")
