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
