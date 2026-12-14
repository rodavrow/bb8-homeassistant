// Timeline zoom, ruler and grab maths. Run by tests/test_frontend.py with Node's test runner.

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  MAX_SCALE, MIN_SCALE, clampScale, fitScale, grabMode, rulerTicks, zoomScroll,
} from "../../custom_components/sphero_bb8_ble/frontend/zoom.js";

test("zoom stays between its limits", () => {
  assert.equal(clampScale(100), MAX_SCALE);
  assert.equal(clampScale(0), MIN_SCALE);
  assert.equal(clampScale(0.3), 0.3);
});

test("fit shows the whole mood in the room there is", () => {
  assert.equal(fitScale(10000, 800), 0.08);
});

test("fit never zooms past the limits", () => {
  assert.equal(fitScale(10, 800), MAX_SCALE);
});

test("zooming keeps the moment under the pointer still", () => {
  // Lane starts 96 px into the scrolled content; the pointer is 296 px into the view.
  // Before: 200 px into the lane at 0.1 px/ms is 2000 ms. After, at 0.2, 2000 ms is 400 px in.
  const scrollLeft = zoomScroll({ scrollLeft: 0, pointerX: 296, offset: 96, from: 0.1, to: 0.2 });
  assert.equal(scrollLeft, 200);
  assert.equal((scrollLeft + 296 - 96) / 0.2, 2000);
});

test("zooming out at the start never scrolls before zero", () => {
  assert.equal(zoomScroll({ scrollLeft: 0, pointerX: 296, offset: 96, from: 0.2, to: 0.1 }), 0);
});

test("ruler marks are at least 60 px apart and land on round times", () => {
  const ticks = rulerTicks({ widthPx: 1000, scale: 0.1, timeScale: 1 });
  assert.deepEqual(ticks.slice(0, 3).map((t) => [t.x, t.label]), [[0, "0s"], [100, "1s"], [200, "2s"]]);
});

test("zoomed in, the ruler shows fractions of a second", () => {
  const ticks = rulerTicks({ widthPx: 1000, scale: 2, timeScale: 1 });
  assert.deepEqual(ticks.slice(0, 3).map((t) => [t.x, t.label]), [[0, "0s"], [100, "0.05s"], [200, "0.1s"]]);
});

test("the ruler shows real seconds when movement scale slows the mood", () => {
  // At movement scale 2 a mood second takes two real seconds: 2 s sits where 1 s would.
  const ticks = rulerTicks({ widthPx: 1000, scale: 0.1, timeScale: 2 });
  assert.deepEqual(ticks.slice(0, 2).map((t) => [t.x, t.label]), [[0, "0s"], [100, "2s"]]);
});

test("a wide clip resizes from either edge and moves from the middle", () => {
  assert.equal(grabMode({ x: 3, width: 200, endPx: 200 }), "start");
  assert.equal(grabMode({ x: 197, width: 200, endPx: 200 }), "end");
  assert.equal(grabMode({ x: 100, width: 200, endPx: 200 }), "move");
});

test("regression: a small clip moves wherever it is grabbed", () => {
  // A zero-length colour change is drawn 18 px wide; grabbing it used to resize it.
  for (const x of [1, 9, 17]) assert.equal(grabMode({ x, width: 18, endPx: 0 }), "move");
});
