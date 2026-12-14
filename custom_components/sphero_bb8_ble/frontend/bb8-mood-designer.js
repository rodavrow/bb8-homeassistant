// BB-8 mood designer: Home Assistant loads this module for the "BB-8 Moods" panel and sets
// `hass`, `narrow`, `route` and `panel` on the element.

import { MoodApi, errorText, isNameTaken } from "./api.js";
import { blankMood, clone, normalise } from "./mood.js";
import { styles } from "./styles.js";
import "./preview.js";
import "./timeline.js";
import "./inspector.js";

const UNDO_DEPTH = 50;
const PREVIEW_DEBOUNCE_MS = 350;
const DEVICE_REFRESH_MS = 15000;

const template = `
<style>${styles}</style>
<div class="app">
  <header>
    <span class="menu"></span>
    <h1>BB-8 Moods</h1>
    <span class="dirty"></span>
  </header>
  <nav class="list" aria-label="Moods">
    <input type="search" placeholder="Search moods" aria-label="Search moods">
    <div class="groups"></div>
    <button class="new edit-only" type="button">New mood</button>
  </nav>
  <main>
    <bb8-preview></bb8-preview>
    <bb8-timeline class="edit-only"></bb8-timeline>
    <div class="actions">
      <button type="button" class="undo edit-only" title="Undo (Ctrl+Z)">Undo</button>
      <button type="button" class="redo edit-only" title="Redo (Ctrl+Shift+Z)">Redo</button>
      <button type="button" class="save primary edit-only">Save</button>
      <button type="button" class="submit primary edit-only" title="Send your version to an admin; the mood BB-8 plays doesn't change until they approve it">Submit for approval</button>
      <button type="button" class="save-as edit-only">Save as…</button>
      <button type="button" class="reset edit-only">Reset to original</button>
      <button type="button" class="delete danger edit-only">Delete</button>
      <button type="button" class="approve primary edit-only">Approve</button>
      <button type="button" class="discard danger edit-only">Discard</button>
      <span class="spacer"></span>
      <button type="button" class="reshuffle" title="Draw the random parts again">Reshuffle</button>
      <button type="button" class="try primary">Try on BB-8</button>
    </div>
    <div class="status" role="status"></div>
  </main>
  <aside class="side" aria-label="Settings"><bb8-inspector></bb8-inspector></aside>
</div>
`;

function newSeed() {
  return Math.floor(Math.random() * 2 ** 32);
}

class BB8MoodDesigner extends HTMLElement {
  constructor() {
    super();
    this._api = null;
    this._moods = [];
    this._drafts = [];
    this._devices = [];
    this._search = "";
    this._open = null; // {name, kind, draft, saved, mood}
    this._variant = 0;
    this._selection = null;
    this._undo = [];
    this._redo = [];
    this._seed = newSeed();
    this._previewToken = 0;
    this._fitOnPreview = false;
    this._onBeforeUnload = (event) => {
      if (this._dirty()) event.preventDefault();
    };
  }

  // --- Home Assistant properties -------------------------------------------

  set hass(hass) {
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
    if (this._api) {
      this._api.hass = hass;
      return;
    }
    this._api = new MoodApi(hass);
    this._build();
    this._start();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    this.shadowRoot?.querySelector(".app").classList.toggle("narrow", Boolean(narrow));
    if (this._menu) this._menu.narrow = narrow;
  }

  set route(route) { this._route = route; }
  set panel(panel) { this._panel = panel; }

  connectedCallback() {
    window.addEventListener("beforeunload", this._onBeforeUnload);
    this._deviceTimer = setInterval(() => this._loadDevices(), DEVICE_REFRESH_MS);
    if (this._api && !this._unsubscribe) this._subscribe(); // HA re-attached the panel
  }

  disconnectedCallback() {
    window.removeEventListener("beforeunload", this._onBeforeUnload);
    clearInterval(this._deviceTimer);
    clearTimeout(this._previewTimer);
    this._unsubscribe?.then((unsubscribe) => unsubscribe()).catch(() => {});
    this._unsubscribe = null;
  }

  // --- setup ---------------------------------------------------------------

  _build() {
    this.attachShadow({ mode: "open" }).innerHTML = template;
    const $ = (selector) => this.shadowRoot.querySelector(selector);
    this._app = $(".app");
    this._app.classList.toggle("narrow", Boolean(this._narrow));
    this._groups = $(".groups");
    this._dirtyLabel = $(".dirty");
    this._status = $(".status");
    this._preview = $("bb8-preview");
    this._timeline = $("bb8-timeline");
    this._inspector = $("bb8-inspector");
    this._buttons = Object.fromEntries(
      ["undo", "redo", "save", "submit", "save-as", "reset", "delete", "approve", "discard",
        "reshuffle", "try"].map((name) => [name, $(`.actions .${name}`)]),
    );
    // HA's own sidebar toggle, shown on narrow screens.
    if (customElements.get("ha-menu-button")) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      $(".menu").append(this._menu);
    }
    $("input[type=search]").addEventListener("input", (event) => {
      this._search = event.target.value.trim().toLowerCase();
      this._renderList();
    });
    $(".new").addEventListener("click", () => this._newMood());
    const run = (name, action) => this._buttons[name].addEventListener("click", () => this._run(action));
    run("undo", () => this._step(this._undo, this._redo));
    run("redo", () => this._step(this._redo, this._undo));
    run("save", () => this._save());
    run("submit", () => this._submit());
    run("save-as", () => this._saveAs());
    run("reset", () => this._reset());
    run("delete", () => this._delete());
    run("approve", () => this._approve());
    run("discard", () => this._discard());
    run("reshuffle", () => { this._seed = newSeed(); this._schedulePreview(0); });
    run("try", () => this._try());
    this.shadowRoot.addEventListener("edit", (event) => this._edited(event.detail));
    this.shadowRoot.addEventListener("select", (event) => this._select(event.detail));
    this.shadowRoot.addEventListener("variant", (event) => {
      this._variant = event.detail.index;
      this._selection = null;
      this._renderEditor();
      this._schedulePreview(0);
    });
    this.shadowRoot.addEventListener("notice", (event) => this._say(event.detail.message, true));
    this.shadowRoot.addEventListener("seek", (event) => {
      this._preview.time = event.detail.time;
      this._timeline.playhead = event.detail.time;
    });
    this._preview.addEventListener("time-change", (event) => {
      this._timeline.playhead = event.detail.time;
    });
    this._preview.addEventListener("options-change", () => {
      this._renderActions();
      this._schedulePreview(0);
    });
    this.addEventListener("keydown", (event) => this._shortcut(event));
    this._renderAll();
  }

  async _start() {
    await this._run(async () => {
      await Promise.all([this._loadList(), this._loadDevices()]);
    });
    this._subscribe();
  }

  // Moods change elsewhere too (an agent's draft, another browser): keep the list current.
  _subscribe() {
    this._unsubscribe = this._api.subscribeChanges(() => this._run(() => this._loadList()));
  }

  async _loadList() {
    const result = await this._api.list();
    this._moods = result.moods;
    this._drafts = result.drafts;
    this._renderList();
    this._renderActions(); // Withdraw depends on which drafts are yours
  }

  async _loadDevices() {
    if (!this._api) return;
    try {
      this._devices = await this._api.devices();
      this._preview.devices = this._devices;
      this._renderActions();
    } catch (error) {
      this._say(errorText(error), true);
    }
  }

  // Run an action, showing its error (if any) in the status line.
  async _run(action) {
    try {
      await action();
    } catch (error) {
      this._say(errorText(error), true);
    }
  }

  _say(message, isError = false) {
    this._status.textContent = message || "";
    this._status.classList.toggle("error", isError);
  }

  _dirty() {
    return Boolean(this._open) && JSON.stringify(this._open.mood) !== this._open.saved;
  }

  _leaveOk() {
    return !this._dirty() || confirm("You have unsaved changes to this mood. Leave them?");
  }

  // --- opening moods --------------------------------------------------------

  async _openMood(name, draft) {
    if (!this._leaveOk()) return;
    const result = await this._api.get(name);
    const mood = draft ? (result.draft ?? result.mood) : result.mood;
    this._show({ name, kind: draft ? "draft" : result.kind, draft, mood: normalise(mood) });
  }

  _newMood() {
    if (!this._leaveOk()) return;
    const taken = new Set([...this._moods, ...this._drafts].map((m) => m.name));
    let name = "new_mood";
    for (let n = 2; taken.has(name); n += 1) name = `new_mood_${n}`;
    this._show({ name, kind: "new", draft: false, mood: blankMood(name), saved: "" });
  }

  _show({ name, kind, draft, mood, saved }) {
    this._open = { name, kind, draft, mood, saved: saved ?? JSON.stringify(mood) };
    this._variant = 0;
    this._selection = null;
    this._undo = [];
    this._redo = [];
    this._say("");
    this._timeline.played = null;
    this._renderAll();
    requestAnimationFrame(() => this._timeline.fit());
    this._fitOnPreview = true; // fit again once the preview says how long repeats play
    this._schedulePreview(0);
  }

  // --- editing ----------------------------------------------------------------

  _edited({ mood, label, selection }) {
    this._undo.push({ mood: this._open.mood, selection: this._selection, label });
    if (this._undo.length > UNDO_DEPTH) this._undo.shift();
    this._redo = [];
    this._open.mood = mood;
    this._selection = selection;
    this._variant = Math.min(this._variant, mood.variants.length - 1);
    this._renderEditor();
    this._schedulePreview();
  }

  _step(from, to) {
    const entry = from.pop();
    if (!entry) return;
    to.push({ mood: this._open.mood, selection: this._selection, label: entry.label });
    this._open.mood = entry.mood;
    this._selection = entry.selection;
    this._variant = Math.min(this._variant, entry.mood.variants.length - 1);
    this._say(`${from === this._undo ? "Undid" : "Redid"}: ${entry.label}`);
    this._renderEditor();
    this._schedulePreview();
  }

  _select(selection) {
    this._selection = selection;
    this._timeline.selection = selection;
    this._inspector.selection = selection;
  }

  _shortcut(event) {
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(event.composedPath()[0]?.tagName);
    if (typing || !this._open || !(event.ctrlKey || event.metaKey)) return;
    const key = event.key.toLowerCase();
    if (key === "z" && !event.shiftKey) {
      event.preventDefault();
      this._step(this._undo, this._redo);
    } else if ((key === "z" && event.shiftKey) || key === "y") {
      event.preventDefault();
      this._step(this._redo, this._undo);
    }
  }

  // --- the virtual BB-8 -----------------------------------------------------

  _previewOptions() {
    const options = this._preview.options;
    return { ...options, seed: this._seed, variant: this._variant };
  }

  _schedulePreview(delay = PREVIEW_DEBOUNCE_MS) {
    clearTimeout(this._previewTimer);
    if (!this._open) return;
    this._previewTimer = setTimeout(() => this._refreshPreview(), delay);
  }

  async _refreshPreview() {
    const token = (this._previewToken += 1);
    const mood = this._open.mood;
    try {
      const result = await this._api.preview(mood, this._previewOptions());
      if (token !== this._previewToken) return; // a newer edit is on its way
      this._preview.result = result;
      this._preview.error = "";
      this._timeline.played = {
        variant: result.variant, passes: result.repeat_passes, scale: result.time_scale,
        clips: result.clips, mood, // where each clip played, for this exact mood
      };
      if (this._fitOnPreview) {
        this._fitOnPreview = false;
        this._timeline.fit();
      }
    } catch (error) {
      if (token !== this._previewToken) return;
      this._preview.error = `Can't play this yet: ${errorText(error)}`;
    }
  }

  // --- actions -----------------------------------------------------------------

  async _saveMood(mood, replace) {
    try {
      return await this._api.save(mood, replace);
    } catch (error) {
      if (isNameTaken(error) && confirm(`A mood called "${mood.name}" already exists. Replace it?`)) {
        return this._api.save(mood, true);
      }
      throw error;
    }
  }

  _savedAs(name, change) {
    this._open.name = name;
    this._open.kind = change === "override" ? "edited" : "custom";
    this._open.draft = false;
    this._open.saved = JSON.stringify(this._open.mood);
    this._renderAll();
  }

  async _save() {
    if (this._open.draft) return this._approve();
    const mood = this._open.mood;
    const renamed = mood.name !== this._open.name;
    const result = await this._saveMood(mood, !renamed && this._open.kind !== "new");
    if (!result) return undefined;
    this._savedAs(result.name, result.change);
    this._say(`Saved "${result.name}".`);
    return this._loadList();
  }

  async _saveAs() {
    const answer = prompt("Save a copy as (lower-case letters, digits and _):",
      `${this._open.mood.name}_copy`);
    if (!answer) return;
    const name = answer.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "_").slice(0, 40);
    const copy = { ...clone(this._open.mood), name };
    const result = await this._saveMood(copy, false);
    this._open.mood = copy;
    this._savedAs(result.name, result.change);
    this._say(`Saved a copy as "${result.name}".`);
    await this._loadList();
  }

  async _approve() {
    const { name, mood } = this._open;
    let result;
    if (this._dirty() || mood.name !== name) {
      // Approving an edited draft saves the edited version, then drops the draft.
      result = await this._saveMood(mood, false);
      await this._api.discard(name);
    } else {
      try {
        result = await this._api.approve(name, false);
      } catch (error) {
        if (!isNameTaken(error) || !confirm(`A mood called "${name}" already exists. Replace it with this draft?`)) {
          throw error;
        }
        result = await this._api.approve(name, true);
      }
    }
    this._savedAs(result.name, result.change);
    this._say(`Approved "${result.name}": agents and automations can play it now.`);
    await this._loadList();
  }

  // Anyone but an admin sends changes as a draft; resubmitting replaces their own draft.
  async _submit() {
    const { mood } = this._open;
    const result = await this._api.submit(mood);
    this._open.name = result.name;
    this._open.kind = "draft";
    this._open.draft = true;
    this._open.saved = JSON.stringify(mood);
    this._renderAll();
    this._say(`Sent "${result.name}" for approval. It appears under Drafts until an admin approves it.`);
    await this._loadList();
  }

  _admin() { return Boolean(this._hass?.user?.is_admin); }

  _ownDraft() {
    const open = this._open;
    return Boolean(open?.draft) && this._drafts.some((d) => d.name === open.name && d.mine);
  }

  async _discard() {
    const verb = this._admin() ? "Discard" : "Withdraw";
    if (!confirm(`${verb} the draft "${this._open.name}"?`)) return;
    await this._api.discard(this._open.name);
    this._say(`${verb === "Discard" ? "Discarded" : "Withdrew"} the draft "${this._open.name}".`);
    this._close();
    await this._loadList();
  }

  async _reset() {
    const { name } = this._open;
    if (!confirm(`Reset "${name}" to the original built-in mood? Your edits will be lost.`)) return;
    await this._api.remove(name);
    this._open.saved = JSON.stringify(this._open.mood); // nothing left to lose
    await this._openMood(name, false);
    this._say(`Reset "${name}" to the original.`);
    await this._loadList();
  }

  async _delete() {
    const { name } = this._open;
    if (!confirm(`Delete the mood "${name}"? Automations that play it will stop working.`)) return;
    await this._api.remove(name);
    this._say(`Deleted "${name}".`);
    this._close();
    await this._loadList();
  }

  async _try() {
    const options = this._previewOptions();
    if (!options.entry_id) {
      this._say("Pick a BB-8 above the virtual one first.", true);
      return;
    }
    const device = this._devices.find((d) => d.entry_id === options.entry_id);
    await this._api.play(this._open.mood, { ...options, mode: undefined });
    this._say(`Playing on ${device ? device.name : "BB-8"}.`);
  }

  _close() {
    this._open = null;
    this._renderAll();
    this._preview.result = null;
    this._preview.error = "";
    this._timeline.played = null;
  }

  // --- rendering -------------------------------------------------------------------

  _renderAll() {
    this._renderList();
    this._renderEditor();
  }

  _renderEditor() {
    const open = this._open;
    this._timeline.hidden = !open;
    this._inspector.hidden = !open;
    if (open) {
      this._timeline.mood = open.mood;
      this._timeline.variant = this._variant;
      this._timeline.selection = this._selection;
      this._inspector.mood = open.mood;
      this._inspector.variant = this._variant;
      this._inspector.selection = this._selection;
      this._preview.message = "";
    } else {
      this._preview.message = "Pick a mood on the left to watch it here, or start a new one.";
    }
    this._dirtyLabel.textContent = this._dirty() ? "Unsaved changes" : "";
    this._renderActions();
    this._renderListSelection();
  }

  _renderActions() {
    if (!this._buttons) return;
    const open = this._open;
    const show = (name, visible, enabled = true) => {
      this._buttons[name].hidden = !visible;
      this._buttons[name].disabled = !enabled;
    };
    const dirty = this._dirty();
    show("undo", Boolean(open), this._undo.length > 0);
    show("redo", Boolean(open), this._redo.length > 0);
    // Admins change what BB-8 plays; everyone else submits drafts for them to approve.
    const admin = this._admin();
    show("save", admin && Boolean(open) && !open.draft, dirty || open?.kind === "new");
    show("submit", !admin && Boolean(open), dirty || open?.kind === "new");
    show("save-as", admin && Boolean(open) && open.kind !== "new");
    show("reset", admin && open?.kind === "edited" && !open.draft);
    show("delete", admin && open?.kind === "custom" && !open.draft);
    show("approve", admin && Boolean(open?.draft));
    show("discard", admin ? Boolean(open?.draft) : this._ownDraft());
    this._buttons.discard.textContent = admin ? "Discard" : "Withdraw";
    show("reshuffle", Boolean(open));
    const device = this._preview.options.entry_id;
    show("try", Boolean(open), Boolean(device));
    this._buttons.try.title = device ? "Play this version once on the BB-8 you picked"
      : "Pick a BB-8 above the virtual one first";
    if (this._dirtyLabel) this._dirtyLabel.textContent = dirty ? "Unsaved changes" : "";
  }

  _renderList() {
    if (!this._groups) return;
    const matches = (item) => !this._search || [item.name, item.description ?? "",
      ...(item.tags ?? [])].some((text) => text.toLowerCase().includes(this._search));
    const groups = [
      ["Built-in", this._moods.filter((m) => m.kind === "builtin" || m.kind === "edited"), false],
      ["Custom", this._moods.filter((m) => m.kind === "custom"), false],
      ["Drafts", this._drafts.map((d) => ({ ...d, ...d.mood, kind: "draft" })), true],
    ];
    const sections = [];
    for (const [title, items, draft] of groups) {
      const shown = items.filter(matches);
      if (!shown.length && !(title === "Drafts" && this._drafts.length)) continue;
      const heading = document.createElement("h2");
      heading.textContent = title;
      const list = document.createElement("ul");
      for (const item of shown) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.name = item.name;
        button.dataset.draft = String(draft);
        button.title = item.description ?? "";
        const name = document.createElement("span");
        name.textContent = item.name.replace(/_/g, " ");
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = draft ? (item.mine ? "yours" : `by ${item.by}`)
          : item.kind === "edited" ? "edited"
          : item.floor_only ? "floor" : "";
        button.append(name, badge);
        button.addEventListener("click", () => this._run(() => this._openMood(item.name, draft)));
        const row = document.createElement("li");
        row.append(button);
        list.append(row);
      }
      sections.push(heading, list);
    }
    if (!sections.length) {
      const none = document.createElement("p");
      none.className = "empty";
      none.textContent = this._search ? "No moods match that search." : "Loading moods…";
      sections.push(none);
    }
    this._groups.replaceChildren(...sections);
    this._renderListSelection();
  }

  _renderListSelection() {
    if (!this._groups) return;
    for (const button of this._groups.querySelectorAll("button[data-name]")) {
      const current = Boolean(this._open) && button.dataset.name === this._open.name &&
        button.dataset.draft === String(Boolean(this._open.draft));
      button.setAttribute("aria-current", String(current));
    }
  }
}

if (!customElements.get("bb8-mood-designer")) {
  customElements.define("bb8-mood-designer", BB8MoodDesigner);
}
