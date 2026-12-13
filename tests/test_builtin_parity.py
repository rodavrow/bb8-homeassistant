"""The converted built-in moods behave like the 0.1.0 step behaviours they replace.

Both engines run with midpoint draws. Their command streams can't be byte-identical (the
timeline skips redundant stops and spaces commands 50 ms apart), so each track is compared
as a timeline of state changes: same changes, in the same order, within two queue slots.
"""

from __future__ import annotations

import random
import unittest
from typing import Any
from unittest.mock import patch

from fakes import FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")
lights_module = load("lights")
steps = load("behaviours.steps")
library = load("behaviours.library")
engine_module = load("behaviours.engine")
compiler = load("moods.compile")
player_module = load("moods.player")
builtin = load("moods.builtin")

Mode = motion.MovementMode
OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
MOTION_CIDS = {0x30, 0x33, 0x09, 0x02}
# Up to three commands (one per track) can fall due at one instant; 50 ms apart, the third
# goes 100 ms late. The 0.1.0 transport spaced them the same way on real hardware.
TOLERANCE_S = 0.10


class MidpointRandom(random.Random):
    def uniform(self, a: float, b: float) -> float:
        return (a + b) / 2

    def choice(self, seq: Any) -> Any:
        return seq[0]


class TimedTransport(FakeTransport):
    def __init__(self, clock: FakeClock) -> None:
        super().__init__(OK)
        self.clock = clock
        self.log: list[tuple[float, Any]] = []

    async def send(self, command: Any, **kwargs: Any) -> None:
        self.log.append((self.clock(), command))
        await super().send(command, **kwargs)


def _key(track: str, command: Any) -> Any:
    if track == "motion":
        return (command.cid, bytes(command.data))
    return bytes(command.data)


def timeline(log: list[tuple[float, Any]], track: str) -> list[tuple[float, Any]]:
    """State changes on one track: same-instant overwrites and repeats removed."""
    if track == "motion":
        events = [(t, c) for t, c in log if c.cid in MOTION_CIDS]
    else:
        cid = 0x20 if track == "main" else 0x21
        events = [(t, c) for t, c in log if c.cid == cid]
    # Drop a roll/stop that another roll/stop replaces at the same instant.
    kept = [
        (t, _key(track, c)) for i, (t, c) in enumerate(events)
        if not (i + 1 < len(events) and events[i + 1][0] == t
                and (track != "motion" or (c.cid == 0x30 and events[i + 1][1].cid == 0x30)))
    ]
    changes: list[tuple[float, Any]] = []
    for t, key in kept:
        if changes and changes[-1][1] == key and (track != "motion" or key[0] == 0x30):
            continue
        changes.append((t, key))
    return changes


class Harness:
    def __init__(self, mode: Any) -> None:
        self.clock = FakeClock()
        self.transport = TimedTransport(self.clock)
        self.motion = motion.MotionController(self.transport, self.clock.sleep)
        self.motion.set_mode(mode)
        if mode is Mode.TABLE_TOP:
            # The 0.1.0 engine also cut turns to the longest-roll limit; timelines hold a
            # turn for its whole clip. Raise the limit so both hold every built-in turn.
            self.motion.set_limit(mode, "max_roll_ms", 1500)
        self.lights = lights_module.LightController(self.transport)

    def relative(self) -> list[tuple[float, Any]]:
        start = self.transport.log[0][0] if self.transport.log else 0.0
        return [(t - start, c) for t, c in self.transport.log]


async def run_old(behaviour: Any, mode: Any) -> list[tuple[float, Any]]:
    harness = Harness(mode)
    engine = engine_module.BehaviourEngine(
        harness.motion, harness.lights, sleep=harness.clock.sleep, clock=harness.clock,
        rng_factory=lambda: MidpointRandom(0), on_status=lambda status: None,
    )
    harness.transport.log.append((harness.clock(), protocol.set_heading(0)))  # time origin
    await engine.start(behaviour, steps.Intensity.NORMAL)
    await engine.wait()
    return harness.relative()


async def run_new(mood: Any, mode: Any) -> list[tuple[float, Any]]:
    harness = Harness(mode)
    player = player_module.MoodPlayer(
        harness.motion, harness.lights, sleep=harness.clock.sleep, clock=harness.clock,
        on_status=lambda status: None, seed_factory=lambda: 0,
    )
    harness.transport.log.append((harness.clock(), protocol.set_heading(0)))  # time origin
    with patch.object(compiler.random, "Random", MidpointRandom):
        await player.start(mood, compiler.Intensity.NORMAL)
    await player.wait()
    return harness.relative()


class BuiltinParityTests(unittest.IsolatedAsyncioTestCase):
    def test_builtin_json_valid_and_complete(self) -> None:
        self.assertEqual(builtin.BUILTIN_NAMES, tuple(b.name for b in library.BEHAVIOURS))
        self.assertEqual(len(builtin.BUILTIN), 27)
        self.assertEqual({n for n, m in builtin.BUILTIN.items() if m.floor_only},
                         {b.name for b in library.BEHAVIOURS if b.floor_only})

    async def test_every_builtin_matches_old_engine(self) -> None:
        for behaviour in library.BEHAVIOURS:
            modes = [Mode.FLOOR] if behaviour.floor_only else [Mode.FLOOR, Mode.TABLE_TOP]
            for mode in modes:
                with self.subTest(behaviour.name, mode=mode):
                    old = await run_old(behaviour, mode)
                    new = await run_new(builtin.BUILTIN[behaviour.name], mode)
                    for track in ("motion", "main", "aim"):
                        old_line, new_line = timeline(old, track), timeline(new, track)
                        self.assertEqual([k for _, k in new_line], [k for _, k in old_line],
                                         f"{track} changes differ")
                        for (t_old, _), (t_new, _) in zip(old_line, new_line, strict=True):
                            self.assertLessEqual(abs(t_old - t_new), TOLERANCE_S + 1e-9,
                                                 f"{track} timing differs at {t_old:.3f}s")


if __name__ == "__main__":
    unittest.main()
