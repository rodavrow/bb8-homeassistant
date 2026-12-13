"""Wake, sleep, stop, center head and calibrate heading buttons."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import BB8Error
from .controller import BB8Controller
from .entity import BB8Entity
from .models import RuntimeData

ACTIONS: dict[str, Callable[[BB8Controller], Awaitable[None]]] = {
    "wake": lambda controller: controller.wake(),
    "sleep": lambda controller: controller.sleep(),
    "stop": lambda controller: controller.stop(),
    "center_head": lambda controller: controller.center_head(),
    "calibrate_heading": lambda controller: controller.calibrate_heading(),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities(BB8Button(runtime, key) for key in ACTIONS)


class BB8Button(BB8Entity, ButtonEntity):
    def __init__(self, runtime: RuntimeData, key: str) -> None:
        super().__init__(runtime, key)
        self._action = ACTIONS[key]

    async def async_press(self) -> None:
        try:
            await self._action(self.controller)
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        self.coordinator.async_push()
