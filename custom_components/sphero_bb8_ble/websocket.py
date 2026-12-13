"""The designer panel's WebSocket commands: admin only, under sphero_bb8_ble/moods/."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .api import BB8Error
from .const import DOMAIN
from .mood_store import async_get_library
from .moods.compile import Intensity
from .moods.designer import Device, MoodDesigner
from .moods.model import MAX_VARIANTS, MoodError
from .motion import MovementMode
from .targeting import loaded_runtimes

PREFIX = f"{DOMAIN}/moods"
_DESIGNER = "designer"

_BYTE = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
_NAME = {vol.Required("name"): str}
_TRY = {
    vol.Required("mood"): dict,
    vol.Optional("intensity", default=Intensity.NORMAL.value): vol.In([i.value for i in Intensity]),
    vol.Optional("seed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=2**32 - 1)),
    vol.Optional("variant"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_VARIANTS - 1)),
    vol.Optional("color"): vol.All(vol.ExactSequence([_BYTE, _BYTE, _BYTE]), vol.Coerce(tuple)),
}
COMMANDS: dict[str, dict[Any, Any]] = {
    "list": {},
    "get": _NAME,
    "save": {vol.Required("mood"): dict, vol.Optional("replace", default=False): bool},
    "approve": {**_NAME, vol.Optional("replace", default=False): bool},
    "delete": _NAME,
    "discard": _NAME,
    "preview": {
        **_TRY,
        vol.Optional("entry_id"): str,
        vol.Optional("mode"): vol.In([mode.value for mode in MovementMode]),
    },
    "play": {**_TRY, vol.Required("entry_id"): str},
    "devices": {},
}


def _handlers(designer: MoodDesigner) -> dict[str, Callable[[Mapping[str, Any]], Any]]:
    return {
        "list": designer.list_moods,
        "get": designer.get_mood,
        "save": designer.save_mood,
        "approve": designer.approve_draft,
        "delete": designer.delete_mood,
        "discard": designer.discard_draft,
        "preview": designer.preview,
        "play": designer.play,
        "devices": designer.devices,
    }


def _command(kind: str, schema: dict[Any, Any]) -> websocket_api.WebSocketCommandHandler:
    @websocket_api.websocket_command({vol.Required("type"): f"{PREFIX}/{kind}", **schema})
    @websocket_api.require_admin
    @websocket_api.async_response
    async def handle(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        designer: MoodDesigner = hass.data[DOMAIN][_DESIGNER]
        try:
            result = _handlers(designer)[kind](msg)
            if inspect.isawaitable(result):
                result = await result
        except MoodError as err:
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
            return
        except BB8Error as err:
            connection.send_error(msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, str(err))
            return
        connection.send_result(msg["id"], result)

    return handle


async def async_register_websocket(hass: HomeAssistant) -> None:
    library = await async_get_library(hass)

    def devices() -> dict[str, Device]:
        return {entry_id: runtime.controller for entry_id, runtime in loaded_runtimes(hass).items()}

    hass.data.setdefault(DOMAIN, {})[_DESIGNER] = MoodDesigner(library, devices)
    for kind, schema in COMMANDS.items():
        websocket_api.async_register_command(hass, _command(kind, schema))
