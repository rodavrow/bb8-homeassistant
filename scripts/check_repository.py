"""Offline repository checks. The official HACS and Hassfest jobs remain authoritative.

Adapted from FutureGUIs' sphero_r2d2_ble (MIT).
"""

from __future__ import annotations

import ast
import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "sphero_bb8_ble"
OWNER = "rodavrow"
REPO = "bb8-homeassistant"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise SystemExit(message)


def main() -> None:
    components = ROOT / "custom_components"
    domains = sorted(p.name for p in components.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    check(domains == [DOMAIN], "Expected exactly one integration directory")
    component = components / DOMAIN
    manifest = json.loads((component / "manifest.json").read_text(encoding="utf-8"))
    required = {"domain", "name", "documentation", "issue_tracker", "codeowners", "version"}
    check(required <= manifest.keys(), "Missing HACS integration manifest fields")
    check(manifest["domain"] == DOMAIN, "Manifest domain must match its directory")
    check(manifest["codeowners"] == [f"@{OWNER}"], "Expected the repository owner as codeowner")
    check(
        list(manifest) == ["domain", "name"] + sorted(set(manifest) - {"domain", "name"}),
        "Manifest order must be domain, name, then alphabetical",
    )
    for key in ("documentation", "issue_tracker"):
        check(f"github.com/{OWNER}/{REPO}" in manifest[key], f"{key} must point at the repo")
    check(
        re.fullmatch(r"\d+\.\d+\.\d+(-dev\.\d+)?", manifest["version"]) is not None,
        "Version must be X.Y.Z or X.Y.Z-dev.N",
    )
    categories = manifest.get("categories", [])
    check(1 <= len(categories) <= 3 and len(set(categories)) == len(categories),
          "Manifest needs one to three distinct categories for the Marketplace")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    check(f"## [{manifest['version']}]" in changelog, "Release version needs a changelog entry")
    hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    check(set(hacs) == {"name", "homeassistant"}, "Unexpected HACS manifest fields")
    check(hacs["name"] == manifest["name"], "HACS and integration names must match")
    for name in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        check((ROOT / name).is_file(), f"{name} is required")
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for credit in ("Stephen Cross", "Stephen Rutkowski"):
        check(credit in notices, f"Credit {credit} in THIRD_PARTY_NOTICES.md")
    check((component / "config_flow.py").is_file(), "Config flow is required")
    png = (component / "brand" / "icon.png").read_bytes()
    check(png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR", "Brand icon must be PNG")
    check(struct.unpack(">II", png[16:24]) == (256, 256), "Brand icon must be 256x256")
    for path in component.rglob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))
    for directory in (component, ROOT / "tests", ROOT / "scripts"):
        for path in directory.rglob("*.py"):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    workflow = (ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
    check("hacs/action@main" in workflow and "home-assistant/actions/hassfest@master" in workflow,
          "Both official validation actions are required")
    check("ignore:" not in workflow, "HACS validation must not ignore checks")
    print(f"Local metadata, brand icon, JSON and Python syntax checks passed for {manifest['version']}")
    print("Official HACS and Hassfest validation must still run on GitHub.")


if __name__ == "__main__":
    main()
