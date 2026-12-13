"""The built-in moods, shipped as timelines in ``builtin.json``.

They were converted from the 0.1.0 step behaviours. ``droid_wake``, ``shimmy``,
``rainbow_dance``, ``panic_spin``, ``figure_eight``, ``patrol_circle``, ``droid_charge`` and
``motor_wiggle`` are adapted from the example scripts in Stephen Cross's bb8-esphome (MIT).
Descriptions describe the feeling, not the motion, because an LLM chooses from them.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from .model import Mood, parse_mood

_PATH = Path(__file__).with_name("builtin.json")


def _load() -> Mapping[str, Mood]:
    moods = (parse_mood(item) for item in json.loads(_PATH.read_text(encoding="utf-8")))
    return MappingProxyType({mood.name: mood for mood in moods})


BUILTIN: Mapping[str, Mood] = _load()
BUILTIN_NAMES: tuple[str, ...] = tuple(BUILTIN)
