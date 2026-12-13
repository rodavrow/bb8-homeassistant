"""Protocol tests: golden packets from bb8-esphome's hardware-verified host tests.

Run with: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import inspect
import unittest

from fakes import load

protocol = load("protocol")


class EncodeTests(unittest.TestCase):
    def test_roll_golden_packet(self) -> None:
        packet = protocol.encode(protocol.roll(0x30, 0x1E), seq=1)
        self.assertEqual(packet, bytes.fromhex("ffff0230010530001e0178"))

    def test_ping_golden_packet(self) -> None:
        self.assertEqual(protocol.encode(protocol.ping(), 1), bytes.fromhex("ffff00010101fc"))

    def test_checksum_wraps(self) -> None:
        self.assertEqual(protocol.checksum(bytes([0xFF] * 3 + [7] + [0xFF] * 6)), 0x01)

    def test_sleep_payload_is_always_zero(self) -> None:
        self.assertEqual(protocol.sleep().data, bytes(5))
        self.assertEqual(dict(inspect.signature(protocol.sleep).parameters), {})

    def test_set_rgb_three_bytes(self) -> None:
        self.assertEqual(protocol.set_rgb(1, 2, 3), protocol.Command(0x02, 0x20, b"\x01\x02\x03"))

    def test_stop_is_roll_speed_zero_go(self) -> None:
        self.assertEqual(protocol.stop(), protocol.Command(0x02, 0x30, bytes([0, 0, 0, 1])))

    def test_raw_motors_signed(self) -> None:
        self.assertEqual(protocol.raw_motors(-100, 100).data, bytes([2, 100, 1, 100]))
        self.assertEqual(protocol.raw_motors(0, 0).data, bytes([0, 0, 0, 0]))

    def test_encoders_reject_out_of_range(self) -> None:
        bad_calls = (
            lambda: protocol.set_rgb(256, 0, 0),
            lambda: protocol.roll(256, 0),
            lambda: protocol.roll(0, 360),
            lambda: protocol.raw_motors(300, 0),
            lambda: protocol.set_back_led(-1),
            lambda: protocol.set_heading(360),
            lambda: protocol.encode(protocol.ping(), 0),
        )
        for call in bad_calls:
            with self.subTest(call=call), self.assertRaises(ValueError):
                call()

    def test_next_seq_skips_zero(self) -> None:
        self.assertEqual(protocol.next_seq(255), 1)
        self.assertEqual(protocol.next_seq(1), 2)

    def test_self_level_and_collision_payloads(self) -> None:
        self.assertEqual(protocol.self_level().data, bytes([1, 0, 0, 0]))
        self.assertEqual(
            protocol.configure_collision().data, bytes([1, 0x64, 0x64, 0x64, 0x64, 0x32])
        )

    def test_roll_heading_is_big_endian(self) -> None:
        self.assertEqual(protocol.roll(10, 300).data, bytes([10, 0x01, 0x2C, 1]))

    def test_core_command_ids(self) -> None:
        self.assertEqual(protocol.get_version(), protocol.Command(0x00, 0x02))
        self.assertEqual(protocol.get_power_state(), protocol.Command(0x00, 0x20))
        self.assertEqual(protocol.set_power_notify(True), protocol.Command(0x00, 0x21, b"\x01"))
        self.assertEqual(protocol.set_back_led(7), protocol.Command(0x02, 0x21, b"\x07"))


if __name__ == "__main__":
    unittest.main()
