"""Sphero BB-8 BLE: BB-8's body for Home Assistant agents and automations."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth as ha_bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import (
    Event,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import BB8Api, BB8Error
from .const import (
    CONF_EXPERIMENTAL,
    DOMAIN,
    EVENT_BEHAVIOUR,
    EVENT_COLLISION,
    SERVICE_LIST_BEHAVIOURS,
    SERVICE_PLAY_BEHAVIOUR,
    SERVICE_ROLL,
    SERVICE_SET_LIGHTS,
    SERVICE_STOP,
)
from .controller import BB8Controller
from .coordinator import BB8Coordinator
from .models import RuntimeData
from .moods.compile import Intensity

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_TARGET = {
    vol.Optional("device_id"): cv.string,
    vol.Optional("entity_id"): cv.entity_id,
}
_BYTE = vol.All(vol.Coerce(int), vol.Range(min=0, max=255))
_RGB = vol.All(vol.ExactSequence([_BYTE, _BYTE, _BYTE]), vol.Coerce(tuple))

PLAY_SCHEMA = vol.Schema(
    {
        # Any saved mood name: checked at call time against the live library.
        vol.Required("behaviour"): cv.string,
        vol.Optional("intensity", default=Intensity.NORMAL.value): vol.In(
            [i.value for i in Intensity]
        ),
        vol.Optional("color"): _RGB,
        **_TARGET,
    }
)
TARGET_SCHEMA = vol.Schema(_TARGET)
ROLL_SCHEMA = vol.Schema(
    {
        vol.Required("heading"): vol.All(vol.Coerce(int), vol.Range(min=0, max=359)),
        vol.Required("speed"): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
        vol.Required("duration"): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10)),
        **_TARGET,
    }
)
LIGHTS_SCHEMA = vol.Schema(
    {
        vol.Optional("rgb_color"): _RGB,
        vol.Optional("brightness"): _BYTE,
        vol.Optional("aim"): _BYTE,
        **_TARGET,
    }
)


def _runtime_for(hass: HomeAssistant, call: ServiceCall) -> RuntimeData:
    entries: dict[str, RuntimeData] = {
        entry.entry_id: entry.runtime_data
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    }
    if entity_id := call.data.get("entity_id"):
        registry_entry = er.async_get(hass).async_get(entity_id)
        if registry_entry is None or registry_entry.config_entry_id not in entries:
            raise HomeAssistantError(f"{entity_id} does not belong to a BB-8")
        return entries[registry_entry.config_entry_id]
    if device_id := call.data.get("device_id"):
        device = dr.async_get(hass).async_get(device_id)
        if device is not None:
            for entry_id in device.config_entries:
                if entry_id in entries:
                    return entries[entry_id]
        raise HomeAssistantError(f"Device {device_id} is not a BB-8")
    if len(entries) == 1:
        return next(iter(entries.values()))
    raise HomeAssistantError(
        "More than one BB-8 is set up (or none): target one with device_id or entity_id"
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async def run(call: ServiceCall, action: Any) -> Any:
        runtime = _runtime_for(hass, call)
        try:
            result = await action(runtime.controller)
        except BB8Error as err:
            raise HomeAssistantError(str(err)) from err
        runtime.coordinator.async_push()
        return result

    async def play(call: ServiceCall) -> None:
        color = call.data.get("color")
        await run(call, lambda c: c.play_behaviour(
            call.data["behaviour"], Intensity(call.data["intensity"]),
            tuple(color) if color else None,
        ))

    async def list_behaviours(call: ServiceCall) -> ServiceResponse:
        runtime = _runtime_for(hass, call)
        controller = runtime.controller
        return {
            "mode": controller.motion.selected_mode.value,
            "behaviours": controller.list_behaviours(),
        }

    async def stop(call: ServiceCall) -> None:
        await run(call, lambda c: c.stop())

    async def roll(call: ServiceCall) -> None:
        await run(call, lambda c: c.roll(
            call.data["heading"], call.data["speed"], call.data["duration"]
        ))

    async def set_lights(call: ServiceCall) -> None:
        async def apply(controller: BB8Controller) -> None:
            if "rgb_color" in call.data or "brightness" in call.data:
                rgb = call.data.get("rgb_color")
                await controller.set_main_light(
                    rgb=tuple(rgb) if rgb else None,
                    brightness=call.data.get("brightness"),
                    on=True,
                )
            if "aim" in call.data:
                await controller.set_aim(call.data["aim"])

        await run(call, apply)

    hass.services.async_register(DOMAIN, SERVICE_PLAY_BEHAVIOUR, play, schema=PLAY_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_LIST_BEHAVIOURS, list_behaviours, schema=TARGET_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_STOP, stop, schema=TARGET_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_ROLL, roll, schema=ROLL_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_SET_LIGHTS, set_lights, schema=LIGHTS_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    api = BB8Api(hass, entry.data[CONF_ADDRESS], entry.data[CONF_NAME])
    controller = BB8Controller(api, experimental=bool(entry.options.get(CONF_EXPERIMENTAL)))
    coordinator = BB8Coordinator(hass, entry, api, controller)

    def device_id() -> str | None:
        device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, api.address)})
        return device.id if device else None

    @callback
    def on_event(kind: str, payload: dict[str, Any]) -> None:
        if kind == "collision":
            coordinator.last_collision = dt_util.utcnow()
            hass.bus.async_fire(EVENT_COLLISION, {"device_id": device_id(), **payload})
        elif kind == "behaviour":
            hass.bus.async_fire(EVENT_BEHAVIOUR, {"device_id": device_id(), **payload})
        coordinator.async_push()

    controller.set_listener(on_event)

    @callback
    def seen(service_info: Any, change: Any) -> None:
        api.async_update_presence(True)

    @callback
    def gone(service_info: Any) -> None:
        api.async_update_presence(False)

    api.async_update_presence(
        ha_bluetooth.async_address_present(hass, api.address, connectable=False)
    )
    entry.async_on_unload(
        ha_bluetooth.async_register_callback(
            hass, seen, {"address": api.address, "connectable": False},
            ha_bluetooth.BluetoothScanningMode.PASSIVE,
        )
    )
    entry.async_on_unload(
        ha_bluetooth.async_track_unavailable(hass, gone, api.address, connectable=False)
    )
    entry.async_on_unload(entry.add_update_listener(_async_reload))

    async def sleep_on_stop(_event: Event) -> None:
        # HA stopping does not unload entries; send BB-8 to sleep rather than leave it awake.
        try:
            await controller.sleep()
        except BB8Error as err:
            _LOGGER.debug("Could not put %s to sleep on shutdown: %s", api.name, err)

    # async_listen, not async_listen_once: a once-listener removes itself after firing, and
    # removing it again on unload logs an error.
    entry.async_on_unload(hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, sleep_on_stop))

    entry.runtime_data = RuntimeData(api=api, controller=controller, coordinator=coordinator)
    coordinator.async_push()
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await controller.async_shutdown()
        raise
    # No connection here: BB-8 connects only when something asks it to act.
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        runtime: RuntimeData = entry.runtime_data
        await runtime.controller.async_shutdown()
    return bool(unloaded)
