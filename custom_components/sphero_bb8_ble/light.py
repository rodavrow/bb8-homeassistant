"""Main LED (colour + brightness) and aim LED (brightness)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import BB8Error
from .entity import BB8Entity
from .models import RuntimeData


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities([MainLight(runtime), AimLight(runtime)])


class MainLight(BB8Entity, LightEntity):
    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "main_led")

    @property
    def is_on(self) -> bool:
        return bool(self.controller.lights.is_on)

    @property
    def brightness(self) -> int:
        return int(self.controller.lights.brightness)

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        return tuple(self.controller.lights.rgb)  # type: ignore[return-value]

    async def async_turn_on(self, **kwargs: Any) -> None:
        rgb = kwargs.get(ATTR_RGB_COLOR)
        try:
            await self.controller.set_main_light(
                rgb=tuple(rgb) if rgb is not None else None,
                brightness=kwargs.get(ATTR_BRIGHTNESS),
                on=True,
            )
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.controller.set_main_light(on=False)
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()


class AimLight(BB8Entity, LightEntity):
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "aim_led")

    @property
    def is_on(self) -> bool:
        return int(self.controller.lights.aim) > 0

    @property
    def brightness(self) -> int:
        return int(self.controller.lights.aim)

    async def async_turn_on(self, **kwargs: Any) -> None:
        try:
            await self.controller.set_aim(int(kwargs.get(ATTR_BRIGHTNESS, 255)))
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        try:
            await self.controller.set_aim(0)
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        self.async_write_ha_state()
