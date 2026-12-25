/** Builds HTML safely: html`<b>${name}</b>` escapes every value, unless it was made by html`` itself. */

class Safe {
  constructor(text) { this.text = text; }
  toString() { return this.text; }
}

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function render(value) {
  if (value instanceof Safe) return value.text;
  if (Array.isArray(value)) return value.map(render).join("");
  if (value === null || value === undefined || value === false) return "";
  return String(value).replace(/[&<>"']/g, (char) => ESCAPES[char]);
}

export function html(strings, ...values) {
  return new Safe(strings.reduce((text, part, i) => text + render(values[i - 1]) + part));
}
