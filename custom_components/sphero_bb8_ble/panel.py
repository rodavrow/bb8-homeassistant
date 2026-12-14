"""The mood designer panel in Home Assistant's sidebar, for every user (see websocket.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN, PANEL_URL, STATIC_URL

FRONTEND_DIR = Path(__file__).parent / "frontend"
_PANEL = "panel_registered"
# Home Assistant can't unregister a static path, so it is added once per run.
_STATIC = "static_registered"
# Several BB-8s set up at the same time; only one may register the panel.
_LOCK = "panel_lock"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Add the designer to the sidebar, unless it is already there."""
    data: dict[str, Any] = hass.data.setdefault(DOMAIN, {})
    lock: asyncio.Lock = data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        await _async_register(hass, data)


async def _async_register(hass: HomeAssistant, data: dict[str, Any]) -> None:
    if data.get(_PANEL):
        return
    if not data.get(_STATIC):
        # No cache headers: the panel's modules import each other without the ?v= suffix,
        # so a cached copy would outlive an upgrade.
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
        data[_STATIC] = True
    integration = await async_get_integration(hass, DOMAIN)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL,
        webcomponent_name="bb8-mood-designer",
        sidebar_title="BB-8 Moods",
        sidebar_icon="mdi:robot-happy-outline",
        module_url=f"{STATIC_URL}/bb8-mood-designer.js?v={integration.version}",
        require_admin=False,
    )
    data[_PANEL] = True


def async_unregister_panel(hass: HomeAssistant, unloading_entry_id: str) -> None:
    """Take the designer out of the sidebar when the last BB-8 is unloaded."""
    data: dict[str, Any] = hass.data.setdefault(DOMAIN, {})
    others = [
        entry for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        if entry.entry_id != unloading_entry_id
    ]
    if others or not data.get(_PANEL):
        return
    frontend.async_remove_panel(hass, PANEL_URL)
    data[_PANEL] = False
