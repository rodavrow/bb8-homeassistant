"""Built-in behaviours: emotions an agent can pick, plus ported motion scripts.

Descriptions describe the feeling, not the motion, because an LLM chooses from
them. Table top behaviours move in out-and-back pairs so they stay where they
started. ``droid_wake``, ``shimmy``, ``rainbow_dance``, ``panic_spin``,
``figure_eight``, ``patrol_circle``, ``droid_charge`` and ``motor_wiggle`` are
adapted from the example scripts in Stephen Cross's bb8-esphome (MIT).
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .steps import (
    Aim,
    Behaviour,
    CenterHead,
    Light,
    Num,
    Repeat,
    Roll,
    Step,
    Stop,
    Wait,
    Wiggle,
)


def turn(offset: Num, ms: Num) -> Roll:
    """Turn in place to ``offset`` degrees from the starting heading."""
    return Roll(offset, 0, ms)


def hop(speed: float, ms: int, offset: float = 0) -> tuple[Step, ...]:
    """Roll out and straight back, then face the starting heading again."""
    return (
        Roll(offset, speed, ms),
        Roll(offset, speed, ms, reverse=True),
        turn(0, 250),
    )


def shake(degrees: float, ms: Num, count: int) -> Repeat:
    """Quick left-right head shake; which side goes first is random."""
    return Repeat(count, (turn(degrees, ms), turn(-degrees, ms)), mirror=True)


def flash(colour: str, other: str, ms: int, count: int) -> Repeat:
    return Repeat(count, (Light(colour), Wait(ms), Light(other), Wait(ms)))


def emotion(name: str, description: str, *steps: Step, tags: tuple[str, ...] = ()) -> Behaviour:
    return Behaviour(name, description, ("emotion", *tags), tuple(steps))


EMOTIONS: tuple[Behaviour, ...] = (
    emotion(
        "happy",
        "Content and cheerful, pleased with how things are going.",
        Light("warm_yellow", fade_ms=200),
        Aim(255),
        shake(25, (130, 170), 2),
        *hop(0.5, 300),
        tags=("positive",),
    ),
    emotion(
        "excited",
        "Thrilled and bursting with energy, can't sit still.",
        Repeat(
            3,
            (Light("orange"), turn(35, 110), Light("yellow"), turn(-35, 110)),
            mirror=True,
        ),
        *hop(0.8, 350),
        flash("orange", "yellow", 80, 2),
        Light("orange"),
        tags=("positive",),
    ),
    emotion(
        "curious",
        "Interested and wants a closer look at something.",
        Light("cyan", fade_ms=400),
        Repeat(
            1,
            (
                turn(50, 600),
                Wait((400, 700)),
                Roll(50, 0.3, 250),
                Roll(50, 0.3, 250, reverse=True),
                turn(50, 300),
                Wait((300, 500)),
                turn(0, 500),
            ),
            mirror=True,
        ),
        tags=("neutral",),
    ),
    emotion(
        "confused",
        "Puzzled and doesn't understand what just happened.",
        Light("purple", fade_ms=300),
        Repeat(
            1,
            (
                turn(-20, (300, 400)),
                Wait((300, 500)),
                turn(20, (300, 400)),
                Wait((300, 500)),
                turn(120, 700),
                Wait(300),
                turn(0, 500),
            ),
            mirror=True,
        ),
        tags=("neutral",),
    ),
    emotion(
        "thinking",
        "Processing and considering something carefully.",
        Repeat(
            3,
            (
                Light("blue", fade_ms=400),
                turn(10, 200),
                Light("dim_blue", fade_ms=400),
                turn(-10, 200),
            ),
            mirror=True,
        ),
        Light("blue"),
        tags=("neutral",),
    ),
    emotion(
        "agree",
        "Yes, nodding along in agreement.",
        Light("green"),
        Aim(255),
        Repeat(2, hop(0.4, 180)),
        tags=("response",),
    ),
    emotion(
        "disagree",
        "No, shaking its head in disagreement.",
        Light("red_orange"),
        Repeat(3, (Aim(255), turn(30, 150), Aim(40), turn(-30, 150)), mirror=True),
        Aim(255),
        turn(0, 150),
        tags=("response",),
    ),
    emotion(
        "sad",
        "Disappointed and feeling down.",
        Light("blue", fade_ms=300),
        Light("dim_blue", fade_ms=1200),
        Aim(0),
        Repeat(1, (turn(150, 900),), mirror=True),
        Wait((1500, 2000)),
        tags=("negative",),
    ),
    emotion(
        "scared",
        "Frightened and backing away from something.",
        flash("white", "off", 60, 3),
        Light("white"),
        Roll(0, 0.7, 350, reverse=True),
        Repeat(4, (turn(170, 70), turn(190, 70))),
        Wait((300, 500)),
        Roll(0, 0.4, 600),
        tags=("negative",),
    ),
    emotion(
        "angry",
        "Annoyed and frustrated.",
        Repeat(2, (Light("red"), Wait(150), Light((90, 0, 0)), Wait(150))),
        shake(40, 90, 3),
        *hop(0.9, 200),
        Light("red"),
        tags=("negative",),
    ),
    emotion(
        "shy",
        "Embarrassed and bashful.",
        Light("pink", fade_ms=500),
        Repeat(
            1,
            (
                turn(120, 800),
                Wait((600, 900)),
                turn(40, 400),
                Wait(500),
                turn(120, 400),
                Wait((500, 800)),
                turn(0, 800),
            ),
            mirror=True,
        ),
        tags=("neutral",),
    ),
    emotion(
        "proud",
        "Pleased with itself after doing something well.",
        Light("gold", fade_ms=400),
        Aim(255),
        turn(91, 500),
        turn(180, 500),
        turn(270, 500),
        turn(0, 500),
        Wait(1000),
        tags=("positive",),
    ),
    emotion(
        "love",
        "Full of affection and fondness.",
        Repeat(
            2,
            (
                Light("pink_red", fade_ms=150),
                Wait(120),
                Light((60, 0, 20), fade_ms=150),
                Wait(100),
                Light("pink_red", fade_ms=120),
                Wait(500),
            ),
        ),
        shake(15, 400, 2),
        tags=("positive",),
    ),
    emotion(
        "surprised",
        "Startled, as if saying whoa!",
        Light("white"),
        Roll(0, 0.8, 250, reverse=True),
        Wait((600, 900)),
        Roll(0, 0.4, 500),
        Light("blue", fade_ms=400),
        tags=("neutral",),
    ),
    emotion(
        "sleepy",
        "Tired and winding down for a rest.",
        Light("blue", fade_ms=600),
        Light("dim_blue", fade_ms=1500),
        shake(10, 700, 2),
        Aim(120),
        Wait(300),
        Aim(40),
        Wait(300),
        Aim(0),
        Wait(800),
        tags=("neutral",),
    ),
    emotion(
        "greeting",
        "Saying hello and welcoming someone.",
        Light("blue_white"),
        Aim(255),
        Roll(0, 0.5, 400),
        shake(30, 150, 2),
        Roll(0, 0.5, 400, reverse=True),
        turn(0, 300),
        tags=("social",),
    ),
    emotion(
        "goodbye",
        "Saying see you later as someone leaves.",
        Light("blue"),
        shake(20, 200, 2),
        turn(180, 1000),
        Light("dim_blue", fade_ms=1200),
        Light("off", fade_ms=800),
        tags=("social",),
    ),
    emotion(
        "alert",
        "Attention, something needs noticing right now.",
        flash("amber", "off", 120, 4),
        Repeat(1, (turn((60, 90), 250),), mirror=True),
        Light("amber"),
        Wait(700),
        turn(0, 400),
        tags=("attention",),
    ),
    emotion(
        "celebrate",
        "Party time, a big success to celebrate.",
        Repeat(
            2,
            (
                Light("red"),
                turn(91, 250),
                Light("yellow"),
                turn(180, 250),
                Light("green"),
                turn(270, 250),
                Light("blue"),
                turn(0, 250),
            ),
        ),
        *hop(0.6, 300),
        Light("purple"),
        tags=("positive",),
    ),
)

PORTED: tuple[Behaviour, ...] = (
    Behaviour(
        "droid_wake",
        "Waking up and booting into the day.",
        ("routine",),
        (
            Light((0, 0, 40)),
            Wait(500),
            Light((0, 0, 120)),
            Wait(500),
            Aim(255),
            *hop(0.4, 450),
            CenterHead(),
            Light("blue"),
        ),
    ),
    Behaviour(
        "shimmy",
        "A playful little shimmy.",
        ("routine",),
        (
            Repeat(3, (Aim(255), turn(30, 150), turn(-30, 150), Aim(40), turn(30, 150),
                       turn(-30, 150))),
            Aim(255),
            turn(0, 150),
        ),
    ),
    Behaviour(
        "rainbow_dance",
        "A colourful dance through the rainbow.",
        ("routine",),
        (
            Repeat(
                3,
                (
                    Light("red"),
                    Wait(700),
                    Light("green"),
                    Wait(700),
                    Light("blue"),
                    Wait(700),
                    turn(91, 300),
                    turn(180, 300),
                    turn(270, 300),
                    turn(0, 300),
                ),
            ),
            Light("white"),
        ),
    ),
    Behaviour(
        "panic_spin",
        "Full alarm, panicking about something urgent.",
        ("routine", "alarm"),
        (
            Repeat(
                4,
                (
                    Light("red"),
                    turn(91, 100),
                    turn(180, 100),
                    turn(270, 100),
                    turn(0, 100),
                    Light("off"),
                    Wait(200),
                ),
            ),
            Light("white"),
        ),
        floor_only=True,
    ),
    Behaviour(
        "figure_eight",
        "Showing off by tracing a figure eight.",
        ("routine",),
        (
            Repeat(
                2,
                (
                    Roll(0, 0.5, 800),
                    Roll(91, 0.5, 800),
                    Roll(180, 0.5, 800),
                    Roll(270, 0.5, 800),
                    Roll(0, 0.5, 800),
                    Roll(270, 0.5, 800),
                    Roll(180, 0.5, 800),
                    Roll(91, 0.5, 800),
                ),
            ),
            Stop(),
        ),
        floor_only=True,
    ),
    Behaviour(
        "patrol_circle",
        "On patrol, checking the area.",
        ("routine",),
        (
            Light("green"),
            Roll(0, 0.55, 1000),
            Roll(91, 0.55, 1000),
            Roll(180, 0.55, 1000),
            Roll(270, 0.55, 1000),
            Stop(),
            Light("blue"),
        ),
        floor_only=True,
    ),
    Behaviour(
        "droid_charge",
        "Charging forward heroically, then back.",
        ("routine",),
        (
            Light("blue"),
            Roll(0, 1.0, 1200),
            Wait(300),
            Light("orange"),
            Roll(0, 1.0, 1200, reverse=True),
            Light("blue"),
            turn(0, 300),
        ),
        floor_only=True,
    ),
    Behaviour(
        "motor_wiggle",
        "A quick wiggle on the spot.",
        ("routine",),
        (Wiggle(0.8, 600), Stop()),
        floor_only=True,
    ),
)

BEHAVIOURS: tuple[Behaviour, ...] = EMOTIONS + PORTED
BY_NAME: Mapping[str, Behaviour] = MappingProxyType({b.name: b for b in BEHAVIOURS})
TABLE_TOP_NAMES: tuple[str, ...] = tuple(b.name for b in BEHAVIOURS if not b.floor_only)
