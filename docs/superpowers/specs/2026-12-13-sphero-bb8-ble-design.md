# Sphero BB-8 BLE for Home Assistant: design

Date: 2026-12-13. Status: final draft for owner approval.
Repository: this repo (`bb8-homeassistant` locally), to be published as
`rodavrow/bb8-homeassistant`. Domain `sphero_bb8_ble`. Author identity for commits: `rodavrow`
with the GitHub noreply address; no personal details anywhere in the repo.

## 1. Intent

The owner wants BB-8 in Home Assistant the way their R2-D2 already is. R2-D2 has a small agent and
memory of its own; when the home's main agent talks to it, it expresses how it feels by firing the
closest matching trigger. BB-8 should play the same part.

This integration is **BB-8's body, not its brain**. It controls what BB-8 can physically do
(roll, turn, main LED, aim LED, self-level, sleep) and ships a **library of emotional behaviours**
built from those, each named and described so an LLM can pick the closest one. The home agent,
BB-8's own agent and automations live in the owner's HA configuration and are out of scope.

BB-8 has no speaker and no built-in animations, so every behaviour is ours: motion plus light.

### Success looks like

- An agent calls one action with an emotion name and BB-8 visibly acts it out within a few
  seconds (instantly when the "stay awake" switch is on).
- Firing the same emotion repeatedly doesn't look like the same canned clip.
- BB-8 never drives off the table in Table top mode, and never knocks itself off its charger.
- Installs and updates from the owner's GitHub through HACS, including dev pre-releases.

### Goals

1. Direct BLE control through HA's Bluetooth stack (local adapters and ESPHome Bluetooth proxies).
2. A safe motion layer with two modes, **Table top** (default) and **Floor**.
3. A behaviour engine plus roughly 18 built-in emotional behaviours and the ported ESPHome scripts.
4. Agent-friendly surface: one action, clear names and descriptions, a way to list them.
5. Lights, battery, charging, connection and collision entities.
6. Hardware-free test suite, CI (tests, Hassfest, HACS), README, CHANGELOG, credits.

### Non-goals

- Any LLM, conversation agent, memory or prompt. The owner's home agent handles that.
- Joystick/dashboard driving controls beyond a raw `roll` action (can come later).
- Autonomous "idle alive" routines running on their own timer. Automations can trigger
  behaviours for that.
- User-authored behaviours in YAML. The engine is built so it can be added later.
- Supporting other Sphero toys (BB-9E, Sphero 2.0, SPRK+), even where the protocol overlaps.

### Anti-goals (failure even if it "works")

- BB-8 rolling off a table, or off its charger, because of something this integration did.
- Emotions that are indistinguishable from each other: an LLM can't choose well if "happy",
  "excited" and "proud" all look like the same spin.
- Holding a Bluetooth proxy slot forever when nobody asked for that.
- Reconnect storms after BB-8 is switched off or out of range.
- Copying R2-D2 protocol code (its provenance is unresolved; it's also the wrong protocol).

## 2. Constraints

- **Protocol:** Sphero v1 over BLE. Hardware-verified facts come from `rodavrow/bb8-esphome`
  (fork of `scross01/bb8-esphome`): UUIDs, handshake, packet framing and checksum, async message
  layout, command table. See the project brief and that
  repo's `docs/REFERENCE.md`. Unverified commands are treated as optional (section 5.6).
- **Keep-alive:** BB-8 sleeps or disconnects if nothing is sent for ~2 s. While connected, a
  background task pings (`00 01`, no-reply) when nothing else has been sent for 1.5 s.
- **Rate limit:** at least 50 ms between no-reply packets, enforced in one place.
- **Proxy slots are scarce:** a held connection costs one of a proxy's few slots.
- **HA minimum version** 2026.3.0 (same as the R2-D2 integration's `hacs.json`).
- **Runtime dependency:** `bleak-retry-connector` only (already used by HA core).
- **Licences:** this repo MIT, © rodavrow. Derived material credited per section 9.
- **Owner's engineering standards** apply: TDD, conventional commits, typed boundaries, no
  unverified claims, feature branch, no push or GitHub repo creation without the owner's go-ahead.

## 3. Approaches considered (behaviours)

| | Approach | Trade-off |
|---|---|---|
| A | Fixed step lists replayed verbatim (like the ESPHome scripts) | Simple and testable, but every "happy" is identical, and each mode needs its own copy or crude capping. |
| B | Each behaviour is Python code generating its own motion | Most expressive, but harder to review and test, and nothing structurally stops a behaviour bypassing safety. |
| **C** | **Step lists with built-in variation: steps use relative sizes and bounded randomness; the engine scales them to the active mode and intensity, and every step passes through the safety layer** | Keeps A's reviewability and safety; avoids the "same dance every time" problem. Slightly more engine work. |

**Chosen: C** (owner's choice, 2026-12-13).

Connection strategy, also decided by the owner: **connect on demand, linger, then sleep; plus a
"Stay awake" switch** that automations can turn on to keep BB-8 connected for instant reactions.

## 4. Architecture

```mermaid
flowchart TD
    A[Agents / automations] -->|play_behaviour, roll, stop, lights| S[services + entities]
    S --> E[Behaviour engine]
    S --> M[Motion safety layer]
    E -->|each step| M
    E -->|light steps| C
    M --> C[Connection / API layer]
    C -->|packets| P[Protocol module: pure]
    C <-->|BLE via HA bluetooth / proxies| B((BB-8))
    C -->|async: power, collision| M
    C -->|async: power, collision| S
```

Files under `custom_components/sphero_bb8_ble/`:

| File | Responsibility |
|---|---|
| `protocol.py` | Pure, no I/O. Packet building, checksum, command encoders, response reassembly and parsing, voltage→percent. |
| `api.py` | BLE connection lifecycle (adapted from R2-D2's `api.py`), handshake, keep-alive task, send queue with 50 ms spacing, linger/stay-awake policy, diagnostics, `status_snapshot()`. |
| `motion.py` | Motion safety layer. The only path to roll/turn/raw-motor packets. Applies mode limits. Pure decision core plus a thin async shell. |
| `behaviours/engine.py` | Script runner: one script at a time, cancellable, seeded RNG, scaling. |
| `behaviours/steps.py` | Typed step dataclasses and validation. |
| `behaviours/library.py` | Built-in behaviours (data) with names, descriptions, tags. |
| `__init__.py`, `config_flow.py`, `bluetooth.py`, `coordinator.py`, `entity.py` | HA wiring, discovery, presence tracking (pattern adapted from R2-D2). |
| `light.py`, `sensor.py`, `binary_sensor.py`, `button.py`, `select.py`, `switch.py`, `number.py` | Entities (section 7). |
| `services.yaml`, `translations/en.json`, `strings.json` | Actions and UI text. |

The rule that keeps this safe: **`api.py` exposes motion only to `motion.py`**, and `motion.py`
is the only caller. The engine and services never build motion packets themselves. A test
asserts this (no other module imports the motion encoders).

## 5. Protocol and connection

### 5.1 Protocol module (pure)

- `build_command(did, cid, seq, data, *, want_reply) -> bytes`: `FF (FF|FE) DID CID SEQ DLEN
  DATA… CHK`, `DLEN = len(data)+1`, `CHK = ~(sum(DID..last data) % 256) & 0xFF`.
- Encoders for every command in the brief's table, with range validation (`ValueError` on bad
  input, fail loudly).
- `Reassembler`: feed notification fragments, yields `SyncReply(mrsp, seq, data)` and
  `AsyncMessage(id, data)`. Caps buffered length (e.g. 512 bytes), drops bytes until the next
  `FF FF`/`FF FE` on bad checksum or overflow.
- Parsers: power state (`0x01`: Charging/OK/Low/Critical, voltage when present), collision
  (`0x07`: magnitude from bytes 12–15, speed byte 16), version reply.
- `battery_percent(voltage)`: 2S pack, linear 7.0–8.4 V clamped to 0–100; `None` for implausible
  voltages; never derived from the state category. Marked unreliable while charging.
- Tested with golden byte fixtures copied from packets verified in bb8-esphome, plus property
  tests for the reassembler (any split of a valid stream yields the same messages; garbage
  between frames never yields a false message with a valid checksum… beyond chance, asserted by
  injecting only non-`FF` noise).

### 5.2 Connection lifecycle (adapted from R2-D2 `api.py`)

Kept from R2-D2: one `asyncio.Lock` for GATT work, timeouts on every GATT operation, stale
disconnect callbacks ignored, exponential backoff 60→300 s for background reconnects with user
actions bypassing it, `_stopped` flag after unload, `status_snapshot()` never connects,
`last_error` / `last_communication` / `last_seen`, Nearby tracked separately from Connected.

Handshake (write-with-response): `"011i3"` to `2bbd` → `0x07` to `2bb2` → `0x01` to `2bbf` →
subscribe to `2ba6` → wait 500 ms. (Hardware showed BB-8 refuses the subscription write with
"Insufficient authorization" before the `011i3` unlock, so subscribing comes last, as in gobot.) Then: enable power notifications (`00 21 01`), configure
collision detection (`02 12 …`), request version (`00 02`) and power state (`00 20`).

### 5.3 Send queue and keep-alive

- All command writes go through one async sender that enforces ≥50 ms between packets and
  assigns sequence numbers. Reply-expecting commands await their sync reply by sequence with a
  timeout.
- Keep-alive task runs only while connected; sends a no-reply ping after 1.5 s of silence.
- LEDs and motion are sent no-reply (`SOP2 = FE`), matching the reference.

### 5.4 Connection policy

| Situation | Behaviour |
|---|---|
| A user action or behaviour arrives while disconnected | Connect now (bypasses backoff), run it. |
| Connected, Stay awake **off** | After the last command, linger for *Linger time* (default 3 min, number entity, 1–30 min). Then send Sleep (`00 22`) and disconnect. |
| Connected, Stay awake **on** | Stay connected with keep-alive. If the connection drops unexpectedly, retry with backoff (60 s, 120 s, 300 s). After 3 failed attempts the switch turns itself off and `last_error` says why, so a BB-8 that is off or out of range is not hammered. (Builder's call; see 14.) |
| Power state goes Critical | Stop behaviours, turn Stay awake off, send Sleep, disconnect. |
| Stay awake turned off | Starts the linger timer. |
| Wake button | Connect and stay for one linger period. |
| Sleep button | Stop any behaviour, turn Stay awake off (otherwise it would reconnect), send Sleep, disconnect, clear linger. |
| BB-8 asleep (our Sleep or its own idle sleep), Stay awake off | Nothing connects in the background. Only an explicit action (a behaviour, a light change, Wake, turning Stay awake on) connects, because any connection wakes it. Matches the brief and R2-D2's sleep handling. |
| No background polling | Battery and charging update only while connected (power notifications) and are shown as last-known values with a timestamp otherwise. |

**Sleep payload:** always `00 22 [00 00 00 00 00]` (no timed wake). Per the brief, a BB-8 slept
this way keeps advertising and is woken by the next connection and handshake; bb8-esphome's
Disconnect/Connect buttons rely on exactly this on hardware (its REFERENCE.md calls it "deep
sleep" loosely). The protocol module refuses to encode a wakeup value of `0xFFFF`, which is
believed to switch Bluetooth off and need the charging base to recover; a unit test pins this.
The README troubleshooting section covers the charger-base recovery for a BB-8 that has stopped
advertising.

Expected first-reaction latency when disconnected: a few seconds (connect + handshake + 500 ms).
To be measured on hardware and stated in the README, not guessed.

### 5.5 Advertised name and discovery

The advertised name is believed to be `BB-XXXX` but is unconfirmed. Config flow supports manual
MAC entry from day one. The `bluetooth` matcher in `manifest.json` is added only after the owner
confirms the name (and, if useful, the advertised service UUID) from HA's Bluetooth panel; it
must not overlap R2-D2's `D2-*`/`Q5-*` or BB-9E's `GB-*`. The config flow also verifies a
candidate device by checking for the `22bb746f-2ba1-…` characteristic before creating an entry.

### 5.6 Unverified commands

Set heading `02 01`, stabilisation `02 02`, rotation rate `02 03`, inactivity timeout `00 25`,
locator `02 13`/`02 15`, data streaming `02 11`. Each is implemented behind a capability flag
that starts **off** and is switched on only after the hardware checklist confirms it. Nothing
safety-critical depends on them (section 6.3).

## 6. Motion safety layer

### 6.1 Modes

A select entity, **Movement mode**: `Table top` (default) and `Floor`. The mode is **never
restored**: it starts as Table top on every HA start and integration reload, and drops back to
Table top whenever BB-8 sleeps or disconnects. Floor must be chosen again each session, by a
person or an automation (owner's decision, 2026-12-13). A third value, **Lights only**, disables all motion; it is
also forced automatically while charging (6.4).

Proposed limits (owner may tune; to be calibrated on hardware):

| Limit | Table top | Floor |
|---|---|---|
| Speed cap (0–255 roll speed) | 30 | 180 |
| Max single roll duration | 500 ms | 2 s |
| Max behaviour run time | 15 s | 60 s |
| Net displacement budget (open-loop estimate) | ~15 cm | ~3 m |
| Raw motor commands | blocked | allowed, power capped at 120 |
| Stop on collision | yes, abort behaviour | yes, stop that roll, behaviour continues unless magnitude is high |

### 6.2 How limits apply

- Behaviour steps express speed as a **fraction of the mode's cap** (0.0–1.0), so the same
  behaviour fits both modes naturally instead of being clipped.
- Direct `roll` actions are clamped to the cap and duration and always end with a stop.
- Every roll is time-limited by the layer itself: it schedules the stop, it doesn't trust the
  caller to.
- Any manual command (light, roll, stop, sleep) cancels a running behaviour first.
- The **Stop** button and `stop` action are always allowed, in every mode, and bypass the queue's
  normal ordering (sent next).

### 6.3 Staying on the table without a locator

Dead reckoning drifts, and the locator is unverified, so Table top safety doesn't depend on it:

1. Low speed cap and short rolls.
2. **Net displacement budget:** the layer keeps an open-loop estimate (speed × time × heading,
   with a conservative speed-to-distance factor) of displacement since the behaviour started,
   and refuses any roll that would push the estimate past the budget. Table top behaviours are
   written as out-and-back pairs so they stay near zero.
3. Collision detection aborts the behaviour and stops.
4. Once the locator is verified, a real leash (stop beyond a radius from the start point) is
   added as an extra layer, not a replacement.

The README will still say: Table top mode reduces risk, it does not make a table edge safe. Keep
BB-8 away from edges.

### 6.4 Charging

After every (re)connect, motion is held until a fresh power-state reply (`00 20`) arrives; light
steps start immediately. If no reply comes within 1 s, motion stays blocked for that behaviour
(fail closed) and the behaviour runs lights-only. A last-known value from an earlier session is
never trusted for this.

While the power state is Charging, the effective mode is **Lights only**: behaviours run their
light steps with timing intact and skip motion and self-level. Turning in place is also skipped
(it can unseat BB-8 from the cradle).

## 7. Entities and actions

### Entities

| Entity | Type | Notes |
|---|---|---|
| Main LED | light (RGB, brightness) | Colour and brightness stored separately so they don't drift (lesson from R2-D2 0.3.1). |
| Aim LED | light (brightness) | Back LED. |
| Battery | sensor % | From voltage only; unavailable when unknown. |
| Battery voltage | sensor V, diagnostic | |
| Charging | binary_sensor (battery_charging) | |
| Power state | sensor enum, diagnostic | Charging / OK / Low / Critical. |
| Connected | binary_sensor, diagnostic | Active session. |
| Nearby | binary_sensor, diagnostic | Recent advertisement. |
| Collision | binary_sensor | On for ~1 s per collision; also fires an event. |
| Firmware | sensor, diagnostic | From version reply. |
| Last error | sensor, diagnostic | |
| Movement mode | select | Table top / Floor / Lights only. |
| Behaviour | select | Rests on "Idle"; choosing one plays it, then returns to "Idle", so the same one can be picked twice. |
| Behaviour status | sensor | `idle`, `running: <name>`, `cancelled`, `failed: <reason>`. Attributes: current behaviour, started_at. |
| Stay awake | switch | Section 5.4. |
| Linger time | number (minutes) | Default 3. |
| Wake, Sleep, Stop, Center head, Calibrate heading | buttons | Sleep also turns Stay awake off. Calibrate heading: aim LED on, lights off, operator turns BB-8 so the tail faces them, then the button confirms it as 0° (uses set heading once verified; until then, documented as a manual aim step). |

### Actions

- `sphero_bb8_ble.play_behaviour`: `behaviour` (select of built-in names), optional
  `intensity` (`subtle` / `normal` / `big`, default `normal`), optional `color` override for
  behaviours with a mood colour. Returns when the behaviour has started (not finished).
- `sphero_bb8_ble.list_behaviours`: response-only action returning
  `[{name, description, tags, moves}]`, so an agent or script can show the menu to an LLM.
- `sphero_bb8_ble.stop`: stop motion and cancel behaviour.
- `sphero_bb8_ble.roll`: `heading` (0–359), `speed` (0–100 % of mode cap), `duration` (s). Clamped.
- `sphero_bb8_ble.set_lights`: main RGB and/or aim brightness in one call.

All actions target a BB-8 by `device_id` or `entity_id`, like R2-D2's.

### Events

- `sphero_bb8_ble_behaviour` with `{device_id, behaviour, state: started|finished|cancelled|failed}`.
- `sphero_bb8_ble_collision` with `{device_id, magnitude, speed}`.

## 8. Behaviour engine and library

### 8.1 Step vocabulary

| Step | Parameters | Notes |
|---|---|---|
| `roll` | `turn` (degrees relative to the behaviour's starting heading), `speed` (fraction), `ms` | Speed 0 with a turn = rotate in place (verified pattern from the ESPHome "Shimmy"). |
| `stop` | | |
| `wiggle` | `ms`, `power` (fraction) | Raw-motor pivot; Floor only, replaced by small turns in Table top. |
| `light` | `rgb` or named mood colour, optional `fade_ms` | Fades are stepped at ≥50 ms. |
| `aim` | `brightness` | Back LED. |
| `center_head` | | Self-level. |
| `wait` | `ms` | |
| `repeat` | `count`, `steps` | |
| `choose` | list of step lists | Picks one at random (variation). |

Every numeric parameter may be a range, e.g. `ms: [120, 180]` or `turn: [25, 40]`, drawn per
run from an injected RNG; `mirror: true` on a block randomly flips the sign of all its turns
(left-first vs right-first). Intensity scales speed, turn size and repeat counts
(`subtle` ≈ 0.6×, `big` ≈ 1.3×, never past the mode cap).

Validation happens at load: unknown steps, out-of-range values or behaviours that exceed the
Table top displacement budget fail the test suite, not at runtime in front of the user.

Engine rules: one behaviour at a time; a new one cancels the current one (latest feeling wins);
manual commands cancel; on finish or cancel the engine stops motion and restores the main LED
and aim LED to what they were before; the connection drops → behaviour fails cleanly.

### 8.2 Built-in behaviours (starting set)

Descriptions are what the agent reads, so they describe the *feeling*, not the motion. Final
choreography is tuned on hardware; this is the intent of each.

| Name | Description for the agent | Sketch |
|---|---|---|
| happy | Content and cheerful. | Warm yellow, two quick left-right head turns, small hop forward and back. |
| excited | Thrilled, can't sit still. | Fast colour flicker orange/yellow, rapid alternating turns, short dash and return. |
| curious | Interested; wants to look closer. | Soft cyan, slow turn one way, pause, slight lean forward, turn back. |
| confused | Doesn't understand; puzzled. | Purple, turn a little left, pause, a little right, pause, slow half turn. |
| thinking | Processing, considering. | Slow blue pulse, tiny alternating turns at long intervals. |
| agree | Yes, nodding along. | Green flash, two short forward-back rocks. |
| disagree | No; shaking head. | Red-orange, three quick left-right turns (Shimmy). |
| sad | Disappointed, down. | Dim blue fade-down, slow turn away, aim LED off, long pause. |
| scared | Frightened; backs away. | White flicker, quick reverse roll, trembling small turns. |
| angry | Annoyed, frustrated. | Red pulse, sharp short turns, a forward jab and back. |
| shy | Embarrassed, bashful. | Pink, turn away slowly, peek back, turn away. |
| proud | Pleased with itself. | Gold, slow full turn in place, bright hold. |
| love | Affection, fondness. | Pink-red slow heartbeat pulse (two beats), gentle sway. |
| surprised | Startled; "whoa!". | Instant white flash, quick back-off, freeze, colour returns. |
| sleepy | Tired, winding down. | Slow fade to dim blue, slow sway, aim LED fades out. |
| greeting | Hello! Welcome. | Blue-white, roll a little forward, two quick turns, roll back. |
| goodbye | See you later. | Blue fading, slow turn away, fade out. |
| alert | Attention! Something needs noticing. | Amber strobe, still, then a quick turn to "look". |
| celebrate | Party; big success. | Rainbow cycle, spins (Floor) or small turns (Table top). |

Ported from bb8-esphome (credited, adapted to the step vocabulary): Droid Wake, Shimmy (basis
of *disagree*), Rainbow Dance (basis of *celebrate*), Panic Spin (Floor only), Figure Eight
(Floor only), Patrol Circle (Floor only), Droid Charge (Floor only), Motor Wiggle (Floor only).
Floor-only behaviours are hidden from the select and rejected by the action in Table top mode,
with a clear error.

## 9. Credits and licensing

- **Stephen Cross (scross01), `scross01/bb8-esphome`, MIT:** protocol facts, handshake, command
  and async layouts, battery mapping, script engine design and example scripts. Credited in
  README and `THIRD_PARTY_NOTICES.md` with the MIT notice.
- **Stephen Rutkowski (FutureGUIs), `FutureGUIs/sphero_r2d2_ble`, MIT:** HA connection,
  presence, config flow and test-harness patterns. Where code is adapted substantially, its MIT
  notice is kept in `THIRD_PARTY_NOTICES.md`. No R2-D2 protocol code is used.
- **gobot, sphero.js, spherov2, ali1234's gist:** credited only for constants or layouts we
  actually take from them (expected: the unverified commands in 5.6), with their licences noted.
- No Star Wars / Lucasfilm / Disney artwork or logos. "Sphero" and "BB-8" are used only
  descriptively, with a trademark disclaimer in the README.

## 10. Testing

- `python -m unittest discover -s tests -v`, hardware-free, with fake HA and bleak modules in the
  style of the R2-D2 suite.
- Layers: protocol golden fixtures; reassembler property tests; motion layer limit tests per mode
  (including displacement budget and collision abort); engine tests with a seeded RNG and a fake
  clock (no real sleeping); behaviour library validation (every behaviour valid and within Table
  top budget); connection-policy tests (linger, stay awake, backoff, stale callbacks, unload);
  light colour/brightness drift tests; config flow tests.
- Regression tests named `test_regression_<issue>_*` as bugs are found.
- `mypy --strict` on the package.
- Dev-only tools (approved by the owner 2026-12-13; never runtime requirements): `hypothesis`
  for the property tests and `mypy` for type checking, pinned exactly in `requirements-dev.txt`.
  CI gets a `mypy --strict` step; the fake HA/bleak test modules ship minimal type stubs as needed.
- README hardware checklist covering: handshake, keep-alive, each LED, roll/stop, collision,
  power notifications and voltage, sleep, linger, stay awake, charging lockout, each unverified
  command, advertised name.

## 11. Delivery

- Work on branch `feat/initial-integration`. Conventional, atomic commits.
- `hacs.json` (`name: "Sphero BB-8 BLE"`, `homeassistant: "2026.3.0"`), `manifest.json` with
  `codeowners: ["@rodavrow"]`, documentation/issue links to `rodavrow/bb8-homeassistant`,
  `version` matching the release tag.
- `.github/workflows/validate.yml` copied from the R2-D2 setup (tests, `scripts/check_repository.py`,
  `git diff --check`, Hassfest, HACS action).
- First release: `v0.1.0-dev.1`, git tag + GitHub release marked pre-release; README explains
  adding the custom repository in HACS and enabling beta versions to see dev releases.
- README, CHANGELOG (Keep a Changelog), `THIRD_PARTY_NOTICES.md`, `LICENSE` kept current with
  each change.
- Creating the GitHub repo, pushing and cutting releases wait for the owner's go-ahead.

## 12. Left to the builder

- Exact choreography and timing of each behaviour within the intent above (tuned on hardware).
- Internal class and function names, module splits within the files listed.
- Exact speed-to-distance factor for the displacement estimate (start conservative).
- Reassembler buffer cap and timeouts within the stated ranges.

## 13. Open items needing the owner or hardware

- Confirm BB-8's advertised name (HA → Settings → Bluetooth → advertisement monitor).
- Confirm or tune the mode limits in 6.1 after first hardware runs.

## 14. Calls made without the owner (review these)

- Stay awake gives up after 3 failed reconnects and turns itself off (5.4).
- Critical battery forces sleep and turns Stay awake off (5.4).
- Motion waits for a fresh power-state reply after connecting; 1 s timeout, then lights-only (6.4).
- Sleep always uses the zero payload; `0xFFFF` is refused in code (5.4).
- Mode limits in 6.1, linger default of 3 min, intensity factors in 8.1.
- Behaviour descriptions and sketches in 8.2.
