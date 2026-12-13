"""Minimal Home Assistant stand-ins for entity tests (CI has no Home Assistant)."""

from __future__ import annotations

from enum import StrEnum
from types import ModuleType, SimpleNamespace
from typing import Any

from fakes import module


class _Entity:
    _attr_has_entity_name = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.written = 0

    def async_write_ha_state(self) -> None:
        self.written += 1


class CoordinatorEntity(_Entity):
    def __class_getitem__(cls, item: Any) -> type:
        return cls

    def __init__(self, coordinator: Any) -> None:
        super().__init__()
        self.coordinator = coordinator


class DataUpdateCoordinator:
    def __class_getitem__(cls, item: Any) -> type:
        return cls

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.data: Any = None

    def async_set_updated_data(self, data: Any) -> None:
        self.data = data


class ColorMode(StrEnum):
    RGB = "rgb"
    BRIGHTNESS = "brightness"


class EntityCategory(StrEnum):
    DIAGNOSTIC = "diagnostic"
    CONFIG = "config"


class HomeAssistantError(Exception):
    pass


def stub_modules() -> dict[str, ModuleType]:
    bluetooth = module(
        "homeassistant.components.bluetooth",
        async_discovered_service_info=lambda hass, connectable=True: [],
        BluetoothServiceInfoBleak=object,
    )
    return {
        "homeassistant": module("homeassistant"),
        "homeassistant.components": module("homeassistant.components", bluetooth=bluetooth),
        "homeassistant.components.bluetooth": bluetooth,
        "homeassistant.components.light": module(
            "homeassistant.components.light",
            ATTR_BRIGHTNESS="brightness", ATTR_RGB_COLOR="rgb_color",
            ColorMode=ColorMode, LightEntity=_Entity,
        ),
        "homeassistant.components.select": module(
            "homeassistant.components.select", SelectEntity=_Entity
        ),
        "homeassistant.config_entries": module("homeassistant.config_entries", ConfigEntry=object),
        "homeassistant.const": module("homeassistant.const", EntityCategory=EntityCategory),
        "homeassistant.core": module("homeassistant.core", HomeAssistant=object,
                                     callback=lambda f: f),
        "homeassistant.exceptions": module(
            "homeassistant.exceptions", HomeAssistantError=HomeAssistantError
        ),
        "homeassistant.helpers": module("homeassistant.helpers"),
        "homeassistant.helpers.device_registry": module(
            "homeassistant.helpers.device_registry",
            CONNECTION_BLUETOOTH="bluetooth", DeviceInfo=dict,
        ),
        "homeassistant.helpers.entity_platform": module(
            "homeassistant.helpers.entity_platform", AddEntitiesCallback=object
        ),
        "homeassistant.helpers.update_coordinator": module(
            "homeassistant.helpers.update_coordinator",
            CoordinatorEntity=CoordinatorEntity, DataUpdateCoordinator=DataUpdateCoordinator,
        ),
        "bleak": module("bleak", BleakClient=object),
        "bleak.exc": module("bleak.exc", BleakError=type("BleakError", (Exception,), {})),
        "bleak_retry_connector": module(
            "bleak_retry_connector", establish_connection=None,
            BleakClientWithServiceCache=object,
        ),
    }


def runtime(controller: Any) -> Any:
    coordinator = SimpleNamespace(data={})
    api = SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="BB-8")
    return SimpleNamespace(controller=controller, coordinator=coordinator, api=api)
