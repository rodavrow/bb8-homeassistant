"""Sphero v1 BLE protocol for BB-8: pure packet building and parsing, no I/O.

Characteristic UUIDs, the unlock handshake, packet framing, checksum and the
command table are taken from Stephen Cross's hardware-verified ESPHome component
(https://github.com/scross01/bb8-esphome, MIT). ``set_heading`` follows the Sphero
v1 API as documented by gobot and spherov2 and is not yet verified on BB-8.
"""

from __future__ import annotations

from dataclasses import dataclass

_UUID_TEMPLATE = "22bb746f-{}-7554-2d6f-726568705327"
CHAR_WAKE = _UUID_TEMPLATE.format("2bbf")
CHAR_TX_POWER = _UUID_TEMPLATE.format("2bb2")
CHAR_ANTI_DOS = _UUID_TEMPLATE.format("2bbd")
CHAR_COMMANDS = _UUID_TEMPLATE.format("2ba1")
CHAR_RESPONSES = _UUID_TEMPLATE.format("2ba6")

ANTI_DOS_UNLOCK = b"011i3"
TX_POWER_VALUE = b"\x07"
WAKE_VALUE = b"\x01"

SOP1 = 0xFF
SOP2_SYNC = 0xFF
SOP2_ASYNC = 0xFE

DID_CORE = 0x00
DID_SPHERO = 0x02

# Encoders that move the droid. Only motion.py may call them (enforced by a test).
MOTION_ENCODERS = frozenset({"roll", "stop", "raw_motors", "self_level", "set_heading"})


@dataclass(frozen=True, slots=True)
class Command:
    """A device/command id pair with its payload, before framing."""

    did: int
    cid: int
    data: bytes = b""


def _require_byte(name: str, value: int, low: int = 0, high: int = 255) -> int:
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {value}")
    return value


def checksum(body: bytes) -> int:
    """Sphero v1 checksum: bitwise NOT of the byte sum modulo 256."""
    return ~(sum(body) % 256) & 0xFF


def next_seq(seq: int) -> int:
    """Next sequence number in 1..255; 0 is skipped as in the reference."""
    return 1 if seq >= 255 else seq + 1


def encode(command: Command, seq: int) -> bytes:
    """Frame a command: ``FF FF DID CID SEQ DLEN DATA… CHK``.

    SOP2 is always 0xFF, as in the hardware-verified reference; callers that do
    not want to wait simply ignore the reply.
    """
    _require_byte("seq", seq, 1, 255)
    if len(command.data) > 254:
        raise ValueError("command data must be at most 254 bytes")
    body = bytes((command.did, command.cid, seq, len(command.data) + 1)) + command.data
    return bytes((SOP1, SOP2_SYNC)) + body + bytes((checksum(body),))


def ping() -> Command:
    return Command(DID_CORE, 0x01)


def get_version() -> Command:
    return Command(DID_CORE, 0x02)


def get_power_state() -> Command:
    return Command(DID_CORE, 0x20)


def set_power_notify(enabled: bool) -> Command:
    return Command(DID_CORE, 0x21, b"\x01" if enabled else b"\x00")


def sleep() -> Command:
    """Sleep with no timed wake. BB-8 keeps advertising and wakes on reconnect.

    Deliberately takes no arguments: a wakeup of 0xFFFF is believed to request
    deep sleep with Bluetooth off, which only the charging base can undo.
    """
    return Command(DID_CORE, 0x22, bytes(5))


def set_rgb(red: int, green: int, blue: int) -> Command:
    for name, value in (("red", red), ("green", green), ("blue", blue)):
        _require_byte(name, value)
    return Command(DID_SPHERO, 0x20, bytes((red, green, blue)))


def set_back_led(brightness: int) -> Command:
    return Command(DID_SPHERO, 0x21, bytes((_require_byte("brightness", brightness),)))


def roll(speed: int, heading: int) -> Command:
    """Roll at ``speed`` (0-255) towards ``heading`` (0-359 degrees), mode Go."""
    _require_byte("speed", speed)
    _require_byte("heading", heading, 0, 359)
    return Command(DID_SPHERO, 0x30, bytes((speed, heading >> 8, heading & 0xFF, 0x01)))


def stop() -> Command:
    """Decelerate to a stop (roll at speed 0, mode Go), as the reference does."""
    return Command(DID_SPHERO, 0x30, bytes((0, 0, 0, 0x01)))


def _motor(power: int) -> tuple[int, int]:
    _require_byte("motor power", power, -255, 255)
    if power > 0:
        return 0x01, power
    if power < 0:
        return 0x02, -power
    return 0x00, 0


def raw_motors(left: int, right: int) -> Command:
    """Drive the motors directly; positive is forward, negative reverse."""
    left_mode, left_power = _motor(left)
    right_mode, right_power = _motor(right)
    return Command(DID_SPHERO, 0x33, bytes((left_mode, left_power, right_mode, right_power)))


def self_level() -> Command:
    """Start self-levelling ("center head") with the firmware defaults."""
    return Command(DID_SPHERO, 0x09, bytes((0x01, 0x00, 0x00, 0x00)))


def configure_collision() -> Command:
    """Enable collision detection with the reference thresholds."""
    return Command(DID_SPHERO, 0x12, bytes((0x01, 0x64, 0x64, 0x64, 0x64, 0x32)))


def set_heading(heading: int) -> Command:
    """Make the current orientation ``heading`` degrees. Unverified on BB-8."""
    _require_byte("heading", heading, 0, 359)
    return Command(DID_SPHERO, 0x01, bytes((heading >> 8, heading & 0xFF)))
