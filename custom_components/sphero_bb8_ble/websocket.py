"""The designer panel's WebSocket commands, under sphero_bb8_ble/moods/.

Any user may look, try moods on a BB-8 and submit drafts; only admins save, approve or
delete what BB-8 plays (ADMIN_ONLY). Withdrawing a draft is checked in moods/designer.py.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .api import BB8Error
from .const import DOMAIN
from .mood_store import async_get_library
from .moods.compile import Intensity
from .moods.designer import Caller, Device, MoodDesigner, NotAllowed
from .moods.library import Change
from .moods.model import MAX_VARIANTS, MoodError
from .motion import MovementMode
from .targeting import loaded_runtimes

PREFIX = f"{DOMAIN}/moods"
_DESIGNER = "designer"
_LIBRARY = "designer_library"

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
    "submit": {vol.Required("mood"): dict},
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
ADMIN_ONLY = frozenset({"save", "approve", "delete"})

Handler = Callable[[Mapping[str, Any], Caller], Any]


def _handlers(designer: MoodDesigner) -> dict[str, Handler]:
    return {
        "list": designer.list_moods,
        "get": lambda data, _: designer.get_mood(data),
        "save": lambda data, _: designer.save_mood(data),
        "submit": designer.submit_mood,
        "approve": lambda data, _: designer.approve_draft(data),
        "delete": lambda data, _: designer.delete_mood(data),
        "discard": designer.discard_draft,
        "preview": lambda data, _: designer.preview(data),
        "play": lambda data, _: designer.play(data),
        "devices": lambda data, _: designer.devices(data),
    }


def _caller(connection: websocket_api.ActiveConnection) -> Caller:
    user = connection.user
    return Caller(user_id=user.id, name=user.name or "A user", is_admin=user.is_admin)


def _command(kind: str, schema: dict[Any, Any]) -> websocket_api.WebSocketCommandHandler:
    async def handle(
        hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
    ) -> None:
        designer: MoodDesigner = hass.data[DOMAIN][_DESIGNER]
        try:
            result = _handlers(designer)[kind](msg, _caller(connection))
            if inspect.isawaitable(result):
                result = await result
        except MoodError as err:
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, str(err))
            return
        except NotAllowed as err:
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, str(err))
            return
        except BB8Error as err:
            connection.send_error(msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, str(err))
            return
        connection.send_result(msg["id"], result)

    handler = websocket_api.async_response(handle)
    if kind in ADMIN_ONLY:
        handler = websocket_api.require_admin(handler)
    command: websocket_api.WebSocketCommandHandler = websocket_api.websocket_command(
        {vol.Required("type"): f"{PREFIX}/{kind}", **schema}
    )(handler)
    return command


# Any user's panel follows library changes here: Home Assistant lets only admins subscribe
# to integration events such as sphero_bb8_ble_moods_updated.
@websocket_api.websocket_command({vol.Required("type"): f"{PREFIX}/subscribe"})
@callback
def _subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    library = hass.data[DOMAIN][_LIBRARY]

    @callback
    def changed(name: str, change: Change) -> None:
        connection.send_message(
            websocket_api.event_message(msg["id"], {"name": name, "change": change})
        )

    connection.subscriptions[msg["id"]] = library.add_listener(changed)
    connection.send_result(msg["id"])


async def async_register_websocket(hass: HomeAssistant) -> None:
    library = await async_get_library(hass)

    def devices() -> dict[str, Device]:
        return {entry_id: runtime.controller for entry_id, runtime in loaded_runtimes(hass).items()}

    hass.data.setdefault(DOMAIN, {})[_DESIGNER] = MoodDesigner(library, devices)
    hass.data[DOMAIN][_LIBRARY] = library
    for kind, schema in COMMANDS.items():
        websocket_api.async_register_command(hass, _command(kind, schema))
    websocket_api.async_register_command(hass, _subscribe)
