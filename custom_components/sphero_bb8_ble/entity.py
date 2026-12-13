"""Base entity: one device per BB-8, state pushed by the coordinator."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL, PANEL_URL
from .coordinator import BB8Coordinator
from .models import RuntimeData


class BB8Entity(CoordinatorEntity[BB8Coordinator]):
    _attr_has_entity_name = True

    def __init__(self, runtime: RuntimeData, key: str) -> None:
        super().__init__(runtime.coordinator)
        self.runtime = runtime
        self.controller = runtime.controller
        address = runtime.api.address
        self._attr_translation_key = key
        self._attr_unique_id = f"{address}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, address)},
            connections={(CONNECTION_BLUETOOTH, address)},
            name=runtime.api.name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            # "Visit" on the device page opens the mood designer.
            configuration_url=f"homeassistant://{PANEL_URL}",
        )

    @property
    def data(self) -> dict[str, object]:
        return self.coordinator.data or {}
