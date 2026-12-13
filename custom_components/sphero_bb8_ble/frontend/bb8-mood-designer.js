// BB-8 mood designer panel. Home Assistant loads this module and creates the element.
class BB8MoodDesigner extends HTMLElement {
  set hass(hass) {
    this._hass = hass;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" }).textContent = "BB-8 mood designer";
    }
  }
}

if (!customElements.get("bb8-mood-designer")) {
  customElements.define("bb8-mood-designer", BB8MoodDesigner);
}
