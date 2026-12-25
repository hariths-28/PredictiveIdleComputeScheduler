/** Tuning studies. */

import { ago, number } from "../format.js";
import { html } from "../html.js";

export const studyBadge = (status) => {
  const [symbol, label, colour] = {
    RUNNING: ["▶", "Running", "info"],
    COMPLETED: ["✓", "Completed", "good"],
    FAILED: ["✕", "Failed", "bad"],
    CANCELLED: ["⊘", "Cancelled", "muted"],
  }[status];
  return html`<span class="badge ${colour}"><span aria-hidden="true">${symbol}</span> ${label}</span>`;
};

export function parts(state) {
  const { studies } = state.snapshot;
  return {
    list: html`<h1>Tuning</h1>
      <p>A study tries many parameter settings of one model, each as a job on whichever laptop is free.</p>
      ${studies.length ? html`<div class="scroll"><table>
        <thead><tr><th>Study</th><th>Status</th><th>Trials</th><th class="n">Failed</th><th class="n">Best value</th><th>Started</th></tr></thead>
        <tbody>${studies.map((s) => html`<tr>
          <td><a href="#/hpo/${s.study_id}">${s.name}</a><small>${s.study_id}</small></td>
          <td>${studyBadge(s.status)}</td>
          <td><div class="meter"><span class="track"><span style="width:${(100 * s.completed) / s.n_trials}%"></span></span>
            <b>${s.completed} of ${s.n_trials}</b></div></td>
          <td class="n">${s.failed}</td><td class="n">${number(s.best_value)}</td>
          <td>${ago(s.created_at, state.now())}</td></tr>`)}</tbody></table></div>`
        : html`<p class="empty">No studies yet. Start one with:<br>
          <code>gridctl hpo create examples/hpo/objective.py --space examples/hpo/space.json --n-trials 20</code></p>`}`,
  };
}
