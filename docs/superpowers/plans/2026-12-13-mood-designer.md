# BB-8 Mood Designer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the step-based behaviour engine with a multi-track mood timeline (Motion, Main
LED, Aim LED) shared by a real player and a virtual preview, and add an admin sidebar designer
plus draft-only agent actions, released as 0.2.0.

**Architecture:** A pure core under `custom_components/sphero_bb8_ble/moods/` — model/validation,
compile (draws, intensity, scale, limits), expand + schedule (one 50 ms command queue), simulate
(virtual BB-8) — feeds both `MoodPlayer` (real BB-8, through the existing motion/light layers)
and the preview. Built-ins become `moods/builtin.json`. A `MoodLibrary` persists custom moods,
built-in overrides and drafts in HA storage. HA wiring adds agent services, admin WebSocket
commands and a vanilla-JS panel served by the integration.

**Tech Stack:** Python 3.14, Home Assistant 2026.3+ (`panel_custom`, `http`, `frontend`,
`websocket_api`, `helpers.storage`), bleak via existing layers, stdlib `unittest` + `hypothesis`,
mypy --strict, plain ES-module custom elements (no build).

**Spec:** `docs/superpowers/specs/2026-12-13-mood-designer-design.md` (binding). Earlier spec
`docs/superpowers/specs/2026-12-13-sphero-bb8-ble-design.md` §6 safety rules remain binding.

## Global Constraints

- No new runtime or dev dependencies; no npm/bundler; frontend is plain ES modules.
- `mypy --strict` passes for the component; tests are stdlib `unittest` (+ `hypothesis`), run with
  `cd tests && python -m unittest discover -s .`.
- Manifest `dependencies`: `["bluetooth_adapters", "frontend", "http", "panel_custom",
  "websocket_api"]`; version `0.2.0` in Task 10 only.
- Mood limits (spec §7): name `^[a-z0-9_]{1,40}$`; description 1–300 chars; ≤10 tags ≤30 chars;
  1–5 variants; ≤100 clips per track; clips within 0–60 000 ms; no overlap within a track.
- Intensity factors stay `subtle 0.6 / normal 1.0 / big 1.3`; gesture turns ≤90° scaled, larger
  offsets unscaled; reverse adds unscaled 180°.
- Light frames every 60 ms; BLE spacing 50 ms; motion commands never delayed by light frames.
- Safety: every limit of `MotionController` (speed cap, longest roll, distance budget, run-time
  cap × movement scale, collision rules, Lights only when charging / power not fresh, Floor-only
  moods) applies to every mood from any source.
- The agent never changes a live mood: services can only read, preview, draft, discard drafts and
  play once. Save/approve/delete/reset exist only as admin WebSocket commands.
- Commits: conventional, author `rodavrow`, ending with the Co-Authored-By line; no personal data.

## Review Focus

1. **Agent-written extreme mood in Table top** (60 s, 100 clips per track, speed 1, wide ranges,
   scale 4): compiles without exceeding any Table top limit, with a warning per cut. Test in
   Task 2 (`test_any_valid_mood_respects_table_top_limits`, hypothesis).
2. **Try/play while charging, before the power report, or across a disconnect:** lights only, a
   clear status, no reconnect after a drop. Tests in Task 4.
3. **Approving a draft over an existing custom mood or a built-in:** replaced/overridden, Reset to
   original restores the built-in, the select and `list_behaviours` refresh. Tests in Task 7.
4. **Corrupt or hand-edited storage file:** bad entries are skipped with a warning, built-ins still
   play, nothing crashes setup. Test in Task 7 (`test_load_skips_invalid_entries`).
5. **Dense light transitions on two tracks during rolls:** spacing respected, motion never late,
   preview matches the real command stream. Tests in Task 3 (hypothesis) and Task 4.

---

### Task 1: Mood model and validation

**Files:**
- Create: `custom_components/sphero_bb8_ble/moods/__init__.py` (empty docstring module),
  `custom_components/sphero_bb8_ble/moods/model.py`
- Test: `tests/test_mood_model.py`

**Interfaces:**
- Produces (`moods/model.py`):
  - `Value = float | tuple[float, float]` (JSON number or `{"min": a, "max": b}`, min ≤ max).
  - `RGB = tuple[int, int, int]`; `MOOD_COLOURS` (moved verbatim from `behaviours/steps.py`).
  - `@dataclass(frozen=True) MotionClip(start: int, duration: Value, kind: Literal["roll","turn","wiggle","center_head"], turn: Value = 0.0, speed: Value = 0.0, reverse: bool = False, power: Value = 0.0)`
  - `@dataclass(frozen=True) MainClip(start: int, duration: Value, color: RGB, transition: Literal["none","fade","crossfade","flash","pulse"] = "none", from_color: RGB | None = None, count: Value = 1.0)`
  - `@dataclass(frozen=True) AimClip(start: int, duration: Value, brightness: Value, transition: Literal["none","fade","flash","pulse"] = "none", count: Value = 1.0)`
  - `@dataclass(frozen=True) RepeatSection(start: int, end: int, count: Value, mirror: bool = False)`
  - `@dataclass(frozen=True) Variant(motion: tuple[MotionClip, ...], main: tuple[MainClip, ...], aim: tuple[AimClip, ...], mirror: bool = False, repeats: tuple[RepeatSection, ...] = ())`
  - `@dataclass(frozen=True) Mood(name: str, description: str, tags: tuple[str, ...], variants: tuple[Variant, ...], floor_only: bool = False)`
  - `class MoodError(ValueError)` with attribute `path: str` (e.g. `"variants[0].motion[3].speed"`).
  - `parse_mood(data: Mapping[str, Any]) -> Mood` and `mood_to_dict(mood: Mood) -> dict[str, Any]`
    (schema 1; colours accept names, `#rrggbb`, `[r,g,b]`; output uses `[r,g,b]`).
- Ruling carried from planning: `start` is a fixed integer (not a range); only `duration` and
  parameters may be ranges. Later clips on a track shift by earlier clips' drawn-minus-minimum
  duration (Task 2). Validation therefore checks overlaps with every duration at its **maximum**.

- [ ] **Step 1: Write the failing tests** in `tests/test_mood_model.py`:
  `test_round_trip_preserves_mood` (hypothesis over generated valid moods:
  `parse_mood(mood_to_dict(m)) == m`), `test_colour_forms_accepted` (`"yellow"`, `"#ff8000"`,
  `[255, 128, 0]`), and one test per rule, each asserting `MoodError` and its `.path`:
  `test_rejects_bad_name` (`"Happy!"` → `path == "name"`), `test_rejects_long_description`
  (301 chars), `test_rejects_too_many_tags` (11), `test_rejects_six_variants`,
  `test_rejects_101_clips`, `test_rejects_clip_past_60s` (`start 59_900, duration 200`),
  `test_rejects_overlap_at_max_duration` (`roll start 0 duration {min 100,max 400}` then
  `turn start 300` → `path == "variants[0].motion[1].start"`), `test_rejects_range_min_above_max`,
  `test_rejects_speed_above_1`, `test_rejects_unknown_key` (`"sped"`),
  `test_rejects_repeat_cutting_a_clip` (section end inside a clip),
  `test_rejects_crossfade_without_from_color`, `test_error_message_says_what_to_change`
  (message contains the allowed range, e.g. `"between 0 and 1"`).
- [ ] **Step 2: Run** `cd tests && python -m unittest test_mood_model` — Expected: ImportError/FAIL.
- [ ] **Step 3: Implement** `moods/model.py`. Parameter ranges: `speed`, `power` 0–1; `turn`
  −360–360; `brightness` 0–255; `count` 1–20; `duration` 0–60 000 (0 allowed only for
  `transition: "none"` light clips and `center_head`); repeat `count` 1–10.
- [ ] **Step 4: Run** the same command — Expected: OK. Run `python -m mypy` — Expected: no issues.
- [ ] **Step 5: Commit** `feat(moods): add mood timeline model and validation`.

### Task 2: Compile

**Files:** Create `custom_components/sphero_bb8_ble/moods/compile.py`; Test `tests/test_mood_compile.py`

**Interfaces:**
- Consumes: Task 1 model; `motion.ModeLimits`, `motion.MovementMode`, `motion.plan_roll`,
  `motion.DisplacementTracker`, `motion.CM_PER_SPEED_UNIT_SECOND`.
- Produces:
  - `INTENSITY_FACTOR` (moved from steps), `Intensity` StrEnum (moved), `GESTURE_LIMIT_DEGREES = 90`,
    `TABLE_TOP_WIGGLE_DEGREES` (value moved from `behaviours/engine.py`).
  - `@dataclass(frozen=True) PlannedMotion(start: int, end: int, kind: Literal["roll","turn","wiggle","center_head"], speed: int, heading: int, power: int)`
    — `heading` relative to the mood's start heading (0–359); `speed` in BB-8 units; `power` raw units.
  - `@dataclass(frozen=True) PlannedLight(track: Literal["main","aim"], start: int, end: int, transition: str, color: RGB, from_color: RGB | None, count: int)` (aim uses `color=(b, b, b)`).
  - `@dataclass(frozen=True) PlanWarning(time_ms: int, track: str, clip: int, message: str)`
  - `@dataclass(frozen=True) Plan(variant: int, seed: int, duration_ms: int, motion: tuple[PlannedMotion, ...], lights: tuple[PlannedLight, ...], warnings: tuple[PlanWarning, ...])`
  - `compile_mood(mood: Mood, *, limits: ModeLimits, mode: MovementMode, intensity: Intensity, seed: int, variant: int | None = None, color: RGB | None = None) -> Plan`
- Order (spec §9 step 1): pick variant (`rng.choice` unless given) → expand repeat sections
  (copies keep range specs; later clips shift by `(count−1) × (end−start)`; intensity scales
  count `max(1, round(count × factor))`) → draw ranges (`rng.uniform` only; draw order = track
  order motion, main, aim, then clip order) → shift later clips by drawn-minus-minimum duration →
  mirror (variant `mirror`: one `rng.choice((1, -1))` for the whole run; section `mirror`: one
  sign per section, all passes — ruling: matches today's `Repeat(mirror=True)`) → intensity →
  `color` override (spec §11) → movement scale stretches all times → limits.
- Limits: roll `speed = round(min(1, speed × factor) × limits.speed_cap)`; roll longer than
  `max_roll_ms` cut (warning `"cut to N ms by Longest roll"`); budget via `DisplacementTracker`
  in time order, refused rolls dropped (warning `"refused: distance budget"`); everything after
  `max_behaviour_ms × movement_scale` dropped (warning `"cut by run-time limit"`); `LIGHTS_ONLY`
  drops all motion (one warning); Table top `wiggle` becomes two turns ±`power × TABLE_TOP_WIGGLE_DEGREES`
  then a turn back, splitting the clip duration; Floor `wiggle` power `round(power × raw_motor_power_cap)`.
  `rng` is `random.Random(seed)`.

- [ ] **Step 1: Write the failing tests:** `test_same_seed_same_plan`,
  `test_variant_index_selects_variant`, `test_ranges_drawn_within_bounds`,
  `test_later_clips_shift_when_duration_draws_long`, `test_repeat_section_unrolls_and_shifts`,
  `test_intensity_scales_repeat_and_flash_counts` (subtle 3→2, big 3→4),
  `test_gesture_turns_scaled_directions_not` (big: 60→78, 120→120), `test_reverse_adds_180`,
  `test_mirror_flips_all_turns_together`, `test_color_override_replaces_first_main_target`
  (and crossfade end colour; and a variant without main clips gets one full-length clip),
  `test_speed_capped_by_mode` (Table top 1.0 → 30), `test_long_roll_cut_with_warning`,
  `test_budget_refuses_with_warning`, `test_movement_scale_stretches_all_tracks`
  (scale 2: light clip at 500 → 1000), `test_runtime_cap_grows_with_scale`,
  `test_lights_only_drops_motion_with_one_warning`, `test_table_top_wiggle_becomes_turns`,
  and hypothesis `test_any_valid_mood_respects_table_top_limits` (generated valid moods, any
  intensity/scale ≤4: every roll speed ≤ cap, length ≤ `max_roll_ms`, tracker distance ≤ budget,
  `duration_ms ≤ max_behaviour_ms × scale`).
- [ ] **Step 2: Run** `python -m unittest test_mood_compile` — Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `moods/compile.py`.
- [ ] **Step 4: Run** — Expected: OK; mypy clean.
- [ ] **Step 5: Commit** `feat(moods): compile moods with draws, intensity, scale and limits`.

### Task 3: Expand, schedule and simulate

**Files:** Create `moods/schedule.py`, `moods/simulate.py`; Test `tests/test_mood_schedule.py`, `tests/test_mood_simulate.py`

**Interfaces:**
- Produces (`moods/schedule.py`):
  - `@dataclass(frozen=True) Op(due: int, track: Literal["motion","main","aim"], kind: Literal["roll","stop","turn","raw","level","stabilise","rgb","aim"], speed: int = 0, heading: int = 0, left: int = 0, right: int = 0, rgb: RGB = (0,0,0), level: int = 0)`
  - `expand(plan: Plan, *, start_rgb: RGB, start_aim: int) -> list[Op]` — roll → `roll` at start,
    `stop` at end unless the next motion clip starts within 50 ms; turn → `turn`; wiggle (Floor)
    → `raw(-p, p)`, `raw(p, -p)` at half, `stop`, `stabilise`; center_head → `level`; light
    transitions → frames every 60 ms (`fade` from the colour showing before, `crossfade` from
    `from_color`, `flash` = `count` on/off pairs splitting the duration, `pulse` = `count`
    triangle breaths sampled at 60 ms).
  - `@dataclass(frozen=True) Sent(at: int, op: Op)`; `schedule(ops: Sequence[Op], spacing_ms: int = 50) -> list[Sent]`
    — one queue; each slot sends the earliest due motion op if any, else the newest due light op
    of the track whose oldest pending op is earliest (older pending frames on that track are
    dropped); never two sends closer than `spacing_ms`.
- Produces (`moods/simulate.py`):
  - `@dataclass(frozen=True) Frame(t: int, x_cm: float, y_cm: float, heading: int, main_rgb: RGB, aim: int)`
  - `simulate(sent: Sequence[Sent], *, duration_ms: int, start_rgb: RGB, start_aim: int, step_ms: int = 50) -> list[Frame]`
    (heading 0 = +y, clockwise; rolling moves `speed × CM_PER_SPEED_UNIT_SECOND` cm/s).
  - `preview(mood, *, limits, mode, intensity, seed, variant=None, color=None, start_rgb=(0,0,0), start_aim=0, frames=False) -> dict[str, Any]`
    returning spec §9's keys: `duration_ms, variant, seed, frames, path_length_cm,
    max_distance_cm, warnings, commands_per_second_peak` (`frames` omitted unless asked).

- [ ] **Step 1: Write the failing tests:** `test_roll_expands_to_roll_and_stop`,
  `test_back_to_back_rolls_skip_middle_stop`, `test_fade_frames_every_60ms`,
  `test_flash_and_pulse_frames`, `test_floor_wiggle_restores_stabilisation`,
  `test_schedule_spacing_never_below_50ms`, `test_motion_not_delayed_by_light_frames`,
  `test_light_frames_collapse_to_newest_when_behind`; hypothesis
  `test_dense_lights_with_rolls_keep_spacing_and_motion_priority` (two pulse tracks + rolls);
  `test_simulated_roll_distance` (speed 100 for 1000 ms → 80 cm ±1 along heading 90 = +x),
  `test_preview_reports_seed_variant_and_warnings`, `test_preview_frames_only_when_asked`.
- [ ] **Step 2: Run** `python -m unittest test_mood_schedule test_mood_simulate` — Expected: FAIL.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** — Expected: OK; mypy clean.
- [ ] **Step 5: Commit** `feat(moods): expand, schedule and simulate mood plans`.

### Task 4: Real player and non-blocking motion

**Files:** Modify `motion.py`; Create `moods/player.py`; Test `tests/test_mood_player.py`, add to `tests/test_motion.py`

**Interfaces:**
- Produces (`motion.py`, `MotionController`): `start_roll(speed: int, heading: int, ms: int) -> bool`
  (applies `plan_roll`; sends `roll`; remembers the active plan), `end_roll(spent_ms: int) -> None`
  (sends `stop(heading)`, commits the tracker with `spent_ms`), `turn_to(heading: int) -> bool`,
  `raw(left: int, right: int) -> bool` (Floor cap; False otherwise), `stabilise() -> None`,
  `level() -> bool` (= `center_head`), `bumped: bool` property, `clear_bump() -> None`.
  Existing blocking `roll` stays (manual `roll` action); `turn`/`wiggle` stay until Task 6.
  Update the `ModeLimits.movement_scale` comment to "stretches the whole mood in time".
- Produces (`moods/player.py`): `MoodPlayer(motion, lights, *, sleep, clock, on_status, seed_factory: Callable[[], int])`
  with the `BehaviourEngine` API: `running`, `status: BehaviourStatus` (moved here, same fields),
  `refusals`, `start(mood: Mood, intensity: Intensity, color: RGB | None = None, seed: int | None = None, variant: int | None = None) -> None`,
  `cancel(*, state="cancelled", detail=None, restore=True)`, `wait()`, `report_failure(name, detail)`;
  plus `last_plan: Plan | None`. Keeps the 0.1.0 rules: start/cancel lock, motion allowed decided
  at start, cleanup sends never reconnect, finish restores lights, collision handling per spec §9
  step 5 (Table top abort → `failed: collision`; Floor below threshold → current roll ends early,
  timeline continues; run-time refusal → status detail `"refused: …"`).

- [ ] **Step 1: Write the failing tests** (FakeTransport/FakeClock): motion —
  `test_start_and_end_roll_commit_actual_time`, `test_start_roll_refused_over_budget`,
  `test_raw_refused_in_table_top`; player — `test_plays_sent_ops_at_scheduled_times`
  (transport times vs `schedule` within 50 ms), `test_preview_matches_real_command_stream`
  (same seed: commands equal), `test_lights_only_while_charging_sends_no_motion`,
  `test_power_arriving_mid_run_keeps_run_lights_only`, `test_cancel_stops_and_restores`,
  `test_new_start_supersedes_without_restore`, `test_overlapping_starts_leave_no_orphan`,
  `test_table_top_collision_fails_run`, `test_floor_light_bump_cuts_roll_and_continues`,
  `test_drop_mid_run_does_not_reconnect` (fake api, as `test_controller`), `test_finish_restores_lights`.
- [ ] **Step 2: Run** `python -m unittest test_mood_player test_motion` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** full suite — Expected: OK; mypy clean.
- [ ] **Step 5: Commit** `feat(moods): add timeline player and non-blocking motion`.

### Task 5: Convert the built-ins

**Files:** Create `scripts/convert_behaviours.py`, `custom_components/sphero_bb8_ble/moods/builtin.json`, `custom_components/sphero_bb8_ble/moods/builtin.py`; Test `tests/test_builtin_parity.py`

**Interfaces:**
- Produces: `moods/builtin.py`: `BUILTIN: Mapping[str, Mood]` (loaded once from `builtin.json`
  via `parse_mood`; order preserved), `BUILTIN_NAMES: tuple[str, ...]`.
- Converter (run once, output committed): walks each `Behaviour`'s steps with a time cursor:
  `Roll` speed>0 → `roll` clip, speed 0 → `turn` clip; `Wiggle` → `wiggle`; `CenterHead` →
  `center_head` (duration 0); `Light` → main clip (`fade` if `fade_ms` > 0 else `none`, duration
  = fade); `Aim` → aim clip `none` duration 0; `Wait` → advance; `Stop` → nothing;
  `Repeat` → body once + `RepeatSection`; `Choose` → one variant per option (product of all
  Chooses; fail loudly above 5). Durations that are ranges stay ranges; the cursor advances by
  the range minimum.
- Parity test uses a `MidpointRandom(random.Random)` whose `uniform` returns the midpoint and
  `choice` the first item, for both the old `BehaviourEngine` and `MoodPlayer`, and compares the
  sent command streams (bytes equal, send times within 50 ms) for all 27 built-ins at normal
  intensity in Floor and Table top.

- [ ] **Step 1: Write the failing parity test** `test_every_builtin_matches_old_engine` (subTest per name and mode) and `test_builtin_json_valid_and_complete` (27 names, Floor-only set unchanged).
- [ ] **Step 2: Run** `python -m unittest test_builtin_parity` — Expected: FAIL (no `builtin.json`).
- [ ] **Step 3: Write the converter, run** `python scripts/convert_behaviours.py > custom_components/sphero_bb8_ble/moods/builtin.json`, **and implement** `moods/builtin.py`. Read the JSON diff by eye for three moods (happy, sad, patrol_circle).
- [ ] **Step 4: Run** — Expected: OK. Any mood that can't match gets a ledgered ruling with the reason.
- [ ] **Step 5: Commit** `feat(moods): convert built-in behaviours to timelines`.

### Task 6: Switch the integration to moods; remove the step engine

**Files:** Modify `controller.py`, `__init__.py`, `select.py`, `services.yaml`, `motion.py`
(remove `turn`, `wiggle` if unused); Delete `behaviours/` and `tests/test_engine.py`,
`tests/test_library.py`, `tests/test_builtin_parity.py`, `scripts/convert_behaviours.py`; Create
`tests/test_builtin_moods.py` (ported library safety test); Modify `tests/test_controller.py`,
`tests/test_ha.py`.

**Interfaces:**
- Consumes: `MoodPlayer`, `BUILTIN`, `compile`, `preview`.
- Produces: `BB8Controller(api, *, moods: Callable[[str], Mood | None], mood_names: Callable[[], Sequence[str]], sleep, clock, seed_factory, experimental)`;
  `list_behaviours()` keeps its keys (`name, description, tags, moves, floor_only`; `moves` =
  any motion clip in any variant); `play_behaviour(name, intensity=NORMAL, color=None, seed=None, variant=None)`;
  `play_mood(mood, intensity, color, seed, variant)` (unsaved); `preview(mood, *, intensity, seed, variant, color, frames, mode=None) -> dict` using this BB-8's limits and lights.
  `play_behaviour` service schema `behaviour: cv.string` (unknown → error naming `list_behaviours`);
  `services.yaml` selector gets `custom_value: true`.
- Until Task 7, `moods=BUILTIN.get` and `mood_names=lambda: BUILTIN_NAMES` (wired in `__init__`).

- [ ] **Step 1: Port tests first:** `tests/test_builtin_moods.py` —
  `test_table_top_safe_at_big_intensity_across_seeds` (10 seeds, all non-Floor-only built-ins,
  no limit exceeded, run ≤ 15 s × scale) and `test_floor_only_set`; update controller tests to the
  new constructor and add `test_play_unknown_mood_points_to_list_behaviours`,
  `test_play_behaviour_accepts_custom_name` (fake `moods` callable), `test_color_option_still_applies`.
- [ ] **Step 2: Run** suite — Expected: FAIL on the new constructor.
- [ ] **Step 3: Implement**, delete the old engine/library/steps and their tests (parity was
  recorded in Task 5's ledger line).
- [ ] **Step 4: Run** full suite + mypy + `python scripts/check_repository.py` — Expected: all pass.
  Run the real-HA smoke (`smoke/run.sh`) — Expected: pass.
- [ ] **Step 5: Commit** `refactor(moods): play behaviours through the timeline player` (body notes the removal).

### Task 7: Mood library, storage and agent services

**Files:** Create `moods/library.py` (pure), `mood_store.py` (HA `Store` wrapper), `mood_services.py`;
Modify `__init__.py`, `services.yaml`, `translations/en.json`, `select.py`, `const.py`;
Test `tests/test_mood_library.py`, `tests/test_mood_services.py`.

**Interfaces:**
- Produces (`moods/library.py`): `MoodLibrary(builtin: Mapping[str, Mood])` with
  `load(data: Mapping[str, Any]) -> list[str]` (returns warnings; skips invalid entries),
  `dump() -> dict[str, Any]`, `get(name) -> Mood | None` (live: override > built-in > custom),
  `kind(name) -> Literal["builtin","edited","custom","draft"] | None`, `names() -> list[str]`
  (built-ins first in built-in order, then custom sorted), `drafts() -> list[dict]`,
  `get_draft(name)`, `save(mood) -> str` (custom, or override for built-in names),
  `draft(mood, author: Literal["agent","user"]) -> None` (≤20; same name replaces),
  `approve(name) -> str`, `discard(name)`, `delete(name) -> str` (custom → deleted, edited →
  reset, built-in unedited → `MoodError`), `add_listener(cb: Callable[[str, str], None])`.
- Produces (`mood_store.py`): `async_get_library(hass) -> MoodLibrary` (singleton in
  `hass.data[DOMAIN]["moods"]`, `Store(hass, 1, "sphero_bb8_ble.moods")`, saves with
  `async_delay_save(…, 1.0)`, fires `sphero_bb8_ble_moods_updated` `{name, kind}` on change).
- Produces (`mood_services.py`): `async_register_mood_services(hass)` registering `get_mood`,
  `preview_mood`, `draft_mood`, `discard_draft`, `play_mood` per spec §11 (responses
  `SupportsResponse.ONLY` for get/preview/draft; `play_mood` targets a BB-8 like `stop`);
  `MoodError` → `ServiceValidationError` with the path in the message.
- Behaviour select options refresh on `sphero_bb8_ble_moods_updated`.

- [ ] **Step 1: Write the failing tests:** library — `test_custom_save_and_get`,
  `test_override_then_reset_restores_builtin`, `test_cannot_delete_unedited_builtin`,
  `test_approve_draft_creates_custom`, `test_approve_draft_with_builtin_name_overrides`,
  `test_approve_draft_replaces_existing_custom`, `test_draft_limit_20`,
  `test_name_clash_custom_vs_builtin_is_override`, `test_load_skips_invalid_entries`,
  `test_dump_load_round_trip`, `test_listener_called_with_kind`; services (stubs) —
  `test_agent_cannot_save_or_delete_live_moods` (no such services registered),
  `test_draft_mood_returns_preview_and_stores_draft`, `test_preview_mood_by_name_and_json`,
  `test_invalid_mood_error_names_path`, `test_play_mood_plays_without_saving`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; wire `__init__` to use the library for `moods`/`mood_names`; add
  `services.yaml` and translations for the five services.
- [ ] **Step 4: Run** suite + mypy + check_repository; extend the real-HA smoke with
  `draft_mood` → approve via library → `play_behaviour` with the new name — Expected: pass.
- [ ] **Step 5: Commit** `feat(moods): add mood library, storage and draft-only agent actions`.

### Task 8: Panel registration, WebSocket API and device link

**Files:** Create `panel.py`, `websocket.py`; Modify `__init__.py`, `entity.py`, `manifest.json`
(dependencies only), `const.py`; Test `tests/test_websocket.py`, `tests/test_panel.py`.

**Interfaces:**
- Produces: `PANEL_URL = "bb8-moods"`, `STATIC_URL = "/sphero_bb8_ble_static"`;
  `async_register_panel(hass)` (static path → `frontend/`, `panel_custom.async_register_panel(hass, frontend_url_path=PANEL_URL, webcomponent_name="bb8-mood-designer", sidebar_title="BB-8 Moods", sidebar_icon="mdi:robot-happy-outline", module_url=f"{STATIC_URL}/bb8-mood-designer.js?v={VERSION}", require_admin=True)`;
  once per HA run) and `async_unregister_panel(hass)` (`frontend.async_remove_panel` when the last
  entry unloads). Device info gains `configuration_url=f"homeassistant://{PANEL_URL}"`.
- WebSocket commands (all `@require_admin`, `@async_response`): `sphero_bb8_ble/moods/list`
  (`{moods: [{name, kind, description, tags, floor_only}], drafts: [...]}`), `…/get` (`name`),
  `…/save` (`mood`, `replace: bool` — refuses overwriting without `replace`), `…/approve`
  (`name`, `replace`), `…/delete` (`name`), `…/discard` (`name`), `…/preview` (`mood`,
  `entry_id?`, `mode?`, `intensity`, `seed`, `variant`, `color?`; returns frames),
  `…/play` (`entry_id`, `mood`, `intensity`, `seed`, `variant`, `color?`), `…/devices`
  (`[{entry_id, name, connected, selected_mode, effective_mode, reason, limits}]`).

- [ ] **Step 1: Write the failing tests** (stubs for `websocket_api`, `panel_custom`, `frontend`,
  `http`): `test_panel_registered_once_admin_only`, `test_panel_removed_with_last_entry`,
  `test_device_info_links_to_panel`, `test_ws_save_refuses_overwrite_without_replace`,
  `test_ws_preview_uses_device_effective_mode` (charging → Lights only + reason),
  `test_ws_play_uses_given_seed_and_variant`, `test_ws_commands_require_admin`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement**; manifest dependencies per Global Constraints.
- [ ] **Step 4: Run** suite + mypy + check_repository; real-HA smoke: panel listed in
  `hass.data["frontend_panels"]`, static file served (HTTP 200 via `hass_client`), `…/list`
  over `hass_ws_client` — Expected: pass.
- [ ] **Step 5: Commit** `feat(designer): register mood designer panel and WebSocket API`.

### Task 9: Designer frontend

**Files:** Create `custom_components/sphero_bb8_ble/frontend/bb8-mood-designer.js` (entry custom
element) and siblings `timeline.js`, `preview.js`, `inspector.js`, `api.js`, `styles.js`.

**Interfaces:**
- Consumes: Task 8 WebSocket commands via `this.hass.connection.sendMessagePromise`; HA sets the
  `hass`, `narrow`, `route`, `panel` properties on the element.
- Produces (per spec §12): mood list (Built-in/edited, Custom, Drafts, search); virtual BB-8
  canvas (floor grid, path, ball colour, aim dot, warning markers, play/pause/scrub, mode and
  intensity pickers locked when a device is picked); timeline (ruler, three tracks, palette drag
  in, move, edge-resize, 50 ms snap, zoom, variant tabs, repeat sections); inspector (clip params
  with range toggles; mood name/description/tags/Floor-only); actions Save, Save as…, Reset to
  original, Delete, Approve/Discard, Reshuffle, Try on BB-8; unsaved-changes guard; undo/redo
  (builder's depth). Preview requests debounced (builder's interval). Narrow screens: list +
  preview + Try only. Theme via HA CSS variables.

- [ ] **Step 1:** Write `api.js` (thin WebSocket wrapper) and the element skeleton that lists moods.
- [ ] **Step 2:** Real-HA smoke serves the module (HTTP 200, `Content-Type` JavaScript) and the
  element is defined — add `node --check` only if Node is already present (no install); otherwise
  syntax-check with the smoke's fetch + a manual load in the README checklist.
- [ ] **Step 3:** Build preview, timeline, inspector and actions.
- [ ] **Step 4:** Add the README UI checklist items (drag, resize, transitions, preview matches
  Try, approve draft, reset built-in, narrow view).
- [ ] **Step 5: Commit** `feat(designer): add mood designer panel UI`.

### Task 10: Docs, release prep and smoke

**Files:** Modify `README.md`, `CHANGELOG.md`, `manifest.json` (version `0.2.0`),
`custom_components/sphero_bb8_ble/translations/en.json` (number names if needed),
`scripts/check_repository.py` (if needed for new files).

- [ ] **Step 1:** README: "Mood designer" section (open, edit, preview, try, drafts and approval,
  reset), agent actions table, changed meaning of Movement scale, mood JSON reference pointer to
  the spec, UI checklist; CHANGELOG `## [0.2.0]`.
- [ ] **Step 2:** Full suite, mypy, check_repository, real-HA smoke — Expected: all pass.
- [ ] **Step 3: Commit** `chore(release): 0.2.0`.
