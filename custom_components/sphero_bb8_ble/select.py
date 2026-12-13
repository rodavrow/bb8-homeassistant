"""Movement mode and behaviour selects."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import BB8Error
from .const import EVENT_MOODS_UPDATED
from .entity import BB8Entity
from .models import RuntimeData
from .motion import MovementMode

IDLE = "idle"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime: RuntimeData = entry.runtime_data
    async_add_entities([MovementModeSelect(runtime), BehaviourSelect(runtime)])


class MovementModeSelect(BB8Entity, SelectEntity):
    """Never restored: every start and every new session begins in Table top."""

    _attr_options = [mode.value for mode in MovementMode]

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "movement_mode")

    @property
    def current_option(self) -> str:
        return str(self.controller.motion.selected_mode.value)

    async def async_select_option(self, option: str) -> None:
        self.controller.set_mode(MovementMode(option))
        self.async_write_ha_state()


class BehaviourSelect(BB8Entity, SelectEntity):
    """Rests on Idle so the same behaviour can be chosen twice in a row."""

    def __init__(self, runtime: RuntimeData) -> None:
        super().__init__(runtime, "behaviour")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def refresh(_event: Event) -> None:
            self.async_write_ha_state()  # options come from the live mood library

        self.async_on_remove(self.hass.bus.async_listen(EVENT_MOODS_UPDATED, refresh))

    @property
    def options(self) -> list[str]:
        return [IDLE, *(item["name"] for item in self.controller.list_behaviours())]

    @property
    def current_option(self) -> str:
        return IDLE

    async def async_select_option(self, option: str) -> None:
        if option == IDLE:
            return
        try:
            await self.controller.play_behaviour(option)
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        finally:
            self.async_write_ha_state()
