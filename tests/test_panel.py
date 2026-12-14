"""The designer panel: registered once, for every user, gone with the last BB-8."""

from __future__ import annotations

import asyncio
import sys
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from fakes import COMPONENT, load, module, unload_all
from ha_stubs import runtime, stub_modules


@dataclass
class StaticPathConfig:
    url_path: str
    path: str
    cache_headers: bool = True


class FakeHass:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.static: list[StaticPathConfig] = []
        self.loaded: list[str] = []
        self.http = SimpleNamespace(async_register_static_paths=self._register_static)
        self.config_entries = SimpleNamespace(
            async_loaded_entries=lambda domain: [
                SimpleNamespace(entry_id=entry_id) for entry_id in self.loaded
            ]
        )

    async def _register_static(self, configs: list[StaticPathConfig]) -> None:
        await asyncio.sleep(0)  # the real call hops to the executor
        self.static.extend(configs)


class PanelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.panels: list[dict[str, Any]] = []
        self.removed: list[str] = []

        async def register_panel(hass: Any, **kwargs: Any) -> None:
            if len(self.panels) > len(self.removed):
                raise ValueError("Overwriting panel bb8-moods")  # as Home Assistant does
            self.panels.append(kwargs)

        async def get_integration(hass: Any, domain: str) -> Any:
            return SimpleNamespace(version="9.8.7")

        stubs = {
            **stub_modules(),
            "homeassistant.components.frontend": module(
                "homeassistant.components.frontend",
                async_remove_panel=lambda hass, path, **kw: self.removed.append(path),
            ),
            "homeassistant.components.panel_custom": module(
                "homeassistant.components.panel_custom", async_register_panel=register_panel
            ),
            "homeassistant.components.http": module(
                "homeassistant.components.http", StaticPathConfig=StaticPathConfig
            ),
            "homeassistant.loader": module(
                "homeassistant.loader", async_get_integration=get_integration
            ),
        }
        stubs["homeassistant.components"].frontend = stubs["homeassistant.components.frontend"]
        stubs["homeassistant.components"].panel_custom = stubs[
            "homeassistant.components.panel_custom"
        ]
        patcher = patch.dict(sys.modules, stubs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(unload_all)
        unload_all()
        self.panel = load("panel")
        self.hass = FakeHass()

    async def test_panel_registered_once_for_every_user(self) -> None:
        await self.panel.async_register_panel(self.hass)
        await self.panel.async_register_panel(self.hass)
        (panel,) = self.panels
        self.assertEqual(panel, {
            "frontend_url_path": "bb8-moods",
            "webcomponent_name": "bb8-mood-designer",
            "sidebar_title": "BB-8 Moods",
            "sidebar_icon": "mdi:robot-happy-outline",
            "module_url": "/sphero_bb8_ble_static/bb8-mood-designer.js?v=9.8.7",
            "require_admin": False,
        })
        (static,) = self.hass.static
        self.assertEqual(static.url_path, "/sphero_bb8_ble_static")
        self.assertEqual(static.path, str(COMPONENT / "frontend"))
        # Panel modules import their siblings without the ?v= suffix: never cache them.
        self.assertFalse(static.cache_headers)

    async def test_regression_two_bb8s_starting_together_register_once(self) -> None:
        await asyncio.gather(self.panel.async_register_panel(self.hass),
                             self.panel.async_register_panel(self.hass))
        self.assertEqual((len(self.panels), len(self.hass.static)), (1, 1))

    async def test_panel_removed_with_last_entry(self) -> None:
        await self.panel.async_register_panel(self.hass)
        self.hass.loaded = ["one", "two"]
        self.panel.async_unregister_panel(self.hass, "one")
        self.assertEqual(self.removed, [])
        self.hass.loaded = ["two"]
        self.panel.async_unregister_panel(self.hass, "two")
        self.assertEqual(self.removed, ["bb8-moods"])

    async def test_panel_comes_back_after_reinstall_without_static_twice(self) -> None:
        await self.panel.async_register_panel(self.hass)
        self.panel.async_unregister_panel(self.hass, "one")
        await self.panel.async_register_panel(self.hass)
        self.assertEqual(len(self.panels), 2)
        self.assertEqual(len(self.hass.static), 1)

    def test_device_info_links_to_panel(self) -> None:
        entity = load("entity").BB8Entity(runtime(SimpleNamespace()), "status")
        self.assertEqual(entity._attr_device_info["configuration_url"],
                         "homeassistant://bb8-moods")


if __name__ == "__main__":
    unittest.main()
