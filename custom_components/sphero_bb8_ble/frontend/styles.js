// Panel styles. Colours come from the Home Assistant theme so light and dark themes work;
// only the track accents are ours (BB-8's orange for motion, a cool blue for the aim light).

export const styles = `
:host {
  --bb8-motion: #e8772e;
  --bb8-aim: #4a8fd9;
  --bb8-gap: 12px;
  --bb8-radius: 6px;
  display: block;
  height: 100%;
  background: var(--primary-background-color);
  color: var(--primary-text-color);
  font-family: var(--ha-font-family-body, Roboto, sans-serif);
  font-size: 14px;
  box-sizing: border-box;
}
* { box-sizing: border-box; }
button, select, input, textarea { font: inherit; color: inherit; }
button {
  border: 1px solid var(--divider-color);
  background: var(--card-background-color);
  border-radius: var(--bb8-radius);
  padding: 6px 12px;
  cursor: pointer;
}
button:hover:not(:disabled) { border-color: var(--primary-color); }
button:disabled { opacity: 0.45; cursor: default; }
button.primary {
  background: var(--primary-color);
  border-color: var(--primary-color);
  color: var(--text-primary-color, #fff);
}
button.danger { color: var(--error-color); }
:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
select, input, textarea {
  background: var(--card-background-color);
  border: 1px solid var(--divider-color);
  border-radius: var(--bb8-radius);
  padding: 5px 8px;
  min-width: 0;
}

.app {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr) 290px;
  grid-template-rows: auto minmax(0, 1fr);
  grid-template-areas: "head head head" "list main side";
  height: 100%;
}
header {
  grid-area: head;
  display: flex;
  align-items: center;
  gap: var(--bb8-gap);
  padding: 8px 16px;
  min-height: 56px;
  background: var(--app-header-background-color, var(--primary-color));
  color: var(--app-header-text-color, var(--text-primary-color, #fff));
}
header h1 { font-size: 20px; font-weight: 400; margin: 0; flex: 1; }
header .dirty { font-size: 13px; opacity: 0.85; }

.list {
  grid-area: list;
  border-right: 1px solid var(--divider-color);
  overflow: auto;
  padding: var(--bb8-gap);
  background: var(--card-background-color);
}
.list input[type="search"] { width: 100%; margin-bottom: 8px; }
.list h2 {
  font-size: 13px;
  font-weight: 500;
  color: var(--secondary-text-color);
  margin: 16px 0 4px;
}
.list ul { list-style: none; margin: 0; padding: 0; }
.list li button {
  width: 100%;
  text-align: left;
  border: none;
  background: none;
  padding: 6px 8px;
  display: flex;
  justify-content: space-between;
  gap: 8px;
}
.list li button[aria-current="true"] {
  background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.14);
  color: var(--primary-color);
}
.list .badge { font-size: 12px; color: var(--secondary-text-color); }
.list .new { width: 100%; margin-top: 16px; }

main {
  grid-area: main;
  display: grid;
  grid-template-rows: minmax(260px, 1fr) auto auto;
  grid-template-columns: minmax(0, 1fr);
  min-width: 0;
  min-height: 0;
  overflow: auto;
}
.side {
  grid-area: side;
  border-left: 1px solid var(--divider-color);
  overflow: auto;
  padding: var(--bb8-gap);
  background: var(--card-background-color);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px var(--bb8-gap);
  border-top: 1px solid var(--divider-color);
  background: var(--card-background-color);
}
.actions .spacer { flex: 1; }
.status {
  padding: 6px var(--bb8-gap);
  font-size: 13px;
  border-top: 1px solid var(--divider-color);
}
.status.error { color: var(--error-color); }
.status:empty { display: none; }

.empty { padding: 32px; color: var(--secondary-text-color); max-width: 46ch; }

/* Narrow screens: pick a mood, watch it, try it. */
.app.narrow {
  grid-template-columns: 1fr;
  grid-template-rows: auto auto minmax(0, 1fr);
  grid-template-areas: "head" "list" "main";
}
.app.narrow .list { border-right: none; max-height: 34vh; }
.app.narrow .side, .app.narrow bb8-timeline, .app.narrow .edit-only { display: none; }
@media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
`;
