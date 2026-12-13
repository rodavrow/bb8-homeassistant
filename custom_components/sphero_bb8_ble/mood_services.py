"""Mood actions for agents and automations: read, preview, draft, discard a draft, play.

None of these can change a live mood: saving, approving, deleting and resetting happen
only in the designer panel (owner's decision, spec section 11).
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import BB8Error
from .const import DOMAIN
from .mood_store import async_get_library
from .moods.actions import MoodActions, MoodTarget
from .moods.compile import Intensity
from .moods.model import MAX_VARIANTS, MoodError
from .motion import MovementMode
from .targeting import TARGET_FIELDS, is_targeted, runtime_for


def _mood_json(value: Any) -> dict[str, Any]:
    """A mood as an object, or as a JSON string (some agents send text)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as err:
            raise vol.Invalid(f"mood is not valid JSON: {err}") from err
    if not isinstance(value, dict):
        raise vol.Invalid("mood must be an object")
    return value


_BYTE = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
_SOURCE = {
    vol.Exclusive("mood", "source"): _mood_json,
    vol.Exclusive("name", "source"): cv.string,
}
_OPTIONS = {
    vol.Optional("intensity", default=Intensity.NORMAL.value): vol.In([i.value for i in Intensity]),
    vol.Optional("seed"): vol.All(vol.Coerce(int), vol.Range(min=0, max=2**32 - 1)),
    vol.Optional("variant"): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_VARIANTS - 1)),
    vol.Optional("color"): vol.All(vol.ExactSequence([_BYTE, _BYTE, _BYTE]), vol.Coerce(tuple)),
}
_NEEDS_SOURCE = cv.has_at_least_one_key("mood", "name")

GET_SCHEMA = vol.Schema({vol.Required("name"): cv.string})
PREVIEW_SCHEMA = vol.All(
    vol.Schema({
        **_SOURCE, **_OPTIONS, **TARGET_FIELDS,
        vol.Optional("mode"): vol.In([mode.value for mode in MovementMode]),
        vol.Optional("frames", default=False): cv.boolean,
    }),
    _NEEDS_SOURCE,
)
DRAFT_SCHEMA = vol.Schema({vol.Required("mood"): _mood_json, **TARGET_FIELDS})
DISCARD_SCHEMA = vol.Schema({vol.Required("name"): cv.string})
PLAY_SCHEMA = vol.All(vol.Schema({**_SOURCE, **_OPTIONS, **TARGET_FIELDS}), _NEEDS_SOURCE)

Handler = Callable[[Mapping[str, Any]], Any]


def _guarded(handler: Handler) -> Callable[[ServiceCall], Awaitable[Any]]:
    """Turn mood and BB-8 errors into errors Home Assistant shows the caller."""

    async def call(service: ServiceCall) -> Any:
        try:
            result = handler(service.data)
            if inspect.isawaitable(result):
                result = await result
        except MoodError as err:
            raise ServiceValidationError(str(err)) from err
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        return result

    return call


async def async_register_mood_services(hass: HomeAssistant) -> None:
    library = await async_get_library(hass)

    def resolve(data: Mapping[str, Any]) -> MoodTarget | None:
        if not is_targeted(hass, data):
            return None
        return runtime_for(hass, data).controller

    actions = MoodActions(library, resolve)
    responding: list[tuple[str, Handler, vol.Schema]] = [
        ("get_mood", actions.get_mood, GET_SCHEMA),
        ("preview_mood", actions.preview_mood, PREVIEW_SCHEMA),
        ("draft_mood", actions.draft_mood, DRAFT_SCHEMA),
    ]
    for name, handler, schema in responding:
        hass.services.async_register(
            DOMAIN, name, _response(handler), schema=schema,
            supports_response=SupportsResponse.ONLY,
        )
    hass.services.async_register(
        DOMAIN, "discard_draft", _guarded(actions.discard_draft), schema=DISCARD_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, "play_mood", _guarded(actions.play_mood), schema=PLAY_SCHEMA
    )


def _response(handler: Handler) -> Callable[[ServiceCall], Awaitable[ServiceResponse]]:
    guarded = _guarded(handler)

    async def call(service: ServiceCall) -> ServiceResponse:
        result: ServiceResponse = await guarded(service)
        return result

    return call
