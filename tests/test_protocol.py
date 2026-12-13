"""Protocol tests: golden packets from bb8-esphome's hardware-verified host tests.

Run with: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import inspect
import unittest

from hypothesis import given, strategies as st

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

    def test_stop_keeps_the_given_heading(self) -> None:
        self.assertEqual(protocol.stop(270).data, bytes([0, 0x01, 0x0E, 1]))
        self.assertEqual(protocol.stop().data, bytes([0, 0, 0, 1]))

    def test_set_stabilisation_payload(self) -> None:
        self.assertEqual(protocol.set_stabilisation(True), protocol.Command(0x02, 0x02, b"\x01"))

    def test_roll_heading_is_big_endian(self) -> None:
        self.assertEqual(protocol.roll(10, 300).data, bytes([10, 0x01, 0x2C, 1]))

    def test_core_command_ids(self) -> None:
        self.assertEqual(protocol.get_version(), protocol.Command(0x00, 0x02))
        self.assertEqual(protocol.get_power_state(), protocol.Command(0x00, 0x20))
        self.assertEqual(protocol.set_power_notify(True), protocol.Command(0x00, 0x21, b"\x01"))
        self.assertEqual(protocol.set_back_led(7), protocol.Command(0x02, 0x21, b"\x07"))



def frame_sync(mrsp: int, seq: int, data: bytes) -> bytes:
    body = bytes((mrsp, seq, len(data) + 1)) + data
    return b"\xff\xff" + body + bytes((protocol.checksum(body),))


def frame_async(id_code: int, data: bytes) -> bytes:
    length = len(data) + 1
    body = bytes((id_code, length >> 8, length & 0xFF)) + data
    return b"\xff\xfe" + body + bytes((protocol.checksum(body),))


class ReassemblerTests(unittest.TestCase):
    def test_sync_reply_single_chunk(self) -> None:
        messages = protocol.Reassembler().feed(frame_sync(0, 5, b"\x01\x02"))
        self.assertEqual(messages, [protocol.SyncReply(0, 5, b"\x01\x02")])

    def test_async_power_split_across_chunks(self) -> None:
        frame = frame_async(0x01, b"\x02")
        for split in range(1, len(frame)):
            with self.subTest(split=split):
                reassembler = protocol.Reassembler()
                messages = reassembler.feed(frame[:split]) + reassembler.feed(frame[split:])
                self.assertEqual(messages, [protocol.AsyncMessage(0x01, b"\x02")])

    def test_bad_checksum_dropped_then_resyncs(self) -> None:
        corrupt = bytearray(frame_sync(0, 1, b"\x09"))
        corrupt[-1] ^= 0x55
        good = frame_sync(0, 2, b"\x08")
        messages = protocol.Reassembler().feed(bytes(corrupt) + good)
        self.assertEqual(messages, [protocol.SyncReply(0, 2, b"\x08")])

    def test_oversized_length_resyncs(self) -> None:
        good = frame_async(0x07, b"\x00")
        messages = protocol.Reassembler().feed(bytes.fromhex("fffe077fff") + good)
        self.assertEqual(messages, [protocol.AsyncMessage(0x07, b"\x00")])

    def test_buffer_never_exceeds_cap(self) -> None:
        reassembler = protocol.Reassembler()
        reassembler.feed(b"\xff\xfe\x01\x00\x7f" + bytes(1000))
        self.assertLessEqual(reassembler.buffered, protocol.MAX_BUFFER)

    @given(
        st.lists(
            st.tuples(st.booleans(), st.integers(0, 255), st.binary(max_size=20)),
            min_size=1,
            max_size=6,
        ),
        st.lists(st.integers(1, 200), max_size=10),
    )
    def test_reassembler_any_split_yields_same_messages(self, frames, cuts) -> None:
        stream = b"".join(
            frame_async(ident, data) if is_async else frame_sync(0, ident, data)
            for is_async, ident, data in frames
        )
        expected = protocol.Reassembler().feed(stream)
        self.assertEqual(len(expected), len(frames))
        reassembler = protocol.Reassembler()
        got = []
        points = sorted({c % len(stream) for c in cuts} | {0, len(stream)})
        for start, end in zip(points, points[1:]):
            got += reassembler.feed(stream[start:end])
        self.assertEqual(got, expected)

    @given(st.binary(max_size=300).map(lambda b: bytes(x % 0xFF for x in b)))
    def test_reassembler_noise_without_ff_never_yields(self, noise) -> None:
        self.assertEqual(protocol.Reassembler().feed(noise), [])


class ParserTests(unittest.TestCase):
    def test_parse_power_reply(self) -> None:
        report = protocol.parse_power_reply(bytes([1, 2, 0x03, 0x34, 0, 0, 0, 0]))
        self.assertEqual(report, protocol.PowerReport(protocol.PowerState.OK, 8.2))

    def test_parse_power_reply_too_short(self) -> None:
        self.assertIsNone(protocol.parse_power_reply(b"\x01\x02"))

    def test_parse_power_reply_unknown_state(self) -> None:
        self.assertIsNone(protocol.parse_power_reply(bytes([1, 9, 3, 0x34])))

    def test_parse_power_async_bare_state(self) -> None:
        report = protocol.parse_power_async(b"\x01")
        self.assertEqual(report, protocol.PowerReport(protocol.PowerState.CHARGING, None))

    def test_parse_power_async_full_form(self) -> None:
        report = protocol.parse_power_async(bytes([1, 3, 0x02, 0xD0, 0, 0, 0, 0]))
        self.assertEqual(report, protocol.PowerReport(protocol.PowerState.LOW, 7.2))

    def test_parse_collision(self) -> None:
        data = bytes(7) + bytes([0, 3, 0, 4, 9]) + bytes(4)
        self.assertEqual(protocol.parse_collision(data), protocol.CollisionReport(5.0, 9))

    def test_parse_collision_negative_magnitudes(self) -> None:
        data = bytes(7) + bytes([0xFF, 0xFD, 0xFF, 0xFC, 1]) + bytes(4)
        self.assertEqual(protocol.parse_collision(data), protocol.CollisionReport(5.0, 1))

    def test_parse_collision_short(self) -> None:
        self.assertIsNone(protocol.parse_collision(bytes(10)))

    def test_parse_version(self) -> None:
        self.assertEqual(protocol.parse_version(bytes([1, 2, 3, 4, 5])), "4.5.0")
        self.assertIsNone(protocol.parse_version(bytes(3)))

    def test_battery_percent(self) -> None:
        cases = {8.4: 100, 7.0: 0, 7.7: 50, 9.5: None, 1.0: None, 8.6: 100, 6.5: 0}
        for voltage, expected in cases.items():
            with self.subTest(voltage=voltage):
                self.assertEqual(protocol.battery_percent(voltage), expected)


if __name__ == "__main__":
    unittest.main()
