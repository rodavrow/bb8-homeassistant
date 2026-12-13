# Sphero BB-8 BLE Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A HACS/Marketplace-installable Home Assistant integration that controls a Sphero BB-8 over BLE with a motion safety layer and a library of emotional behaviours.

**Architecture:** Pure core (protocol, motion limits, behaviour steps and engine) with no HA imports, tested directly. A BLE connection layer (`api.py`, pattern adapted from FutureGUIs' R2-D2 integration) and one `BB8Controller` facade that every entity and service goes through. Entities are thin.

**Tech Stack:** Python 3.13+ (CI 3.14), Home Assistant ≥ 2026.3.0, `bleak-retry-connector`, stdlib `unittest`, `hypothesis` and `mypy` (dev only).

**Spec:** `docs/superpowers/specs/2026-12-13-sphero-bb8-ble-design.md`

## Global Constraints

- Domain `sphero_bb8_ble`; name `Sphero BB-8 BLE`; codeowner `@rodavrow`; repo `rodavrow/bb8-homeassistant`.
- `hacs.json`: `{"name": "Sphero BB-8 BLE", "homeassistant": "2026.3.0"}`.
- First version `0.1.0-dev.1` (manifest `version`, CHANGELOG heading, tag `v0.1.0-dev.1`, GitHub pre-release).
- Runtime requirement only `bleak-retry-connector>=3.9.0` (same as the R2-D2 integration; HA's own
  package constraints pin the real version, and an exact pin here would conflict with HA core).
- Dev tools pinned exactly in `requirements-dev.txt`: `hypothesis==6.173.2`, `mypy==2.4.1`.
- No personal details in any file or commit. Commits as `rodavrow` with the noreply address.
  Conventional commits, branch `feat/initial-integration`.
- No R2-D2 protocol code. Credit Stephen Cross (scross01) and FutureGUIs per spec section 9.
- No Star Wars artwork. Brand icon is an original generic glyph, 256×256 PNG.
- **Correction to the brief, from the reference code:** bb8-esphome always sends `SOP2 = 0xFF`;
  "no reply" only means write-without-response. We do the same (hardware-verified). Replies to
  no-reply commands are parsed and ignored.
- Sequence numbers run 1–255, skipping 0 (as bb8-esphome).
- Power state is polled every 60 s **only while connected** (async power messages carry no
  voltage on real hardware, per bb8-esphome).
- Mode limits (spec 6.1): Table top speed 30, roll 500 ms, behaviour 15 s, budget 15 cm, raw motors
  blocked; Floor speed 180, roll 2000 ms, behaviour 60 s, budget 300 cm, raw motor power cap 120.
- Displacement estimate factor `CM_PER_SPEED_UNIT_SECOND = 0.8` (ruling in Task 3).
- Linger default 180 s, range 60–1800 s. Keep-alive after 1.5 s idle. Packet spacing ≥ 50 ms.
  Power-state wait after connect: 1 s. Stay-awake retries: 60, 120, 300 s, then switch off.
- mypy: `--strict` for the pure core; HA platform modules get `disallow_subclassing_any = false`
  and `ignore_missing_imports = true` (HA is not installed in CI). Configured in `pyproject.toml`.

## Review Focus

1. **A behaviour fired while BB-8 is unreachable** (off, out of range): the action raises a clear
   `HomeAssistantError` within the connect timeout, status shows `failed: …`, nothing retries in
   the background. Test in Task 7 (`test_play_behaviour_when_unreachable_fails_cleanly`).
2. **Two behaviours fired back-to-back by an agent:** the first is cancelled, its motion stopped,
   lights end on the second's colours, not the first's restore. Test in Task 4
   (`test_new_behaviour_cancels_running_one_without_restoring_over_it`).
3. **Disconnect mid-behaviour:** behaviour ends `failed`, mode drops to Table top, no exception
   escapes into HA's loop. Test in Task 7 (`test_disconnect_mid_behaviour_resets_mode_and_fails`).
4. **Floor-only behaviour requested in Table top:** rejected with an actionable message naming
   the mode. Test in Task 7 (`test_floor_only_behaviour_rejected_in_table_top`).
5. **Power reply never arrives after connect:** behaviour runs lights-only, motion never sent.
   Test in Task 6 (`test_motion_blocked_until_power_state_fresh`).

---

## File Structure

```
custom_components/sphero_bb8_ble/
  __init__.py        setup/unload, services, events
  manifest.json  services.yaml  translations/en.json  brand/icon.png
  const.py           domain, keys, defaults
  protocol.py        pure: packets, encoders, reassembler, parsers, battery
  motion.py          pure core (modes, limits, tracker, plan_roll) + MotionController shell
  lights.py          LightController: main RGB + brightness, aim
  behaviours/__init__.py
  behaviours/steps.py    step dataclasses, Behaviour, mood colours, Intensity
  behaviours/engine.py   BehaviourEngine
  behaviours/library.py  BEHAVIOURS: tuple[Behaviour, ...]
  api.py             BB8Api: BLE lifecycle, sender, keep-alive, linger, stay awake
  controller.py      BB8Controller facade
  models.py          RuntimeData
  coordinator.py     push-only coordinator
  bluetooth.py       discovery helpers
  config_flow.py     user + bluetooth + options (experimental commands)
  entity.py          base entity
  light.py sensor.py binary_sensor.py button.py select.py switch.py number.py
tests/
  fakes.py  test_protocol.py  test_motion.py  test_engine.py  test_library.py
  test_api.py  test_controller.py  test_ha.py
scripts/check_repository.py
.github/workflows/validate.yml
pyproject.toml requirements-dev.txt .gitignore .gitattributes
README.md CHANGELOG.md LICENSE THIRD_PARTY_NOTICES.md hacs.json
```

Pure-core modules (`protocol`, `motion`, `lights`, `behaviours/*`) import nothing from
`homeassistant` or `bleak`. Tests load them through `tests/fakes.py:load(name)` which imports the
component package with stub HA modules installed (so the package `__init__` can import).

---

### Task 1: Protocol encoding and repo test scaffolding

**Files:**
- Create: `.gitignore`, `.gitattributes` (`* text=auto eol=lf`, `*.png binary`), `pyproject.toml`,
  `requirements-dev.txt`, `custom_components/sphero_bb8_ble/protocol.py`, `tests/fakes.py`,
  `tests/test_protocol.py`

**Interfaces:**
- Produces (`protocol.py`):
  - `CHAR_WAKE, CHAR_TX_POWER, CHAR_ANTI_DOS, CHAR_COMMANDS, CHAR_RESPONSES: str` (base
    `22bb746f-XXXX-7554-2d6f-726568705327` with 2bbf, 2bb2, 2bbd, 2ba1, 2ba6)
  - `ANTI_DOS_UNLOCK = b"011i3"`, `TX_POWER_VALUE = b"\x07"`, `WAKE_VALUE = b"\x01"`
  - `@dataclass(frozen=True) Command(did: int, cid: int, data: bytes = b"")`
  - `checksum(body: bytes) -> int`; `encode(command: Command, seq: int) -> bytes`
  - `next_seq(seq: int) -> int` (1..255, skips 0)
  - Encoders returning `Command`: `ping()`, `get_version()`, `get_power_state()`,
    `set_power_notify(enabled: bool)`, `sleep()`, `set_rgb(r, g, b)`, `set_back_led(brightness)`,
    `roll(speed: int, heading: int)`, `stop()`, `raw_motors(left: int, right: int)` (signed
    −255..255 → mode 1 fwd / 2 rev / 0 off), `self_level()`, `configure_collision()`,
    `set_heading(heading: int)`
  - `MOTION_ENCODERS = frozenset({"roll", "stop", "raw_motors", "self_level", "set_heading"})`
- `tests/fakes.py`: `load(module: str) -> ModuleType` (installs stub `homeassistant.*`, `bleak`,
  `bleak_retry_connector`, `voluptuous` modules as needed and imports
  `custom_components.sphero_bb8_ble.<module>`); `FakeClock` with `now`, `advance(s)`, and
  `async sleep(s)` that advances.

- [ ] **Step 1: Write failing tests** in `tests/test_protocol.py`:
  - `test_roll_golden_packet`: `encode(roll(0x30, 0x1E), seq=1) == bytes.fromhex("ffff0230010530001e0178")` (from bb8-esphome `tests/host/test_protocol.cpp`).
  - `test_ping_golden_packet`: `encode(ping(), 1) == bytes.fromhex("ffff00010101fc")`.
  - `test_checksum_wraps`: `checksum(bytes([0xFF]*3 + [7] + [0xFF]*6)) == 0x01`.
  - `test_sleep_payload_is_always_zero`: `sleep().data == bytes(5)` and `inspect.signature(sleep).parameters == {}` (0xFFFF deep sleep can't be encoded).
  - `test_set_rgb_three_bytes`: `set_rgb(1,2,3) == Command(0x02, 0x20, b"\x01\x02\x03")`.
  - `test_stop_is_roll_speed_zero_go`: `stop().data == bytes([0,0,0,1])`.
  - `test_raw_motors_signed`: `raw_motors(-100, 100).data == bytes([2,100,1,100])`; `raw_motors(0,0).data == bytes([0,0,0,0])`.
  - `test_encoders_reject_out_of_range`: `ValueError` for `set_rgb(256,0,0)`, `roll(256,0)`, `roll(0,360)`, `raw_motors(300,0)`, `set_back_led(-1)`.
  - `test_next_seq_skips_zero`: `next_seq(255) == 1`, `next_seq(1) == 2`.
  - `test_self_level_and_collision_payloads`: `self_level().data == bytes([1,0,0,0])`; `configure_collision().data == bytes([1,0x64,0x64,0x64,0x64,0x32])`.
- [ ] **Step 2:** `python -m unittest tests.test_protocol -v` → FAIL (module missing).
- [ ] **Step 3:** Implement `protocol.py` encoders; scaffolding files; `pip install -r requirements-dev.txt`.
- [ ] **Step 4:** Tests PASS; `mypy --strict custom_components/sphero_bb8_ble/protocol.py` clean.
- [ ] **Step 5:** Commit `feat(protocol): add BB-8 v1 packet encoding`.

### Task 2: Response reassembly and parsing

**Files:** Modify `protocol.py`; test `tests/test_protocol.py`.

**Interfaces (produces):**
- `SyncReply(mrsp: int, seq: int, data: bytes)`, `AsyncMessage(id_code: int, data: bytes)` frozen dataclasses
- `class Reassembler: feed(chunk: bytes) -> list[SyncReply | AsyncMessage]` (max frame 128, buffer cap 256, resync on bad checksum by dropping one byte)
- `class PowerState(IntEnum): CHARGING=1, OK=2, LOW=3, CRITICAL=4`
- `PowerReport(state: PowerState, voltage: float | None)`
- `parse_power_reply(data: bytes) -> PowerReport | None` (sync: state `data[1]`, voltage `data[2:4]`/100)
- `parse_power_async(data: bytes) -> PowerReport | None` (len ≥ 8: state `data[1]`, voltage; else state `data[0]`)
- `CollisionReport(magnitude: float, speed: int)`; `parse_collision(data) -> CollisionReport | None` (x mag `data[7:9]`, y mag `data[9:11]` signed BE, speed `data[11]`, needs ≥ 16 bytes)
- `parse_version(data) -> str | None` (`f"{data[3]}.{data[4]}.0"`, needs ≥ 5)
- `battery_percent(voltage: float) -> int | None` (None outside 2.0–9.0; 2S linear 7.0–8.4, clamped; 1S branch as bb8-esphome)
- ASYNC_POWER = 0x01, ASYNC_COLLISION = 0x07

- [ ] **Step 1: Failing tests:**
  - `test_sync_reply_single_chunk`: feed `ffff00010101fd`-style frame built by helper `frame_sync(mrsp, seq, data)` → one `SyncReply`.
  - `test_async_power_split_across_chunks`: async frame `ff fe 01 00 02 02 <chk>` split at every index → exactly one `AsyncMessage(1, b"\x02")`.
  - `test_bad_checksum_dropped_then_resyncs`: corrupt frame followed by a good one → only the good one.
  - `test_oversized_length_resyncs`: `ff fe 07 7f ff` + good frame → good frame returned.
  - `test_parse_power_reply`: `parse_power_reply(bytes([1, 2, 0x03, 0x34, 0, 0, 0, 0]))` → `PowerReport(OK, 8.2)`.
  - `test_parse_power_async_bare_state`: `parse_power_async(b"\x01")` → `PowerReport(CHARGING, None)`.
  - `test_parse_collision`: payload with mag x=3, y=4, speed 9 → magnitude 5.0, speed 9.
  - `test_parse_version`: `parse_version(bytes([1,2,3,4,5]))` → `"4.5.0"`.
  - `test_battery_percent`: 8.4→100, 7.0→0, 7.7→50, 9.5→None, 1.0→None, 8.6→100.
  - Hypothesis `test_reassembler_any_split_yields_same_messages`: random list of valid frames, random split points → same messages as single feed.
  - Hypothesis `test_reassembler_noise_without_ff_never_yields`: bytes from 0x00–0xFE → `[]`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS + mypy strict.
- [ ] **Step 5:** Commit `feat(protocol): reassemble and parse BB-8 responses`.

### Task 3: Motion safety core (pure)

**Files:** Create `motion.py` (core part), `tests/test_motion.py`.

**Interfaces (produces):**
- `class MovementMode(StrEnum): TABLE_TOP="table_top", FLOOR="floor", LIGHTS_ONLY="lights_only"`
- `ModeLimits(speed_cap: int, max_roll_ms: int, max_behaviour_ms: int, displacement_budget_cm: float, raw_motor_power_cap: int | None, abort_on_collision: bool)`
- `LIMITS: Mapping[MovementMode, ModeLimits]` (LIGHTS_ONLY: speed_cap 0, raw None)
- `CM_PER_SPEED_UNIT_SECOND = 0.6`
- `class DisplacementTracker: reset(); offset_after(speed, heading, ms) -> tuple[float, float]; distance_after(...) -> float; commit(speed, heading, ms)`
- `RollPlan(speed: int, heading: int, ms: int)`
- `plan_roll(limits, tracker, speed, heading, ms) -> RollPlan | None` — clamps speed to cap and ms to max_roll_ms; returns None when speed>0 and `distance_after` > budget, or cap is 0 and speed>0. Speed 0 always allowed (turn in place) unless mode is LIGHTS_ONLY.
- `effective_mode(selected: MovementMode, power: PowerReport | None, power_fresh: bool) -> MovementMode` — LIGHTS_ONLY if not fresh, power None, or CHARGING.

- [ ] **Step 1: Failing tests:** `test_table_top_clamps_speed_and_duration` (200, 0, 5000 → RollPlan(45, 0, 600)); `test_budget_refuses_roll_past_limit` (repeated forward rolls until None, cumulative ≤ 15 cm); `test_out_and_back_stays_within_budget` (forward then heading+180 → distance ≈ 0); `test_lights_only_refuses_all_rolls`; `test_effective_mode_charging_is_lights_only`; `test_effective_mode_stale_power_is_lights_only`; `test_floor_allows_raw_motor_cap_120`.
- [ ] **Step 2–4:** FAIL → implement → PASS + mypy strict.
- [ ] **Step 5:** Commit `feat(motion): add mode limits and displacement budget`.

### Task 4: Behaviour steps, lights controller and engine

**Files:** Create `behaviours/__init__.py`, `behaviours/steps.py`, `behaviours/engine.py`, `lights.py`; add `MotionController` to `motion.py`; tests `tests/test_engine.py`, extend `tests/test_motion.py`.

**Interfaces:**
- `steps.py`: `Num = int | float | tuple[float, float]`; frozen dataclasses `Roll(turn: Num, speed: Num, ms: Num)`, `Stop()`, `Wiggle(power: Num, ms: Num)`, `Light(color: str | tuple[int,int,int], fade_ms: Num = 0)`, `Aim(brightness: Num)`, `CenterHead()`, `Wait(ms: Num)`, `Repeat(count: Num, steps: tuple[Step, ...], mirror: bool = False)`, `Choose(options: tuple[tuple[Step, ...], ...])`; `Step` union; `Behaviour(name: str, description: str, tags: tuple[str, ...], steps: tuple[Step, ...], floor_only: bool = False)`; `class Intensity(StrEnum): SUBTLE, NORMAL, BIG` with `INTENSITY_FACTOR = {SUBTLE: 0.6, NORMAL: 1.0, BIG: 1.3}`; `MOOD_COLOURS: Mapping[str, tuple[int,int,int]]`; `resolve(value: Num, rng) -> float`; `validate(behaviour) -> None` (raises `ValueError`: speed fractions 0–1, ms ≥ 0, brightness 0–255, unknown colour names, counts ≥ 1).
- `lights.py`: `class LightOutput(Protocol): async set_main(rgb), async set_aim(brightness)`; `class LightController` with `rgb: tuple[int,int,int]` (full-brightness hue), `brightness: int`, `is_on`, `aim: int`, `async set_main_light(rgb | None, brightness | None, on: bool)`, `async set_aim(brightness)`, `snapshot() -> LightSnapshot`, `async restore(snapshot)`; sends `round(c * brightness / 255)` per channel; hue never derived back from sent values.
- `motion.py` shell: `class MotionTransport(Protocol): async send(command: Command) -> None; power: PowerReport | None; power_fresh: bool`; `class MotionController(transport, sleep)`: `selected_mode` (default TABLE_TOP), `set_mode(mode)`, `effective_mode`, `limits`, `heading: int`, `begin_behaviour()` (resets tracker), `async roll(speed, heading, ms) -> bool` (sends roll, sleeps ms, sends stop, commits tracker; False if refused or LIGHTS_ONLY; raises `CollisionAbort` if a collision arrived during the roll and limits say abort), `async turn(heading, ms) -> bool`, `async wiggle(power_fraction, ms) -> bool`, `async center_head() -> bool`, `async stop()` (always sent), `notify_collision(report)`.
- `engine.py`: `BehaviourStatus(state: Literal["idle","running","finished","cancelled","failed"], behaviour: str | None, detail: str | None)`; `class BehaviourEngine(motion, lights: LightController, sleep, rng_factory, on_status: Callable[[BehaviourStatus], None])`: `async start(behaviour, intensity, color_override=None) -> None` (cancels current, starts task, returns once running), `async cancel(reason="cancelled", restore=True)`, `status`, `running: bool`.
  Execution rules: speed = fraction × limits.speed_cap × factor (≤ cap); turn × factor; repeat count `max(1, round(count × factor))`; heading = `(base + turn) % 360` with base = motion.heading at start, negated per `mirror` block chosen by rng; `Wiggle` in TABLE_TOP → two turns ±`power×30°` of `ms/2` each; in LIGHTS_ONLY motion steps become `Wait(ms)` and `CenterHead` is skipped; `Light` fades stepped every 60 ms; total run time capped at `limits.max_behaviour_ms` (then stop, status finished with detail "time limit"); `color_override` replaces the first `Light` step's colour; on finish/cancel: `motion.stop()` then restore lights snapshot unless cancelled by a newer behaviour.
- [ ] **Step 1: Failing tests** (fake transport recording commands, `FakeClock`, `random.Random(1)`):
  - `test_roll_step_scales_to_table_top_cap` (speed 1.0 → roll speed 45).
  - `test_big_intensity_never_exceeds_cap`.
  - `test_lights_only_sends_no_motion_but_keeps_timing` (clock advanced by step ms).
  - `test_wiggle_becomes_turns_in_table_top`.
  - `test_cancel_stops_motion_and_restores_lights`.
  - `test_new_behaviour_cancels_running_one_without_restoring_over_it` (Review Focus 2).
  - `test_mirror_flips_turns_with_seeded_rng` (two seeds give opposite first turn).
  - `test_collision_aborts_in_table_top` (status failed, detail "collision", stop sent).
  - `test_time_limit_ends_behaviour`.
  - `test_light_brightness_does_not_drift_hue` (set rgb, change brightness 3×, rgb unchanged).
  - `test_validate_rejects_bad_steps`.
- [ ] **Step 2–4:** FAIL → implement → PASS + mypy strict.
- [ ] **Step 5:** Commit `feat(behaviours): add step model, light controller and engine`.

### Task 5: Behaviour library

**Files:** Create `behaviours/library.py`; test `tests/test_library.py`.

**Interfaces (produces):** `BEHAVIOURS: tuple[Behaviour, ...]`, `BY_NAME: Mapping[str, Behaviour]`, `TABLE_TOP_NAMES: tuple[str, ...]`.

Names and descriptions exactly as spec 8.2 table (lower-case names): happy, excited, curious, confused, thinking, agree, disagree, sad, scared, angry, shy, proud, love, surprised, sleepy, greeting, goodbye, alert, celebrate. Ported (credited in module docstring): `droid_wake`, `shimmy`, `rainbow_dance`, and floor-only `panic_spin`, `figure_eight`, `patrol_circle`, `droid_charge`, `motor_wiggle`. Choreography follows each sketch; Table top behaviours written as out-and-back pairs.

- [ ] **Step 1: Failing tests:**
  - `test_all_behaviours_validate`.
  - `test_names_unique_and_snake_case`.
  - `test_every_description_is_one_sentence_under_100_chars`.
  - `test_table_top_behaviours_never_refused` (run each non-floor behaviour through the engine at BIG intensity with seeds 0–19 on a fake transport; assert no `plan_roll` refusal and run time ≤ 15 s).
  - `test_floor_behaviours_fit_floor_limits` (same, Floor limits, ≤ 60 s).
  - `test_floor_only_set_matches_spec`.
- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(behaviours): add emotional behaviour library`.

### Task 6: BLE connection layer

**Files:** Create `api.py`, `const.py`; test `tests/test_api.py`.

**Interfaces:**
- Consumes: `protocol.*`, `MotionTransport` protocol.
- Produces `class BB8Api(hass, address: str, name: str, *, clock: Callable[[], float] = monotonic)`:
  - Errors: `BB8Error`, `BB8NotFoundError(BB8Error)`.
  - `set_state_callback(cb | None)`, `async_update_presence(nearby: bool)`, `is_connected`,
    `status_snapshot() -> dict[str, Any]` (keys: connected, connection_status, nearby, last_seen,
    last_communication, last_error, power_state, voltage, battery, charging, firmware,
    stay_awake, linger_seconds, power_updated_at).
  - `power: PowerReport | None`, `power_fresh: bool` (reset on every connect).
  - `async async_connect()` (explicit; bypasses backoff; handshake per spec 5.2 then
    power notify, collision config, version, power request), `async send(command, *,
    want_reply=False, timeout=2.0) -> SyncReply | None` (connects if needed, spacing ≥ 50 ms,
    write `response=want_reply`, touches activity), `async async_sleep()` (stay_awake off, sleep
    packet, disconnect), `async async_disconnect()`, `async async_shutdown()`.
  - `stay_awake: bool`, `async async_set_stay_awake(on: bool)`, `linger_seconds: int`,
    `set_linger_seconds(s)` (clamped 60–1800).
  - `add_collision_listener(cb) -> Callable[[], None]`, `add_disconnect_listener(cb) -> Callable[[], None]`, `add_power_listener(cb)`.
  - `async async_tick() -> None`: one housekeeping pass, called every 0.5 s by a background task while connected or stay-awake retrying: keep-alive ping after 1.5 s idle; power poll every 60 s; linger expiry → sleep when stay_awake off; stay-awake reconnect schedule 60/120/300 s then `stay_awake=False` with `last_error`.
  - Critical power → `async_sleep()`.
  - Stale disconnect callbacks ignored; `_stopped` blocks reconnects after unload.
- [ ] **Step 1: Failing tests** (fake bleak client like R2-D2's, `FakeClock`, patched `asyncio.sleep`):
  - `test_handshake_order_and_write_types` (start_notify 2ba6, then writes 2bbd `011i3` / 2bb2 `07` / 2bbf `01` all `response=True`).
  - `test_after_handshake_requests_power_notify_collision_version_power`.
  - `test_packets_spaced_50ms`.
  - `test_keepalive_after_idle` / `test_no_keepalive_while_busy`.
  - `test_linger_expiry_sends_sleep_and_disconnects` (sleep packet `ffff0022..` with zero data).
  - `test_stay_awake_keeps_connection_past_linger`.
  - `test_stay_awake_gives_up_after_three_failures`.
  - `test_no_background_connect_when_asleep_and_stay_awake_off`.
  - `test_power_notification_updates_state_and_battery` (voltage reply → battery %; charging hides %).
  - `test_motion_blocked_until_power_state_fresh` (Review Focus 5: `power_fresh` False until reply; reset on reconnect).
  - `test_critical_power_forces_sleep`.
  - `test_collision_listener_called`.
  - `test_stale_disconnect_callback_ignored`; `test_shutdown_prevents_reconnect`.
  - `test_sync_reply_matched_by_seq`; `test_reply_timeout_raises_bb8error`.
- [ ] **Step 2–4:** FAIL → implement → PASS + mypy.
- [ ] **Step 5:** Commit `feat(api): add BB-8 BLE connection with keep-alive and linger`.

### Task 7: Controller facade

**Files:** Create `controller.py`; test `tests/test_controller.py`.

**Interfaces (produces):** `class BB8Controller(api: BB8Api, *, sleep=asyncio.sleep, rng_factory=random.Random, experimental: bool = False)` with `motion`, `lights`, `engine`, `status: BehaviourStatus`, `set_listener(cb)`;
`async play_behaviour(name: str, intensity: Intensity = NORMAL, color: tuple|None = None)` (raises `BB8Error` with message for unknown name, floor-only in non-Floor mode: "‘panic_spin’ needs Floor mode; BB-8 is in Table top mode", connect failures);
`async stop()`, `async roll(heading: int, speed_percent: float, duration_s: float)`,
`async set_main_light(...)`, `async set_aim(brightness)`, `async center_head()`, `async calibrate_heading()` (stop, main off, aim 255; sends `set_heading(0)` only if `experimental`),
`async wake()`, `async sleep()`, `set_mode(mode)`, `async set_stay_awake(on)`, `set_linger_seconds(s)`,
`list_behaviours(mode) -> list[dict]` (`name, description, tags, moves, floor_only`).
Every manual method cancels the engine first. On api disconnect: engine cancel (failed, "disconnected"), mode → TABLE_TOP. Behaviour events emitted through listener `(kind: Literal["behaviour","collision"], payload: dict)`.

- [ ] **Step 1: Failing tests:** `test_play_behaviour_when_unreachable_fails_cleanly` (RF1), `test_disconnect_mid_behaviour_resets_mode_and_fails` (RF3), `test_floor_only_behaviour_rejected_in_table_top` (RF4), `test_manual_light_cancels_behaviour`, `test_roll_clamped_and_stopped`, `test_calibrate_sends_set_heading_only_when_experimental`, `test_list_behaviours_hides_floor_only_in_table_top`, `test_unknown_behaviour_raises`, `test_mode_resets_to_table_top_on_disconnect`.
- [ ] **Step 2–4:** FAIL → implement → PASS + mypy.
- [ ] **Step 5:** Commit `feat(controller): add BB-8 controller facade`.

### Task 8: Home Assistant wiring and entities

**Files:** Create `__init__.py`, `models.py`, `coordinator.py`, `bluetooth.py`, `config_flow.py`, `entity.py`, `light.py`, `sensor.py`, `binary_sensor.py`, `button.py`, `select.py`, `switch.py`, `number.py`, `services.yaml`, `translations/en.json`, `manifest.json`; test `tests/test_ha.py`.

Decisions:
- `manifest.json`: keys in order domain, name, then alphabetical: `bluetooth: []` omitted until the advertised name is confirmed (spec 5.5) — use no `bluetooth` key; `codeowners ["@rodavrow"]`, `config_flow true`, `dependencies ["bluetooth_adapters"]`, `documentation`/`issue_tracker` to `https://github.com/rodavrow/bb8-homeassistant`, `integration_type "device"`, `iot_class "local_push"`, `categories ["media_entertainment"]`, `loggers ["custom_components.sphero_bb8_ble"]`, `requirements`, `version "0.1.0-dev.1"`.
- Config flow: user step lists connectable devices whose names start with `BB-` (best guess, not used for auto-discovery) plus manual MAC entry validated by regex `^([0-9A-F]{2}:){5}[0-9A-F]{2}$`; `async_step_bluetooth` kept for when the matcher is added; options flow with `experimental_commands: bool = False`.
- Coordinator: `DataUpdateCoordinator` with `update_interval=None`, pushed by api/controller callbacks.
- Services: `play_behaviour` (behaviour: `vol.In(BY_NAME)`, intensity, color as `[r,g,b]`), `list_behaviours` (`SupportsResponse.ONLY`), `stop`, `roll`, `set_lights`; targeting by `device_id`/`entity_id`, sole entry default (R2-D2 pattern). `BB8Error` → `HomeAssistantError` with the message.
- Events `sphero_bb8_ble_behaviour`, `sphero_bb8_ble_collision` with `device_id`.
- Entities per spec 7 table. Movement mode select is **not** a RestoreEntity. Behaviour select options = `["Idle", *TABLE_TOP_NAMES]` in Table top, all in Floor; resets to Idle after start. Collision binary sensor on for 1 s. Stay awake switch; linger number in minutes (1–30).
- [ ] **Step 1: Failing tests** (`tests/test_ha.py`, fake HA modules): `test_services_yaml_behaviour_options_match_library`, `test_translations_cover_all_services_and_entities`, `test_manual_mac_validation`, `test_movement_mode_select_starts_table_top`, `test_behaviour_select_returns_to_idle`, `test_light_entity_brightness_keeps_hue`.
- [ ] **Step 2–4:** FAIL → implement → PASS; `python -c "import ast"` parse all files.
- [ ] **Step 5:** Commit `feat(ha): add config flow, services and entities`.

### Task 9: Repository metadata, docs and CI

**Files:** `hacs.json`, `LICENSE` (MIT © 2026 rodavrow), `THIRD_PARTY_NOTICES.md` (scross01 MIT notice; FutureGUIs MIT notice; gobot/spherov2 for unverified command constants), `README.md`, `CHANGELOG.md`, `scripts/check_repository.py` (adapted: domain, codeowner `@rodavrow`, version in CHANGELOG, brand icon 256×256), `.github/workflows/validate.yml` (R2-D2's jobs + `pip install -r requirements-dev.txt` + `mypy`), `custom_components/sphero_bb8_ble/brand/icon.png` (generated by `scripts/make_icon.py`, stdlib zlib only).

README sections: what it is; safety warning; install via Marketplace custom repository (Settings → Marketplace → ⋮ → Custom repositories → `https://github.com/rodavrow/bb8-homeassistant`, type Integration) and HACS; enabling beta versions to see dev pre-releases; setup (manual MAC; find it in Settings → Bluetooth); entities; actions with agent examples; behaviours table; connection, linger and stay awake; movement modes; troubleshooting (charger-base recovery); hardware test checklist; development; releasing (bump manifest + CHANGELOG, tag, pre-release); credits and trademark disclaimer.

- [ ] **Step 1:** `python scripts/check_repository.py` → FAIL until files exist.
- [ ] **Step 2:** Write files.
- [ ] **Step 3:** Full suite `python -m unittest discover -s tests -v`, `mypy`, `check_repository.py`, `git diff --check` all pass.
- [ ] **Step 4:** Commit `docs: add README, changelog, notices and CI` (and `build: …` for CI if split).

### Task 10: Publish dev pre-release (owner authorised on 2026-12-13)

- [ ] **Step 1:** Final whole-branch review (fresh reviewer); fix findings.
- [ ] **Step 2:** `gh repo create rodavrow/bb8-homeassistant --public --description … ` ; add remote; push `feat/initial-integration`; open PR; merge to `main` after CI green (owner asked for an installable result; HACS reads the default branch).
- [ ] **Step 3:** Confirm Validate workflow green (tests, Hassfest, HACS). Fix and re-push if not.
- [ ] **Step 4:** Tag `v0.1.0-dev.1` on `main`, `gh release create v0.1.0-dev.1 --prerelease` with CHANGELOG notes.
- [ ] **Step 5:** Set repo topics (`home-assistant`, `hacs`, `sphero`, `bb-8`, `bluetooth`), issues enabled.
