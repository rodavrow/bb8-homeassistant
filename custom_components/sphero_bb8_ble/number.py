"""Linger time: how long BB-8 stays connected after the last command."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import LINGER_MAX_S, LINGER_MIN_S
from .entity import BB8Entity
from .models import RuntimeData


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities([LingerNumber(runtime)])


class LingerNumber(BB8Entity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = LINGER_MIN_S // 60
    _attr_native_max_value = LINGER_MAX_S // 60
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "linger_time")

    @property
    def native_value(self) -> float:
        return float(self.runtime.api.linger_seconds) / 60

    async def async_set_native_value(self, value: float) -> None:
        self.controller.set_linger_seconds(round(value * 60))
        self.coordinator.async_push()
