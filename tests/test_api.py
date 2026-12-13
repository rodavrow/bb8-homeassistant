"""Connection-layer tests with fake bleak/HA modules; no hardware needed."""

from __future__ import annotations

import asyncio
import sys
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fakes import FakeClock, load, module, unload_all

protocol = load("protocol")


class FakeBleakError(Exception):
    pass


def frame_sync(seq: int, data: bytes) -> bytes:
    body = bytes((0, seq, len(data) + 1)) + data
    return b"\xff\xff" + body + bytes((protocol.checksum(body),))


def frame_async(id_code: int, data: bytes) -> bytes:
    length = len(data) + 1
    body = bytes((id_code, length >> 8, length & 0xFF)) + data
    return b"\xff\xfe" + body + bytes((protocol.checksum(body),))


POWER_OK = bytes([1, 2, 0x03, 0x02, 0, 0, 0, 0])  # OK, 7.70 V
VERSION = bytes([1, 2, 3, 4, 7])


class FakeClient:
    def __init__(self) -> None:
        self.is_connected = True
        self.writes: list[tuple[str, bytes, bool]] = []
        self.notify_uuid: str | None = None
        self.callback: Any = None
        self.on_disconnect: Any = None
        self.replies: dict[int, bytes | None] = {0x20: POWER_OK, 0x02: VERSION}
        self.write_error: BaseException | None = None
        self.services = SimpleNamespace(
            get_characteristic=lambda uuid: object() if uuid == protocol.CHAR_COMMANDS else None
        )

    async def start_notify(self, uuid: str, callback: Any) -> None:
        # Like real BB-8 hardware: the CCCD write is refused until the anti-DOS unlock.
        if not any(written == protocol.CHAR_ANTI_DOS for written, _, _ in self.writes):
            raise FakeBleakError("Insufficient authorization")
        self.notify_uuid = uuid
        self.notify_after_writes = len(self.writes)
        self.callback = callback

    def push(self, data: bytes) -> None:
        self.callback(None, bytearray(data))

    async def write_gatt_char(self, uuid: str, data: bytes, response: bool) -> None:
        if self.write_error is not None:
            raise self.write_error
        self.writes.append((uuid, bytes(data), response))
        if uuid == protocol.CHAR_COMMANDS and data[1] == 0xFF and data[2] == 0x00:
            reply = self.replies.get(data[3])
            if reply is not None:
                self.push(frame_sync(data[4], reply))

    def drop(self) -> None:
        self.is_connected = False
        if self.on_disconnect:
            self.on_disconnect(self)

    async def disconnect(self) -> None:
        self.drop()

    def commands(self) -> list[bytes]:
        return [data for uuid, data, _ in self.writes if uuid == protocol.CHAR_COMMANDS]

    def cids(self) -> list[tuple[int, int]]:
        return [(data[2], data[3]) for data in self.commands()]


class ApiHarness(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device: object | None = object()
        bluetooth = SimpleNamespace(
            async_ble_device_from_address=lambda *args, **kwargs: self.device
        )
        stubs = {
            "bleak": module("bleak", BleakClient=FakeClient),
            "bleak.exc": module("bleak.exc", BleakError=FakeBleakError),
            "bleak_retry_connector": module(
                "bleak_retry_connector",
                establish_connection=None,
                BleakClientWithServiceCache=FakeClient,
            ),
            "homeassistant": module("homeassistant"),
            "homeassistant.components": module("homeassistant.components", bluetooth=bluetooth),
            "homeassistant.core": module("homeassistant.core", HomeAssistant=object),
        }
        patcher = patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unload_all)
        unload_all()
        self.api_module = load("api")
        self.clients: list[FakeClient] = []
        self.connect_error: BaseException | None = None

        async def establish(*args: Any, **kwargs: Any) -> FakeClient:
            if self.connect_error is not None:
                raise self.connect_error
            client = FakeClient()
            if not getattr(self, "client_replies_version", True):
                client.replies[0x02] = None
            if not getattr(self, "client_has_commands", True):
                client.services = SimpleNamespace(get_characteristic=lambda uuid: None)
            client.on_disconnect = kwargs.get("disconnected_callback")
            self.clients.append(client)
            return client

        self.api_module.establish_connection = establish
        self.clock = FakeClock()
        self.api = self.api_module.BB8Api(
            SimpleNamespace(), "aa:bb:cc:dd:ee:ff", "BB-8",
            clock=self.clock, sleep=self.clock.sleep, run_housekeeping=False,
        )

    @property
    def client(self) -> FakeClient:
        return self.clients[-1]


class HandshakeTests(ApiHarness):
    async def test_handshake_order_and_write_types(self) -> None:
        await self.api.async_connect()
        self.assertEqual(self.client.notify_uuid, protocol.CHAR_RESPONSES)
        self.assertEqual(
            self.client.writes[:3],
            [
                (protocol.CHAR_ANTI_DOS, b"011i3", True),
                (protocol.CHAR_TX_POWER, b"\x07", True),
                (protocol.CHAR_WAKE, b"\x01", True),
            ],
        )
        self.assertIn(0.5, self.clock.sleeps)

    async def test_regression_subscribes_only_after_unlock_tx_power_and_wake(self) -> None:
        await self.api.async_connect()
        self.assertEqual((self.api.is_connected, self.client.notify_after_writes), (True, 3))

    async def test_unanswered_reply_handlers_expire(self) -> None:
        self.client_replies_version = False
        await self.api.async_connect()
        self.assertEqual(len(self.api._pending), 1)
        self.clock.advance(10)
        await self.api.send(protocol.set_back_led(1))
        self.assertEqual(self.api._pending, {})

    async def test_shutdown_cancels_background_work(self) -> None:
        task = self.api._spawn(asyncio.Event().wait(), "test work")
        await self.api.async_shutdown()
        self.assertTrue(task.cancelled())

    async def test_urgent_waiter_goes_ahead_of_queued_commands(self) -> None:
        lock = self.api_module.PriorityLock()
        order: list[str] = []
        await lock.acquire()

        async def take(name: str, urgent: bool) -> None:
            async with lock.hold(urgent=urgent):
                order.append(name)

        normal = asyncio.create_task(take("normal", False))
        await asyncio.sleep(0)
        urgent = asyncio.create_task(take("urgent", True))
        await asyncio.sleep(0)
        lock.release()
        await asyncio.gather(normal, urgent)
        self.assertEqual((order, lock.locked()), (["urgent", "normal"], False))

    async def test_cancelled_waiter_does_not_keep_the_lock(self) -> None:
        lock = self.api_module.PriorityLock()
        await lock.acquire()
        waiter = asyncio.create_task(lock.acquire())
        await asyncio.sleep(0)
        waiter.cancel()
        await asyncio.gather(waiter, return_exceptions=True)
        lock.release()
        self.assertFalse(lock.locked())

    async def test_after_handshake_requests_power_notify_collision_version_power(self) -> None:
        await self.api.async_connect()
        self.assertEqual(self.client.cids()[:4], [(0, 0x21), (2, 0x12), (0, 0x02), (0, 0x20)])
        snapshot = self.api.status_snapshot()
        self.assertEqual(snapshot["firmware"], "4.7.0")
        self.assertEqual(snapshot["battery"], 50)
        self.assertTrue(snapshot["connected"])

    async def test_unreachable_device_raises_not_found(self) -> None:
        self.device = None
        with self.assertRaises(self.api_module.BB8NotFoundError):
            await self.api.async_connect()


    async def test_connect_attempts_bounded_by_connect_timeout(self) -> None:
        async def hang(*args: Any, **kwargs: Any) -> None:
            await asyncio.Event().wait()

        self.api_module.establish_connection = hang
        self.api_module.CONNECT_TIMEOUT_S = 0.05
        with self.assertRaises(self.api_module.BB8Error):
            await asyncio.wait_for(self.api.async_connect(), timeout=2)

class ProbeTests(ApiHarness):
    async def probe(self) -> bool:
        return bool(await self.api_module.async_probe(SimpleNamespace(), "AA:BB:CC:DD:EE:FF"))

    async def test_probe_finds_command_characteristic_and_disconnects(self) -> None:
        self.assertTrue(await self.probe())
        self.assertFalse(self.client.is_connected)

    async def test_probe_rejects_device_without_command_characteristic(self) -> None:
        self.client_has_commands = False
        self.assertFalse(await self.probe())

    async def test_probe_connect_failure_raises_bb8error(self) -> None:
        self.connect_error = FakeBleakError("out of range")
        with self.assertRaises(self.api_module.BB8Error):
            await self.probe()

    async def test_probe_unreachable_raises_not_found(self) -> None:
        self.device = None
        with self.assertRaises(self.api_module.BB8NotFoundError):
            await self.probe()


class SendTests(ApiHarness):
    async def test_packets_spaced_50ms(self) -> None:
        await self.api.async_connect()
        self.clock.sleeps.clear()
        await self.api.send(protocol.set_rgb(1, 2, 3))
        await self.api.send(protocol.set_rgb(4, 5, 6))
        # Each packet waits out the 50 ms since the previous write (the clock is frozen).
        self.assertEqual([round(s, 3) for s in self.clock.sleeps], [0.05, 0.05])

    async def test_send_connects_when_disconnected(self) -> None:
        await self.api.send(protocol.set_back_led(9))
        self.assertTrue(self.api.is_connected)
        self.assertEqual(self.client.commands()[-1], protocol.encode(protocol.set_back_led(9),
                                                                     self.client.commands()[-1][4]))

    async def test_send_without_connect_is_dropped_when_disconnected(self) -> None:
        await self.api.send(protocol.stop(), connect=False)
        self.assertEqual((self.clients, self.api.is_connected), ([], False))

    async def test_sync_reply_matched_by_seq(self) -> None:
        await self.api.async_connect()
        reply = await self.api.send(protocol.get_power_state(), want_reply=True)
        self.assertEqual(reply.data, POWER_OK)

    async def test_reply_timeout_raises_bb8error(self) -> None:
        await self.api.async_connect()
        self.client.replies[0x02] = None
        with self.assertRaises(self.api_module.BB8Error):
            await self.api.send(protocol.get_version(), want_reply=True, timeout=0.01)

    async def test_write_failure_disconnects_and_records_error(self) -> None:
        await self.api.async_connect()
        self.client.write_error = FakeBleakError("gatt write failed")
        with self.assertRaises(self.api_module.BB8Error):
            await self.api.send(protocol.set_rgb(1, 1, 1))
        self.assertFalse(self.api.is_connected)
        self.assertIn("gatt write failed", self.api.status_snapshot()["last_error"])


class HousekeepingTests(ApiHarness):
    async def test_keepalive_after_idle(self) -> None:
        await self.api.async_connect()
        self.clock.advance(1.6)
        await self.api.async_tick()
        self.assertEqual(self.client.cids()[-1], (0, 0x01))

    async def test_no_keepalive_while_busy(self) -> None:
        await self.api.async_connect()
        self.clock.advance(1.0)
        before = len(self.client.writes)
        await self.api.async_tick()
        self.assertEqual(len(self.client.writes), before)

    async def test_power_polled_every_60s_while_connected(self) -> None:
        await self.api.async_connect()
        for _ in range(41):
            self.clock.advance(1.5)
            await self.api.async_tick()
        self.assertEqual(self.client.cids().count((0, 0x20)), 2)

    async def test_linger_expiry_sends_sleep_and_disconnects(self) -> None:
        await self.api.async_connect()
        for _ in range(130):
            self.clock.advance(1.5)
            await self.api.async_tick()
        self.assertEqual(self.client.commands()[-1][2:4], bytes([0x00, 0x22]))
        self.assertEqual(self.client.commands()[-1][6:11], bytes(5))
        self.assertFalse(self.api.is_connected)

    async def test_stay_awake_keeps_connection_past_linger(self) -> None:
        await self.api.async_set_stay_awake(True)
        for _ in range(200):
            self.clock.advance(1.5)
            await self.api.async_tick()
        self.assertTrue(self.api.is_connected)
        self.assertNotIn((0, 0x22), self.client.cids())

    async def test_stay_awake_gives_up_after_three_failures(self) -> None:
        await self.api.async_set_stay_awake(True)
        self.connect_error = FakeBleakError("out of range")
        self.client.drop()
        for _ in range(1000):
            self.clock.advance(1.0)
            await self.api.async_tick()
        self.assertFalse(self.api.stay_awake)
        self.assertIn("out of range", self.api.status_snapshot()["last_error"])
        self.assertEqual(len(self.clients), 1)

    async def test_no_background_connect_when_asleep_and_stay_awake_off(self) -> None:
        await self.api.async_connect()
        await self.api.async_sleep()
        for _ in range(500):
            self.clock.advance(1.0)
            await self.api.async_tick()
        self.assertEqual(len(self.clients), 1)

    async def test_sleep_turns_stay_awake_off(self) -> None:
        await self.api.async_set_stay_awake(True)
        await self.api.async_sleep()
        self.assertFalse(self.api.stay_awake)
        self.assertFalse(self.api.is_connected)

    async def test_linger_seconds_clamped(self) -> None:
        self.api.set_linger_seconds(5)
        self.assertEqual(self.api.linger_seconds, 60)
        self.api.set_linger_seconds(99999)
        self.assertEqual(self.api.linger_seconds, 1800)


class NotificationTests(ApiHarness):
    async def test_power_notification_updates_state_and_battery(self) -> None:
        await self.api.async_connect()
        self.client.push(frame_async(0x01, b"\x01"))
        snapshot = self.api.status_snapshot()
        self.assertEqual(snapshot["power_state"], "charging")
        self.assertTrue(snapshot["charging"])
        self.assertEqual(snapshot["battery"], 50)  # kept, not inflated by charging

    async def test_motion_blocked_until_power_state_fresh(self) -> None:
        self.assertFalse(self.api.power_fresh)
        await self.api.async_connect()
        self.assertTrue(self.api.power_fresh)
        self.client.drop()
        self.assertFalse(self.api.power_fresh)
        self.clients_replies_missing = True
        original = FakeClient.__init__

        def without_power(client: FakeClient) -> None:
            original(client)
            client.replies[0x20] = None

        with patch.object(FakeClient, "__init__", without_power):
            await self.api.async_connect()
        self.assertFalse(self.api.power_fresh)

    async def test_critical_power_forces_sleep(self) -> None:
        await self.api.async_set_stay_awake(True)
        self.client.push(frame_async(0x01, b"\x04"))
        await self.clock.sleep(0)
        await self.api.async_wait_idle()
        self.assertFalse(self.api.stay_awake)
        self.assertFalse(self.api.is_connected)
        self.assertIn((0, 0x22), self.client.cids())

    async def test_collision_listener_called(self) -> None:
        reports = []
        self.api.add_collision_listener(reports.append)
        await self.api.async_connect()
        self.client.push(frame_async(0x07, bytes(7) + bytes([0, 3, 0, 4, 9]) + bytes(4)))
        self.assertEqual(reports, [self.api_module.protocol.CollisionReport(5.0, 9)])

    async def test_stale_disconnect_callback_ignored(self) -> None:
        await self.api.async_connect()
        old = self.client
        old.drop()
        await self.api.async_connect()
        old.on_disconnect(old)
        self.assertTrue(self.api.is_connected)

    async def test_stale_notification_ignored(self) -> None:
        await self.api.async_connect()
        old = self.client
        old.drop()
        await self.api.async_connect()
        old.push(frame_async(0x01, b"\x04"))
        self.assertEqual(self.api.status_snapshot()["power_state"], "ok")

    async def test_disconnect_listener_called_once_per_drop(self) -> None:
        events = []
        self.api.add_disconnect_listener(lambda: events.append("dropped"))
        await self.api.async_connect()
        self.client.drop()
        self.assertEqual(events, ["dropped"])

    async def test_shutdown_prevents_reconnect(self) -> None:
        await self.api.async_connect()
        await self.api.async_shutdown()
        with self.assertRaises(self.api_module.BB8Error):
            await self.api.send(protocol.ping())
        self.assertEqual(len(self.clients), 1)

    async def test_presence_tracked_separately(self) -> None:
        self.api.async_update_presence(True)
        snapshot = self.api.status_snapshot()
        self.assertTrue(snapshot["nearby"])
        self.assertFalse(snapshot["connected"])
        self.assertIsNotNone(snapshot["last_seen"])


if __name__ == "__main__":
    unittest.main()
