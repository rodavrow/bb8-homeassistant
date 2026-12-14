# Changelog

All notable changes to this integration are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.2.1-dev.5] - 2026-12-14

### Added

- **A clip can start after another one ends.** In the designer, set a clip's
  **Starts** to *After* another clip, plus a gap, and it waits for that clip to
  finish however long a random length makes it: a light that comes on after a
  random spin, for example. A dotted line joins them on the timeline; moving
  the first clip carries the linked one, and dragging the linked one changes
  its gap. Links can chain, but not loop, and both clips must be in the same
  repeat section (or both outside one). In mood JSON the first clip gets an
  `"id"` and the later one `"after"` with `"start"` as the gap; moods without
  links are unchanged.

## [0.2.1-dev.4] - 2026-12-14

### Changed

- **The timeline shows what this preview plays.** Clips with a random length
  are drawn as long as they lasted this time, and later clips on the same track
  sit where they actually start; a dotted line under a clip shows where its
  length can end. **Reshuffle** draws again and the clips move to match.

## [0.2.1-dev.3] - 2026-12-14

### Changed

- **The mood designer is open to every user.** Anyone can browse, edit on
  screen, watch the virtual BB-8 and use **Try on BB-8**. Non-admins **Submit
  for approval** instead of saving: their version waits under Drafts, marked
  with their name, until an admin approves or discards it. They can withdraw or
  resubmit their own drafts. Saving, deleting, resetting and approving stay
  admin only, enforced by the server.
- A draft is never replaced by someone else's draft of the same name, including
  the agent's; the later one is asked to choose another name.
- The agent actions `discard_draft`, `play_mood` and `preview_mood` only use the
  agent's own drafts. A person's submission can't be discarded or played by
  name through them; it waits for an admin in the designer.

## [0.2.1-dev.2] - 2026-12-14

### Added

- **Timeline zoom like a video editor.** Ctrl + scroll or a trackpad pinch
  zooms smoothly around the pointer; the − and + buttons and keys zoom around
  the middle of the view, and \\ fits the whole mood. Drag along the ruler to
  scrub the preview.

### Fixed

- The timeline ruler shows real seconds, so it agrees with the preview when a
  BB-8's movement scale slows moods down.
- Short clips (such as instant colour changes) move wherever you grab them;
  grabbing one used to resize it instead.

## [0.2.1-dev.1] - 2026-12-14

### Fixed

- **Mood designer timeline** now draws repeat sections as long as they play. A
  section marked × 2 or × 3 was drawn once, so the mood ran two or three times
  longer than the timeline showed. Later passes now appear as faded copies (edit
  the first pass), later clips sit where they actually play, and the length
  follows the intensity you preview at.

### Added

- Mood previews (panel and `preview_mood`) report `repeat_passes` and `time_scale`.

## [0.2.0] - 2026-12-13

### Added

- **Mood designer.** A **BB-8 Moods** panel in the sidebar (admins only, also
  linked as **Visit** from the device page) to view, edit and create moods on a
  timeline: Motion, Main light and Aim light tracks, clips dragged in, moved and
  resized, light transitions (switch, fade, crossfade, flash, pulse), random
  ranges, variants and repeat sections, undo and redo.
- **Virtual BB-8.** Every mood previews on a top-down floor before it moves the
  real one, using the same player, so the preview matches **Try on BB-8**.
- **Custom moods and edited built-ins**, stored by Home Assistant and shared by
  every BB-8. An edited built-in can be reset to the original.
- **Agent actions** `get_mood`, `preview_mood`, `draft_mood`, `discard_draft`
  and `play_mood`. Agents can propose moods as drafts; only you can approve them.
- `play_behaviour` plays any saved mood by name.

### Changed

- The built-in behaviours are now moods (timelines), played by a new player that
  spaces commands 50 ms apart and gives movement priority over lights.
- **Movement scale** now stretches the whole mood in time (all tracks together)
  instead of only lengthening rolls.
- In Table top mode, turns longer than half a second are held for their full length
  (0.1.0 cut them short), so curious, confused, shy, sad, sleepy and goodbye pause
  a little longer.

### Fixed

- Collision and behaviour events looked up BB-8's device in a way Home Assistant
  deprecates; every event logged a warning, and it would stop working in 2027.8.

## [0.1.0] - 2026-12-13

First release. It brings together the four development pre-releases below; see
them for details.

### Added

- **Direct Bluetooth control of BB-8** through Home Assistant's adapters and
  ESPHome Bluetooth proxies. Connects only when needed, with an optional **Stay
  awake** switch.
- **Setup that finds BB-8** without its name, which most proxies can't see.
  Devices advertising the Sphero service are listed as **Sphero**, and manual
  address entry is always offered. Setup checks the device is a BB-8 before
  adding it.
- **Movement modes.** **Table top** (the default, always restored on start),
  **Floor** and **Lights only**, with collision handling and hard safety limits.
- **Movement calibration.** Top speed, longest roll, distance budget and
  movement scale for each mode, as configuration entities that agents can adjust.
- **Behaviours:** 19 emotional behaviours plus 8 adapted routines, with
  variation and intensity.
- **Actions** `play_behaviour`, `list_behaviours`, `stop`, `roll` and
  `set_lights`, plus **events** for behaviours and collisions.
- **Lights, sensors, buttons and switches.** BB-8 sleeps when Home Assistant
  shuts down.

### Confirmed on hardware

- BB-8 advertises as `BB-` plus the last four characters of its Bluetooth
  address.
- The connection handshake must unlock BB-8 before subscribing to replies (fixed
  in 0.1.0-dev.3).

## [0.1.0-dev.4] - 2026-12-13

### Added

- **Movement calibration.** Each mode (Table top and Floor) has top speed, longest
  roll, distance budget and movement scale settings. They appear under
  Configuration on the device page and are ordinary `number` entities, so agents
  can adjust them too. Hard bounds keep Table top safe, and values survive
  restarts. Raise **Floor movement scale** if behaviours only jiggle on the floor.

### Fixed

- No more "Unable to remove unknown job listener" error when the integration
  unloads after Home Assistant has stopped.

## [0.1.0-dev.3] - 2026-12-13

### Fixed

- **Commands work on real hardware.** BB-8 refused every command with
  "Insufficient authorization". Its unlock step must come before subscribing to
  replies; the connection handshake now unlocks first.

## [0.1.0-dev.2] - 2026-12-13

Second development pre-release: setup that finds BB-8, plus the review follow-ups.

### Added

- **Setup finds BB-8 without its name.** Bluetooth proxies usually scan
  passively and never see BB-8's name. Devices advertising the Sphero service
  are now listed as **Sphero**, and **Enter an address manually** is always
  offered. Home Assistant also offers BB-8 automatically when it hears the
  Sphero service or a `BB-…` name.
- **Setup checks the device.** Before adding it, setup connects briefly and
  refuses devices without BB-8's command service. It shows clear errors when
  BB-8 can't be reached.
- **BB-8 sleeps when Home Assistant shuts down.**

### Fixed

- Stopping no longer swings BB-8 back to heading 0. Stop also goes ahead of
  commands already waiting to be sent.
- In Floor mode, a hard collision now ends the behaviour, and lighter bumps only
  cut the current roll short. In Table top, a bump during a pause now ends the
  behaviour too.
- Self-balancing is switched back on after the Floor-mode wiggle.
- A behaviour's first colour fade starts from the colour already showing, not
  from black.
- Moving before BB-8 has reported its power state now says so, instead of
  blaming Lights only mode.
- The remembered heading resets when BB-8 disconnects.
- Overlapping behaviour requests can no longer leave a run that Stop can't stop.
- Cleaning up after a disconnect or Stop no longer reconnects to BB-8.
- Connecting to an unreachable BB-8 gives up within 30 seconds.
- Stop and other manual commands put the lights back after interrupting a
  behaviour.
- Battery sensors show unavailable, not unknown, before the first report.
- The handshake waits 200 ms after subscribing, as bb8-esphome does.
- Replies that never arrive no longer leave waiting entries behind.
- Unloading cancels all background work.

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
