"""Finding BB-8's device for events without Home Assistant's deprecated lookup."""

from __future__ import annotations

import sys
import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fakes import load, module, unload_all


class FakeRegistry:
    def __init__(self, devices: dict[str, list[Any]]) -> None:
        self.devices = devices

    def async_get_device(self, **kwargs: Any) -> Any:
        raise AssertionError("deprecated: stops working in Home Assistant 2027.8")


class DeviceLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.registry = FakeRegistry({"entry1": [SimpleNamespace(id="device1")], "empty": []})
        registry_module = module(
            "homeassistant.helpers.device_registry",
            async_get=lambda hass: self.registry,
            async_entries_for_config_entry=lambda registry, entry_id: registry.devices[entry_id],
        )
        stubs = {
            "homeassistant": module("homeassistant"),
            "homeassistant.core": module("homeassistant.core", HomeAssistant=object),
            "homeassistant.helpers": module("homeassistant.helpers",
                                            device_registry=registry_module),
            "homeassistant.helpers.device_registry": registry_module,
        }
        patcher = patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unload_all)
        unload_all()
        self.device = load("device")

    def test_regression_event_device_id_comes_from_the_entry(self) -> None:
        self.assertEqual(self.device.entry_device_id(object(), "entry1"), "device1")

    def test_entry_without_a_device_has_no_device_id(self) -> None:
        self.assertIsNone(self.device.entry_device_id(object(), "empty"))


if __name__ == "__main__":
    unittest.main()
