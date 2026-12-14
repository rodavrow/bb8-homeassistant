"""Mood library: built-ins, edits (overrides), custom moods and drafts awaiting approval."""

from __future__ import annotations

import unittest
from typing import Any

from fakes import load

model = load("moods.model")
library_module = load("moods.library")
builtin = load("moods.builtin")


def mood(name: str, colour: str = "red") -> Any:
    return model.parse_mood({
        "schema": 1, "name": name, "description": f"The {name} mood.",
        "variants": [{"main": [{"start": 0, "duration": 0, "type": "color", "color": colour}]}],
    })


class LibraryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.library = library_module.MoodLibrary(builtin.BUILTIN, now=lambda: "2026-12-13T10:00:00")
        self.events: list[tuple[str, str]] = []
        self.library.add_listener(lambda name, kind: self.events.append((name, kind)))

    def test_builtins_are_live_and_listed_first(self) -> None:
        self.assertEqual(self.library.get("happy"), builtin.BUILTIN["happy"])
        self.assertEqual(self.library.kind("happy"), "builtin")
        self.library.save(mood("zebra"))
        self.library.save(mood("aardvark"))
        self.assertEqual(self.library.names(),
                         [*builtin.BUILTIN_NAMES, "aardvark", "zebra"])

    def test_custom_save_and_get(self) -> None:
        self.assertEqual(self.library.save(mood("wave")), "custom")
        self.assertEqual((self.library.get("wave"), self.library.kind("wave")),
                         (mood("wave"), "custom"))

    def test_override_then_reset_restores_builtin(self) -> None:
        self.assertEqual(self.library.save(mood("happy", "blue")), "override")
        self.assertEqual(self.library.kind("happy"), "edited")
        self.assertEqual(self.library.get("happy"), mood("happy", "blue"))
        self.assertEqual(self.library.delete("happy"), "reset")
        self.assertEqual(self.library.get("happy"), builtin.BUILTIN["happy"])
        self.assertEqual(self.library.kind("happy"), "builtin")

    def test_cannot_delete_unedited_builtin(self) -> None:
        with self.assertRaises(model.MoodError) as caught:
            self.library.delete("happy")
        self.assertEqual(caught.exception.path, "name")

    def test_delete_custom(self) -> None:
        self.library.save(mood("wave"))
        self.assertEqual(self.library.delete("wave"), "deleted")
        self.assertIsNone(self.library.get("wave"))

    def test_delete_unknown_is_an_error(self) -> None:
        with self.assertRaises(model.MoodError):
            self.library.delete("nothing")

    def test_draft_is_not_live(self) -> None:
        self.library.draft(mood("wave"), "agent")
        self.assertIsNone(self.library.get("wave"))
        self.assertEqual(self.library.kind("wave"), "draft")
        self.assertEqual(self.library.get_draft("wave"), mood("wave"))
        self.assertEqual(self.library.drafts(), [{
            "name": "wave", "author": "agent", "by": "agent", "submitter": None,
            "created": "2026-12-13T10:00:00", "mood": model.mood_to_dict(mood("wave")),
        }])

    def test_submitted_draft_names_who_sent_it(self) -> None:
        sam = library_module.Submitter("u1", "Sam")
        self.library.draft(mood("wave"), "user", sam)
        (entry,) = self.library.drafts()
        self.assertEqual((entry["author"], entry["by"], entry["submitter"]), ("user", "Sam", sam))
        self.assertEqual(self.library.draft_submitter("wave"), sam)

    def test_submitter_can_replace_their_own_draft(self) -> None:
        sam = library_module.Submitter("u1", "Sam")
        self.library.draft(mood("wave", "red"), "user", sam)
        self.library.draft(mood("wave", "green"), "user", library_module.Submitter("u1", "Sam B"))
        self.assertEqual(self.library.get_draft("wave"), mood("wave", "green"))

    def test_draft_never_replaces_someone_elses(self) -> None:
        sam = library_module.Submitter("u1", "Sam")
        alex = library_module.Submitter("u2", "Alex")
        self.library.draft(mood("wave", "red"), "user", sam)
        for author, submitter in (("user", alex), ("agent", None)):
            with self.assertRaises(model.MoodError) as caught:
                self.library.draft(mood("wave", "green"), author, submitter)
            self.assertIn("Sam", str(caught.exception))
        self.library.draft(mood("agent_idea"), "agent")
        with self.assertRaises(model.MoodError):
            self.library.draft(mood("agent_idea", "blue"), "user", sam)
        self.assertEqual(self.library.get_draft("wave"), mood("wave", "red"))

    def test_submitter_survives_storage(self) -> None:
        sam = library_module.Submitter("u1", "Sam")
        self.library.draft(mood("wave"), "user", sam)
        stored = self.library.dump()
        self.assertEqual((stored["drafts"]["wave"]["user_id"], stored["drafts"]["wave"]["user_name"]),
                         ("u1", "Sam"))
        again = library_module.MoodLibrary(builtin.BUILTIN)
        self.assertEqual(again.load(stored), [])
        self.assertEqual(again.draft_submitter("wave"), sam)

    def test_approve_draft_creates_custom(self) -> None:
        self.library.draft(mood("wave"), "agent")
        self.assertEqual(self.library.approve("wave"), "custom")
        self.assertEqual(self.library.get("wave"), mood("wave"))
        self.assertEqual(self.library.drafts(), [])

    def test_approve_draft_with_builtin_name_overrides(self) -> None:
        self.library.draft(mood("happy", "blue"), "agent")
        self.assertEqual(self.library.approve("happy"), "override")
        self.assertEqual(self.library.kind("happy"), "edited")

    def test_approve_draft_replaces_existing_custom(self) -> None:
        self.library.save(mood("wave", "red"))
        self.library.draft(mood("wave", "green"), "user")
        self.library.approve("wave")
        self.assertEqual(self.library.get("wave"), mood("wave", "green"))

    def test_approve_missing_draft_is_an_error(self) -> None:
        with self.assertRaises(model.MoodError):
            self.library.approve("wave")

    def test_draft_limit_20(self) -> None:
        for index in range(20):
            self.library.draft(mood(f"d{index}"), "agent")
        self.library.draft(mood("d3", "blue"), "agent")  # same name replaces
        self.assertEqual(len(self.library.drafts()), 20)
        with self.assertRaises(model.MoodError) as caught:
            self.library.draft(mood("d20"), "agent")
        self.assertEqual(caught.exception.path, "drafts")

    def test_discard_draft(self) -> None:
        self.library.draft(mood("wave"), "agent")
        self.library.discard("wave")
        self.assertIsNone(self.library.get_draft("wave"))
        with self.assertRaises(model.MoodError):
            self.library.discard("wave")

    def test_name_clash_custom_vs_builtin_is_override(self) -> None:
        self.library.save(mood("sad", "green"))
        self.assertEqual(self.library.kind("sad"), "edited")
        self.assertEqual(self.library.dump()["custom"], {})
        self.assertIn("sad", self.library.dump()["overrides"])

    def test_load_skips_invalid_entries(self) -> None:
        good = model.mood_to_dict(mood("wave"))
        warnings = self.library.load({
            "custom": {"wave": good, "broken": {"schema": 1, "name": "broken"},
                       "other": good, "happy": model.mood_to_dict(mood("happy"))},
            "overrides": {"nope": model.mood_to_dict(mood("nope"))},
            "drafts": {"x": {"mood": {"name": "x"}, "author": "agent", "created": "t"}},
        })
        self.assertEqual(self.library.names()[-1:], ["wave"])
        self.assertIsNone(self.library.get("broken"))
        self.assertIsNone(self.library.get("nope"))
        self.assertEqual(self.library.get("happy"), builtin.BUILTIN["happy"])
        self.assertEqual(self.library.drafts(), [])
        self.assertEqual(len(warnings), 5)

    def test_regression_load_survives_malformed_sections(self) -> None:
        for data in ({"custom": None}, {"drafts": ["x"]}, {"custom": ["a"]}, ["list"],
                     {"overrides": 3}, {"drafts": {"x": "not a draft"}}):
            with self.subTest(data=data):
                library = library_module.MoodLibrary(builtin.BUILTIN)
                warnings = library.load(data)
                self.assertTrue(warnings)
                self.assertEqual(library.get("happy"), builtin.BUILTIN["happy"])

    def test_regression_skipped_entries_survive_the_next_save(self) -> None:
        broken = {"schema": 1, "name": "broken", "description": "typo", "variants": "oops"}
        bad_draft = {"mood": {"name": "x"}, "author": "agent", "created": "t"}
        self.library.load({"custom": {"broken": broken}, "drafts": {"x": bad_draft},
                           "overrides": ["unreadable"]})
        self.library.save(mood("wave"))
        dumped = self.library.dump()
        self.assertEqual(dumped["custom"]["broken"], broken)
        self.assertEqual(dumped["drafts"]["x"], bad_draft)
        self.assertEqual(dumped["unreadable"], {"overrides": ["unreadable"]})
        self.assertIn("wave", dumped["custom"])
        # Saving a real mood under a skipped name replaces the broken copy.
        self.library.save(mood("broken"))
        self.assertEqual(self.library.dump()["custom"]["broken"],
                         model.mood_to_dict(mood("broken")))

    def test_dump_load_round_trip(self) -> None:
        self.library.save(mood("wave"))
        self.library.save(mood("happy", "blue"))
        self.library.draft(mood("idea"), "user")
        copy = library_module.MoodLibrary(builtin.BUILTIN)
        self.assertEqual(copy.load(self.library.dump()), [])
        self.assertEqual(copy.dump(), self.library.dump())

    def test_listener_called_with_kind(self) -> None:
        self.library.save(mood("wave"))
        self.library.save(mood("happy", "blue"))
        self.library.draft(mood("idea"), "agent")
        self.library.discard("idea")
        self.library.draft(mood("idea2"), "agent")
        self.library.approve("idea2")
        self.library.delete("wave")
        self.library.delete("happy")
        self.assertEqual(self.events, [
            ("wave", "custom"), ("happy", "override"), ("idea", "draft"), ("idea", "deleted"),
            ("idea2", "draft"), ("idea2", "custom"), ("wave", "deleted"), ("happy", "reset"),
        ])


if __name__ == "__main__":
    unittest.main()
