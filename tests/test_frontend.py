"""The designer panel's files: what Python can check without a JS toolchain."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest

from fakes import COMPONENT, load

FRONTEND = COMPONENT / "frontend"
ROOT = COMPONENT.parents[1]
IMPORT = re.compile(r'^import\s+(?:[^"\']+\s+from\s+)?["\'](\./[^"\']+)["\']', re.MULTILINE)


def source(name: str) -> str:
    return (FRONTEND / name).read_text(encoding="utf-8")


class FrontendTests(unittest.TestCase):
    def test_mood_colours_match_the_model(self) -> None:
        block = re.search(r"MOOD_COLOURS = \{(.*?)\};", source("mood.js"), re.DOTALL)
        assert block is not None
        pairs = re.findall(r"(\w+): \[(\d+), (\d+), (\d+)\]", block.group(1))
        colours = {name: (int(r), int(g), int(b)) for name, r, g, b in pairs}
        self.assertEqual(colours, dict(load("moods.model").MOOD_COLOURS))

    def test_every_relative_import_is_shipped(self) -> None:
        for path in FRONTEND.glob("*.js"):
            for target in IMPORT.findall(path.read_text(encoding="utf-8")):
                self.assertTrue((FRONTEND / target).is_file(), f"{path.name} imports {target}")

    def test_entry_module_defines_the_panel_element(self) -> None:
        self.assertIn('customElements.define("bb8-mood-designer"', source("bb8-mood-designer.js"))
        for name, element in (("preview.js", "bb8-preview"), ("timeline.js", "bb8-timeline"),
                              ("inspector.js", "bb8-inspector")):
            self.assertIn(f'customElements.define("{element}"', source(name))

    def test_commands_used_by_the_panel_exist(self) -> None:
        api = source("api.js")
        used = set(re.findall(r'this\._send\("(\w+)"', api))
        websocket = (COMPONENT / "websocket.py").read_text(encoding="utf-8")
        block = re.search(r"COMMANDS: .*?= \{(.*?)\n\}", websocket, re.DOTALL)
        assert block is not None
        offered = set(re.findall(r'^\s{4}"(\w+)":', block.group(1), re.MULTILINE))
        self.assertEqual(used, offered)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js to run the panel's own tests")
    def test_regression_timeline_draws_repeats_as_played(self) -> None:
        # The timeline drew a repeat section once, so a "× 2" mood played twice as long as
        # it looked; tests/frontend/*.test.mjs pin the played-time maths.
        tests = sorted(str(path) for path in (ROOT / "tests" / "frontend").glob("*.test.mjs"))
        self.assertTrue(tests)
        result = subprocess.run(["node", "--test", *tests], capture_output=True, text=True,
                                check=False, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_regression_repeat_mirror_label_matches_the_player(self) -> None:
        # The player mirrors a whole section one way per run (compile.py section_signs);
        # it never alternates left and right between passes.
        inspector = source("inspector.js")
        self.assertNotIn("every other pass", inspector)
        self.assertIn("Mirror this section's turns at random", inspector)

    def test_limits_shown_in_the_panel_match_the_model(self) -> None:
        model = load("moods.model")
        mood_js = source("mood.js")
        self.assertIn(f"MAX_MOOD_MS = {model.MAX_MOOD_MS};", mood_js)
        self.assertIn(f"MAX_VARIANTS = {model.MAX_VARIANTS};", mood_js)
        for name in ("MOTION_KINDS", "MAIN_TRANSITIONS", "AIM_TRANSITIONS"):
            listed = re.search(rf"{name} = (\[.*?\]);", mood_js)
            assert listed is not None
            self.assertEqual(tuple(json.loads(listed.group(1))), getattr(model, name), name)


if __name__ == "__main__":
    unittest.main()
