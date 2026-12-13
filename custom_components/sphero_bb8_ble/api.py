"""BLE connection to BB-8: lifecycle, handshake, keep-alive and linger.

The connection pattern (one lock around GATT work, timeouts on every GATT call,
ignoring stale disconnect callbacks, a stop flag after unload, presence tracked
apart from the connection, snapshots that never connect) is adapted from
FutureGUIs' sphero_r2d2_ble (MIT). The BB-8 handshake, keep-alive and packet
details come from Stephen Cross's bb8-esphome (MIT).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from datetime import datetime, timezone
from time import monotonic
from typing import Any

from bleak import BleakClient
from bleak.exc import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from . import protocol
from .const import (
    CONNECT_TIMEOUT_S,
    GATT_TIMEOUT_S,
    HANDSHAKE_SETTLE_S,
    HOUSEKEEPING_INTERVAL_S,
    KEEPALIVE_IDLE_S,
    LINGER_DEFAULT_S,
    LINGER_MAX_S,
    LINGER_MIN_S,
    PACKET_SPACING_S,
    POWER_POLL_S,
    REPLY_TTL_S,
    STAY_AWAKE_RETRY_S,
)
from .protocol import (
    AsyncMessage,
    CollisionReport,
    Command,
    PowerReport,
    PowerState,
    SyncReply,
)

_LOGGER = logging.getLogger(__name__)

ReplyHandler = Callable[[SyncReply], None]


class PriorityLock:
    """A lock whose urgent waiters (Stop) are served before queued normal ones."""

    def __init__(self) -> None:
        self._held = False
        self._urgent: deque[asyncio.Future[None]] = deque()
        self._normal: deque[asyncio.Future[None]] = deque()

    def locked(self) -> bool:
        return self._held

    async def acquire(self, urgent: bool = False) -> None:
        if not self._held and not self._urgent and not self._normal:
            self._held = True
            return
        queue = self._urgent if urgent else self._normal
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        queue.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            if waiter.done() and not waiter.cancelled():
                self.release()  # ownership was handed over just as we were cancelled
            else:
                with contextlib.suppress(ValueError):
                    queue.remove(waiter)
            raise

    def release(self) -> None:
        """Hand the lock to the next waiter (urgent first), or free it."""
        for queue in (self._urgent, self._normal):
            while queue:
                waiter = queue.popleft()
                if not waiter.done():
                    waiter.set_result(None)  # stays held: ownership moves to the waiter
                    return
        self._held = False

    @contextlib.asynccontextmanager
    async def hold(self, *, urgent: bool = False) -> AsyncIterator[None]:
        await self.acquire(urgent)
        try:
            yield
        finally:
            self.release()


class BB8Error(Exception):
    """Base error for BB-8 communication."""


class BB8NotFoundError(BB8Error):
    """BB-8 is not currently reachable through any Bluetooth adapter or proxy."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BB8Api:
    """One BB-8 over BLE. Every GATT operation happens under ``_lock``."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        name: str,
        *,
        clock: Callable[[], float] = monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        run_housekeeping: bool = True,
    ) -> None:
        self.hass = hass
        self.address = address.upper()
        self.name = name
        self._clock = clock
        self._sleep = sleep
        self._run_housekeeping = run_housekeeping
        self._lock = PriorityLock()
        self._client: BleakClient | None = None
        self._reassembler = protocol.Reassembler()
        self._seq = 0
        self._pending: dict[int, tuple[ReplyHandler, float]] = {}  # seq -> handler, expiry
        self._stopped = False
        self._connecting = False
        self._intentional_disconnect = False
        self._housekeeping: asyncio.Task[None] | None = None
        self._background: set[asyncio.Task[Any]] = set()
        self._state_callback: Callable[[], None] | None = None
        self._collision_listeners: list[Callable[[CollisionReport], None]] = []
        self._disconnect_listeners: list[Callable[[], None]] = []
        self._last_write = 0.0
        self._last_activity = 0.0
        self._last_power_poll = 0.0
        self._retry_attempt = 0
        self._next_retry: float | None = None
        self.stay_awake = False
        self.linger_seconds = LINGER_DEFAULT_S
        self.power: PowerReport | None = None
        self.power_fresh = False
        self.voltage: float | None = None
        self.battery: int | None = None
        self.firmware: str | None = None
        self._nearby = False
        self._last_seen: datetime | None = None
        self._last_communication: datetime | None = None
        self._power_updated_at: datetime | None = None
        self.last_error: str | None = None

    # --- state publication -------------------------------------------------

    def set_state_callback(self, callback: Callable[[], None] | None) -> None:
        self._state_callback = callback

    def _publish(self) -> None:
        if self._state_callback is not None:
            self._state_callback()

    def add_collision_listener(
        self, listener: Callable[[CollisionReport], None]
    ) -> Callable[[], None]:
        self._collision_listeners.append(listener)
        return lambda: self._collision_listeners.remove(listener)

    def add_disconnect_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._disconnect_listeners.append(listener)
        return lambda: self._disconnect_listeners.remove(listener)

    def async_update_presence(self, nearby: bool) -> None:
        """Advertisements only; never implies or triggers a connection."""
        changed = nearby != self._nearby
        self._nearby = nearby
        if nearby:
            self._last_seen = _utcnow()
        if changed:
            self._publish()

    @property
    def is_connected(self) -> bool:
        return self._client is not None and bool(self._client.is_connected)

    @property
    def charging(self) -> bool | None:
        if self.power is None:
            return None
        return self.power.state is PowerState.CHARGING

    def status_snapshot(self) -> dict[str, Any]:
        """Known state; never connects or wakes BB-8."""
        return {
            "connected": self.is_connected,
            "connection_status": (
                "connecting" if self._connecting
                else "connected" if self.is_connected
                else "disconnected"
            ),
            "nearby": self._nearby,
            "last_seen": self._last_seen,
            "last_communication": self._last_communication,
            "last_error": self.last_error,
            "power_state": self.power.state.name.lower() if self.power else None,
            "voltage": self.voltage,
            "battery": self.battery,
            "charging": self.charging,
            "firmware": self.firmware,
            "stay_awake": self.stay_awake,
            "linger_seconds": self.linger_seconds,
            "power_updated_at": self._power_updated_at,
        }

    # --- background tasks --------------------------------------------------

    def _spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(coro, name=name)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def async_wait_idle(self) -> None:
        """Wait for one-off background work (e.g. a forced sleep) to finish."""
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    def _ensure_housekeeping(self) -> None:
        if not self._run_housekeeping or self._stopped:
            return
        if self._housekeeping is None or self._housekeeping.done():
            self._housekeeping = asyncio.create_task(
                self._housekeeping_loop(), name=f"bb8 housekeeping {self.address}"
            )

    async def _housekeeping_loop(self) -> None:
        while not self._stopped and (self.is_connected or self.stay_awake):
            try:
                await self.async_tick()
            except Exception:  # noqa: BLE001 - keep the loop alive, errors are recorded
                _LOGGER.debug("Housekeeping failed for %s", self.address, exc_info=True)
            await asyncio.sleep(HOUSEKEEPING_INTERVAL_S)

    async def async_tick(self) -> None:
        """One housekeeping pass: keep-alive, power poll, linger, stay-awake retry."""
        if self._stopped:
            return
        now = self._clock()
        if self.is_connected:
            if not self.stay_awake and now - self._last_activity >= self.linger_seconds:
                _LOGGER.debug("Linger expired for %s; sleeping", self.address)
                await self.async_sleep()
                return
            if now - self._last_power_poll >= POWER_POLL_S:
                self._last_power_poll = now
                await self._send(protocol.get_power_state(), self._handle_power_reply,
                                 activity=False, connect=False)
            elif now - self._last_write >= KEEPALIVE_IDLE_S:
                await self._send(protocol.ping(), None, activity=False, connect=False)
            return
        if self.stay_awake and self._next_retry is not None and now >= self._next_retry:
            await self._retry_stay_awake()

    async def _retry_stay_awake(self) -> None:
        try:
            await self.async_connect()
        except BB8Error:
            self._retry_attempt += 1
            if self._retry_attempt >= len(STAY_AWAKE_RETRY_S):
                _LOGGER.warning(
                    "Giving up keeping %s awake after %d attempts: %s",
                    self.address, self._retry_attempt, self.last_error,
                )
                self.stay_awake = False
                self._next_retry = None
            else:
                self._next_retry = self._clock() + STAY_AWAKE_RETRY_S[self._retry_attempt]
            self._publish()

    # --- connection --------------------------------------------------------

    async def async_connect(self) -> None:
        """Connect now (an explicit action: ignores any retry schedule)."""
        await self._send(None, None, activity=True, connect=True)

    async def _ensure_connected_locked(self) -> bool:
        """Connect and handshake if needed. True if a new session was opened."""
        if self._stopped:
            raise BB8Error("The BB-8 integration is unloading")
        if self.is_connected:
            return False
        self._client = None
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise BB8NotFoundError(
                f"BB-8 {self.address} is not reachable by any Bluetooth adapter or proxy"
            )
        self._connecting = True
        self._publish()
        try:
            # One budget for every attempt plus the handshake, so an action against an
            # unreachable BB-8 fails within CONNECT_TIMEOUT_S rather than after all retries.
            async with asyncio.timeout(CONNECT_TIMEOUT_S):
                client = await establish_connection(
                    BleakClientWithServiceCache,
                    ble_device,
                    self.name,
                    disconnected_callback=self._on_disconnect,
                    max_attempts=3,
                    use_services_cache=True,
                )
                self._client = client
                self._reassembler = protocol.Reassembler()
                self.power_fresh = False
                await self._handshake(client)
            if self._client is not client or not client.is_connected:
                raise BB8Error("BB-8 disconnected during the handshake")
        except BaseException:
            await self._disconnect_locked()
            raise
        finally:
            self._connecting = False
        self._intentional_disconnect = False
        self._retry_attempt = 0
        self._next_retry = None
        self.last_error = None
        self._last_communication = _utcnow()
        return True

    async def _handshake(self, client: BleakClient) -> None:
        def received(_handle: Any, data: bytearray) -> None:
            self._on_notify(client, bytes(data))

        # Unlock first: BB-8 refuses the notification (CCCD) write with "Insufficient
        # authorization" until the anti-DOS string is written. bb8-esphome subscribes first
        # only because ESP-IDF's register_for_notify never writes to the device; gobot,
        # whose subscribe does, unlocks first as here (confirmed on hardware).
        for uuid, value in (
            (protocol.CHAR_ANTI_DOS, protocol.ANTI_DOS_UNLOCK),
            (protocol.CHAR_TX_POWER, protocol.TX_POWER_VALUE),
            (protocol.CHAR_WAKE, protocol.WAKE_VALUE),
        ):
            async with asyncio.timeout(GATT_TIMEOUT_S):
                await client.write_gatt_char(uuid, value, response=True)
        async with asyncio.timeout(GATT_TIMEOUT_S):
            await client.start_notify(protocol.CHAR_RESPONSES, received)
        await self._sleep(HANDSHAKE_SETTLE_S)

    async def _post_connect_locked(self) -> None:
        await self._write_locked(protocol.set_power_notify(True), None)
        await self._write_locked(protocol.configure_collision(), None)
        await self._write_locked(protocol.get_version(), self._handle_version_reply)
        await self._write_locked(protocol.get_power_state(), self._handle_power_reply)
        self._last_power_poll = self._clock()

    def _on_disconnect(self, client: BleakClient) -> None:
        if client is not self._client:
            return
        self._client = None
        self._after_disconnect()

    def _after_disconnect(self) -> None:
        self.power_fresh = False
        self._pending.clear()
        intentional = self._intentional_disconnect
        self._intentional_disconnect = False
        if self.stay_awake and not intentional and not self._stopped:
            self._retry_attempt = 0
            self._next_retry = self._clock() + STAY_AWAKE_RETRY_S[0]
            self._ensure_housekeeping()
        for listener in list(self._disconnect_listeners):
            listener()
        self._publish()

    async def _disconnect_locked(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            self._intentional_disconnect = True
            if client.is_connected:
                try:
                    async with asyncio.timeout(GATT_TIMEOUT_S):
                        await client.disconnect()
                except (BleakError, TimeoutError):
                    _LOGGER.debug("Disconnect failed for %s", self.address, exc_info=True)
            self._after_disconnect()

    async def async_disconnect(self) -> None:
        async with self._lock.hold():
            await self._disconnect_locked()

    async def async_shutdown(self) -> None:
        """Unload: nothing reconnects after this."""
        self._stopped = True
        self.stay_awake = False
        self.set_state_callback(None)
        if self._housekeeping is not None:
            self._housekeeping.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._housekeeping
        background = list(self._background)
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        await self.async_disconnect()

    # --- sending -----------------------------------------------------------

    async def _write_locked(self, command: Command, on_reply: ReplyHandler | None) -> None:
        client = self._client
        if client is None or not client.is_connected:
            raise BB8Error("BB-8 is not connected")
        wait = PACKET_SPACING_S - (self._clock() - self._last_write)
        if wait > 0:
            await self._sleep(wait)
        self._seq = protocol.next_seq(self._seq)
        now = self._clock()
        self._pending = {seq: entry for seq, entry in self._pending.items() if entry[1] > now}
        if on_reply is not None:
            self._pending[self._seq] = (on_reply, now + REPLY_TTL_S)
        packet = protocol.encode(command, self._seq)
        async with asyncio.timeout(GATT_TIMEOUT_S):
            await client.write_gatt_char(protocol.CHAR_COMMANDS, packet,
                                         response=on_reply is not None)
        self._last_write = self._clock()
        self._last_communication = _utcnow()

    async def _send(
        self,
        command: Command | None,
        on_reply: ReplyHandler | None,
        *,
        activity: bool,
        connect: bool,
        urgent: bool = False,
    ) -> None:
        async with self._lock.hold(urgent=urgent):
            try:
                if connect:
                    if await self._ensure_connected_locked():
                        await self._post_connect_locked()
                        self._ensure_housekeeping()
                elif not self.is_connected:
                    return
                if command is not None:
                    await self._write_locked(command, on_reply)
                if activity:
                    self._last_activity = self._clock()
            except (BleakError, TimeoutError, BB8Error) as err:
                self.last_error = str(err) or type(err).__name__
                await self._disconnect_locked()
                if isinstance(err, BB8Error):
                    raise
                raise BB8Error(f"BB-8 command failed: {self.last_error}") from err
            finally:
                self._publish()

    async def send(
        self,
        command: Command,
        *,
        want_reply: bool = False,
        timeout: float = 2.0,
        connect: bool = True,
        urgent: bool = False,
    ) -> SyncReply | None:
        """Send a command. ``connect=False`` drops it silently when not connected;
        ``urgent`` puts it ahead of commands already waiting to be sent."""
        if not want_reply:
            await self._send(command, None, activity=True, connect=connect, urgent=urgent)
            return None
        future: asyncio.Future[SyncReply] = asyncio.get_running_loop().create_future()

        def resolve(reply: SyncReply) -> None:
            if not future.done():
                future.set_result(reply)

        await self._send(command, resolve, activity=True, connect=connect)
        try:
            async with asyncio.timeout(timeout):
                return await future
        except TimeoutError as err:
            self.last_error = f"No reply from BB-8 within {timeout} s"
            self._publish()
            raise BB8Error(self.last_error) from err

    async def async_wake(self) -> None:
        await self.async_connect()

    async def async_sleep(self) -> None:
        """Sleep with no timed wake and disconnect; stops stay-awake.

        Never connects just to send Sleep: a disconnected BB-8 is left alone.
        """
        self.stay_awake = False
        self._next_retry = None
        async with self._lock.hold():
            client = self._client
            if client is not None and client.is_connected:
                try:
                    await self._write_locked(protocol.sleep(), None)
                except (BleakError, TimeoutError, BB8Error) as err:
                    self.last_error = str(err) or type(err).__name__
            await self._disconnect_locked()
        self._publish()

    async def async_set_stay_awake(self, on: bool) -> None:
        self.stay_awake = on
        if not on:
            self._next_retry = None
            self._last_activity = self._clock()
            self._publish()
            return
        try:
            await self.async_connect()
        except BB8Error:
            self._retry_attempt = 0
            self._next_retry = self._clock() + STAY_AWAKE_RETRY_S[0]
            self._ensure_housekeeping()
        self._publish()

    def set_linger_seconds(self, seconds: int) -> None:
        self.linger_seconds = max(LINGER_MIN_S, min(LINGER_MAX_S, int(seconds)))
        self._publish()

    # --- notifications -----------------------------------------------------

    def _on_notify(self, client: BleakClient, data: bytes) -> None:
        if self._stopped or client is not self._client:
            return
        for message in self._reassembler.feed(data):
            if isinstance(message, SyncReply):
                entry = self._pending.pop(message.seq, None)
                if entry is not None and entry[1] > self._clock():
                    entry[0](message)
            else:
                self._handle_async(message)

    def _handle_async(self, message: AsyncMessage) -> None:
        if message.id_code == protocol.ASYNC_POWER:
            report = protocol.parse_power_async(message.data)
            if report is not None:
                self._apply_power(report)
        elif message.id_code == protocol.ASYNC_COLLISION:
            collision = protocol.parse_collision(message.data)
            if collision is not None:
                for listener in list(self._collision_listeners):
                    listener(collision)

    def _handle_power_reply(self, reply: SyncReply) -> None:
        report = protocol.parse_power_reply(reply.data)
        if report is not None:
            self._apply_power(report)

    def _handle_version_reply(self, reply: SyncReply) -> None:
        self.firmware = protocol.parse_version(reply.data)
        self._publish()

    def _apply_power(self, report: PowerReport) -> None:
        self.power = report
        self.power_fresh = True
        self._power_updated_at = _utcnow()
        if report.voltage is not None:
            self.voltage = report.voltage
            if report.state is not PowerState.CHARGING:
                self.battery = protocol.battery_percent(report.voltage)
        self._publish()
        if report.state is PowerState.CRITICAL:
            _LOGGER.warning("BB-8 %s battery is critical; putting it to sleep", self.address)
            self._spawn(self.async_sleep(), f"bb8 critical sleep {self.address}")


async def async_probe(hass: HomeAssistant, address: str, name: str = "BB-8") -> bool:
    """Connect briefly and report whether the device has BB-8's command characteristic.

    Used by setup to refuse devices that are not a BB-8 (spec 5.5). Raises BB8Error when
    the device can't be reached or connected to within CONNECT_TIMEOUT_S.
    """
    ble_device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
    if ble_device is None:
        raise BB8NotFoundError(f"BB-8 {address} is not reachable by any Bluetooth adapter or proxy")
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT_S):
            client = await establish_connection(
                BleakClientWithServiceCache, ble_device, name, max_attempts=2
            )
    except (BleakError, TimeoutError) as err:
        raise BB8Error(f"Could not connect to {address}: {err or type(err).__name__}") from err
    try:
        return client.services.get_characteristic(protocol.CHAR_COMMANDS) is not None
    finally:
        with contextlib.suppress(BleakError, TimeoutError):
            async with asyncio.timeout(GATT_TIMEOUT_S):
                await client.disconnect()
