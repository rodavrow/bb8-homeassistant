"""The mood library: built-ins, the owner's edits and custom moods, and drafts.

Live moods are what BB-8 plays. Drafts never play by name and never change a live mood
until approved. Only admins (in the panel) save, approve, delete or reset; the agent and
other users can only draft, and a draft never replaces someone else's.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from .model import Mood, MoodError, mood_to_dict, parse_mood

MAX_DRAFTS = 20
SECTIONS = ("custom", "overrides", "drafts")
# Stored data that couldn't be read is kept here, untouched, so the owner can repair it.
UNREADABLE = "unreadable"

Kind = Literal["builtin", "edited", "custom", "draft"]
Author = Literal["agent", "user"]
# Change kinds passed to listeners (and fired as sphero_bb8_ble_moods_updated).
Change = Literal["custom", "override", "draft", "deleted", "reset"]
Listener = Callable[[str, Change], None]


@dataclass(frozen=True, slots=True)
class Submitter:
    """The Home Assistant user who submitted a draft from the panel."""

    user_id: str
    name: str


@dataclass(frozen=True, slots=True)
class _Draft:
    mood: Mood
    author: Author
    created: str
    submitter: Submitter | None


def _by(draft: _Draft) -> str:
    if draft.author == "agent":
        return "agent"
    return draft.submitter.name if draft.submitter else "a user"


def _same_owner(draft: _Draft, author: Author, submitter: Submitter | None) -> bool:
    if draft.author != author:
        return False
    if draft.submitter is None or submitter is None:
        return draft.submitter is submitter
    return draft.submitter.user_id == submitter.user_id


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MoodLibrary:
    def __init__(self, builtin: Mapping[str, Mood], *, now: Callable[[], str] = _now) -> None:
        self._builtin = builtin
        self._now = now
        self._custom: dict[str, Mood] = {}
        self._overrides: dict[str, Mood] = {}
        self._drafts: dict[str, _Draft] = {}
        self._listeners: list[Listener] = []
        # Entries skipped at load, kept as stored until a mood of the same name replaces them.
        self._skipped: dict[str, dict[str, Any]] = {section: {} for section in SECTIONS}
        self._unreadable: dict[str, Any] = {}

    # --- persistence --------------------------------------------------------

    def load(self, data: Any) -> list[str]:
        """Replace the stored moods with ``data``; returns a warning per skipped entry.

        Nothing stored is lost: skipped entries and unreadable sections are written back
        unchanged by ``dump`` until the owner replaces them.
        """
        warnings: list[str] = []
        self._skipped = {section: {} for section in SECTIONS}
        self._unreadable = {}
        if not isinstance(data, Mapping):
            warnings.append("Ignored the stored moods: they are not a JSON object")
            self._unreadable = {"stored": data}
            data = {}
        kept = data.get(UNREADABLE)
        if isinstance(kept, Mapping):
            self._unreadable.update(kept)
        self._custom = self._section(self._entries(data, "custom", warnings), "custom",
                                     warnings, builtin=False)
        self._overrides = self._section(self._entries(data, "overrides", warnings),
                                        "overrides", warnings, builtin=True)
        self._drafts = {}
        for name, entry in self._entries(data, "drafts", warnings).items():
            try:
                mood = self._named(name, entry["mood"])
                author = entry["author"]
                if author not in ("agent", "user"):
                    raise MoodError("author", "must be agent or user")
                self._drafts[name] = _Draft(mood, author, str(entry["created"]),
                                            self._stored_submitter(entry))
            except (MoodError, KeyError, TypeError) as err:
                warnings.append(f"Skipped draft '{name}': {err}")
                self._skipped["drafts"][name] = entry
        return warnings

    def _entries(
        self, data: Mapping[str, Any], label: str, warnings: list[str]
    ) -> Mapping[str, Any]:
        entries = data.get(label, {})
        if isinstance(entries, Mapping):
            return entries
        warnings.append(f"Skipped the stored {label}: they are not a JSON object")
        self._unreadable[label] = entries
        return {}

    def _section(
        self, entries: Mapping[str, Any], label: str, warnings: list[str], *, builtin: bool
    ) -> dict[str, Mood]:
        result: dict[str, Mood] = {}
        for name, data in entries.items():
            try:
                mood = self._named(name, data)
            except (MoodError, TypeError) as err:
                warnings.append(f"Skipped {label} mood '{name}': {err}")
                self._skipped[label][name] = data
                continue
            if (name in self._builtin) != builtin:
                expected = "a built-in" if builtin else "not a built-in"
                warnings.append(f"Skipped {label} mood '{name}': its name must be {expected}")
                self._skipped[label][name] = data
                continue
            result[name] = mood
        return result

    @staticmethod
    def _stored_submitter(entry: Mapping[str, Any]) -> Submitter | None:
        user_id, name = entry.get("user_id"), entry.get("user_name")
        if isinstance(user_id, str) and isinstance(name, str):
            return Submitter(user_id, name)
        return None

    @staticmethod
    def _named(name: str, data: Any) -> Mood:
        mood = parse_mood(data)
        if mood.name != name:
            raise MoodError("name", f"is '{mood.name}' but it is stored as '{name}'")
        return mood

    def dump(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "custom": {**self._skipped["custom"],
                       **{name: mood_to_dict(mood) for name, mood in self._custom.items()}},
            "overrides": {
                **self._skipped["overrides"],
                **{name: mood_to_dict(mood) for name, mood in self._overrides.items()},
            },
            "drafts": {
                **self._skipped["drafts"],
                **{name: self._stored_draft(draft) for name, draft in self._drafts.items()},
            },
        }
        if self._unreadable:
            result[UNREADABLE] = dict(self._unreadable)
        return result

    @staticmethod
    def _stored_draft(draft: _Draft) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "mood": mood_to_dict(draft.mood), "author": draft.author, "created": draft.created,
        }
        if draft.submitter is not None:
            entry["user_id"] = draft.submitter.user_id
            entry["user_name"] = draft.submitter.name
        return entry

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
        """Every draft: ``by`` is "agent" or the submitter's name; ``submitter`` stays
        server-side (callers strip it before sending drafts to other users)."""
        return [
            {"name": name, "author": draft.author, "by": _by(draft),
             "submitter": draft.submitter, "created": draft.created,
             "mood": mood_to_dict(draft.mood)}
            for name, draft in self._drafts.items()
        ]

    def get_draft(self, name: str) -> Mood | None:
        entry = self._drafts.get(name)
        return None if entry is None else entry.mood

    def draft_author(self, name: str) -> Author | None:
        entry = self._drafts.get(name)
        return None if entry is None else entry.author

    def draft_submitter(self, name: str) -> Submitter | None:
        entry = self._drafts.get(name)
        return None if entry is None else entry.submitter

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
            self._skipped["overrides"].pop(mood.name, None)
            change: Change = "override"
        else:
            self._custom[mood.name] = mood
            self._skipped["custom"].pop(mood.name, None)
            change = "custom"
        self._changed(mood.name, change)
        return change

    def draft(self, mood: Mood, author: Author, submitter: Submitter | None = None) -> None:
        """Store a draft, replacing one of the same name only if it came from the same
        author (the agent, or the same user): nobody's waiting work is overwritten."""
        existing = self._drafts.get(mood.name)
        if existing is not None and not _same_owner(existing, author, submitter):
            raise MoodError(
                "name",
                f"'{mood.name}' already has a draft waiting from {_by(existing)}; "
                "choose another name",
            )
        if existing is None and len(self._drafts) >= MAX_DRAFTS:
            raise MoodError(
                "drafts", f"at most {MAX_DRAFTS} drafts; approve or discard one first"
            )
        self._drafts[mood.name] = _Draft(mood, author, self._now(), submitter)
        self._skipped["drafts"].pop(mood.name, None)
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
