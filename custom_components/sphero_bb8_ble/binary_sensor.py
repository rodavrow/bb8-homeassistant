"""Charging, connection, presence and collision binary sensors."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later

from .entity import BB8Entity
from .models import RuntimeData

COLLISION_HOLD = timedelta(seconds=1)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities(
        [
            StateBinarySensor(runtime, "charging", BinarySensorDeviceClass.BATTERY_CHARGING,
                              None, lambda data: data.get("charging")),
            StateBinarySensor(runtime, "connected", BinarySensorDeviceClass.CONNECTIVITY,
                              EntityCategory.DIAGNOSTIC, lambda data: data.get("connected")),
            StateBinarySensor(runtime, "nearby", BinarySensorDeviceClass.PRESENCE,
                              EntityCategory.DIAGNOSTIC, lambda data: data.get("nearby")),
            CollisionBinarySensor(runtime),
        ]
    )


class StateBinarySensor(BB8Entity, BinarySensorEntity):
    def __init__(
        self,
        runtime: RuntimeData,
        key: str,
        device_class: BinarySensorDeviceClass,
        category: EntityCategory | None,
        value: Callable[[dict[str, Any]], Any],
    ) -> None:
        super().__init__(runtime, key)
        self._attr_device_class = device_class
        self._attr_entity_category = category
        self._value = value

    @property
    def is_on(self) -> bool | None:
        value = self._value(self.data)
        return None if value is None else bool(value)


class CollisionBinarySensor(BB8Entity, BinarySensorEntity):
    """On for a second after each collision."""

    _attr_device_class = BinarySensorDeviceClass.VIBRATION

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "collision")
        self._seen: datetime | None = None
        self._attr_is_on = False
        self._cancel_off: Callable[[], None] | None = None

    @callback
    def _handle_coordinator_update(self) -> None:
        latest = self.data.get("last_collision")
        if isinstance(latest, datetime) and latest != self._seen:
            self._seen = latest
            self._attr_is_on = True
            if self._cancel_off is not None:
                self._cancel_off()
            self._cancel_off = async_call_later(self.hass, COLLISION_HOLD, self._turn_off)
        super()._handle_coordinator_update()

    @callback
    def _turn_off(self, _now: datetime) -> None:
        self._cancel_off = None
        self._attr_is_on = False
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        if self._cancel_off is not None:
            self._cancel_off()
        await super().async_will_remove_from_hass()
