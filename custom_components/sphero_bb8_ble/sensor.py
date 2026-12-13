"""Battery, power and behaviour sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfElectricPotential
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BB8Entity
from .models import RuntimeData


@dataclass(frozen=True, kw_only=True)
class BB8SensorDescription(SensorEntityDescription):
    value: Callable[[dict[str, Any]], Any]


_NEEDS_POWER_REPORT = frozenset({"battery", "battery_voltage"})

SENSORS = (
    BB8SensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value=lambda data: data.get("battery"),
    ),
    BB8SensorDescription(
        key="battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.get("voltage"),
    ),
    BB8SensorDescription(
        key="power_state",
        device_class=SensorDeviceClass.ENUM,
        options=["charging", "ok", "low", "critical"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.get("power_state"),
    ),
    BB8SensorDescription(
        key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.get("firmware"),
    ),
    BB8SensorDescription(
        key="last_error",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.get("last_error"),
    ),
    BB8SensorDescription(
        key="behaviour_status",
        device_class=SensorDeviceClass.ENUM,
        options=["idle", "running", "finished", "cancelled", "failed"],
        value=lambda data: data.get("behaviour_state", "idle"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities(BB8Sensor(runtime, description) for description in SENSORS)


class BB8Sensor(BB8Entity, SensorEntity):
    entity_description: BB8SensorDescription

    def __init__(self, runtime: RuntimeData, description: BB8SensorDescription) -> None:
        super().__init__(runtime, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.data)

    @property
    def available(self) -> bool:
        # Battery readings are unavailable, not unknown, until BB-8 first reports (spec 7).
        if self.entity_description.key in _NEEDS_POWER_REPORT and self.native_value is None:
            return False
        return bool(super().available)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key == "behaviour_status":
            return {
                "behaviour": self.data.get("behaviour"),
                "detail": self.data.get("behaviour_detail"),
            }
        if self.entity_description.key == "battery":
            return {"updated_at": self.data.get("power_updated_at")}
        return None
