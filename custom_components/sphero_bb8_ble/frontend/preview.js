// The virtual BB-8: a top-down floor with the path, the ball lit by its main LED and the
// aim light at its back. It only draws what the server's preview returns, so it always
// matches what the real player would send.

import { css } from "./mood.js";

const BALL_RADIUS_CM = 3.65; // BB-8's body is about 7.3 cm across
const MODES = [
  ["table_top", "Table top"],
  ["floor", "Floor"],
  ["lights_only", "Lights only"],
];
const INTENSITIES = [
  ["subtle", "Subtle"],
  ["normal", "Normal"],
  ["big", "Big"],
];

const template = `
<style>
  * { box-sizing: border-box; }
  :host { display: flex; flex-direction: column; min-height: 0; padding: 12px; gap: 8px; }
  .stage {
    position: relative;
    flex: 1;
    min-height: 200px;
    border-radius: 6px;
    overflow: hidden;
    background: var(--secondary-background-color, #f2f2f2);
  }
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
  .message {
    position: absolute; left: 12px; right: 12px; bottom: 12px;
    padding: 8px 10px; border-radius: 6px; font-size: 13px;
    background: var(--card-background-color); border-left: 4px solid var(--warning-color);
  }
  .message.error { border-left-color: var(--error-color); }
  .message:empty { display: none; }
  .controls, .options { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .scrub { position: relative; flex: 1; min-width: 160px; }
  .scrub input { width: 100%; margin: 0; }
  .marks { position: absolute; left: 0; right: 0; top: -4px; height: 4px; pointer-events: none; }
  .marks span {
    position: absolute; width: 3px; height: 8px; border-radius: 1px;
    background: var(--warning-color); transform: translateX(-1px);
  }
  .time { font-variant-numeric: tabular-nums; min-width: 9ch; text-align: right; }
  .facts { display: flex; gap: 16px; flex-wrap: wrap; font-size: 13px;
           color: var(--secondary-text-color); }
  label { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; }
  button, select {
    font: inherit; color: inherit; background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 5px 10px;
  }
  button.play { min-width: 74px; }
  :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  ul.warnings { margin: 0; padding-left: 18px; font-size: 13px; }
  ul.warnings:empty { display: none; }
</style>
<div class="options">
  <label>BB-8 <select class="device"></select></label>
  <label>Mode <select class="mode"></select></label>
  <label>Intensity <select class="intensity"></select></label>
</div>
<div class="stage"><canvas></canvas><div class="message"></div></div>
<div class="controls">
  <button class="play" type="button">Play</button>
  <div class="scrub"><div class="marks"></div>
    <input type="range" min="0" max="0" step="50" value="0" aria-label="Time"></div>
  <span class="time">0.00 s</span>
</div>
<div class="facts"></div>
<ul class="warnings"></ul>
`;

function fill(select, options, value) {
  select.replaceChildren(...options.map(([key, label]) => {
    const option = document.createElement("option");
    option.value = key;
    option.textContent = label;
    return option;
  }));
  select.value = value;
}

export class BB8Preview extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = template;
    const $ = (selector) => this.shadowRoot.querySelector(selector);
    this._canvas = $("canvas");
    this._message = $(".message");
    this._scrub = $(".scrub input");
    this._marks = $(".marks");
    this._timeLabel = $(".time");
    this._playButton = $(".play");
    this._facts = $(".facts");
    this._warnings = $("ul.warnings");
    this._device = $(".device");
    this._mode = $(".mode");
    this._intensity = $(".intensity");
    this._result = null;
    this._time = 0;
    this._playing = false;
    this._devices = [];
    this._options = { entry_id: "", mode: "table_top", intensity: "normal" };
    fill(this._mode, MODES, "table_top");
    fill(this._intensity, INTENSITIES, "normal");
    this._fillDevices();
    this._playButton.addEventListener("click", () => (this._playing ? this.pause() : this.play()));
    this._scrub.addEventListener("input", () => {
      this.pause();
      this._setTime(Number(this._scrub.value), true);
    });
    for (const select of [this._device, this._mode, this._intensity]) {
      select.addEventListener("change", () => this._optionsChanged());
    }
    this._resize = new ResizeObserver(() => this._draw());
  }

  connectedCallback() { this._resize.observe(this._canvas.parentElement); }

  disconnectedCallback() {
    this._resize.disconnect();
    this.pause();
  }

  set devices(devices) {
    this._devices = devices || [];
    this._fillDevices();
  }

  get options() { return { ...this._options }; }

  // The preview the server returned: {frames, warnings, duration_ms, mode, reason, ...}.
  set result(result) {
    this._result = result;
    const end = this._end();
    this._scrub.max = String(end);
    this._marks.replaceChildren(...(result?.warnings || []).map((warning) => {
      const mark = document.createElement("span");
      mark.style.left = `${end ? (100 * warning.time_ms) / end : 0}%`;
      return mark;
    }));
    this._warnings.replaceChildren(...(result?.warnings || []).map((warning) => {
      const item = document.createElement("li");
      item.textContent = `${(warning.time_ms / 1000).toFixed(2)} s, ${warning.track}: ` +
        warning.message;
      return item;
    }));
    this._showFacts();
    this._setTime(Math.min(this._time, end), false);
  }

  set message(text) {
    this._message.classList.remove("error");
    this._message.textContent = text || "";
  }

  set error(text) {
    this._message.classList.toggle("error", Boolean(text));
    this._message.textContent = text || "";
  }

  set time(ms) {
    if (!this._playing) this._setTime(ms, false);
  }

  play() {
    if (!this._result?.frames?.length) return;
    if (this._time >= this._end()) this._setTime(0, true);
    this._playing = true;
    this._playButton.textContent = "Pause";
    const startedAt = performance.now() - this._time;
    const tick = (now) => {
      if (!this._playing) return;
      const t = now - startedAt;
      if (t >= this._end()) {
        this._setTime(this._end(), true);
        this.pause();
        return;
      }
      this._setTime(t, true);
      this._frameRequest = requestAnimationFrame(tick);
    };
    this._frameRequest = requestAnimationFrame(tick);
  }

  pause() {
    this._playing = false;
    this._playButton.textContent = "Play";
    if (this._frameRequest) cancelAnimationFrame(this._frameRequest);
  }

  _end() {
    const frames = this._result?.frames || [];
    return frames.length ? frames[frames.length - 1].t : 0;
  }

  _fillDevices() {
    const options = [["", "None (preview only)"],
      ...this._devices.map((device) => [device.entry_id, device.name])];
    const keep = options.some(([key]) => key === this._options.entry_id);
    fill(this._device, options, keep ? this._options.entry_id : "");
    this._optionsChanged(false);
  }

  _optionsChanged(notify = true) {
    const device = this._devices.find((d) => d.entry_id === this._device.value);
    // A picked BB-8 previews in its own current mode, exactly as Try would play.
    this._mode.disabled = Boolean(device);
    if (device) this._mode.value = device.effective_mode;
    this._options = {
      entry_id: this._device.value,
      mode: device ? "" : this._mode.value,
      intensity: this._intensity.value,
    };
    if (notify) {
      this.dispatchEvent(new CustomEvent("options-change", { detail: this.options }));
    }
  }

  _showFacts() {
    const result = this._result;
    if (!result) {
      this._facts.replaceChildren();
      return;
    }
    const facts = [
      `Length ${(result.duration_ms / 1000).toFixed(2)} s`,
      `Travels ${result.path_length_cm} cm`,
      `Ends up to ${result.max_distance_cm} cm from where it started`,
      `Variant ${result.variant + 1}, shuffle ${result.seed}`,
    ];
    if (result.mode === "lights_only") {
      facts.unshift(result.reason ? `Lights only: ${result.reason}` : "Lights only");
    }
    this._facts.replaceChildren(...facts.map((fact) => {
      const span = document.createElement("span");
      span.textContent = fact;
      return span;
    }));
  }

  _setTime(ms, notify) {
    this._time = Math.max(0, ms);
    this._scrub.value = String(Math.round(this._time));
    this._timeLabel.textContent = `${(this._time / 1000).toFixed(2)} s`;
    this._draw();
    if (notify) {
      this.dispatchEvent(new CustomEvent("time-change", { detail: { time: this._time } }));
    }
  }

  // The state at `ms`, interpolating position between the 50 ms frames.
  _state(ms) {
    const frames = this._result?.frames || [];
    if (!frames.length) return null;
    let index = frames.findIndex((frame) => frame.t > ms);
    if (index === -1) return frames[frames.length - 1];
    if (index === 0) return frames[0];
    const before = frames[index - 1];
    const after = frames[index];
    const share = (ms - before.t) / (after.t - before.t || 1);
    return {
      ...before,
      x_cm: before.x_cm + (after.x_cm - before.x_cm) * share,
      y_cm: before.y_cm + (after.y_cm - before.y_cm) * share,
    };
  }

  _draw() {
    const canvas = this._canvas;
    const box = canvas.parentElement.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(box.width * ratio));
    canvas.height = Math.max(1, Math.round(box.height * ratio));
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, box.width, box.height);
    const frames = this._result?.frames || [];
    const view = this._view(frames, box);
    this._drawGrid(ctx, view, box);
    if (!frames.length) return;
    this._drawPath(ctx, view, frames);
    const state = this._state(this._time);
    this._drawBall(ctx, view, state);
  }

  // Fit the whole path, at least 40 cm across, centred on the stage.
  _view(frames, box) {
    const xs = [0, ...frames.map((f) => f.x_cm)];
    const ys = [0, ...frames.map((f) => f.y_cm)];
    const margin = 12;
    const spanX = Math.max(40, Math.max(...xs) - Math.min(...xs) + 2 * margin);
    const spanY = Math.max(40, Math.max(...ys) - Math.min(...ys) + 2 * margin);
    const scale = Math.min(box.width / spanX, box.height / spanY);
    const midX = (Math.max(...xs) + Math.min(...xs)) / 2;
    const midY = (Math.max(...ys) + Math.min(...ys)) / 2;
    return {
      scale,
      x: (cm) => box.width / 2 + (cm - midX) * scale,
      y: (cm) => box.height / 2 - (cm - midY) * scale,
      cmX: (px) => midX + (px - box.width / 2) / scale,
      cmY: (px) => midY - (px - box.height / 2) / scale,
    };
  }

  _drawGrid(ctx, view, box) {
    const style = getComputedStyle(this);
    const line = style.getPropertyValue("--divider-color").trim() || "rgba(0,0,0,0.12)";
    const step = view.scale * 10 < 14 ? 50 : 10; // a line every 10 cm, or 50 cm zoomed out
    ctx.lineWidth = 1;
    ctx.strokeStyle = line;
    ctx.beginPath();
    const left = Math.floor(view.cmX(0) / step) * step;
    for (let cm = left; view.x(cm) <= box.width; cm += step) {
      ctx.moveTo(Math.round(view.x(cm)) + 0.5, 0);
      ctx.lineTo(Math.round(view.x(cm)) + 0.5, box.height);
    }
    const bottom = Math.floor(view.cmY(box.height) / step) * step;
    for (let cm = bottom; view.y(cm) >= 0; cm += step) {
      ctx.moveTo(0, Math.round(view.y(cm)) + 0.5);
      ctx.lineTo(box.width, Math.round(view.y(cm)) + 0.5);
    }
    ctx.stroke();
    ctx.fillStyle = style.getPropertyValue("--secondary-text-color").trim() || "#777";
    ctx.font = "12px sans-serif";
    ctx.fillText(`grid ${step} cm`, 8, box.height - 8);
    // Where the mood starts.
    ctx.beginPath();
    ctx.arc(view.x(0), view.y(0), 3, 0, 2 * Math.PI);
    ctx.fill();
  }

  _drawPath(ctx, view, frames) {
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 5]);
    ctx.strokeStyle = "rgba(232, 119, 46, 0.35)";
    ctx.beginPath();
    frames.forEach((f, i) => (i ? ctx.lineTo(view.x(f.x_cm), view.y(f.y_cm))
      : ctx.moveTo(view.x(f.x_cm), view.y(f.y_cm))));
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.lineWidth = 3;
    ctx.strokeStyle = "rgba(232, 119, 46, 0.9)";
    ctx.beginPath();
    let started = false;
    for (const f of frames) {
      if (f.t > this._time) break;
      if (started) ctx.lineTo(view.x(f.x_cm), view.y(f.y_cm));
      else ctx.moveTo(view.x(f.x_cm), view.y(f.y_cm));
      started = true;
    }
    ctx.stroke();
  }

  _drawBall(ctx, view, state) {
    const x = view.x(state.x_cm);
    const y = view.y(state.y_cm);
    const radius = Math.max(12, BALL_RADIUS_CM * view.scale);
    const [r, g, b] = state.main_rgb;
    const lit = r + g + b > 0;
    if (lit) {
      const glow = ctx.createRadialGradient(x, y, radius * 0.6, x, y, radius * 2.6);
      glow.addColorStop(0, `rgba(${r}, ${g}, ${b}, 0.55)`);
      glow.addColorStop(1, `rgba(${r}, ${g}, ${b}, 0)`);
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(x, y, radius * 2.6, 0, 2 * Math.PI);
      ctx.fill();
    }
    // The body: white with BB-8's orange ring, tinted by the main LED.
    const body = ctx.createRadialGradient(x - radius / 3, y - radius / 3, radius / 5, x, y, radius);
    body.addColorStop(0, "#ffffff");
    body.addColorStop(1, lit ? css([(r + 470) / 3, (g + 470) / 3, (b + 470) / 3]) : "#d9d9d9");
    ctx.fillStyle = body;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 2 * Math.PI);
    ctx.fill();
    ctx.lineWidth = Math.max(2, radius / 6);
    ctx.strokeStyle = "#e8772e";
    ctx.beginPath();
    ctx.arc(x, y, radius * 0.62, 0, 2 * Math.PI);
    ctx.stroke();
    // Heading 0 is up the screen and grows clockwise; the aim light sits at the back.
    const angle = (state.heading * Math.PI) / 180;
    const ahead = [Math.sin(angle), -Math.cos(angle)];
    ctx.fillStyle = "#555";
    ctx.beginPath();
    ctx.arc(x + ahead[0] * radius * 0.82, y + ahead[1] * radius * 0.82, Math.max(2, radius / 7),
      0, 2 * Math.PI);
    ctx.fill();
    const aim = state.aim / 255;
    ctx.fillStyle = `rgba(74, 143, 217, ${0.15 + 0.85 * aim})`;
    ctx.beginPath();
    ctx.arc(x - ahead[0] * radius * 0.82, y - ahead[1] * radius * 0.82,
      Math.max(3, radius / 5) * (aim > 0 ? 1.2 : 0.8), 0, 2 * Math.PI);
    ctx.fill();
  }
}

if (!customElements.get("bb8-preview")) customElements.define("bb8-preview", BB8Preview);
