// The timeline: three tracks of clips you drag in from the palette, move and resize by
// their edges (snapping to 50 ms), with variant tabs, repeat sections and zoom.
// It never changes the mood it was given: every edit is sent up as a new copy.

import {
  MAX_MOOD_MS, MAX_VARIANTS, PALETTE, SNAP_MS, TRACKS, clipEnd, clipLabel,
  clipStart, clone, css, freeStart, highest, lowest, moodEnd,
  clipCopies, linkRoom, playedEnd, playedTimes, repeatPasses, resolveVariant, shifted, snap,
  sortByPlay, sourceTimeOnTrack, toRgb, unlinkFollowers,
} from "./mood.js";
import { clampScale, fitScale, grabMode, rulerTicks, zoomScroll } from "./zoom.js";

const LABEL_WIDTH = 96;
const ZOOM_STEP = 1.5; // the - and + buttons and keys
const WHEEL_ZOOM = 0.002; // per wheel delta unit: a mouse notch (100) zooms about 1.2x

const template = `
<style>
  * { box-sizing: border-box; }
  :host { display: block; border-top: 1px solid var(--divider-color);
          background: var(--card-background-color); }
  :host([hidden]) { display: none; }
  .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 12px; }
  .bar .spacer { flex: 1; }
  .tabs { display: flex; gap: 2px; }
  .tabs button[aria-selected="true"] { border-color: var(--primary-color);
                                       color: var(--primary-color); }
  button {
    font: inherit; color: inherit; background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 4px 10px; cursor: pointer;
  }
  button:disabled { opacity: 0.45; cursor: default; }
  label { display: inline-flex; gap: 6px; align-items: center; font-size: 13px; }
  .palette { display: flex; flex-wrap: wrap; gap: 6px; padding: 0 12px 8px; }
  .chip { cursor: grab; font-size: 13px; padding: 3px 10px; border-radius: 14px; }
  .chip[data-track="motion"] { border-color: var(--bb8-motion, #e8772e); }
  .chip[data-track="main"] { border-color: var(--secondary-text-color); }
  .chip[data-track="aim"] { border-color: var(--bb8-aim, #4a8fd9); }
  .scroller { overflow-x: auto; overflow-y: hidden; padding-bottom: 8px; position: relative; }
  .rows { position: relative; }
  .row { display: flex; height: 40px; }
  .row.ruler { height: 24px; }
  .row.repeats { height: 22px; }
  .name {
    position: sticky; left: 0; z-index: 2; flex: none; width: ${LABEL_WIDTH}px;
    display: flex; align-items: center; padding-left: 12px; font-size: 13px;
    background: var(--card-background-color); color: var(--secondary-text-color);
  }
  .lane { position: relative; flex: none; border-bottom: 1px solid var(--divider-color); }
  .row.ruler .lane { cursor: col-resize; border-bottom: none; touch-action: none; }
  .tick { position: absolute; top: 0; height: 100%; border-left: 1px solid var(--divider-color);
          font-size: 11px; padding-left: 3px; color: var(--secondary-text-color);
          font-variant-numeric: tabular-nums; }
  .lane.drop { background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.08); }
  .clip {
    position: absolute; top: 5px; height: 30px; min-width: 6px; padding: 0 8px;
    border-radius: 5px; border: 1px solid rgba(0, 0, 0, 0.25); overflow: hidden;
    font-size: 12px; line-height: 28px; white-space: nowrap; text-overflow: ellipsis;
    text-align: left; cursor: grab; touch-action: none; color: #fff;
  }
  .clip.motion { background: var(--bb8-motion, #e8772e); }
  .clip.aim { background: var(--bb8-aim, #4a8fd9); }
  .clip.selected { outline: 2px solid var(--primary-text-color); outline-offset: 1px; z-index: 1; }
  /* A random length's span, under its clip: the clip ends somewhere along it. */
  .range {
    position: absolute; top: 36px; height: 3px; pointer-events: none; border-radius: 2px;
    background: repeating-linear-gradient(90deg, var(--secondary-text-color) 0 3px, transparent 3px 6px);
  }
  .range.ghost { opacity: 0.4; }
  /* A link: from the anchor's end along to the follower's start (an elbow of two borders). */
  .link {
    position: absolute; z-index: 2; pointer-events: none; box-sizing: border-box;
    border-left: 2px dotted var(--primary-color); border-bottom: 2px dotted var(--primary-color);
  }
  .link.up { border-bottom: none; border-top: 2px dotted var(--primary-color); }
  .clip.edge-cursor { cursor: ew-resize; }
  .clip.ghost { opacity: 0.4; pointer-events: none; border-style: dashed; }
  .repeat .pass { position: absolute; top: 0; bottom: 0; border-left: 1px dashed var(--primary-color); }
  .repeat {
    position: absolute; top: 3px; height: 16px; border-radius: 8px; font-size: 11px;
    line-height: 14px; padding: 0 8px; cursor: pointer; text-align: left;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    border: 1px dashed var(--primary-color); color: var(--primary-color);
    background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.1);
  }
  .repeat.selected { border-style: solid; }
  .playhead { position: absolute; top: 0; bottom: 0; width: 2px; z-index: 3;
              background: var(--primary-color); pointer-events: none; }
  .hint { font-size: 12px; color: var(--secondary-text-color); padding: 0 12px 8px; }
</style>
<div class="bar">
  <div class="tabs" role="tablist" aria-label="Variants"></div>
  <button class="add-variant" type="button" title="Add a variant: one is picked at random each time">Add variant</button>
  <button class="remove-variant" type="button">Remove variant</button>
  <label><input type="checkbox" class="mirror"> Mirror turns at random</label>
  <button class="add-repeat" type="button" title="Repeat the selected clip's span (or the whole variant)">Add repeat</button>
  <span class="spacer"></span>
  <button class="zoom-out" type="button" aria-label="Zoom out">−</button>
  <button class="zoom-fit" type="button">Fit</button>
  <button class="zoom-in" type="button" aria-label="Zoom in">+</button>
</div>
<div class="palette" aria-label="Clips to add: drag onto a track, or click to add at the end"></div>
<div class="scroller"><div class="rows"></div></div>
<div class="hint">Ctrl + scroll or pinch to zoom (\\ fits). Drag the ruler to scrub, a clip to move it, an edge to resize. Arrow keys move the selected clip 50 ms (Shift resizes); Delete removes it. Faded clips are repeats: edit the first pass. Clips show this preview's random lengths (dotted: where they can end); Reshuffle draws again. A ↳ clip starts after the clip its dotted line comes from (set in Starts) and moves with it.</div>
`;

export class BB8Timeline extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = template;
    const $ = (selector) => this.shadowRoot.querySelector(selector);
    this._rows = $(".rows");
    this._scroller = $(".scroller");
    this._tabs = $(".tabs");
    this._mirror = $(".mirror");
    this._mood = null;
    this._variant = 0;
    this._selection = null;
    this._playhead = 0;
    this._zoomScale = 0.2; // lane px per mood ms
    this._wheel = null; // zoom gathered from wheel events until the next frame
    this._clipDrag = false;
    this._renderAfterDrag = false;
    this._played = null; // { variant, passes, scale } from the last preview
    this._dragging = null; // palette item being dragged in
    this._buildPalette($(".palette"));
    $(".add-variant").addEventListener("click", () => this._addVariant());
    $(".remove-variant").addEventListener("click", () => this._removeVariant());
    $(".add-repeat").addEventListener("click", () => this._addRepeat());
    this._mirror.addEventListener("change", () => this._edit((variant) => {
      variant.mirror = this._mirror.checked;
    }, "Mirror turns"));
    $(".zoom-in").addEventListener("click", () => this._zoomTo(this._zoomScale * ZOOM_STEP));
    $(".zoom-out").addEventListener("click", () => this._zoomTo(this._zoomScale / ZOOM_STEP));
    this._scroller.addEventListener("wheel", (event) => this._wheelZoom(event), { passive: false });
    this.shadowRoot.addEventListener("keydown", (event) => this._zoomKey(event));
    $(".zoom-fit").addEventListener("click", () => this._fit());
    this._removeVariantButton = $(".remove-variant");
    this._addVariantButton = $(".add-variant");
  }

  set mood(mood) {
    this._mood = mood;
    this._variant = Math.min(this._variant, mood ? mood.variants.length - 1 : 0);
    this._render();
  }

  set variant(index) {
    this._variant = index;
    this._render();
  }

  // Selecting only re-marks blocks: re-rendering would replace a clip mid-drag.
  set selection(selection) {
    this._selection = selection;
    this._markSelection();
  }

  _markSelection() {
    const selected = this._selection;
    for (const block of this.shadowRoot.querySelectorAll(".clip, .repeat")) {
      const index = Number(block.dataset.index);
      const on = block.classList.contains("repeat")
        ? selected?.type === "repeat" && selected.index === index
        : selected?.type === "clip" && selected.track === block.dataset.track &&
          selected.index === index;
      block.classList.toggle("selected", on);
    }
  }

  // What the last preview played: passes per repeat section and the BB-8's time stretch.
  // Re-renders only when the passes change, so a preview landing mid-drag keeps the drag.
  // `clips` says where each clip copy played and belongs to the `mood` object previewed;
  // an edited mood falls back to its shortest lengths until its own preview arrives.
  set played(played) {
    const key = (value) => JSON.stringify(value && { ...value, mood: undefined });
    const changed = key(played) !== key(this._played) || played?.mood !== this._played?.mood;
    this._played = played;
    // Redrawing replaces the clip being dragged, so a preview landing mid-drag waits.
    if (changed && this._clipDrag) this._renderAfterDrag = true;
    else if (changed) this._render();
    else this.playhead = this._playhead;
  }

  // The playhead and seeks are in the preview's time, which movement scale stretches.
  set playhead(ms) {
    this._playhead = ms;
    const line = this.shadowRoot.querySelector(".playhead");
    if (line) line.style.left = `${LABEL_WIDTH + this._toLane(ms)}px`;
  }

  _timeScale() { return this._played?.scale || 1; }

  _toLane(previewMs) { return (previewMs / this._timeScale()) * this._scale(); }

  _passes() {
    const played = this._played?.variant === this._variant ? this._played.passes : null;
    return repeatPasses(this._current(), played);
  }

  _placements() {
    const played = this._played;
    if (played?.variant !== this._variant || played.mood !== this._mood) return null;
    return played.clips ?? null;
  }

  _scale() { return this._zoomScale; }

  // Zoom keeping the moment at pointerX (from the scroller's left edge) still; the buttons
  // and keys keep the middle of the view still.
  _zoomTo(scale, pointerX = this._scroller.clientWidth / 2) {
    const to = clampScale(scale);
    if (to === this._zoomScale) return;
    const scrollLeft = zoomScroll({ scrollLeft: this._scroller.scrollLeft, pointerX,
      offset: LABEL_WIDTH, from: this._zoomScale, to });
    this._zoomScale = to;
    this._render();
    this._scroller.scrollLeft = scrollLeft;
  }

  // Ctrl or Cmd + wheel, and trackpad pinches (which browsers send as Ctrl + wheel), zoom.
  // Wheel events come faster than frames, so they are gathered and applied once a frame.
  _wheelZoom(event) {
    if (!(event.ctrlKey || event.metaKey) || !this._mood) return;
    event.preventDefault();
    const pointerX = event.clientX - this._scroller.getBoundingClientRect().left;
    const factor = Math.exp(-event.deltaY * WHEEL_ZOOM);
    if (this._wheel) {
      this._wheel.factor *= factor;
      this._wheel.pointerX = pointerX;
      return;
    }
    this._wheel = { factor, pointerX };
    requestAnimationFrame(() => {
      const { factor: total, pointerX: at } = this._wheel;
      this._wheel = null;
      this._zoomTo(this._zoomScale * total, at);
    });
  }

  _zoomKey(event) {
    if (!this._mood || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.target instanceof HTMLInputElement) return;
    const actions = {
      "+": () => this._zoomTo(this._zoomScale * ZOOM_STEP),
      "=": () => this._zoomTo(this._zoomScale * ZOOM_STEP),
      "-": () => this._zoomTo(this._zoomScale / ZOOM_STEP),
      "\\": () => this._fit(),
    };
    const action = actions[event.key];
    if (!action) return;
    event.preventDefault();
    action();
  }

  // Zoom so the whole variant fits (called when a mood is opened).
  fit() { this._fit(); }

  _fit() {
    const end = Math.max(1000,
      playedEnd(this._current(), this._passes(), this._placements()) + 300);
    const room = this._scroller.clientWidth - LABEL_WIDTH - 16;
    this._zoomScale = fitScale(end, room);
    this._render();
    this._scroller.scrollLeft = 0;
  }

  // The shown variant laid out: linked clips at their earliest start (see resolveVariant).
  // Read layout from here; edits go to the mood itself through _edit.
  _current() {
    const variant = this._mood.variants[this._variant];
    if (this._resolvedFor !== variant) {
      this._resolvedFor = variant;
      this._resolved = resolveVariant(variant);
    }
    return this._resolved;
  }

  // Where a clip may move or grow, with the clips linked to it carried along.
  _room(track, index) { return linkRoom(this._current(), track, index); }

  _send(name, detail) {
    this.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
  }

  // Apply `change` to a copy of the shown variant and send the new mood up. A clip
  // selection follows its clip through the re-sort (moving an anchor can reorder a track);
  // `change` may return a newly added clip to select instead.
  _edit(change, label, selection = this._selection) {
    const mood = clone(this._mood);
    const variant = mood.variants[this._variant];
    let picked = selection?.type === "clip" ? variant[selection.track][selection.index] : null;
    const result = change(variant, mood);
    if (result === false) return;
    if (result && typeof result === "object") picked = result;
    sortByPlay(variant);
    if (picked) {
      const index = variant[selection.track].indexOf(picked);
      selection = index < 0 ? null : { ...selection, index };
    }
    this._send("edit", { mood, label, selection });
  }

  _buildPalette(container) {
    for (const [index, item] of PALETTE.entries()) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "chip";
      chip.draggable = true;
      chip.dataset.track = item.track;
      chip.textContent = item.label;
      chip.title = `${TRACKS.find((t) => t.key === item.track).label}: drag onto the track`;
      chip.addEventListener("dragstart", (event) => {
        this._dragging = item;
        event.dataTransfer.setData("text/plain", String(index));
        event.dataTransfer.effectAllowed = "copy";
      });
      chip.addEventListener("dragend", () => { this._dragging = null; });
      chip.addEventListener("click", () => {
        const clips = this._current()[item.track];
        const end = clips.reduce((latest, clip) => Math.max(latest, clipEnd(clip)), 0);
        this._insert(item, end);
      });
      container.append(chip);
    }
  }

  _insert(item, at) {
    const clips = this._current()[item.track];
    const start = freeStart(clips, snap(at), item.clip.duration);
    if (start === null) {
      this._send("notice", { message: `No room for that clip: a mood ends by ${MAX_MOOD_MS / 1000} s.` });
      return;
    }
    const clip = { start, ...clone(item.clip) };
    this._edit((variant) => {
      variant[item.track].push(clip);
      return clip;
    }, `Add ${item.label.toLowerCase()}`, { type: "clip", track: item.track, index: -1 });
  }

  _addVariant() {
    if (this._mood.variants.length >= MAX_VARIANTS) return;
    const index = this._mood.variants.length;
    const mood = clone(this._mood);
    // Start from a copy (variants are variations): the stored clips, links and all.
    mood.variants.push(clone(this._mood.variants[this._variant]));
    this._variant = index;
    this._send("edit", { mood, label: "Add variant", selection: null });
    this._send("variant", { index });
  }

  _removeVariant() {
    if (this._mood.variants.length <= 1) return;
    const mood = clone(this._mood);
    mood.variants.splice(this._variant, 1);
    this._variant = Math.max(0, this._variant - 1);
    this._send("edit", { mood, label: "Remove variant", selection: null });
    this._send("variant", { index: this._variant });
  }

  _addRepeat() {
    const variant = this._current();
    const selection = this._selection;
    let from = 0;
    let to = moodEnd(variant);
    if (selection?.type === "clip") {
      const clip = variant[selection.track][selection.index];
      from = clipStart(clip);
      to = clipEnd(clip);
    }
    if (to <= from) {
      this._send("notice", { message: "Add some clips first: a repeat section needs a span to repeat." });
      return;
    }
    const index = variant.repeats.length;
    this._edit((v) => { v.repeats.push({ from, to, count: 2, mirror: false }); }, "Add repeat",
      { type: "repeat", index });
  }

  _render() {
    if (!this._mood) {
      this._rows.replaceChildren();
      return;
    }
    const variant = this._current();
    const hadFocus = this.shadowRoot.activeElement?.classList.contains("clip");
    this._mirror.checked = Boolean(variant.mirror);
    this._removeVariantButton.disabled = this._mood.variants.length <= 1;
    this._addVariantButton.disabled = this._mood.variants.length >= MAX_VARIANTS;
    this._tabs.replaceChildren(...this._mood.variants.map((_, index) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.role = "tab";
      tab.textContent = `Variant ${index + 1}`;
      tab.setAttribute("aria-selected", String(index === this._variant));
      tab.addEventListener("click", () => this._send("variant", { index }));
      return tab;
    }));
    const scale = this._scale();
    const passes = this._passes();
    const placements = this._placements();
    const end = playedEnd(variant, passes, placements);
    const width = Math.ceil((Math.max(5000, end + 2000)) * scale);
    const rows = [this._ruler(width, scale), this._repeatRow(variant, passes, width, scale)];
    for (const { key, label } of TRACKS) {
      rows.push(this._track(key, label, variant, passes, placements, width, scale));
    }
    const playhead = document.createElement("div");
    playhead.className = "playhead";
    playhead.style.left = `${LABEL_WIDTH + this._toLane(this._playhead)}px`;
    this._rows.style.width = `${LABEL_WIDTH + width}px`;
    this._rows.replaceChildren(...rows, playhead);
    this._rows.append(...this._linkLines(variant, passes, placements, scale));
    this._markSelection();
    if (hadFocus) this.shadowRoot.querySelector(".clip.selected")?.focus();
  }

  _row(className, name, width) {
    const row = document.createElement("div");
    row.className = `row ${className}`;
    const label = document.createElement("div");
    label.className = "name";
    label.textContent = name;
    const lane = document.createElement("div");
    lane.className = "lane";
    lane.style.width = `${width}px`;
    row.append(label, lane);
    return [row, lane];
  }

  _ruler(width, scale) {
    const [row, lane] = this._row("ruler", "", width);
    // Marks are in real seconds, so they agree with the preview however slow movement
    // scale makes BB-8; the lane itself stays in mood time.
    for (const { x, label } of rulerTicks({ widthPx: width, scale, timeScale: this._timeScale() })) {
      const tick = document.createElement("span");
      tick.className = "tick";
      tick.style.left = `${x}px`;
      tick.textContent = label;
      lane.append(tick);
    }
    // Press and drag along the ruler to scrub the preview.
    lane.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      lane.setPointerCapture(event.pointerId);
      const seek = (moved) => {
        const ms = (moved.clientX - lane.getBoundingClientRect().left) / scale;
        this._send("seek", { time: Math.max(0, snap(ms * this._timeScale())) });
      };
      const up = () => {
        lane.removeEventListener("pointermove", seek);
        lane.removeEventListener("pointerup", up);
        lane.removeEventListener("pointercancel", up);
      };
      seek(event);
      lane.addEventListener("pointermove", seek);
      lane.addEventListener("pointerup", up);
      lane.addEventListener("pointercancel", up);
    });
    return row;
  }

  // Each band spans every pass it plays, with a divider where each pass starts.
  _repeatRow(variant, passes, width, scale) {
    const [row, lane] = this._row("repeats", "Repeats", width);
    variant.repeats.forEach((section, index) => {
      const block = document.createElement("button");
      block.type = "button";
      block.className = "repeat";
      block.dataset.index = String(index);
      const span = (section.to - section.from) * scale;
      block.style.left = `${playedTimes(variant, passes, section.from)[0] * scale}px`;
      block.style.width = `${Math.max(12, span * passes[index])}px`;
      const count = typeof section.count === "object"
        ? `${section.count.min}–${section.count.max}` : section.count;
      block.textContent = `× ${count}${section.mirror ? " either way" : ""}`;
      block.title = `Plays ${passes[index]} time${passes[index] === 1 ? "" : "s"} in this preview`;
      for (let pass = 1; pass < passes[index]; pass += 1) {
        const divider = document.createElement("span");
        divider.className = "pass";
        divider.style.left = `${pass * span}px`;
        block.append(divider);
      }
      block.addEventListener("click", () => this._send("select", { type: "repeat", index }));
      lane.append(block);
    });
    return row;
  }

  _track(key, label, variant, passes, placements, width, scale) {
    const [row, lane] = this._row(key, label, width);
    lane.dataset.track = key;
    lane.addEventListener("dragover", (event) => {
      if (this._dragging?.track !== key) return;
      event.preventDefault();
      lane.classList.add("drop");
    });
    lane.addEventListener("dragleave", () => lane.classList.remove("drop"));
    lane.addEventListener("drop", (event) => {
      lane.classList.remove("drop");
      if (this._dragging?.track !== key) return;
      event.preventDefault();
      const ms = (event.clientX - lane.getBoundingClientRect().left) / scale;
      this._insert(this._dragging, sourceTimeOnTrack(variant, passes, placements, key, ms));
      this._dragging = null;
    });
    lane.addEventListener("pointerdown", (event) => {
      if (event.target === lane) this._send("select", null);
    });
    let previous = [0, 0, 0];
    variant[key].forEach((clip, index) => {
      const [first, ...later] = clipCopies(variant, passes, placements, key, index);
      lane.append(this._clip(key, clip, index, scale, previous, first));
      const firstRange = this._lengthRange(clip, first, scale);
      if (firstRange) lane.append(firstRange);
      for (const copy of later) {
        const ghost = this._clipBlock(key, clip, scale, previous, copy);
        ghost.classList.add("ghost");
        ghost.tabIndex = -1;
        ghost.setAttribute("aria-hidden", "true");
        lane.append(ghost);
        const range = this._lengthRange(clip, copy, scale);
        if (range) lane.append(Object.assign(range, { className: "range ghost" }));
      }
      if (key === "main") previous = toRgb(clip.color);
    });
    return row;
  }

  _clip(track, clip, index, scale, previousRgb, copy) {
    const block = this._clipBlock(track, clip, scale, previousRgb, copy);
    block.dataset.track = track;
    block.dataset.index = String(index);
    this._dragBehaviour(block, track, index, scale, copy);
    block.addEventListener("keydown", (event) => this._key(event, track, index));
    return block;
  }

  // An elbow from each anchor's end down (or up) to the start of the clip that follows it,
  // drawn for the first pass. Rows are already in place, so their offsets are known.
  _linkLines(variant, passes, placements, scale) {
    const rowOf = Object.fromEntries(TRACKS.map(({ key }) => [key,
      this._rows.querySelector(`.row.${key}`)]));
    const ids = new Map();
    for (const { key } of TRACKS) {
      variant[key].forEach((clip, index) => { if (clip.id) ids.set(clip.id, { key, index }); });
    }
    const lines = [];
    for (const { key } of TRACKS) {
      variant[key].forEach((clip, index) => {
        const anchorAt = clip.after && ids.get(clip.after);
        if (!anchorAt) return;
        const [anchor] = clipCopies(variant, passes, placements, anchorAt.key, anchorAt.index);
        const [follower] = clipCopies(variant, passes, placements, key, index);
        const from = rowOf[anchorAt.key];
        const to = rowOf[key];
        const x1 = LABEL_WIDTH + (anchor.start + anchor.duration) * scale;
        const x2 = LABEL_WIDTH + follower.start * scale;
        const y1 = from.offsetTop + from.offsetHeight - 6;
        const y2 = to.offsetTop + to.offsetHeight / 2;
        const line = document.createElement("div");
        line.className = "link";
        line.title = `Starts ${clip.gap ?? 0} ms after "${clip.after}" ends`;
        Object.assign(line.style, {
          left: `${Math.min(x1, x2)}px`, width: `${Math.max(2, Math.abs(x2 - x1))}px`,
          top: `${Math.min(y1, y2)}px`, height: `${Math.max(2, Math.abs(y2 - y1))}px`,
        });
        line.classList.toggle("up", y2 < y1);
        lines.push(line);
      });
    }
    return lines;
  }

  // One copy of a clip where it played, as long as it lasted this run.
  _clipBlock(track, clip, scale, previousRgb, copy) {
    const block = document.createElement("button");
    block.type = "button";
    block.className = `clip ${track}`;
    const start = clipStart(clip);
    const longest = highest(clip.duration);
    block.style.left = `${copy.start * scale}px`;
    block.style.width = `${Math.max(6, copy.duration * scale)}px`;
    block.textContent = `${clip.after ? "↳ " : ""}${clipLabel(track, clip)}`;
    const range = longest !== lowest(clip.duration) ? `–${longest}` : "";
    const when = clip.after ? `starts ${clip.gap ?? 0} ms after "${clip.after}" ends`
      : `starts at ${start} ms in the mood`;
    block.title = `${clipLabel(track, clip)}: ${when}, lasts ` +
      `${lowest(clip.duration)}${range} ms${range ? ` (${copy.duration} ms this time)` : ""}`;
    if (track === "main") this._paintMain(block, clip, previousRgb);
    if (track === "aim") block.style.opacity = String(0.45 + 0.55 * (lowest(clip.brightness) / 255));
    return block;
  }

  // Where a random-length clip could end: from its shortest to its longest length.
  _lengthRange(clip, copy, scale) {
    const shortest = lowest(clip.duration);
    const longest = highest(clip.duration);
    if (longest === shortest) return null;
    const range = document.createElement("span");
    range.className = "range";
    range.style.left = `${(copy.start + shortest) * scale}px`;
    range.style.width = `${(longest - shortest) * scale}px`;
    range.title = `Ends somewhere here: lasts ${shortest}–${longest} ms`;
    return range;
  }

  // Main-light clips show their light: fades as gradients, flashes and pulses as stripes.
  _paintMain(block, clip, previousRgb) {
    const to = css(toRgb(clip.color));
    const count = Math.max(1, Math.round(lowest(clip.count ?? 1)));
    const stops = [];
    switch (clip.transition) {
      case "fade":
        block.style.background = `linear-gradient(to right, ${css(previousRgb)}, ${to})`;
        break;
      case "crossfade":
        block.style.background = `linear-gradient(to right, ${css(toRgb(clip.from_color ?? [0, 0, 0]))}, ${to})`;
        break;
      case "flash":
        for (let i = 0; i < count; i += 1) {
          const a = (100 * i) / count;
          const b = (100 * (i + 0.5)) / count;
          const c = (100 * (i + 1)) / count;
          stops.push(`${to} ${a}%`, `${to} ${b}%`, `#000 ${b}%`, `#000 ${c}%`);
        }
        block.style.background = `linear-gradient(to right, ${stops.join(", ")})`;
        break;
      case "pulse":
        for (let i = 0; i < count; i += 1) {
          stops.push(`#000 ${(100 * i) / count}%`, `${to} ${(100 * (i + 0.5)) / count}%`,
            `#000 ${(100 * (i + 1)) / count}%`);
        }
        block.style.background = `linear-gradient(to right, ${stops.join(", ")})`;
        break;
      default:
        block.style.background = to;
    }
    // Gradients run from dark to light, so one text colour must read on both.
    block.style.color = "#fff";
    block.style.textShadow = "0 0 3px #000, 0 1px 2px #000";
  }

  _dragBehaviour(block, track, index, scale, { start: at, duration: drawn }) {
    const edgeAt = (event) => {
      const box = block.getBoundingClientRect();
      return grabMode({ x: event.clientX - box.left, width: box.width, endPx: drawn * scale });
    };
    block.addEventListener("pointermove", (event) => {
      if (!block.hasPointerCapture(event.pointerId)) {
        block.classList.toggle("edge-cursor", edgeAt(event) !== "move");
      }
    });
    block.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      block.focus();
      const clips = this._current()[track];
      const clip = clips[index];
      const mode = edgeAt(event);
      const room = this._room(track, index);
      const start = clipStart(clip);
      const duration = lowest(clip.duration);
      const originX = event.clientX;
      let delta = 0;
      block.setPointerCapture(event.pointerId);
      this._clipDrag = true;
      this._send("select", { type: "clip", track, index });
      const move = (moveEvent) => {
        const ms = snap(Math.abs((moveEvent.clientX - originX) / scale)) *
          Math.sign(moveEvent.clientX - originX);
        if (mode === "move") {
          delta = Math.max(room.before - start, Math.min(room.after - start - duration, ms));
          block.style.left = `${(at + delta) * scale}px`;
        } else if (mode === "end") {
          delta = Math.max(-duration, Math.min(room.after - start - duration, ms));
          block.style.width = `${Math.max(6, (drawn + delta) * scale)}px`;
        } else {
          delta = Math.max(room.before - start, Math.min(duration, ms));
          block.style.left = `${(at + delta) * scale}px`;
          block.style.width = `${Math.max(6, (drawn - delta) * scale)}px`;
        }
      };
      const up = () => {
        block.removeEventListener("pointermove", move);
        block.removeEventListener("pointerup", up);
        block.removeEventListener("pointercancel", up);
        this._clipDrag = false;
        const waiting = this._renderAfterDrag;
        this._renderAfterDrag = false;
        if (delta !== 0) this._apply(track, index, mode, delta);
        else if (waiting) this._render();
      };
      block.addEventListener("pointermove", move);
      block.addEventListener("pointerup", up);
      block.addEventListener("pointercancel", up);
    });
  }

  _apply(track, index, mode, delta) {
    const labels = { move: "Move clip", end: "Resize clip", start: "Resize clip" };
    // Clips can't pass each other, so a moved clip keeps its index.
    this._edit((variant) => {
      const clip = variant[track][index];
      if (mode !== "end") clip.start = shifted(clip.start, delta);
      if (mode === "end") clip.duration = shifted(clip.duration, delta);
      if (mode === "start") clip.duration = shifted(clip.duration, -delta);
    }, labels[mode], { type: "clip", track, index });
  }

  _key(event, track, index) {
    const clips = this._current()[track];
    const clip = clips[index];
    const room = this._room(track, index);
    const step = event.key === "ArrowRight" ? SNAP_MS : event.key === "ArrowLeft" ? -SNAP_MS : 0;
    if (event.key === "Delete" || event.key === "Backspace") {
      event.preventDefault();
      this._edit((variant) => {
        if (variant[track][index].id) unlinkFollowers(variant, variant[track][index].id);
        variant[track].splice(index, 1);
      }, "Remove clip", null);
      return;
    }
    if (!step) return;
    event.preventDefault();
    if (event.shiftKey) {
      const duration = lowest(clip.duration) + step;
      if (duration < 0 || clipStart(clip) + duration > room.after) return;
      this._edit((variant) => {
        const target = variant[track][index];
        target.duration = shifted(target.duration, step);
      }, "Resize clip");
    } else {
      const start = clipStart(clip) + step;
      if (start < room.before || start + lowest(clip.duration) > room.after) return;
      // A linked clip's own start is its gap, so the step applies to that.
      this._edit((variant) => {
        const target = variant[track][index];
        target.start = shifted(target.start, step);
      }, "Move clip");
    }
  }
}

if (!customElements.get("bb8-timeline")) customElements.define("bb8-timeline", BB8Timeline);
