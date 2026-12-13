# Changelog

All notable changes to this integration are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.1.0-dev.1] - 2026-12-13

First development pre-release, for hardware testing.

### Added

- **Direct Bluetooth control of BB-8.** Works through Home Assistant's own
  adapters and ESPHome Bluetooth proxies. Setup is manual: you enter BB-8's
  Bluetooth address.
- **Connects only when needed.** Stays connected for the linger time (default
  3 minutes), then puts BB-8 to sleep. The **Stay awake** switch keeps BB-8
  connected for instant reactions.
- **Movement modes.** **Table top** limits speed, distance and run time, and
  stops a behaviour on collision. It is the default, and every restart and new
  connection returns to it. **Floor** allows more speed and range. **Lights
  only** keeps BB-8 still. Motion is blocked while BB-8 charges or before it has
  reported its power state.
- **Behaviours.** 19 emotional behaviours for agents to choose from, plus 8
  routines adapted from bb8-esphome (5 of them need Floor mode). Each run varies
  a little, and an intensity setting (subtle, normal or big) scales it.
- **Actions:** `play_behaviour`, `list_behaviours` (returns a response), `stop`,
  `roll` and `set_lights`.
- **Events:** `sphero_bb8_ble_behaviour` and `sphero_bb8_ble_collision`.
- **Entities:**
  - main LED and aim LED lights
  - battery, battery voltage, power state, firmware, last error and behaviour
    status sensors
  - charging, connected, nearby and collision binary sensors
  - wake, sleep, stop, center head and calibrate heading buttons
  - movement mode and behaviour selects
  - stay awake switch and linger time number
