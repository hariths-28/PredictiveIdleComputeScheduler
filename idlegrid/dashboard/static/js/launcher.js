/** "Start a job": three ready-made jobs, or your own file. */

import { html } from "./html.js";

const PRESETS = [
  ["pi", "Estimate π", "random sampling"],
  ["matrix", "Matrix stress test", "heavy CPU use"],
  ["ml", "Train a random forest", "scikit-learn"],
];

export const launcher = () => html`
  <div class="launcher">
    ${PRESETS.map(([id, name, text]) => html`
      <button data-action="runPreset" data-id="${id}"><b>${name}</b><small>${text}</small></button>`)}
    <label class="upload" data-drop>
      <input type="file" accept=".py,.zip" data-action="uploadJob">
      <b>Run your own file</b><small>choose or drop a .py or a job .zip</small>
    </label>
  </div>`;
