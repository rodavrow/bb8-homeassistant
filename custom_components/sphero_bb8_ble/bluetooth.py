"""Bluetooth helpers: address validation and candidate discovery."""

from __future__ import annotations

import re
from dataclasses import dataclass

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

# Believed BB-8 advertised name prefix; not yet confirmed on hardware, so it only
# filters the setup list and is not used for automatic discovery.
NAME_PREFIX = "BB-"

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


def async_candidates(hass: HomeAssistant) -> list[Candidate]:
    """Connectable devices whose name looks like a BB-8, strongest signal first."""
    found = [
        Candidate(info.address.upper(), info.name, info.rssi)
        for info in bluetooth.async_discovered_service_info(hass, connectable=True)
        if looks_like_bb8(info.name)
    ]
    return sorted(found, key=lambda c: c.rssi if c.rssi is not None else -999, reverse=True)
