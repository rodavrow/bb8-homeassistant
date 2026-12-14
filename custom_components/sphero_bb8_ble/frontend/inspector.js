// The inspector: the selected clip's or repeat's settings, and the mood's own details.
// Numbers commit when you leave the field (or press Enter), so each change is one undo step
// and one preview. Like the timeline, it sends edits up as new copies of the mood.

import {
  AIM_TRANSITIONS, MAIN_TRANSITIONS, MOOD_COLOURS, MOTION_KINDS, PALETTE, TRACKS, anchorChoices,
  clipLabel, clone, firstOverlap, isRange, linkClip, resolveVariant, sortByPlay, toHex, toRgb, unlinkClip, unlinkFollowers,
} from "./mood.js";

const KIND_LABELS = { roll: "Roll", turn: "Turn in place", wiggle: "Wiggle", center_head: "Center head" };
const TRANSITION_LABELS = {
  none: "Switch", fade: "Fade from the last colour", crossfade: "Crossfade between two colours",
  flash: "Flash", pulse: "Pulse",
};

const template = `
<style>
  * { box-sizing: border-box; }
  :host { display: block; font-size: 14px; }
  :host([hidden]) { display: none; }
  h2 { font-size: 16px; font-weight: 500; margin: 4px 0 12px; }
  h3 { font-size: 14px; font-weight: 500; margin: 20px 0 8px; color: var(--secondary-text-color); }
  .field { display: grid; gap: 4px; margin-bottom: 12px; }
  .field > span { font-size: 13px; color: var(--secondary-text-color); }
  .inputs { display: flex; gap: 6px; align-items: center; }
  .inputs input[type="number"] { width: 100%; }
  .range-toggle { font-size: 12px; display: inline-flex; gap: 4px; align-items: center;
                  white-space: nowrap; }
  input, select, textarea {
    font: inherit; color: inherit; background: var(--card-background-color);
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 5px 8px;
    min-width: 0; width: 100%;
  }
  input[type="checkbox"] { width: auto; }
  input[type="color"] { padding: 0 2px; height: 32px; width: 48px; flex: none; }
  textarea { resize: vertical; min-height: 64px; }
  label.check { display: flex; gap: 8px; align-items: center; margin-bottom: 12px; }
  button {
    font: inherit; color: var(--error-color); background: none; cursor: pointer;
    border: 1px solid var(--divider-color); border-radius: 6px; padding: 5px 10px;
  }
  .help { font-size: 12px; color: var(--secondary-text-color); margin: -6px 0 12px; }
  :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
</style>
<div class="selected"></div>
<div class="mood"></div>
`;

let fieldId = 0;

export class BB8Inspector extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" }).innerHTML = template;
    this._selectedBox = this.shadowRoot.querySelector(".selected");
    this._moodBox = this.shadowRoot.querySelector(".mood");
    this._mood = null;
    this._variant = 0;
    this._selection = null;
  }

  set mood(mood) { this._mood = mood; this._render(); }
  set variant(index) { this._variant = index; this._render(); }
  set selection(selection) { this._selection = selection; this._render(); }

  _send(name, detail) {
    this.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
  }

  // Like the timeline's: a clip selection follows its clip when links reorder a track.
  _edit(change, label, selection = this._selection) {
    const mood = clone(this._mood);
    const variant = mood.variants[this._variant];
    const picked = selection?.type === "clip" ? variant[selection.track][selection.index] : null;
    if (change(mood, variant) === false) return;
    sortByPlay(variant);
    if (picked) {
      const index = variant[selection.track].indexOf(picked);
      selection = index < 0 ? null : { ...selection, index };
    }
    this._send("edit", { mood, label, selection });
  }

  _render() {
    if (!this._mood) {
      this._selectedBox.replaceChildren();
      this._moodBox.replaceChildren();
      return;
    }
    const variant = this._mood.variants[this._variant];
    const selection = this._selection;
    if (selection?.type === "clip" && variant?.[selection.track]?.[selection.index]) {
      this._selectedBox.replaceChildren(...this._clipFields(selection.track, selection.index,
        variant[selection.track][selection.index]));
    } else if (selection?.type === "repeat" && variant?.repeats?.[selection.index]) {
      this._selectedBox.replaceChildren(...this._repeatFields(selection.index,
        variant.repeats[selection.index]));
    } else {
      const hint = document.createElement("p");
      hint.className = "help";
      hint.textContent = "Select a clip on the timeline to change it, or drag one in from the palette.";
      this._selectedBox.replaceChildren(hint);
    }
    this._moodBox.replaceChildren(...this._moodFields());
  }

  // --- building blocks ----------------------------------------------------

  _field(label, ...controls) {
    const wrap = document.createElement("label");
    wrap.className = "field";
    const caption = document.createElement("span");
    caption.textContent = label;
    wrap.append(caption, ...controls);
    return wrap;
  }

  _heading(level, text) {
    const heading = document.createElement(level);
    heading.textContent = text;
    return heading;
  }

  _select(options, value, onChange) {
    const select = document.createElement("select");
    for (const [key, label] of options) {
      const option = document.createElement("option");
      option.value = key;
      option.textContent = label;
      select.append(option);
    }
    select.value = value;
    select.addEventListener("change", () => onChange(select.value));
    return select;
  }

  _check(label, checked, onChange) {
    const wrap = document.createElement("label");
    wrap.className = "check";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = Boolean(checked);
    box.addEventListener("change", () => onChange(box.checked));
    wrap.append(box, document.createTextNode(label));
    return wrap;
  }

  // A number, or a range drawn fresh each time the mood plays.
  _number(label, value, { min, max, step = 1, rangeable = true }, onChange) {
    const clamp = (n) => Math.min(max, Math.max(min, Number.isFinite(n) ? n : min));
    const input = (initial, name) => {
      const box = document.createElement("input");
      box.type = "number";
      box.min = String(min);
      box.max = String(max);
      box.step = String(step);
      box.value = String(initial);
      box.setAttribute("aria-label", `${label} ${name}`);
      return box;
    };
    const ranged = isRange(value);
    const low = input(ranged ? value.min : value, ranged ? "from" : "");
    const high = input(ranged ? value.max : value, "to");
    const commit = () => {
      const a = clamp(Number(low.value));
      if (!ranged) return onChange(a);
      const b = clamp(Number(high.value));
      return onChange(a === b ? a : { min: Math.min(a, b), max: Math.max(a, b) });
    };
    low.addEventListener("change", commit);
    high.addEventListener("change", commit);
    const row = document.createElement("div");
    row.className = "inputs";
    row.append(low);
    if (ranged) row.append(document.createTextNode("to"), high);
    if (rangeable) {
      const toggle = document.createElement("label");
      toggle.className = "range-toggle";
      toggle.title = "Pick a random value between two numbers each time";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = ranged;
      box.addEventListener("change", () => {
        const base = ranged ? value.min : value;
        onChange(box.checked ? { min: base, max: clamp(base + Math.max(step, (max - min) / 10)) }
          : base);
      });
      toggle.append(box, document.createTextNode("Random"));
      row.append(toggle);
    }
    const wrap = this._field(label, row);
    wrap.htmlFor = `bb8-field-${(fieldId += 1)}`;
    low.id = wrap.htmlFor;
    return wrap;
  }

  _colour(label, value, onChange) {
    const hex = toHex(toRgb(value));
    const named = Object.entries(MOOD_COLOURS).find(([, rgb]) => toHex(rgb) === hex);
    const options = [...Object.keys(MOOD_COLOURS).map((name) => [name, name.replace(/_/g, " ")]),
      ["custom", "Custom colour"]];
    const picker = document.createElement("input");
    picker.type = "color";
    picker.value = hex;
    picker.setAttribute("aria-label", `${label}: custom colour`);
    picker.addEventListener("change", () => onChange(picker.value));
    const select = this._select(options, named ? named[0] : "custom", (choice) => {
      if (choice !== "custom") onChange(choice);
      else picker.click();
    });
    const row = document.createElement("div");
    row.className = "inputs";
    row.append(select, picker);
    return this._field(label, row);
  }

  _remove(label, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", onClick);
    return button;
  }

  // --- clips ----------------------------------------------------------------

  _clipFields(track, index, clip) {
    const set = (key, label) => (value) => this._edit((mood, variant) => {
      variant[track][index][key] = value;
    }, label);
    const time = { min: 0, max: 60000, step: 50 };
    const fields = [
      this._heading("h2", `${TRACKS.find((t) => t.key === track).label} clip`),
    ];
    if (track === "motion") {
      fields.push(this._field("Action", this._select(
        MOTION_KINDS.map((kind) => [kind, KIND_LABELS[kind]]), clip.type, (kind) => {
          const defaults = PALETTE.find((item) => item.clip.type === kind).clip;
          this._edit((mood, variant) => {
            // The same clip object, so the selection stays on it; its links stay too.
            const target = variant[track][index];
            const { id, after, start, duration } = target;
            for (const key of Object.keys(target)) delete target[key];
            Object.assign(target, clone(defaults), id ? { id } : {}, after ? { after } : {},
              { start, duration });
          }, "Change action");
        },
      )));
    }
    fields.push(
      this._startsField(track, index, clip),
      // Starts are fixed (planning ruling); later clips shift when an earlier one runs long.
      clip.after
        ? this._number("Gap after it ends (ms)", clip.start, { ...time, rangeable: false },
          set("start", "Change gap"))
        : this._number("Starts at (ms)", clip.start, { ...time, rangeable: false },
          set("start", "Move clip")),
      this._number("Lasts (ms)", clip.duration, time, set("duration", "Resize clip")),
    );
    if (track === "motion") fields.push(...this._motionFields(clip, set));
    // Settings a transition doesn't use are dropped: the model refuses them.
    const setTransition = (transition) => this._edit((mood, variant) => {
      const target = variant[track][index];
      target.transition = transition;
      if (transition !== "crossfade") delete target.from_color;
      else target.from_color = target.from_color ?? "off";
      if (transition !== "flash" && transition !== "pulse") delete target.count;
      else target.count = target.count ?? 2;
    }, "Change transition");
    if (track === "main") {
      fields.push(...this._lightFields(clip, set, MAIN_TRANSITIONS, true, setTransition));
    }
    if (track === "aim") {
      fields.push(...this._lightFields(clip, set, AIM_TRANSITIONS, false, setTransition));
    }
    fields.push(this._remove("Remove clip", () => this._edit((mood, variant) => {
      if (variant[track][index].id) unlinkFollowers(variant, variant[track][index].id);
      variant[track].splice(index, 1);
    }, "Remove clip", null)));
    return fields;
  }

  // "Starts": at a time, or after another clip in this variant ends.
  _startsField(track, index, clip) {
    const variant = this._mood.variants[this._variant];
    const trackLabel = (key) => TRACKS.find((t) => t.key === key).label.toLowerCase();
    const choices = anchorChoices(variant, track, index);
    const options = [["at", "At a time"], ...choices.map((choice) => [
      `${choice.track}:${choice.index}`,
      `After ${clipLabel(choice.track, choice.clip)} (${trackLabel(choice.track)})`,
    ])];
    const current = clip.after
      ? choices.find((choice) => choice.clip.id === clip.after) : null;
    const select = this._select(options, current ? `${current.track}:${current.index}` : "at",
      (value) => this._edit((mood, copy) => {
        if (copy[track][index].after) unlinkClip(copy, track, index);
        if (value === "at") return;
        const [anchorTrack, anchorIndex] = value.split(":");
        linkClip(copy, track, index, anchorTrack, Number(anchorIndex));
        const overlap = firstOverlap(resolveVariant(copy));
        if (!overlap) return undefined;
        this._send("notice", { message: "No room to start it there: it would run into the next " +
          `${trackLabel(overlap.track)} clip. Move that clip later first.` });
        this._render(); // put the list back
        return false;
      }, value === "at" ? "Unlink clip" : "Link clip"));
    return this._field("Starts", select);
  }

  _motionFields(clip, set) {
    const turn = { min: -360, max: 360, step: 5 };
    const share = { min: 0, max: 1, step: 0.05 };
    switch (clip.type) {
      case "roll":
        return [
          this._number("Direction (degrees from where it faced at the start)", clip.turn ?? 0,
            turn, set("turn", "Change direction")),
          this._number("Speed (share of the mode's top speed)", clip.speed ?? 0, share,
            set("speed", "Change speed")),
          this._check("Roll backwards", clip.reverse, set("reverse", "Change direction")),
        ];
      case "turn":
        return [this._number("Turn to (degrees from where it faced at the start)", clip.turn ?? 0,
          turn, set("turn", "Change turn"))];
      case "wiggle":
        return [this._number("Power", clip.power ?? 0, share, set("power", "Change power"))];
      default:
        return [];
    }
  }

  _lightFields(clip, set, transitions, main, setTransition) {
    const fields = [];
    if (main) fields.push(this._colour("Colour", clip.color, set("color", "Change colour")));
    else {
      fields.push(this._number("Brightness", clip.brightness, { min: 0, max: 255, step: 5 },
        set("brightness", "Change brightness")));
    }
    fields.push(this._field("Transition", this._select(
      transitions.map((t) => [t, TRANSITION_LABELS[t]]), clip.transition || "none",
      (transition) => setTransition(transition),
    )));
    if (main && clip.transition === "crossfade") {
      fields.push(this._colour("From colour", clip.from_color ?? "off",
        set("from_color", "Change colour")));
    }
    if (clip.transition === "flash" || clip.transition === "pulse") {
      fields.push(this._number(clip.transition === "flash" ? "Flashes" : "Pulses",
        clip.count ?? 1, { min: 1, max: 20 }, set("count", "Change count")));
    }
    return fields;
  }

  // --- repeats ----------------------------------------------------------------

  _repeatFields(index, section) {
    const set = (key, label) => (value) => this._edit((mood, variant) => {
      variant.repeats[index][key] = value;
    }, label);
    const time = { min: 0, max: 60000, step: 50, rangeable: false };
    return [
      this._heading("h2", "Repeat section"),
      this._number("From (ms)", section.from, time, set("from", "Change repeat")),
      this._number("To (ms)", section.to, time, set("to", "Change repeat")),
      this._number("Plays", section.count, { min: 1, max: 10 }, set("count", "Change repeat")),
      this._check("Mirror this section's turns at random (left or right, each run)",
        section.mirror,
        set("mirror", "Change repeat")),
      this._remove("Remove repeat", () => this._edit((mood, variant) => {
        variant.repeats.splice(index, 1);
      }, "Remove repeat", null)),
    ];
  }

  // --- the mood -----------------------------------------------------------------

  _moodFields() {
    const mood = this._mood;
    const name = document.createElement("input");
    name.value = mood.name;
    name.pattern = "[a-z0-9_]{1,40}";
    name.addEventListener("change", () => {
      const cleaned = name.value.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").slice(0, 40);
      this._edit((copy) => { copy.name = cleaned; }, "Rename");
    });
    const description = document.createElement("textarea");
    description.maxLength = 300;
    description.value = mood.description;
    description.addEventListener("change", () => this._edit((copy) => {
      copy.description = description.value.trim();
    }, "Change description"));
    const tags = document.createElement("input");
    tags.value = mood.tags.join(", ");
    tags.addEventListener("change", () => this._edit((copy) => {
      copy.tags = tags.value.split(",").map((tag) => tag.trim()).filter(Boolean).slice(0, 10);
    }, "Change tags"));
    const help = document.createElement("p");
    help.className = "help";
    help.textContent = "Lower-case letters, digits and _. Agents and automations play it by this name.";
    return [
      this._heading("h3", "Mood"),
      this._field("Name", name),
      help,
      this._field("When to use it (agents read this)", description),
      this._field("Tags, separated by commas", tags),
      this._check("Floor only (too big for a table)", mood.floor_only,
        (value) => this._edit((copy) => { copy.floor_only = value; }, "Change Floor only")),
    ];
  }
}

if (!customElements.get("bb8-inspector")) customElements.define("bb8-inspector", BB8Inspector);
