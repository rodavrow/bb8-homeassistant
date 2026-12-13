"""Bluetooth helpers: address validation and candidate discovery."""

from __future__ import annotations

import re
from dataclasses import dataclass

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

# Believed BB-8 advertised name prefix; unconfirmed on hardware. Passive scanners
# (most Bluetooth proxies) often never see the name, so the Sphero service UUIDs
# (22bb746f-XXXX-7554-2d6f-726568705327) are matched as well.
NAME_PREFIX = "BB-"
_SPHERO_UUID_PREFIX = "22bb746f-"
_SPHERO_UUID_SUFFIX = "-7554-2d6f-726568705327"

_ADDRESS = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


@dataclass(frozen=True, slots=True)
class Candidate:
    address: str
    name: str
    rssi: int | None


def normalise_address(value: str) -> str:
    """Upper-case ``AA:BB:CC:DD:EE:FF``; accepts dashes. Raises ValueError otherwise."""
    address = value.strip().upper().replace("-", ":")
    if not _ADDRESS.match(address):
        raise ValueError(f"Not a Bluetooth address: {value!r}")
    return address


def looks_like_bb8(name: str | None) -> bool:
    return bool(name) and str(name).startswith(NAME_PREFIX)


def advertises_sphero_service(service_uuids: list[str] | None) -> bool:
    return any(
        uuid.lower().startswith(_SPHERO_UUID_PREFIX) and uuid.lower().endswith(_SPHERO_UUID_SUFFIX)
        for uuid in service_uuids or ()
    )


def async_candidates(hass: HomeAssistant) -> list[Candidate]:
    """Connectable devices that look like a BB-8 (name or Sphero service), strongest first."""
    found = [
        Candidate(
            info.address.upper(), info.name if looks_like_bb8(info.name) else "Sphero", info.rssi
        )
        for info in bluetooth.async_discovered_service_info(hass, connectable=True)
        if looks_like_bb8(info.name) or advertises_sphero_service(info.service_uuids)
    ]
    return sorted(found, key=lambda c: c.rssi if c.rssi is not None else -999, reverse=True)
