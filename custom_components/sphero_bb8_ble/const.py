"""Constants for the Sphero BB-8 BLE integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "sphero_bb8_ble"
DEFAULT_NAME: Final = "BB-8"
MANUFACTURER: Final = "Sphero"
MODEL: Final = "BB-8"

CONF_EXPERIMENTAL: Final = "experimental_commands"

# Connection policy (design section 5).
KEEPALIVE_IDLE_S: Final = 1.5
PACKET_SPACING_S: Final = 0.05
HANDSHAKE_SETTLE_S: Final = 0.5
REPLY_TTL_S: Final = 5.0  # unanswered reply handlers are dropped after this
POWER_POLL_S: Final = 60.0
POWER_WAIT_S: Final = 1.0
LINGER_DEFAULT_S: Final = 180
LINGER_MIN_S: Final = 60
LINGER_MAX_S: Final = 1800
STAY_AWAKE_RETRY_S: Final = (60.0, 120.0, 300.0)
HOUSEKEEPING_INTERVAL_S: Final = 0.5
GATT_TIMEOUT_S: Final = 15.0
CONNECT_TIMEOUT_S: Final = 30.0

# The mood designer panel (sidebar URL) and where its files are served from.
PANEL_URL: Final = "bb8-moods"
STATIC_URL: Final = f"/{DOMAIN}_static"

EVENT_BEHAVIOUR: Final = f"{DOMAIN}_behaviour"
EVENT_COLLISION: Final = f"{DOMAIN}_collision"
EVENT_MOODS_UPDATED: Final = f"{DOMAIN}_moods_updated"

SERVICE_PLAY_BEHAVIOUR: Final = "play_behaviour"
SERVICE_LIST_BEHAVIOURS: Final = "list_behaviours"
SERVICE_STOP: Final = "stop"
SERVICE_ROLL: Final = "roll"
SERVICE_SET_LIGHTS: Final = "set_lights"
