"""Push-only coordinator: entities refresh when BB-8 or the controller report changes."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import BB8Api
from .controller import BB8Controller

_LOGGER = logging.getLogger(__name__)


class BB8Coordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: BB8Api, controller: BB8Controller
    ) -> None:
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{api.name} state", update_interval=None
        )
        self.api = api
        self.controller = controller
        self.last_collision: datetime | None = None
        api.set_state_callback(self.async_push)

    def snapshot(self) -> dict[str, Any]:
        status = self.controller.status
        return {
            **self.api.status_snapshot(),
            "mode": self.controller.motion.selected_mode.value,
            "effective_mode": self.controller.motion.effective_mode.value,
            "behaviour_state": status.state,
            "behaviour": status.behaviour,
            "behaviour_detail": status.detail,
            "last_collision": self.last_collision,
        }

    def async_push(self) -> None:
        self.async_set_updated_data(self.snapshot())

    async def _async_update_data(self) -> dict[str, Any]:
        return self.snapshot()
