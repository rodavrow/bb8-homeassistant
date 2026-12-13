"""Keep the mood library in Home Assistant storage, shared by every BB-8."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, EVENT_MOODS_UPDATED
from .moods.builtin import BUILTIN
from .moods.library import Change, MoodLibrary

_LOGGER = logging.getLogger(__name__)

STORAGE_KEY = f"{DOMAIN}.moods"
STORAGE_VERSION = 1
SAVE_DELAY_S = 1.0
_LIBRARY = "moods"
_LOCK = "moods_lock"


async def async_get_library(hass: HomeAssistant) -> MoodLibrary:
    """The shared mood library, loaded from storage on first use."""
    data: dict[str, Any] = hass.data.setdefault(DOMAIN, {})
    lock: asyncio.Lock = data.setdefault(_LOCK, asyncio.Lock())
    async with lock:
        if _LIBRARY not in data:
            data[_LIBRARY] = await _async_load(hass)
    library: MoodLibrary = data[_LIBRARY]
    return library


async def _async_load(hass: HomeAssistant) -> MoodLibrary:
    store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
    library = MoodLibrary(BUILTIN)
    stored = await store.async_load()
    for warning in library.load(stored or {}):
        _LOGGER.warning("Mood library: %s", warning)

    def changed(name: str, change: Change) -> None:
        store.async_delay_save(library.dump, SAVE_DELAY_S)
        hass.bus.async_fire(EVENT_MOODS_UPDATED, {"name": name, "kind": change})

    library.add_listener(changed)
    return library
