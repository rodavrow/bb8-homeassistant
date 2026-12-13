"""Which BB-8 a service call is for."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .models import RuntimeData

TARGET_FIELDS = {
    vol.Optional("device_id"): cv.string,
    vol.Optional("entity_id"): cv.entity_id,
}


def loaded_runtimes(hass: HomeAssistant) -> dict[str, RuntimeData]:
    return {
        entry.entry_id: entry.runtime_data
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    }


def is_targeted(hass: HomeAssistant, data: Mapping[str, Any]) -> bool:
    """True when the call names a BB-8, or exactly one is set up."""
    return bool(data.get("device_id") or data.get("entity_id")) or (
        len(loaded_runtimes(hass)) == 1
    )


def runtime_for(hass: HomeAssistant, data: Mapping[str, Any]) -> RuntimeData:
    entries = loaded_runtimes(hass)
    if entity_id := data.get("entity_id"):
        registry_entry = er.async_get(hass).async_get(entity_id)
        if registry_entry is None or registry_entry.config_entry_id not in entries:
            raise HomeAssistantError(f"{entity_id} does not belong to a BB-8")
        return entries[registry_entry.config_entry_id]
    if device_id := data.get("device_id"):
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
