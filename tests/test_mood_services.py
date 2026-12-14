"""Agent mood actions: read, preview, draft and play, but never change a live mood."""

from __future__ import annotations

import ast
import unittest
from typing import Any

from fakes import COMPONENT, load

model = load("moods.model")
compiler = load("moods.compile")
library_module = load("moods.library")
builtin = load("moods.builtin")
actions_module = load("moods.actions")
motion = load("motion")

WAVE = {
    "schema": 1, "name": "wave", "description": "A friendly wave.",
    "variants": [{"motion": [{"start": 0, "duration": 300, "type": "turn", "turn": 30}],
                  "main": [{"start": 0, "duration": 300, "type": "color", "color": "green",
                            "transition": "fade"}]}],
}


class FakeController:
    def __init__(self) -> None:
        self.played: list[tuple[Any, ...]] = []
        self.previews: list[dict[str, Any]] = []

    def preview(self, mood: Any, **options: Any) -> dict[str, Any]:
        self.previews.append(options)
        return {"from": "controller", "name": mood.name, **options}

    async def play_mood(self, mood: Any, intensity: Any, color: Any, seed: Any,
                        variant: Any) -> None:
        self.played.append((mood.name, intensity, color, seed, variant))


class ActionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.library = library_module.MoodLibrary(builtin.BUILTIN)
        self.controller = FakeController()
        self.target: Any = None
        self.actions = actions_module.MoodActions(self.library, lambda data: self.target)

    def test_agent_cannot_save_or_delete_live_moods(self) -> None:
        self.assertEqual(set(actions_module.AGENT_SERVICES),
                         {"get_mood", "preview_mood", "draft_mood", "discard_draft", "play_mood"})
        public = {n for n in dir(actions_module.MoodActions) if not n.startswith("_")}
        self.assertEqual(public, set(actions_module.AGENT_SERVICES))
        source = (COMPONENT / "mood_services.py").read_text(encoding="utf-8")
        calls = {node.attr for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.Attribute)}
        self.assertTrue(calls.isdisjoint({"save", "delete", "approve"}))

    def test_get_mood_reports_kind(self) -> None:
        self.assertEqual(self.actions.get_mood({"name": "happy"})["kind"], "builtin")
        self.library.draft(model.parse_mood(WAVE), "agent")
        result = self.actions.get_mood({"name": "wave"})
        self.assertEqual((result["kind"], result["mood"]["name"]), ("draft", "wave"))
        with self.assertRaises(model.MoodError):
            self.actions.get_mood({"name": "nothing"})

    def test_draft_mood_returns_preview_and_stores_draft(self) -> None:
        result = self.actions.draft_mood({"mood": WAVE})
        self.assertEqual(result["name"], "wave")
        self.assertIn("duration_ms", result)
        self.assertNotIn("frames", result)
        self.assertEqual(self.library.drafts()[0]["author"], "agent")
        self.assertIsNone(self.library.get("wave"))

    def test_preview_mood_by_name_and_json(self) -> None:
        by_name = self.actions.preview_mood({"name": "happy", "seed": 4})
        self.assertEqual((by_name["seed"], by_name["variant"]), (4, 0))
        by_json = self.actions.preview_mood({"mood": WAVE, "seed": 4, "frames": True,
                                             "mode": "floor", "intensity": "big"})
        self.assertGreater(len(by_json["frames"]), 1)

    def test_preview_uses_target_bb8_when_one_is_resolved(self) -> None:
        self.target = self.controller
        result = self.actions.preview_mood({"mood": WAVE, "seed": 2, "mode": "floor"})
        self.assertEqual(result["from"], "controller")
        self.assertEqual(self.controller.previews[0]["mode"], motion.MovementMode.FLOOR)

    def test_invalid_mood_error_names_path(self) -> None:
        bad = {**WAVE, "variants": [{"motion": [{"start": 0, "duration": 300, "type": "roll",
                                                 "speed": 3}]}]}
        with self.assertRaises(model.MoodError) as caught:
            self.actions.draft_mood({"mood": bad})
        self.assertIn("variants[0].motion[0].speed", str(caught.exception))
        self.assertEqual(self.library.drafts(), [])

    async def test_play_mood_plays_without_saving(self) -> None:
        self.target = self.controller
        await self.actions.play_mood({"mood": WAVE, "intensity": "subtle", "seed": 5,
                                      "color": [1, 2, 3]})
        self.assertEqual(self.controller.played,
                         [("wave", compiler.Intensity.SUBTLE, (1, 2, 3), 5, None)])
        self.assertIsNone(self.library.get("wave"))
        self.assertEqual(self.library.drafts(), [])

    async def test_play_mood_by_draft_name(self) -> None:
        self.target = self.controller
        self.library.draft(model.parse_mood(WAVE), "agent")
        await self.actions.play_mood({"name": "wave"})
        self.assertEqual(self.controller.played[0][0], "wave")

    async def test_play_mood_needs_a_target(self) -> None:
        with self.assertRaises(model.MoodError):
            await self.actions.play_mood({"mood": WAVE})

    def test_discard_draft(self) -> None:
        self.actions.draft_mood({"mood": WAVE})
        self.actions.discard_draft({"name": "wave"})
        self.assertEqual(self.library.drafts(), [])


    def submitted(self, mood: dict[str, Any] = WAVE) -> None:
        sam = library_module.Submitter("u1", "Sam")
        self.library.draft(model.parse_mood(mood), "user", sam)

    def test_regression_discard_action_leaves_peoples_drafts_alone(self) -> None:
        # Actions are open to any Home Assistant user, so this was a way round the panel's
        # "only your own draft" rule.
        self.submitted()
        with self.assertRaises(model.MoodError):
            self.actions.discard_draft({"name": "wave"})
        self.assertIsNotNone(self.library.get_draft("wave"))

    def test_regression_by_name_plays_the_live_mood_not_an_unapproved_one(self) -> None:
        # play_mood and preview_mood by name must not run a person's unapproved draft.
        self.submitted({**WAVE, "name": "happy", "description": "Unapproved."})
        self.assertIs(self.actions._by_name("happy"), self.library.get("happy"))

    def test_by_name_skips_a_persons_draft_with_no_live_mood(self) -> None:
        self.submitted()
        with self.assertRaises(model.MoodError):
            self.actions._by_name("wave")


if __name__ == "__main__":
    unittest.main()
