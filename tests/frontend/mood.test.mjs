// The timeline's repeat maths must place clips where moods/compile.py's _unroll plays them.
// Run by tests/test_frontend.py with Node's built-in test runner.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  playedEnd, playedTimes, repeatPasses, sourceTime,
} from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

const clip = (start, duration) => ({ start, duration, type: "turn", turn: 10 });

// A section 1000–2000 played 3 times, a clip before it, two inside and one after.
const variant = {
  motion: [clip(0, 500), clip(1000, 400), clip(1500, 500), clip(2500, 300)],
  main: [],
  aim: [],
  repeats: [{ from: 1000, to: 2000, count: 3 }],
};

test("passes come from the preview when it reports them", () => {
  assert.deepEqual(repeatPasses(variant, [4]), [4]);
});

test("passes fall back to the lowest count before a preview arrives", () => {
  const ranged = { ...variant, repeats: [{ from: 1000, to: 2000, count: { min: 2.4, max: 5 } }] };
  assert.deepEqual(repeatPasses(ranged, null), [2]);
});

test("a clip before every section plays once, where it is", () => {
  assert.deepEqual(playedTimes(variant, [3], 0), [0]);
});

test("a clip inside a section plays once per pass", () => {
  assert.deepEqual(playedTimes(variant, [3], 1500), [1500, 2500, 3500]);
});

test("a clip after a section moves by the passes it added", () => {
  assert.deepEqual(playedTimes(variant, [3], 2500), [4500]);
});

test("each section's extra passes push the next section along", () => {
  const two = { ...variant, repeats: [{ from: 0, to: 500, count: 2 }, { from: 1000, to: 2000, count: 2 }] };
  assert.deepEqual(playedTimes(two, [2, 2], 1000), [1500, 2500]);
});

test("the played mood ends after its last pass", () => {
  assert.equal(playedEnd(variant, [3]), 4800);
  assert.equal(playedEnd({ ...variant, motion: variant.motion.slice(0, 3) }, [3]), 4000);
});

test("a time in a later pass maps back to the same moment of the first", () => {
  assert.equal(sourceTime(variant, [3], 3600), 1600);
});

test("a time after a section maps back past the added passes", () => {
  assert.equal(sourceTime(variant, [3], 4600), 2600);
});

test("a time before every section is unchanged", () => {
  assert.equal(sourceTime(variant, [3], 400), 400);
});

test("mapping round-trips for every clip's first pass", () => {
  for (const { start } of variant.motion) {
    assert.equal(sourceTime(variant, [3], playedTimes(variant, [3], start)[0]), start);
  }
});

// --- clips as the preview placed them --------------------------------------------

import { clipCopies, sourceTimeOnTrack } from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

// A random 200–600 ms turn, then a 100 ms turn at 300 ms; this run drew 500 ms.
const random = {
  motion: [{ start: 0, duration: { min: 200, max: 600 }, type: "turn", turn: 10 },
    clip(300, 100)],
  main: [], aim: [], repeats: [],
};
const placed = [
  { track: "motion", clip: 0, start: 0, duration: 500 },
  { track: "motion", clip: 1, start: 600, duration: 100 },
];

test("clips are drawn where the preview played them", () => {
  assert.deepEqual(clipCopies(random, [], placed, "motion", 1), [{ start: 600, duration: 100 }]);
});

test("before a preview, clips sit where their shortest lengths put them", () => {
  assert.deepEqual(clipCopies(random, [], null, "motion", 1), [{ start: 300, duration: 100 }]);
  assert.deepEqual(clipCopies(variant, [3], null, "motion", 1).map((c) => c.start),
    [1000, 2000, 3000]);
});

test("the played end leaves room for the longest a random clip can be", () => {
  assert.equal(playedEnd(random, [], placed), 700);
  assert.equal(playedEnd({ ...random, motion: random.motion.slice(0, 1) }, [], placed), 600);
});

test("a drop after a long random clip lands in the gap it pushed along", () => {
  // 650 ms is 50 ms into the pushed turn, which starts at 300 ms in the mood.
  assert.equal(sourceTimeOnTrack(random, [], placed, "motion", 650), 350);
  // 450 ms is inside the drawn turn but past its shortest length: its end in the mood.
  assert.equal(sourceTimeOnTrack(random, [], placed, "motion", 450), 200);
});

test("without a preview, a drop maps through repeats alone", () => {
  for (const t of [400, 1600, 3600, 4600]) {
    assert.equal(sourceTimeOnTrack(variant, [3], null, "motion", t), sourceTime(variant, [3], t));
  }
});

// --- links: a clip that starts after another ends ----------------------------------

import {
  anchorChoices, linkFloor, newClipId, resolveVariant, sortByPlay, unlinkFollowers,
} from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

const links = () => ({
  motion: [{ id: "spin", start: 0, duration: { min: 400, max: 800 }, type: "roll", turn: 0,
    speed: 0.5 }],
  main: [{ after: "spin", start: 100, duration: 300, type: "color", color: "green" },
    { start: 200, duration: 100, type: "color", color: "red" }],
  aim: [{ after: "glow", start: 0, duration: 100, type: "level", brightness: 255 }],
  repeats: [],
});

test("a linked clip is laid out after its anchor's shortest end, plus its gap", () => {
  const resolved = resolveVariant(links());
  assert.equal(resolved.main[0].start, 500);
  assert.equal(resolved.main[0].gap, 100);
});

test("a link to a missing clip is left where its gap puts it, for the server to explain", () => {
  assert.equal(resolveVariant(links()).aim[0].start, 0);
});

test("the mood itself is never changed by laying it out", () => {
  const variant = links();
  resolveVariant(variant);
  assert.equal(variant.main[0].start, 100);
});

test("clips are kept in the order they play, links included", () => {
  const variant = links();
  sortByPlay(variant);
  assert.deepEqual(variant.main.map((c) => c.color), ["red", "green"]);
});

test("a linked clip can't move before its anchor ends", () => {
  assert.equal(linkFloor(resolveVariant(links()), "main", 0), 400);
  assert.equal(linkFloor(resolveVariant(links()), "main", 1), 0);
});

test("removing an anchor leaves its followers where they were", () => {
  const variant = links();
  unlinkFollowers(variant, "spin");
  assert.deepEqual([variant.main[0].start, "after" in variant.main[0]], [500, false]);
});

test("new ids are short, readable and unused", () => {
  assert.equal(newClipId(links(), "roll"), "roll_1");
  const taken = links();
  taken.main[1].id = "roll_1";
  assert.equal(newClipId(taken, "roll"), "roll_2");
});

test("a clip can follow any other clip except itself and those that follow it", () => {
  const variant = links();
  const names = (track, index) => anchorChoices(variant, track, index).map((c) => `${c.track}:${c.index}`);
  assert.deepEqual(names("main", 1), ["motion:0", "main:0", "aim:0"]);
  assert.deepEqual(names("motion", 0), ["main:1", "aim:0"]); // main:0 follows it
});

// --- how far a clip may move once links carry other clips with it --------------------

import { linkRoom } from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

const chain = () => ({
  motion: [{ id: "spin", start: 0, duration: 400, type: "turn", turn: 90 },
    { start: 1000, duration: 200, type: "turn", turn: 90 }],
  main: [{ after: "spin", start: 100, duration: 300, type: "color", color: "green" },
    { start: 1200, duration: 100, type: "color", color: "red" }],
  aim: [],
  repeats: [],
});

test("an anchor may move only as far as its follower has room", () => {
  // The green follower ends at 800 and red starts at 1200: 400 ms of slack, though motion
  // itself has room up to 1000.
  assert.deepEqual(linkRoom(resolveVariant(chain()), "motion", 0), { before: 0, after: 800 });
});

test("a follower on its anchor's own track doesn't block the anchor", () => {
  const variant = chain();
  variant.motion.splice(1, 0, { after: "spin", start: 0, duration: 200, type: "turn", turn: 9 });
  variant.main = [];
  // spin 0–400, its follower 400–600, then 1000: spin can end as late as 800.
  assert.deepEqual(linkRoom(resolveVariant(variant), "motion", 0), { before: 0, after: 800 });
});

test("a follower can't move before its anchor ends", () => {
  assert.deepEqual(linkRoom(resolveVariant(chain()), "main", 0), { before: 400, after: 1200 });
});

test("an unlinked clip keeps its plain neighbours", () => {
  assert.deepEqual(linkRoom(resolveVariant(chain()), "main", 1), { before: 800, after: 60000 });
});

// --- linking and unlinking from the inspector -------------------------------------------

import { linkClip, unlinkClip } from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

test("linking keeps the clip where it is, as a gap after its anchor", () => {
  const variant = chain();
  linkClip(variant, "main", 1, "motion", 1); // red at 1200 after the turn ending at 1200
  assert.deepEqual([variant.motion[1].id, variant.main[1].after, variant.main[1].start],
    ["turn_1", "turn_1", 0]);
});

test("linking to a clip that already has an id reuses it", () => {
  const variant = chain();
  linkClip(variant, "main", 1, "motion", 0);
  assert.deepEqual([variant.motion[0].id, variant.main[1].after, variant.main[1].start],
    ["spin", "spin", 800]);
});

test("a clip that started before its new anchor ends starts straight after it", () => {
  const variant = chain();
  variant.aim.push({ start: 100, duration: 100, type: "level", brightness: 255 });
  linkClip(variant, "aim", 0, "motion", 0);
  assert.equal(variant.aim[0].start, 0);
});

test("unlinking pins the clip at the time it started", () => {
  const variant = chain();
  unlinkClip(variant, "main", 0);
  assert.deepEqual([variant.main[0].start, "after" in variant.main[0]], [500, false]);
});

test("unlinking drops an anchor id nothing follows any more", () => {
  const variant = chain();
  unlinkClip(variant, "main", 0);
  assert.equal("id" in variant.motion[0], false);
});

import { firstOverlap } from "../../custom_components/sphero_bb8_ble/frontend/mood.js";

test("clips that don't touch have no overlap", () => {
  assert.equal(firstOverlap(resolveVariant(chain())), null);
});

test("a link that pushes a clip onto the next one is an overlap on that track", () => {
  const variant = chain();
  variant.main[0].start = 500; // green now 900–1200, then red starts at 1200: still fine
  assert.equal(firstOverlap(resolveVariant(variant)), null);
  variant.main[0].start = 600; // green 1000–1300 runs into red at 1200
  assert.deepEqual(firstOverlap(resolveVariant(variant)), { track: "main", index: 0 });
});
