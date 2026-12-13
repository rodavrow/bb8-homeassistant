"""Main LED and aim LED state.

Colour and brightness are stored separately and the colour is never derived back
from what was sent, so repeated brightness changes cannot drift the hue (the lesson
from FutureGUIs' R2-D2 integration, 0.3.1). Behaviours ``show`` colours
transiently; ``restore`` puts the user's chosen state back.
"""

from __future__ import annotations

from typing import Protocol

from . import protocol
from .protocol import Command

RGB = tuple[int, int, int]


class CommandSender(Protocol):
    async def send(
        self, command: Command, *, want_reply: bool = False, connect: bool = True
    ) -> object: ...


class LightController:
    def __init__(self, transport: CommandSender) -> None:
        self._transport = transport
        self.rgb: RGB = (255, 255, 255)
        self.brightness = 255
        self.is_on = False
        self.aim = 0
        self.shown: RGB = (0, 0, 0)  # last colour sent, stored or transient

    async def _send_rgb(self, rgb: RGB, *, connect: bool) -> None:
        await self._transport.send(protocol.set_rgb(*rgb), connect=connect)
        self.shown = rgb

    def output_rgb(self) -> RGB:
        if not self.is_on:
            return (0, 0, 0)
        red, green, blue = self.rgb
        scale = self.brightness / 255
        return (round(red * scale), round(green * scale), round(blue * scale))

    async def set_main_light(
        self, rgb: RGB | None = None, brightness: int | None = None, on: bool = True
    ) -> None:
        if rgb is not None:
            self.rgb = rgb
        if brightness is not None:
            if not 0 <= brightness <= 255:
                raise ValueError(f"brightness must be 0-255, got {brightness}")
            self.brightness = brightness
        self.is_on = on
        await self._send_rgb(self.output_rgb(), connect=True)

    async def set_aim(self, brightness: int) -> None:
        await self._transport.send(protocol.set_back_led(brightness))
        self.aim = brightness

    async def show(self, rgb: RGB) -> None:
        """Show a colour without changing the stored state."""
        await self._send_rgb(rgb, connect=False)

    async def show_aim(self, brightness: int) -> None:
        await self._transport.send(protocol.set_back_led(brightness), connect=False)

    async def restore(self) -> None:
        """Send the stored state again (after a behaviour)."""
        # Restoring is a cleanup step: it must not reconnect after a drop.
        await self._send_rgb(self.output_rgb(), connect=False)
        await self._transport.send(protocol.set_back_led(self.aim), connect=False)
