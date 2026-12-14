// Timeline zoom, ruler and grab maths, kept free of the DOM so they can be tested.
// Scales are lane pixels per millisecond of mood time.

export const MIN_SCALE = 0.02; // a whole 60 s mood in 1200 px
export const MAX_SCALE = 4; // 50 ms is 200 px: room for the finest edits
export const EDGE_PX = 7;

// Ruler steps in real milliseconds, finest first.
const STEPS = [10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000];
const MIN_TICK_PX = 60;

export function clampScale(scale) {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale));
}

export function fitScale(endMs, roomPx) {
  return clampScale(roomPx / endMs);
}

// The scroll position that keeps the moment under the pointer still while zooming.
// pointerX is from the scroller's left edge; offset is where the lane starts in the content.
export function zoomScroll({ scrollLeft, pointerX, offset, from, to }) {
  const time = (scrollLeft + pointerX - offset) / from;
  return Math.max(0, offset + time * to - pointerX);
}

// Ruler marks in real seconds: movement scale stretches every mood millisecond by timeScale.
export function rulerTicks({ widthPx, scale, timeScale }) {
  const pxPerRealMs = scale / timeScale;
  const step = STEPS.find((ms) => ms * pxPerRealMs >= MIN_TICK_PX) ?? STEPS.at(-1);
  const ticks = [];
  for (let real = 0; real * pxPerRealMs < widthPx; real += step) {
    ticks.push({ x: real * pxPerRealMs, label: `${Number((real / 1000).toFixed(3))}s` });
  }
  return ticks;
}

// What grabbing a clip does. x is from the block's left edge; endPx is where its shortest
// length ends. A block too small for both handles always moves (resize it by zooming in,
// or with Shift and the arrow keys).
export function grabMode({ x, width, endPx }) {
  if (width < 3 * EDGE_PX) return "move";
  if (x < EDGE_PX) return "start";
  if (endPx - x < EDGE_PX) return "end";
  return "move";
}
