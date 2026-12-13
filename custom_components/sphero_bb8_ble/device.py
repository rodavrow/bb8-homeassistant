"""BB-8's device in Home Assistant's device registry."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr


def entry_device_id(hass: HomeAssistant, entry_id: str) -> str | None:
    """The device a BB-8 config entry created (each entry has exactly one).

    Looking it up by identifier is deprecated (identifiers are no longer unique across
    entries, and it stops working in 2027.8), and the replacements need a newer Home
    Assistant than 2026.3, so take it from the entry.
    """
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
    return devices[0].id if devices else None
