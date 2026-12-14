// Mood data helpers shared by the panel's modules. Moods are plain schema-1 JSON
// (see moods/model.py); the server validates everything, these only keep edits tidy.

export const MAX_MOOD_MS = 60000;
export const MAX_VARIANTS = 5;
export const SNAP_MS = 50;

// Must match MOOD_COLOURS in moods/model.py (a unit test compares them).
export const MOOD_COLOURS = {
  off: [0, 0, 0],
  white: [255, 255, 255],
  red: [255, 0, 0],
  red_orange: [255, 69, 0],
  orange: [255, 120, 0],
  amber: [255, 170, 0],
  gold: [255, 190, 40],
  yellow: [255, 230, 0],
  warm_yellow: [255, 200, 60],
  green: [0, 255, 0],
  cyan: [0, 220, 255],
  blue: [0, 0, 255],
  blue_white: [150, 180, 255],
  dim_blue: [0, 0, 60],
  purple: [140, 0, 255],
  pink: [255, 80, 160],
  pink_red: [255, 30, 80],
};

export const TRACKS = [
  { key: "motion", label: "Motion" },
  { key: "main", label: "Main light" },
  { key: "aim", label: "Aim light" },
];

export const MOTION_KINDS = ["roll", "turn", "wiggle", "center_head"];
export const MAIN_TRANSITIONS = ["none", "fade", "crossfade", "flash", "pulse"];
export const AIM_TRANSITIONS = ["none", "fade", "flash", "pulse"];

// What each palette item drops onto the timeline.
export const PALETTE = [
  { track: "motion", label: "Roll", clip: { duration: 400, type: "roll", turn: 0, speed: 0.5 } },
  { track: "motion", label: "Turn", clip: { duration: 300, type: "turn", turn: 45 } },
  { track: "motion", label: "Wiggle", clip: { duration: 400, type: "wiggle", power: 0.5 } },
  { track: "motion", label: "Center head", clip: { duration: 500, type: "center_head" } },
  { track: "main", label: "Colour", clip: { duration: 500, type: "color", color: "cyan",
    transition: "fade" } },
  { track: "aim", label: "Aim level", clip: { duration: 300, type: "level", brightness: 255,
    transition: "none" } },
];

export const clone = (value) => structuredClone(value);

export function lowest(value) {
  return value !== null && typeof value === "object" ? value.min : value;
}

export function highest(value) {
  return value !== null && typeof value === "object" ? value.max : value;
}

export function isRange(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

// Move a number or range by delta, keeping a range's spread.
export function shifted(value, delta) {
  if (isRange(value)) return { min: value.min + delta, max: value.max + delta };
  return value + delta;
}

export function snap(ms) {
  return Math.max(0, Math.round(ms / SNAP_MS) * SNAP_MS);
}

export function clipStart(clip) {
  return lowest(clip.start);
}

// Clips may not overlap at their shortest (the server's rule), so layout uses minimums.
export function clipEnd(clip) {
  return lowest(clip.start) + lowest(clip.duration);
}

export function clipLatestEnd(clip) {
  return highest(clip.start) + highest(clip.duration);
}

export function toRgb(color) {
  if (Array.isArray(color)) return color;
  if (typeof color === "string" && color.startsWith("#") && color.length === 7) {
    return [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
  }
  return MOOD_COLOURS[color] || [0, 0, 0];
}

export function toHex(rgb) {
  return `#${rgb.map((c) => Math.round(c).toString(16).padStart(2, "0")).join("")}`;
}

export function css(rgb) {
  return `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`;
}

export function colourName(color) {
  if (typeof color === "string" && !color.startsWith("#")) return color.replace(/_/g, " ");
  const hex = toHex(toRgb(color));
  const named = Object.entries(MOOD_COLOURS).find(([, rgb]) => toHex(rgb) === hex);
  return named ? named[0].replace(/_/g, " ") : hex;
}

function plain(value) {
  return isRange(value) ? `${value.min}–${value.max}` : `${value}`;
}

export function clipLabel(track, clip) {
  if (track === "motion") {
    switch (clip.type) {
      case "roll": return `Roll ${plain(clip.turn ?? 0)}°${clip.reverse ? " back" : ""}`;
      case "turn": return `Turn ${plain(clip.turn ?? 0)}°`;
      case "wiggle": return "Wiggle";
      default: return "Center head";
    }
  }
  const transition = clip.transition && clip.transition !== "none" ? ` ${clip.transition}` : "";
  if (track === "main") return `${colourName(clip.color)}${transition}`;
  return `Aim ${plain(clip.brightness)}${transition}`;
}

export function blankVariant() {
  return { motion: [], main: [], aim: [], mirror: false, repeats: [] };
}

export function blankMood(name = "new_mood") {
  return {
    schema: 1,
    name,
    description: "Describe when BB-8 should feel like this.",
    tags: [],
    floor_only: false,
    variants: [blankVariant()],
  };
}

// Fill in the optional keys so the editor can rely on them.
export function normalise(mood) {
  const result = clone(mood);
  result.tags = result.tags || [];
  result.floor_only = Boolean(result.floor_only);
  result.variants = result.variants.map((variant) => ({ ...blankVariant(), ...variant }));
  return result;
}

// Where a clip of this length fits, starting from `at`: the first gap at or after it.
export function freeStart(clips, at, duration, ignore = -1) {
  const others = clips.filter((_, i) => i !== ignore).sort((a, b) => clipStart(a) - clipStart(b));
  let start = Math.max(0, at);
  for (const other of others) {
    if (start + duration <= clipStart(other)) break;
    if (start < clipEnd(other)) start = clipEnd(other);
  }
  return start + duration <= MAX_MOOD_MS ? start : null;
}

// The room a clip has to move or grow in without touching its neighbours.
export function neighbours(clips, index) {
  const own = clips[index];
  let before = 0;
  let after = MAX_MOOD_MS;
  clips.forEach((clip, i) => {
    if (i === index) return;
    if (clipStart(clip) < clipStart(own)) before = Math.max(before, clipEnd(clip));
    else after = Math.min(after, clipStart(clip));
  });
  return { before, after };
}

export function moodEnd(variant) {
  let end = 0;
  for (const { key } of TRACKS) {
    for (const clip of variant[key]) end = Math.max(end, clipLatestEnd(clip));
  }
  return end;
}

// --- played time ---------------------------------------------------------------
// A repeat section plays several times in a row and pushes later clips along
// (moods/compile.py _unroll). The timeline draws that played time so it lasts as long as
// the preview; edits stay in the mood's own (source) time.

// Passes per section: as the preview played them, else the lowest count, rounded.
export function repeatPasses(variant, played) {
  return variant.repeats.map((section, index) => (Number.isInteger(played?.[index])
    ? played[index] : Math.max(1, Math.round(lowest(section.count)))));
}

// Where a clip starting at source time `ms` plays: once per pass inside a section.
export function playedTimes(variant, passes, ms) {
  let shift = 0;
  for (const [index, section] of variant.repeats.entries()) {
    const span = section.to - section.from;
    if (section.from <= ms && ms < section.to) {
      return Array.from({ length: passes[index] }, (_, pass) => ms + shift + pass * span);
    }
    if (section.to <= ms) shift += (passes[index] - 1) * span;
  }
  return [ms + shift];
}

// The source time under played time `ms`; a later pass maps to the same moment of the first.
export function sourceTime(variant, passes, ms) {
  let shift = 0;
  for (const [index, section] of variant.repeats.entries()) {
    const span = section.to - section.from;
    const start = section.from + shift;
    if (ms < start) break;
    if (ms < start + span * passes[index]) return section.from + ((ms - start) % span);
    shift += (passes[index] - 1) * span;
  }
  return ms - shift;
}

// Where each copy of a clip plays: as the preview placed it (random lengths push later
// clips on the same track along), else from repeats alone with every length at its shortest.
export function clipCopies(variant, passes, placements, track, index) {
  const own = (placements ?? []).filter((p) => p.track === track && p.clip === index)
    .sort((a, b) => a.start - b.start);
  if (own.length) return own.map(({ start, duration }) => ({ start, duration }));
  const clip = variant[track][index];
  return playedTimes(variant, passes, clipStart(clip))
    .map((start) => ({ start, duration: lowest(clip.duration) }));
}

// Room for every copy at the longest its random length allows.
export function playedEnd(variant, passes, placements = null) {
  let end = 0;
  for (const { key } of TRACKS) {
    variant[key].forEach((clip, index) => {
      for (const copy of clipCopies(variant, passes, placements, key, index)) {
        end = Math.max(end, copy.start + highest(clip.duration));
      }
    });
  }
  return end;
}

// The source time under played time `ms` on one track: undo the push from random lengths
// before it (measured from the copy that starts last at or before `ms`), then the repeats.
export function sourceTimeOnTrack(variant, passes, placements, track, ms) {
  let before = null;
  variant[track].forEach((clip, index) => {
    const unpushed = playedTimes(variant, passes, clipStart(clip));
    clipCopies(variant, passes, placements, track, index).forEach((copy, pass) => {
      if (copy.start <= ms && (!before || copy.start > before.copy.start)) {
        before = { copy, at: unpushed[pass] ?? unpushed.at(-1), shortest: lowest(clip.duration) };
      }
    });
  });
  if (!before) return sourceTime(variant, passes, ms);
  const into = ms - before.copy.start;
  const unpushed = into < before.copy.duration
    ? before.at + Math.min(into, before.shortest)
    : before.at + before.shortest + (into - before.copy.duration);
  return sourceTime(variant, passes, unpushed);
}

// --- links: a clip that starts after another ends ----------------------------------------
// A clip with `after` starts its `start` ms (the gap) after the clip with that `id` ends,
// on any track (moods/model.py). Layout works on a resolved copy where every start is the
// earliest the clip can start; edits go to the mood itself, so a moved linked clip keeps
// its link and changes its gap.

function clipsWithIds(variant) {
  const byId = new Map();
  for (const { key } of TRACKS) {
    variant[key].forEach((clip, index) => { if (clip.id) byId.set(clip.id, { key, index }); });
  }
  return byId;
}

// A copy with each linked clip at its anchor's shortest end plus its gap (`gap` keeps the
// gap). Links the server will refuse (missing, looping) are left at their gap.
export function resolveVariant(variant) {
  const resolved = clone(variant);
  const byId = clipsWithIds(variant);
  const state = new Map(); // "key:index" -> "busy" | "done"
  const resolve = (key, index) => {
    const name = `${key}:${index}`;
    const clip = resolved[key][index];
    if (!clip.after || state.get(name) === "done") return clip;
    const anchorAt = byId.get(clip.after);
    if (!anchorAt || state.get(name) === "busy") return clip;
    state.set(name, "busy");
    const anchor = resolve(anchorAt.key, anchorAt.index);
    const gap = variant[key][index].start;
    clip.gap = gap;
    clip.start = clipStart(anchor) + lowest(anchor.duration) + gap;
    state.set(name, "done");
    return clip;
  };
  for (const { key } of TRACKS) variant[key].forEach((_, index) => resolve(key, index));
  return resolved;
}

// Order every track of `variant` (in place) by when its clips play.
export function sortByPlay(variant) {
  const resolved = resolveVariant(variant);
  for (const { key } of TRACKS) {
    const at = new Map(variant[key].map((clip, index) => [clip, clipStart(resolved[key][index])]));
    variant[key].sort((a, b) => at.get(a) - at.get(b));
  }
  return variant;
}

// The earliest a clip may move to: a linked clip can't start before its anchor ends.
export function linkFloor(resolved, track, index) {
  const clip = resolved[track][index];
  return clip.after && clip.gap !== undefined ? clipStart(clip) - clip.gap : 0;
}

// Before a clip's id goes away, its followers stay where they are, unlinked.
export function unlinkFollowers(variant, id) {
  const resolved = resolveVariant(variant);
  for (const { key } of TRACKS) {
    variant[key].forEach((clip, index) => {
      if (clip.after !== id) return;
      clip.start = clipStart(resolved[key][index]);
      delete clip.after;
    });
  }
  return variant;
}

export function newClipId(variant, base) {
  const taken = clipsWithIds(variant);
  let n = 1;
  while (taken.has(`${base}_${n}`)) n += 1;
  return `${base}_${n}`;
}

// Every clip that starts after `track[index]`, directly or down a chain, as "key:index".
function followersOf(variant, track, index) {
  const followers = new Set();
  const grow = (id) => {
    for (const { key } of TRACKS) {
      variant[key].forEach((clip, i) => {
        const name = `${key}:${i}`;
        if (clip.after === id && !followers.has(name)) {
          followers.add(name);
          if (clip.id) grow(clip.id);
        }
      });
    }
  };
  const own = variant[track][index];
  if (own.id) grow(own.id);
  return followers;
}

// Where `track[index]` may move or grow, in a resolved variant (see resolveVariant). Its
// followers move with it, so they don't block it, and each needs room on its own track.
export function linkRoom(resolved, track, index) {
  const moving = followersOf(resolved, track, index);
  moving.add(`${track}:${index}`);
  const freeAfter = (key, i) => resolved[key].reduce((after, clip, j) =>
    moving.has(`${key}:${j}`) || clipStart(clip) < clipStart(resolved[key][i]) ? after
      : Math.min(after, clipStart(clip)), MAX_MOOD_MS);
  const own = resolved[track][index];
  let before = linkFloor(resolved, track, index);
  resolved[track].forEach((clip, j) => {
    if (!moving.has(`${track}:${j}`) && clipStart(clip) < clipStart(own)) {
      before = Math.max(before, clipEnd(clip));
    }
  });
  let after = freeAfter(track, index);
  for (const name of moving) {
    const [key, i] = name.split(":");
    after = Math.min(after, clipEnd(own) + freeAfter(key, Number(i)) - clipEnd(resolved[key][i]));
  }
  return { before, after };
}

// The clips `track[index]` may follow: any but itself and the clips that follow it.
export function anchorChoices(variant, track, index) {
  const followers = followersOf(variant, track, index);
  const choices = [];
  for (const { key } of TRACKS) {
    variant[key].forEach((clip, i) => {
      if ((key === track && i === index) || followers.has(`${key}:${i}`)) return;
      choices.push({ track: key, index: i, clip });
    });
  }
  return choices;
}

// Make `track[index]` start after `anchorTrack[anchorIndex]` ends, in place. It keeps its
// place where it can: the gap is how long after the anchor's shortest end it started.
export function linkClip(variant, track, index, anchorTrack, anchorIndex) {
  const resolved = resolveVariant(variant);
  const anchor = variant[anchorTrack][anchorIndex];
  if (!anchor.id) anchor.id = newClipId(variant, anchor.type);
  const anchorEnd = clipStart(resolved[anchorTrack][anchorIndex]) +
    lowest(resolved[anchorTrack][anchorIndex].duration);
  const clip = variant[track][index];
  clip.after = anchor.id;
  clip.start = Math.max(0, clipStart(resolved[track][index]) - anchorEnd);
  return variant;
}

// Give `track[index]` a fixed start again, where it starts now, in place. An anchor that
// nothing follows any more loses its id.
export function unlinkClip(variant, track, index) {
  const resolved = resolveVariant(variant);
  const clip = variant[track][index];
  const anchorId = clip.after;
  clip.start = clipStart(resolved[track][index]);
  delete clip.after;
  const stillFollowed = TRACKS.some(({ key }) => variant[key].some((c) => c.after === anchorId));
  if (!stillFollowed) {
    for (const { key } of TRACKS) {
      for (const c of variant[key]) if (c.id === anchorId) delete c.id;
    }
  }
  return variant;
}

// The first clip, in a resolved variant, that runs into the next clip on its track at
// their shortest lengths (as the model checks), or null.
export function firstOverlap(resolved) {
  for (const { key } of TRACKS) {
    const order = resolved[key].map((clip, index) => ({ clip, index }))
      .sort((a, b) => clipStart(a.clip) - clipStart(b.clip));
    for (let i = 1; i < order.length; i += 1) {
      if (clipEnd(order[i - 1].clip) > clipStart(order[i].clip)) {
        return { track: key, index: order[i - 1].index };
      }
    }
  }
  return null;
}
