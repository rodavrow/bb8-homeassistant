# Sphero BB-8 BLE for Home Assistant

Control a Sphero BB-8 directly over Bluetooth from Home Assistant, through your
Home Assistant Bluetooth adapter or ESPHome Bluetooth proxies. No phone app or
ESP32 bridge is needed.

This integration is BB-8's **body**. It doesn't add an AI. It gives your agents
and automations a set of behaviours to act out: happy, curious, scared,
greeting and so on. Each one is made from movement and light, and safety limits
stop BB-8 driving off a table.

> **Status: early release (0.1.0).** Setup, connecting, lights and movement have
> worked on a real BB-8, and the protocol details come from a hardware-verified
> ESPHome project. Much of the [hardware test checklist](#hardware-test-checklist)
> is still open, so expect tuning and fixes.

> **Safety:** Table top mode reduces the risk of a fall. It does not make a
> table edge safe. Keep BB-8 well away from edges, stairs and pets' water bowls.

## Install

Home Assistant 2026.3 or later is required.

**Marketplace (Home Assistant 2026.11 and later):**

1. Go to **Settings > Marketplace**, open the **⋮** menu and choose **Custom
   repositories**.
2. Add `https://github.com/rodavrow/bb8-homeassistant` with type **Integration**.
3. Find **Sphero BB-8 BLE** and select **Download**.
4. Restart Home Assistant.

**HACS (Home Assistant 2026.10 and earlier):** do the same in HACS: **⋮ >
Custom repositories**, add the URL above as type **Integration**, download it,
then restart.

### Getting development pre-releases

Releases named `vX.Y.Z-dev.N` are pre-releases for testing. Normal releases
don't need them. To try one, open the repository in Marketplace/HACS, choose
**⋮ > Redownload**, and turn on beta versions.

## Set up

1. Switch BB-8 on: lift it off the charger, or tap it on the charger.
2. Go to **Settings > Devices & services > Add integration** and choose **Sphero
   BB-8 BLE**.
3. Pick your BB-8 from the list, or choose **Enter an address manually**.
   Bluetooth proxies usually scan passively and never see BB-8's name, so a
   nameless device advertising the Sphero service is listed as **Sphero**.
4. Setup connects briefly to check that the device really is a BB-8 before
   adding it.

**Finding the address by hand:** with BB-8 awake and right next to a Bluetooth
adapter or proxy, open **Settings > Devices & services > Bluetooth >
Configure > Advertisement monitor** and sort by RSSI. BB-8 should be at or
near the top. Its details list a service UUID starting `22bb746f`.

Home Assistant also offers BB-8 automatically when it hears a device
advertising the Sphero service or named `BB-…`. Which of these BB-8 actually
advertises is still to be confirmed on hardware.

## How it connects

BB-8 needs a message at least every 2 seconds, or it goes to sleep, so a
connection also holds one of your Bluetooth proxy's connection slots. To keep
that cost down:

- **BB-8 connects only when something asks it to act**: a behaviour, a light
  change, a button. The first reaction after a quiet spell takes a few seconds
  while it connects.
- **It then stays connected for the linger time** (default 3 minutes; set it with
  the **Linger time** entity), so follow-up actions are instant. After that,
  BB-8 is put to sleep and disconnected.
- **Turn on Stay awake** to keep BB-8 connected for instant reactions, for
  example while someone is in the room. If the connection drops, it retries after
  1, 2 and 5 minutes, then turns itself off and records why under **Last error**.
- **Nothing connects in the background.** A sleeping BB-8 is never woken except
  by something you or an automation asked for.
- **A critical battery puts BB-8 to sleep** and turns Stay awake off.

Battery level comes from the battery voltage. It updates while BB-8 is connected
and otherwise shows the last known value. While charging, the voltage reads
high, so the percentage is held and **Charging** shows instead.

## Movement modes

| Mode | What it allows |
|---|---|
| **Table top** (default) | Slow, short moves (speed 30 of 255, rolls of at most 0.5 s) and an estimated 15 cm range from where a behaviour started. A collision stops the behaviour. |
| **Floor** | Speed up to 180, rolls up to 2 s, about 3 m range. Floor-only behaviours become available. |
| **Lights only** | No movement; behaviours play their light parts only. |

Every Home Assistant restart and every new connection starts in **Table top**.
Floor mode is never remembered, so BB-8 can't wake up fast on a table. Choose
Floor again each time, by hand or from an automation.

While BB-8 is charging, or before it has reported its power state after
connecting, it stays still and behaviours run their lights only. The range is an
estimate (no position tracking yet), so it's a safety net, not a guarantee.

### Calibrating movement

Each mode has four settings under **Configuration** on BB-8's device page:

| Setting | What it does | Table top | Floor |
|---|---|---|---|
| Top speed | Fastest BB-8 may go, as % of full speed | default 12%, up to 40% | default 71%, up to 100% |
| Longest roll | Longest single roll, in seconds | default 0.5, up to 1.5 | default 2, up to 4 |
| Distance budget | How far one behaviour may wander, in cm | default 15, up to 50 | default 300, up to 1000 |
| Movement scale | Stretches the whole mood in time (all its tracks together), so rolls last longer and travel further | default 1, 0.5–4 | default 1, 0.5–4 |

Values outside these bounds are refused, so even an automation or agent can't
make Table top unsafe. Settings survive restarts; the movement mode itself
still always starts in Table top.

If behaviours only jiggle on the floor, raise **Floor movement scale** first
(try 2–3). The emotional behaviours are short out-and-back gestures, and BB-8
needs longer rolls to get going.

**Agents:** these are ordinary `number` entities (for example
`number.bb_8_floor_movement_scale`), set with the `number.set_value` action.
An agent with MCP access to Home Assistant can read and change them like any
other entity. With Home Assistant's built-in MCP server, the entities must be
exposed to Assist (**Settings > Voice assistants > Expose**).

## Behaviours

Behaviours are **moods**: timelines of movement, main-light and aim-light clips
that you can edit, copy and add to in the [mood designer](#mood-designer). The
built-ins below are the starting set; `play_behaviour` plays any saved mood by
name.

Each run of a behaviour varies a little, so repeats don't look canned.
`intensity` (`subtle`, `normal`, `big`) scales speed, gesture size and
repetitions, but never past the mode's limits.

| Behaviour | Feeling |
|---|---|
| `happy` | Content and cheerful, pleased with how things are going. |
| `excited` | Thrilled and bursting with energy, can't sit still. |
| `curious` | Interested and wants a closer look at something. |
| `confused` | Puzzled and doesn't understand what just happened. |
| `thinking` | Processing and considering something carefully. |
| `agree` | Yes, nodding along in agreement. |
| `disagree` | No, shaking its head in disagreement. |
| `sad` | Disappointed and feeling down. |
| `scared` | Frightened and backing away from something. |
| `angry` | Annoyed and frustrated. |
| `shy` | Embarrassed and bashful. |
| `proud` | Pleased with itself after doing something well. |
| `love` | Full of affection and fondness. |
| `surprised` | Startled, as if saying whoa! |
| `sleepy` | Tired and winding down for a rest. |
| `greeting` | Saying hello and welcoming someone. |
| `goodbye` | Saying see you later as someone leaves. |
| `alert` | Attention, something needs noticing right now. |
| `celebrate` | Party time, a big success to celebrate. |
| `droid_wake` | Waking up and booting into the day. |
| `shimmy` | A playful little shimmy. |
| `rainbow_dance` | A colourful dance through the rainbow. |
| `panic_spin` | Full alarm, panicking about something urgent. *(Floor)* |
| `figure_eight` | Showing off by tracing a figure eight. *(Floor)* |
| `patrol_circle` | On patrol, checking the area. *(Floor)* |
| `droid_charge` | Charging forward heroically, then back. *(Floor)* |
| `motor_wiggle` | A quick wiggle on the spot. *(Floor)* |

A new behaviour replaces the one that's running, so the latest feeling wins. Any
manual command (lights, roll, stop, sleep) cancels the running behaviour.

## Mood designer

Open **BB-8 Moods** in the sidebar, or **Visit** on a BB-8's device page. Every
Home Assistant user can use it; only admins change what BB-8 plays (see
**Who can do what** below).

- **Pick a mood** on the left: built-in (marked *edited* once you've changed one),
  your custom moods, and drafts from agents. Or start a **New mood**.
- **Watch it** on the virtual BB-8 at the top: a top-down floor with the path, the
  ball lit by its main LED and the aim light at its back. Warnings (a roll cut
  short, a move refused by the limits) show on the scrub bar and below it.
- **Edit the timeline.** Drag clips from the palette onto the Motion, Main light
  and Aim light tracks, move them, and drag their edges to resize them (snapping
  to 50 ms). Arrow keys move the selected clip, Shift+arrows resize it, Delete
  removes it. A mood can have up to five **variants** (one is picked at random
  each time) and **repeat sections**.
- **Fine-tune** the selected clip on the right: direction and speed, colour and
  transition (switch, fade, crossfade, flash, pulse), brightness. Tick
  **Random** on a number to have it drawn fresh each time the mood plays.
- **Start a clip after another.** Set **Starts** to *After* a clip, plus a gap,
  and it waits for that clip to end, however long a random length makes it. A
  dotted line joins them on the timeline; moving the first clip carries the
  linked one along. Both must be in the same repeat section, or both outside one.
- **Try it.** Pick your BB-8 above the virtual one: the preview then uses its
  limits and current mode (on the charger it explains it will only light up).
  **Try on BB-8** plays exactly what the preview shows; **Reshuffle** draws the
  random parts again.
- **Save**, **Save as…**, **Delete** a custom mood, or **Reset to original** for
  an edited built-in. Undo and redo work while you edit, and you're asked before
  leaving unsaved changes.
- **Drafts:** agents and other users can propose moods but can't change live
  ones. Each draft says who sent it. Open one to watch it, then **Approve** it
  (it becomes playable by name) or **Discard** it.

### Who can do what

| | Admins | Everyone else |
| --- | --- | --- |
| Browse moods, edit on screen, watch the virtual BB-8, **Try on BB-8** | ✓ | ✓ |
| **Save**, **Save as…**, **Delete**, **Reset to original** | ✓ | |
| **Submit for approval** (sends your version as a draft) | | ✓ |
| **Approve** or **Discard** any draft | ✓ | |
| **Withdraw** your own draft, or resubmit it | | ✓ |

A submitted draft never changes the live mood until an admin approves it, and
nobody can replace or withdraw someone else's draft. Home Assistant can't hide a
sidebar entry from chosen users, so everyone sees **BB-8 Moods**; users can hide
it from their own sidebar in their profile.

On a phone the panel shows the list, the virtual BB-8 and **Try on BB-8**. The
mood JSON format is described in
[the design notes](docs/superpowers/specs/2026-12-13-mood-designer-design.md#7-the-mood-model-json-schema-version-1).

## Actions

| Action | Does |
|---|---|
| `sphero_bb8_ble.play_behaviour` | Act out a behaviour. Fields: `behaviour`, optional `intensity`, optional `color` (RGB) to replace its first colour. |
| `sphero_bb8_ble.list_behaviours` | Returns `{mode, behaviours: [{name, description, tags, moves, floor_only}]}` for the current mode. Use it to show an agent the menu. |
| `sphero_bb8_ble.stop` | Stop moving and cancel any behaviour. |
| `sphero_bb8_ble.roll` | Roll at `heading` (degrees) and `speed` (% of the mode's limit) for `duration` seconds, then stop. |
| `sphero_bb8_ble.set_lights` | Set `rgb_color`, `brightness` and/or `aim` (tail LED) in one call. |
| `sphero_bb8_ble.get_mood` | Returns a mood's JSON and kind (`builtin`, `edited`, `custom` or `draft`) by `name`. |
| `sphero_bb8_ble.preview_mood` | Simulates a `mood` (JSON) or `name` without moving BB-8: length, distance, warnings, and `frames` if asked. Optional `mode`, `intensity`, `seed`, `variant`, `color`. |
| `sphero_bb8_ble.draft_mood` | Stores an agent's `mood` as a draft for you to approve in the designer, and returns its preview. |
| `sphero_bb8_ble.discard_draft` | Removes a draft by `name`. |
| `sphero_bb8_ble.play_mood` | Plays a `mood` (JSON) or `name` once without saving it. Optional `intensity`, `seed`, `variant`, `color`. |

With one BB-8 set up, the target is optional. Otherwise pass `device_id`.

Agents can read, preview, draft and play moods, but only you can save, approve
or delete them, in the designer.

Example: let an agent's chosen feeling drive BB-8:

```yaml
action: sphero_bb8_ble.play_behaviour
data:
  behaviour: "{{ feeling }}"   # e.g. happy, curious, scared
  intensity: big
```

Example: give an LLM the list of feelings it can choose from:

```yaml
action: sphero_bb8_ble.list_behaviours
response_variable: bb8
# bb8.behaviours is a list of {name, description, ...}
```

### Events

- `sphero_bb8_ble_behaviour`: `{device_id, behaviour, state, detail}`. `state`
  is `running`, `finished`, `cancelled` or `failed`.
- `sphero_bb8_ble_collision`: `{device_id, magnitude, speed}`.

## Entities

| Entity | Notes |
|---|---|
| Main LED, Aim LED | Colour and brightness are kept separately, so the hue never drifts. |
| Battery, Battery voltage, Power state, Charging | From BB-8's power reports. |
| Connected, Nearby | Connected: a live session. Nearby: seen advertising recently. |
| Collision | On for a second after each bump. |
| Behaviour status | `idle`/`running`/`finished`/`cancelled`/`failed`, with the behaviour and detail as attributes. |
| Movement mode, Behaviour | Selects. Behaviour rests on Idle so the same one can be picked twice. |
| Stay awake, Linger time | See [How it connects](#how-it-connects). |
| Top speed, Longest roll, Distance budget, Movement scale (per mode) | See [Calibrating movement](#calibrating-movement). |
| Wake, Sleep, Stop, Center head, Calibrate heading | Buttons. Sleep also turns Stay awake off. |
| Firmware, Last error | Diagnostics. |

**Calibrate heading** stops BB-8, turns the main LED off and the aim (tail) LED
on, so you can see which way it faces. With **Experimental commands** turned on
(integration options), it also makes the current direction BB-8's heading 0.
That command isn't verified on BB-8 yet.

## Troubleshooting

- **BB-8 doesn't respond and Nearby is off:** it may be fully asleep or flat.
  Put it on the charging base and lift it off again. This is the standard wake
  method for Sphero toys, but it's not yet verified on BB-8.
- **Setup lists nothing:** choose **Enter an address manually** and follow
  "Finding the address by hand" above.
- **Actions fail with "not reachable":** move a Bluetooth proxy closer, or check
  that a proxy has a free connection slot.
- **It won't move:** check **Power state**. While charging, BB-8 only uses its
  lights. Also check the **Movement mode**.

## Hardware test checklist

Please report results in an issue, with the firmware version from the
**Firmware** entity.

- [ ] Setup finds BB-8 (listed, or discovered automatically). Note its
      advertised name and service UUIDs from the Advertisement monitor.
- [ ] Setup refuses a device that isn't a BB-8 ("doesn't have BB-8's Sphero
      command service").
- [ ] Connecting works (Wake button) and **Firmware** fills in.
- [ ] BB-8 stays connected while idle (the keep-alive works) and sleeps after the
      linger time.
- [ ] Stay awake keeps it connected; turning it off starts the linger timer.
- [ ] After Sleep, BB-8 can be woken again by any action (it keeps advertising).
- [ ] Main LED colour and brightness; aim LED.
- [ ] `roll` in Table top: speed, distance and stop feel safe. Tune limits if not.
- [ ] Each behaviour in Table top looks like its feeling and stays put.
- [ ] Floor-only behaviours in Floor mode.
- [ ] A collision stops a Table top behaviour and fires the event.
- [ ] In Floor mode a light bump only cuts the current roll short, while a hard
      hit (magnitude 250 or more, see the collision event) ends the behaviour.
      Tune `FLOOR_HARD_COLLISION` if needed.
- [ ] Stop leaves BB-8 facing the way it was going (it doesn't swing back to
      heading 0).
- [ ] After a Floor-mode wiggle, BB-8 balances again on its own (self-balancing
      is switched back on).
- [ ] Shutting Home Assistant down puts a connected BB-8 to sleep.
- [ ] Battery voltage and percentage look right; Charging shows on the base.
- [ ] On the charger, behaviours run their lights only.
- [ ] Center head works.
- [ ] *(Experimental)* Calibrate heading sets the forward direction.
- [ ] First-reaction time after a quiet spell (for this README).

### Mood designer checklist

- [ ] **BB-8 Moods** appears in the sidebar for every user, and **Visit** on the
      BB-8 device page opens it.
- [ ] As a non-admin user, **Submit for approval** sends your edit as a draft
      marked *yours*; an admin sees it *by* your name and can approve it.
      Save, Delete and Approve aren't offered to you.
- [ ] Dragging a clip from the palette onto its track adds it where you drop it;
      clicking a palette item adds it at the end of its track.
- [ ] Clips move by dragging and resize by their edges, snapping to 50 ms, and
      never overlap their neighbours. Arrow keys move the selected clip
      (Shift resizes it) and Delete removes it.
- [ ] Each light transition (switch, fade, crossfade, flash, pulse) looks the same
      on the timeline, on the virtual BB-8 and on the real one.
- [ ] With a BB-8 picked, the virtual BB-8 matches what **Try on BB-8** does
      (same path shape, colours and timing), including after **Reshuffle**.
- [ ] On the charger, the preview says Lights only and why.
- [ ] Approving an agent's draft makes it playable by name; Discard removes it.
- [ ] Saving a built-in marks it "edited"; **Reset to original** restores it.
- [ ] Leaving a mood with unsaved changes asks first; undo and redo work.
- [ ] On a phone (narrow screen) the panel shows the list, the virtual BB-8 and
      **Try on BB-8**.

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v     # hardware-free, no Home Assistant needed
python -m mypy                              # strict type checking
python scripts/check_repository.py         # manifest, changelog, icon, JSON checks
python scripts/make_icon.py                # regenerate the brand icon
```

The code is split into a pure core with no Home Assistant imports and a thin
Home Assistant layer:

- **Pure core:** `protocol.py`, `motion.py`, `lights.py`, `moods/` (the mood model,
  compiler, scheduler, simulator and player, library, agent actions and
  designer handlers)
- **Connection:** `api.py`
- **Facade:** `controller.py`. Every entity and action goes through it.
- **Entities:** the platform files
- **Moods in Home Assistant:** `mood_store.py` (storage), `mood_services.py`
  (agent actions), `websocket.py` and `panel.py` (the designer), `frontend/`
  (the panel: plain custom elements, no build step)

Only `motion.py` may send movement commands, and a test enforces that. Design
notes live in `docs/superpowers/`.

## Releasing

1. Update `version` in `custom_components/sphero_bb8_ble/manifest.json` (for
   example `0.1.1`, or `0.2.0-dev.1` for a pre-release) and add a matching
   `## [0.1.1]` section to `CHANGELOG.md`.
2. Commit and merge to `main`, then wait for the **Validate** workflow to pass.
3. Tag and publish. Dev versions are pre-releases; leave out `--prerelease` for
   a stable release.

   ```bash
   git tag v0.1.1 && git push origin v0.1.1
   gh release create v0.1.1 --title v0.1.1 --notes-file <notes>
   ```

## Credits

- **Stephen Cross ([scross01](https://github.com/scross01))**,
  [bb8-esphome](https://github.com/scross01/bb8-esphome). The hardware-verified
  BB-8 protocol, the motion-script design and the example routines this project
  builds on.
- **Stephen Rutkowski ([FutureGUIs](https://github.com/FutureGUIs))**,
  [sphero_r2d2_ble](https://github.com/FutureGUIs/sphero_r2d2_ble). The Home
  Assistant connection, presence and testing patterns adapted here.
- Sphero v1 protocol documentation from gobot and spherov2.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for licences and details.

Sphero is a trademark of Sphero, Inc. BB-8 and Star Wars are trademarks of
Lucasfilm Ltd. This project is not affiliated with or endorsed by either.

## License

MIT. See [LICENSE](LICENSE).
