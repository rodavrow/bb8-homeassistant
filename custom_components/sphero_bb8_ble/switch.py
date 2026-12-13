"""Stay awake: keep BB-8 connected for instant reactions."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BB8Entity
from .models import RuntimeData


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities([StayAwakeSwitch(runtime)])


class StayAwakeSwitch(BB8Entity, SwitchEntity):
    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "stay_awake")

    @property
    def is_on(self) -> bool:
        return bool(self.data.get("stay_awake"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.controller.set_stay_awake(True)
        self.coordinator.async_push()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.controller.set_stay_awake(False)
        self.coordinator.async_push()
