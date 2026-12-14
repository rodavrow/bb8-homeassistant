# BB-8 Mood Designer — design

Status: draft for owner approval. Target release: 0.2.0.

## 1. Intent

The owner wants to view, edit and create BB-8's moods (behaviours) in a visual designer, the way
a video editor arranges clips on a timeline, and watch a virtual BB-8 perform a mood before
committing it to the real one. The owner's BB-8 agent (an LLM with MCP access to Home Assistant)
must be able to do the same: draft, preview and save moods. The designer lives inside the
integration, with its own sidebar entry, and is linked from BB-8's device page.

Why: the 19 emotional behaviours are hand-written Python today. Expressiveness grows by adding
moods and refining them on real hardware, and both the owner and the agent should be able to do
that without a code release.

## 2. Goals

1. A sidebar panel **BB-8 Moods** (admin only) listing built-in, custom and draft moods.
2. A multi-track timeline editor: **Motion**, **Main LED** and **Aim LED** tracks that play
   together. Clips are dragged in from a palette, moved, resized, and edited in an inspector.
   Light clips have transitions (fade, cross-fade, flash, pulse).
3. A virtual BB-8 preview that plays a mood with the same timing and safety limits the real
   player uses: a top-down floor view with BB-8's path, heading, body colour and aim light, plus
   warnings where limits cut or refuse something.
4. **Try on BB-8**: play the unsaved mood on a chosen real BB-8.
5. Saved custom moods behave exactly like built-ins: `play_behaviour`, `list_behaviours`, the
   Behaviour select and the events all include them.
6. Built-in moods are editable; an edited built-in can be **Reset to original**.
7. The agent can read, preview, draft and try moods through actions, but **only drafts**: it never
   changes the live library. Its drafts appear in the designer, and nothing goes live until the
   owner presses **Approve** (owner's decision).
8. A link from BB-8's device page to the designer.

## 3. Non-goals

- Sound (BB-8 has no speaker), 3D models, or realistic physics. The preview is an estimate.
- Importing/exporting moods between Home Assistant instances (possible later: moods are JSON).
- Per-device mood libraries: moods are shared by all BB-8s.
- Translating custom mood names: custom moods show their own name.

## 4. Anti-goals (failure even if it works)

- A mood, from the designer or the agent, that gets around the movement-mode safety limits.
- An agent changing or deleting any live mood (built-in, edited or custom) without the owner's
  approval. Reset to original must always work for built-ins.
- Anything playing on the real BB-8 without an explicit play/try request (saving never plays).
- A designer that only works on one screen size: it must be usable on a laptop; a phone may be
  view-and-try only.
- New runtime or build dependencies.

## 5. Constraints

- Home Assistant 2026.3+ (current floor); verified APIs in 2026.10: `panel_custom.async_register_panel`
  (`module_url`, `sidebar_title`, `sidebar_icon`, `require_admin`), `hass.http.async_register_static_paths`
  with `StaticPathConfig`, `frontend.async_remove_panel`, `websocket_api.websocket_command` /
  `async_response` / `require_admin` / `async_register_command`, `helpers.storage.Store`,
  device `configuration_url` accepting `homeassistant://…`.
- Manifest gains `"dependencies": ["bluetooth_adapters", "http", "frontend", "panel_custom",
  "websocket_api"]` (all core; no new requirements).
- Frontend: one or a few plain ES modules served by the integration. No npm, no bundler, no Lit
  import; vanilla custom elements.
- BLE: one command at a time, 50 ms minimum spacing (≈20 commands/s across all tracks).
- Existing safety model (spec 2026-12-13-sphero-bb8-ble-design.md §6 and 0.1.0 calibration) is
  binding: speed caps, longest roll, distance budget, run-time cap, collision rules, charging →
  lights only, Floor-only moods, mode never restored.
- Python stays typed under `mypy --strict`; tests stdlib `unittest` + `hypothesis` as today.

## 6. Approaches considered

- **A. Parallel tracks (chosen by the owner).** Motion, Main LED and Aim LED tracks play at the
  same time; one scheduler merges their commands. Most expressive (glow while turning, flash
  while backing away). Cost: a new timeline player replaces the step engine, and built-ins are
  converted.
- **B. One sequential track** (today's model in a timeline view). Simpler; built-ins open as they
  are; but lights and motion never overlap, which is not what a video-editor timeline implies.
- Panel tech: **vanilla web component served by the integration** (chosen: no dependencies, no
  build) over a Lit/TypeScript build (nicer to write, adds a toolchain the owner hasn't approved)
  or an iframe page (awkward auth and theming).

## 7. The mood model (JSON, schema version 1)

```json
{
  "schema": 1,
  "name": "happy",
  "description": "Pleased and bouncy; use for good news or praise.",
  "tags": ["positive", "joy"],
  "floor_only": false,
  "variants": [
    {
      "motion": [ {"start": 0, "duration": 400, "type": "roll", "turn": 0, "speed": 0.6} ],
      "main":   [ {"start": 0, "duration": 600, "type": "color", "color": "yellow",
                   "transition": "fade"} ],
      "aim":    [ {"start": 200, "duration": 300, "type": "level", "brightness": 255,
                   "transition": "flash", "count": 2} ]
    }
  ]
}
```

- **Times** are milliseconds from the mood's start. A mood is at most 60 000 ms long.
- **Variants:** a mood has 1–5 variant timelines; one is picked at random per run. This replaces
  the step engine's `Choose`.
- **Ranges:** any numeric parameter may be a number or `{"min": a, "max": b}`, drawn once per run
  (as today's `(lo, hi)` ranges). `start` and `duration` may be ranges too; a later clip on the
  same track then shifts with the earlier one (clips keep their order and gaps).
- **Links** (added in 0.2.1-dev.5): a clip may start after another clip in the same variant
  ends, on any track. Give the first clip an `"id"` (`^[a-z0-9_]{1,30}$`, unique in the
  variant) and the later one `"after": "<that id>"`; its `start` is then the gap after the
  anchor ends (a fixed number, 0 or more). Each run, it starts when the anchor actually ends,
  however long its random duration drew; later clips on the follower's own track shift with
  it, as for any random length. Chains are allowed, loops are refused. Both clips must be in
  the same repeat section or both outside one, and each pass follows the same pass. Checks
  use the shortest lengths, so the follower must not run into the next clip on its track
  even then. Example:
  `{"id": "spin", "start": 0, "duration": {"min": 400, "max": 900}, "type": "turn", "turn": 360}`
  on motion, then `{"after": "spin", "start": 100, "duration": 300, "type": "color",
  "color": "green", "transition": "flash", "count": 2}` on main: the flash comes 0.1 s after
  the spin, whatever its length.
- **Mirror:** a variant may set `"mirror": true`: each run flips all turn offsets left/right
  together, replacing `Repeat(mirror=True)`.
- **Repeat sections:** a variant may list `"repeats": [{"from": ms, "to": ms, "count": n,
  "mirror": bool}]`. The span `[from, to)` on all three tracks plays `count` times in a row
  (later clips shift by the added time); `mirror` flips the section's turn offsets left or
  right at random each run, the same way on every pass (planning ruling: matches 0.1.0's
  `Repeat(mirror=True)`; an alternating option can be added later).
  Intensity scales `count` exactly as today (`max(1, round(count × factor))`), and flash/pulse
  `count` scales the same way. Sections may not overlap or cut through a clip. (Builder-check
  Q2, my call: preserves today's subtle/big difference for the 14 built-ins that repeat.)
- **Motion clips** (one at a time on the track; they may not overlap; a gap means BB-8 is still):
  - `roll`: `turn` (degrees from the heading at mood start), `speed` (0–1 of the mode's top
    speed), optional `reverse` (adds 180°, unscaled, as today).
  - `turn`: `turn` (degrees), turns in place and holds.
  - `wiggle`: `power` (0–1). Floor: raw-motor pivot with stabilisation restored after; Table top:
    small left-right turns, as today.
  - `center_head`: self-level.
  - A roll clip ends with a stop at its end unless the next motion clip starts at that moment.
- **Main LED clips** (may not overlap): `color` (name from today's mood colours, `#rrggbb`, or
  `[r,g,b]`), `transition` one of:
  - `none` (switch at start), `fade` (from the colour showing before the clip),
    `crossfade` (from `from_color` to `color`), `flash` (`count` on/off flashes of `color`),
    `pulse` (`count` breaths between off and `color`).
  - Gaps keep the last colour; the mood ends by restoring the user's light state (as today).
- **Aim LED clips** (may not overlap): `level` with `brightness` 0–255 and the same transitions
  (`none`, `fade`, `flash`, `pulse`).
- **Validation** (shared by designer, agent actions and storage): name `^[a-z0-9_]{1,40}$`;
  description 1–300 characters; ≤10 tags of ≤30 characters; ≤5 variants; ≤100 clips per track;
  all clips inside 0–60 000 ms; no overlaps within a track; colours and numbers in range; unknown
  keys rejected. Errors name the variant, track and clip index and say what to change.

## 8. Built-in moods

- The 27 built-ins (19 emotions + 8 ported routines) are re-expressed in this model as a JSON file
  shipped with the integration (`moods/builtin.json`). A one-off converter script turns today's
  step lists into timelines (Repeat unrolled at its normal-intensity count; Choose → variants);
  the output is reviewed by eye and committed. The step library and step engine are then removed.
- Parity check: for each built-in at normal intensity and a fixed seed, the new player's command
  stream matches the old engine's in command types and order, with timings within one 50 ms
  slot. Built-ins whose old version drew a random repeat count are allowed to differ in count.
- Editing a built-in saves an **override** under the same name. **Reset to original** deletes the
  override. Built-ins cannot be deleted or renamed.

## 9. Playing a mood (one player for real and virtual)

**What you preview is what Try plays** (builder-check Q1, my call). Every compile takes a
`seed` and an optional `variant` index. The panel previews the variant tab being edited with a
seed it keeps until you press **Reshuffle**; **Try on BB-8** and the agent's `play_mood` accept
the same `seed`/`variant` and replay that exact draw. Previews return the seed and variant they
used. When a device is picked, the preview uses that device's effective mode and limits (its
mode picker is then locked and shows why, e.g. "Charging → Lights only"); with no device picked
the mode picker is free. Only collisions can make the real run differ, and the run's status
reports any run-time cut.

1. **Compile** (pure, no I/O): `mood + intensity + mode limits + rng → plan`. Picks a variant,
   draws ranges, applies mirror and intensity (speed × factor capped at 1; gesture turns ≤90°
   scaled; directions unscaled — as today), applies the **movement scale** by stretching the whole
   timeline in time (all tracks together, so lights stay in sync with motion; the mode's
   run-time cap is multiplied by the same scale so raising it never cuts a mood short, while the
   distance budget still binds — builder-check Q6, my call; README and entity text updated to
   say "stretches the whole mood in time"), then applies
   limits: roll speed capped; a roll longer than the longest-roll limit is cut (the rest of the
   clip BB-8 is still); rolls that would exceed the distance budget are refused (BB-8 stays
   still for that clip); the plan is cut at the mode's run-time cap; Lights only drops all
   motion. Each cut/refusal is recorded as a warning with clip and time.
2. **Expand** each track into timed commands. Light transitions become colour frames every
   60 ms (as today).
3. **Schedule**: merge the tracks into one queue respecting the 50 ms spacing. Motion commands
   (roll, stop, turn, raw motors, self-level) have priority and are never delayed by light frames;
   when the queue is behind, pending light frames on a track collapse to the newest one.
4. **Simulate** (virtual BB-8): the same scheduled queue drives a kinematic model — position from
   speed × time using the motion layer's 0.8 cm per speed-unit-second, heading from roll/turn
   commands, colours from light commands — sampled every 50 ms into preview frames.
5. **Run** (real BB-8): the same queue is sent through the motion/light layers. `MotionController`
   gains non-blocking `start_roll(speed, heading)` / `end_roll()` alongside today's blocking calls
   (in scope); limits are checked at compile time (authoritative for the plan) and again by the
   motion layer as a safety net, and a run-time refusal ends up in the behaviour status detail
   (builder-check Q5, my call). After a collision below the abort threshold, the current roll
   is cut and the timeline carries on at its scheduled times; in Table top a collision still
   aborts. The run otherwise follows the same rules as before, so the
   no-reconnect, urgent-stop, collision and cancellation rules from 0.1.0 still apply. Collision
   handling, status reporting and cancellation keep the current `BehaviourEngine` API
   (`start`, `cancel`, `wait`, `status`, `report_failure`).

Preview output (shared by the panel and the agent): `duration_ms`, `variant`, `frames`
(`t`, `x_cm`, `y_cm`, `heading`, `main_rgb`, `aim`), `path_length_cm`, `max_distance_cm`,
`warnings` (`time_ms`, `track`, `clip`, `message`), `commands_per_second_peak`,
`repeat_passes` (how many times each repeat section played) and `time_scale` (the movement
scale the run was stretched by). The timeline uses the last two to draw the mood as played.

## 10. Storage

- `helpers.storage.Store`, key `sphero_bb8_ble.moods`, version 1, shared by all config entries:
  `{"custom": {name: mood}, "overrides": {name: mood}, "drafts": {name: {"mood": mood,
  "author": "agent"|"user", "created": iso}}}`.
- Loaded once by the first config entry to set up; kept in `hass.data[DOMAIN]`.
- A name may not be both custom and built-in. **Approve** turns a draft into a custom mood, or,
  for a built-in's name, into its override; when that replaces an existing mood the panel asks
  for confirmation first. Only the panel (admin WebSocket) saves, approves, deletes or resets.
- Drafts: at most 20; a new draft with the same name as an existing draft replaces that draft.
- Saving fires `sphero_bb8_ble_moods_updated`
  (`{"name", "kind": "custom"|"override"|"draft"|"deleted"|"reset"}`); the Behaviour select and the
  panel refresh on it.

## 11. Agent actions (services)

The agent only drafts (owner's decision). All actions validate with §7 and return structured
errors; none can change a live mood.

| Action | Data | Response |
|---|---|---|
| `get_mood` | `name` (live mood or draft) | the mood, whether it is a built-in, edited, custom or draft |
| `preview_mood` | `mood` (JSON) or `name`; optional `mode`, `intensity`, `seed`, `variant`, `device_id` (for its limits), `frames` | preview summary (§9; `frames` only if asked) |
| `draft_mood` | `mood` | preview summary; the draft appears in the designer for approval |
| `discard_draft` | `name` | removes a draft |
| `play_mood` | `mood` (JSON) or draft `name` + target BB-8; optional `intensity`, `seed`, `variant`, `color` | none; plays once without saving, under the device's current mode |

`play_behaviour` keeps its `color` option for every mood and `play_mood` gains it too: it
replaces the target colour of the first Main LED clip in the chosen variant (the `color` of a
fade/flash/pulse, the end colour of a crossfade); a variant with no Main LED clip gets the colour
for the whole mood (builder-check Q3, my call: today's behaviour, unchanged for automations).

`play_behaviour` accepts any saved mood name (schema `cv.string`, checked at call time with an
error that points to `list_behaviours`); its `services.yaml` selector keeps the built-in list with
`custom_value: true`.

## 12. Designer panel

- Registered at `/bb8-moods`, sidebar title **BB-8 Moods**, icon `mdi:robot-happy-outline`,
  `require_admin: true`, served from `custom_components/sphero_bb8_ble/frontend/` at
  `/sphero_bb8_ble_static/…` with a version query for cache busting. Registered once (first entry)
  and removed when the last entry unloads.
- WebSocket commands (admin only): `sphero_bb8_ble/moods/list`, `…/get`, `…/save`, `…/delete`,
  `…/preview`, `…/play` (with `entry_id`), `…/devices` (BB-8s with their current mode and limits).
- Layout:
  - Left: mood list grouped Built-in (marked "edited" when overridden) / Custom / Drafts, with
    search.
  - Top: the virtual BB-8 — top-down floor grid, path trace, ball coloured by the main LED, aim
    dot, warnings as markers; play / pause / scrub; mode (Table top / Floor / Lights only) and
    intensity pickers; device picker for limits and Try on BB-8.
  - Bottom: the timeline — time ruler, three tracks, clips as blocks you drag from a palette,
    move, and resize by their edges; snapping to 50 ms; variant tabs; zoom.
  - Right: inspector for the selected clip (with a range toggle on numeric fields) and the mood's
    name, description, tags and Floor-only flag.
  - Actions: Save, Save as…, Reset to original (edited built-ins), Delete (custom), Approve /
    Discard (drafts), Try on BB-8. Unsaved changes are flagged and confirmed before leaving.
- The panel never simulates locally: it asks `…/preview` (debounced as you edit), so the virtual
  BB-8 always matches the real player.
- Device page link: device `configuration_url = "homeassistant://bb8-moods"` (shown as "Visit").

## 13. Testing

- Python unit tests: model validation (each rule and its error text); compile (variants, ranges,
  mirror, intensity, scale, every limit and its warning); expand (each transition's frames);
  schedule (spacing, motion priority, frame collapsing); simulate (positions for known rolls);
  player against the fake transport (cancel, collision, disconnect, lights-only); storage
  (custom/override/draft, reset, name clashes, events); services and WebSocket handlers via stubs.
- Property tests (hypothesis): any valid mood compiles under Table top without exceeding its
  limits; the schedule never violates spacing; motion commands are never later than their slot.
- Built-in parity tests (§8) and the existing library safety test ported to timelines.
- Real-HA smoke (local, WSL): panel registered, static file served, WebSocket list/save/preview,
  `play_behaviour` with a custom mood, device link present.
- Frontend: no JS test toolchain (no new dependencies); interactions go on the README hardware/UI
  checklist.

## 14. Left to the builder

File layout under `moods/` and `frontend/`; exact clip palette visuals; undo/redo depth in the
panel; debounce interval; colours of warnings; whether the converter lives in `scripts/`.
