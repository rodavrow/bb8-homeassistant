// Thin wrapper over the designer's WebSocket commands (websocket.py). Any user may call
// them except save, approve and delete, which the server keeps to admins.

const PREFIX = "sphero_bb8_ble/moods";

export class MoodApi {
  constructor(hass) {
    this.hass = hass;
  }

  _send(kind, fields = {}) {
    return this.hass.connection.sendMessagePromise({ type: `${PREFIX}/${kind}`, ...fields });
  }

  list() { return this._send("list"); }
  get(name) { return this._send("get", { name }); }
  save(mood, replace = false) { return this._send("save", { mood, replace }); }
  submit(mood) { return this._send("submit", { mood }); }
  approve(name, replace = false) { return this._send("approve", { name, replace }); }
  remove(name) { return this._send("delete", { name }); }
  discard(name) { return this._send("discard", { name }); }
  devices() { return this._send("devices"); }

  preview(mood, options) {
    return this._send("preview", { mood, ...withoutEmpty(options) });
  }

  play(mood, options) {
    return this._send("play", { mood, ...withoutEmpty(options) });
  }

  // Resolves to an unsubscribe function; callback gets {name, change} per library change.
  subscribeChanges(callback) {
    return this.hass.connection.subscribeMessage(callback, { type: `${PREFIX}/subscribe` });
  }
}

function withoutEmpty(options) {
  return Object.fromEntries(
    Object.entries(options).filter(([, value]) => value !== undefined && value !== null && value !== "")
  );
}

// A refused command rejects with {code, message}; anything else is shown as text.
export function errorText(error) {
  if (error && typeof error === "object" && error.message) return error.message;
  return String(error);
}

// The server says this when a name is taken and replace wasn't chosen (moods/designer.py).
export function isNameTaken(error) {
  return errorText(error).includes("already exists");
}
