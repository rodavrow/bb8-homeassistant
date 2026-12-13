"""Timeline player on a fake transport: timing, safety rules, cancellation and cleanup."""

from __future__ import annotations

import asyncio
import unittest
from typing import Any

from fakes import FakeClock, FakeTransport, load

protocol = load("protocol")
motion = load("motion")
lights_module = load("lights")
model = load("moods.model")
compiler = load("moods.compile")
schedule_module = load("moods.schedule")
player_module = load("moods.player")

Mode = motion.MovementMode
OK = protocol.PowerReport(protocol.PowerState.OK, 8.0)
CHARGING = protocol.PowerReport(protocol.PowerState.CHARGING, 8.3)
NORMAL = compiler.Intensity.NORMAL
ROLL_CID = 0x30


def mood(name: str = "test", **tracks: Any) -> Any:
    return model.parse_mood({"schema": 1, "name": name, "description": "A test mood.",
                             "variants": [tracks]})


def roll(start: int, duration: int, speed: float = 0.5, turn: float = 0, **more: Any) -> dict:
    return {"start": start, "duration": duration, "type": "roll", "speed": speed, "turn": turn,
            **more}


def colour(start: int, duration: int, color: Any = "red", **more: Any) -> dict:
    return {"start": start, "duration": duration, "type": "color", "color": color, **more}


def command_for(op: Any) -> Any:
    """What the player should send for a scheduled op (base heading 0)."""
    return {
        "roll": lambda: protocol.roll(op.speed, op.heading),
        "stop": lambda: protocol.stop(op.heading),
        "turn": lambda: protocol.roll(0, op.heading),
        "raw": lambda: protocol.raw_motors(op.left, op.right),
        "stabilise": lambda: protocol.set_stabilisation(True),
        "level": lambda: protocol.self_level(),
        "rgb": lambda: protocol.set_rgb(*op.rgb),
        "aim": lambda: protocol.set_back_led(op.level),
    }[op.kind]()


class TimedTransport(FakeTransport):
    def __init__(self, clock: FakeClock, power: object = OK) -> None:
        super().__init__(power)
        self.clock = clock
        self.times: list[float] = []
        self.connected = True
        self.connects = 0

    async def send(self, command: object, *, want_reply: bool = False, connect: bool = True,
                   urgent: bool = False) -> None:
        if not self.connected:
            if connect:
                self.connects += 1
            return
        self.times.append(self.clock())
        await super().send(command, want_reply=want_reply, connect=connect, urgent=urgent)


class PlayerHarness(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.transport = TimedTransport(self.clock)
        self.motion = motion.MotionController(self.transport, self.clock.sleep)
        self.lights = lights_module.LightController(self.transport)
        self.statuses: list[Any] = []
        self.player = self.make_player(self.clock.sleep)

    def make_player(self, sleep: Any) -> Any:
        return player_module.MoodPlayer(
            self.motion, self.lights, sleep=sleep, clock=self.clock,
            on_status=self.statuses.append, seed_factory=lambda: 11,
        )

    async def play(self, item: Any, **options: Any) -> None:
        await self.player.start(item, options.pop("intensity", NORMAL), **options)
        await self.player.wait()

    def moving_rolls(self) -> list[Any]:
        return [c for c in self.transport.sent if c.cid == ROLL_CID and c.data[0] > 0]


class TimingTests(PlayerHarness):
    MOOD = mood(motion=[roll(0, 600), roll(1000, 400, turn=90)],
                main=[colour(0, 500, transition="fade"), colour(700, 400, transition="pulse",
                                                                 count=2)],
                aim=[{"start": 100, "duration": 0, "type": "level", "brightness": 200}])

    async def test_plays_sent_ops_at_scheduled_times(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        start = self.clock()
        await self.play(self.MOOD)
        plan = self.player.last_plan
        sent = schedule_module.schedule(schedule_module.expand(plan, start_rgb=(0, 0, 0),
                                                               start_aim=0))
        actual = [round((t - start) * 1000) for t in self.transport.times[:len(sent)]]
        for expected, at in zip([s.at for s in sent], actual, strict=True):
            self.assertLessEqual(abs(expected - at), 50)

    async def test_preview_matches_real_command_stream(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        await self.play(self.MOOD, seed=4)
        plan = compiler.compile_mood(self.MOOD, limits=self.motion.limits, mode=Mode.FLOOR,
                                     intensity=NORMAL, seed=4)
        sent = schedule_module.schedule(schedule_module.expand(plan, start_rgb=(0, 0, 0),
                                                               start_aim=0))
        self.assertEqual(self.transport.sent[:len(sent)], [command_for(s.op) for s in sent])

    async def test_seed_comes_from_factory_when_not_given(self) -> None:
        await self.play(self.MOOD)
        self.assertEqual(self.player.last_plan.seed, 11)


class SlowTransport(TimedTransport):
    """Like api.py: wait 50 ms after the previous write finished, and each write takes
    20 ms, so a busy queue falls further behind with every command."""

    last_write_end: float | None = None

    async def send(self, command: object, *, want_reply: bool = False, connect: bool = True,
                   urgent: bool = False) -> None:
        if self.last_write_end is not None:
            await self.clock.sleep(max(0.0, self.last_write_end + 0.05 - self.clock()))
        await super().send(command, want_reply=want_reply, connect=connect, urgent=urgent)
        self.clock.advance(0.02)
        self.last_write_end = self.clock()


class SafetyTests(PlayerHarness):
    async def test_regression_roll_ends_on_time_when_sends_fall_behind(self) -> None:
        self.transport = SlowTransport(self.clock)
        self.motion = motion.MotionController(self.transport, self.clock.sleep)
        self.lights = lights_module.LightController(self.transport)
        self.player = self.make_player(self.clock.sleep)
        self.motion.set_mode(Mode.FLOOR)
        # Both lights fade throughout a 2 s roll: more traffic than the link can carry.
        await self.play(mood(
            motion=[roll(0, 2000)],
            main=[colour(0, 2000, "blue", transition="fade")],
            aim=[{"start": 0, "duration": 2000, "type": "level", "brightness": 255,
                  "transition": "fade"}],
        ))
        sends = list(zip(self.transport.times, self.transport.sent, strict=True))
        roll_at = next(t for t, c in sends if c.cid == ROLL_CID and c.data[0] > 0)
        stop_at = next(t for t, c in sends if c.cid == ROLL_CID and c.data[0] == 0
                       and t > roll_at)
        # Planned 2000 ms, plus the 50 ms continuation margin, plus finishing the write in
        # flight and the stop's own wait (2 x (50 + 20) ms) -- not the queue's whole backlog.
        self.assertLessEqual(round((stop_at - roll_at) * 1000), 2000 + 50 + 140)

    async def test_lights_only_while_charging_sends_no_motion(self) -> None:
        self.transport.power = CHARGING
        await self.play(mood(motion=[roll(0, 300)], main=[colour(0, 300)]))
        motion_commands = [c for c in self.transport.sent if c.cid == ROLL_CID]
        self.assertEqual(motion_commands, [protocol.stop(0)])
        self.assertIn(protocol.set_rgb(255, 0, 0), self.transport.sent)

    async def test_power_arriving_mid_run_keeps_run_lights_only(self) -> None:
        self.transport.power_fresh = False
        await self.player.start(mood(motion=[roll(100, 300, speed=1.0)]), NORMAL)
        self.transport.power_fresh = True
        await self.player.wait()
        self.assertEqual(self.moving_rolls(), [])

    async def test_table_top_collision_fails_run(self) -> None:
        async def collide(seconds: float) -> None:
            self.motion.notify_collision(protocol.CollisionReport(90.0, 25))
            await self.clock.sleep(seconds)

        self.player = self.make_player(collide)
        await self.play(mood(motion=[roll(0, 400, speed=1.0),
                                     roll(400, 400, speed=1.0, reverse=True)]))
        self.assertEqual((self.player.status.state, self.player.status.detail),
                         ("failed", "collision"))
        self.assertEqual(len(self.moving_rolls()), 1)

    async def test_floor_light_bump_cuts_roll_and_continues(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        start = self.clock()

        async def bump_once(seconds: float) -> None:
            if not getattr(bump_once, "done", False) and self.clock() - start >= 0.2:
                bump_once.done = True  # type: ignore[attr-defined]
                self.motion.notify_collision(protocol.CollisionReport(100.0, 25))
            await self.clock.sleep(seconds)

        self.player = self.make_player(bump_once)
        await self.play(mood(motion=[roll(0, 1000), {"start": 1500, "duration": 100,
                                                     "type": "turn", "turn": 90}]))
        stops = [t - start for t, c in zip(self.transport.times, self.transport.sent)
                 if c == protocol.stop(0)]
        self.assertLess(stops[0], 0.3)
        self.assertIn(protocol.roll(0, 90), self.transport.sent)
        self.assertEqual(self.player.status.state, "finished")

    async def test_runtime_refusal_reported_in_status(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        await self.player.start(mood(motion=[roll(0, 500, speed=1.0),
                                             roll(600, 500, speed=1.0)]), NORMAL)
        await self.clock.sleep(0)
        self.motion.set_mode(Mode.TABLE_TOP)  # second roll now breaks the 15 cm budget
        await self.player.wait()
        self.assertEqual(self.player.refusals, 1)
        self.assertTrue(self.player.status.detail.startswith("refused: "))

    async def test_runtime_cut_reported_as_time_limit(self) -> None:
        await self.play(mood(main=[colour(0, 10_000), colour(10_000, 10_000)]))
        self.assertEqual((self.player.status.state, self.player.status.detail),
                         ("finished", "time limit"))
        self.assertLessEqual(sum(self.clock.sleeps), 15.1)


class LifecycleTests(PlayerHarness):
    async def test_finish_restores_lights(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        await self.play(mood(main=[colour(0, 300)]))
        self.assertEqual(self.transport.sent[-3:], [protocol.stop(), protocol.set_rgb(0, 0, 255),
                                                    protocol.set_back_led(0)])
        self.assertEqual(self.player.status, player_module.BehaviourStatus("finished", "test", None))

    async def test_cancel_stops_and_restores(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        self.transport.sent.clear()
        await self.player.start(mood(main=[colour(0, 5000)]), NORMAL)
        await self.clock.sleep(0)
        await self.player.cancel()
        self.assertEqual(self.transport.sent[-3:], [protocol.stop(), protocol.set_rgb(0, 0, 255),
                                                    protocol.set_back_led(0)])
        self.assertEqual(self.player.status.state, "cancelled")

    async def test_new_start_supersedes_without_restore(self) -> None:
        await self.lights.set_main_light(rgb=(0, 0, 255), brightness=255, on=True)
        await self.player.start(mood("first", main=[colour(0, 5000)]), NORMAL)
        await self.clock.sleep(0)
        await self.player.start(mood("second", main=[colour(0, 100, "green")]), NORMAL)
        await self.clock.sleep(0)
        shown = [c for c in self.transport.sent if c.cid == 0x20]
        self.assertEqual(shown[-1], protocol.set_rgb(*model.MOOD_COLOURS["green"]))
        self.assertIn(("first", "cancelled"), [(s.behaviour, s.state) for s in self.statuses])
        await self.player.wait()
        self.assertEqual(self.player.status.behaviour, "second")

    async def test_overlapping_starts_leave_no_orphan(self) -> None:
        long = mood("x", main=[colour(0, 50_000)])
        await self.player.start(long, NORMAL)
        await self.clock.sleep(0)
        await asyncio.gather(self.player.start(long, NORMAL), self.player.start(long, NORMAL))
        await self.player.cancel()
        await asyncio.sleep(0)
        live = [t.get_name() for t in asyncio.all_tasks()
                if t.get_name().startswith("bb8 ") and not t.done()]
        self.assertEqual(live, [])

    async def test_drop_mid_run_does_not_reconnect(self) -> None:
        self.motion.set_mode(Mode.FLOOR)
        await self.player.start(mood(motion=[roll(0, 400), roll(500, 400)],
                                     main=[colour(0, 900, transition="fade")]), NORMAL)
        await self.clock.sleep(0)
        self.transport.connected = False
        await self.player.wait()
        await self.player.cancel()
        self.assertEqual(self.transport.connects, 0)

    async def test_transport_error_fails_without_restore(self) -> None:
        self.transport.fail_with = RuntimeError("link lost")
        await self.play(mood(main=[colour(0, 100)]))
        self.assertEqual((self.player.status.state, self.player.status.detail),
                         ("failed", "link lost"))

    async def test_report_failure_publishes_failed(self) -> None:
        self.player.report_failure("happy", "unreachable")
        self.assertEqual(self.player.status,
                         player_module.BehaviourStatus("failed", "happy", "unreachable"))


if __name__ == "__main__":
    unittest.main()
