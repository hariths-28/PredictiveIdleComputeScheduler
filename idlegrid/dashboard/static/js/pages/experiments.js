/** Compares scheduling policies over measured runs. */

import { get } from "../api.js";
import { barChart } from "../charts.js";
import { ago, duration, percent } from "../format.js";
import { html } from "../html.js";

const MEASURES = [
  ["makespan_sec", "Time until all jobs were done", duration],
  ["wasted_compute_sec", "Work lost", duration],
  ["preemptions", "Pauses", (v) => v.toFixed(1)],
  ["goodput", "Share of work that counted", percent],
];
let runs = null;

export async function refresh(state) {
  if (state.me?.is_admin) runs = await get("/experiments");
}

export function parts(state) {
  if (!state.me?.is_admin) return { denied: html`<h1>Experiments</h1><p class="empty">Only admins can see experiment runs.</p>` };
  if (!runs?.length) {
    return { none: html`<h1>Experiments</h1><p class="empty">${runs ? html`No runs yet. Start one with:<br>
      <code>gridctl experiment start pilot --policy reactive_longest_idle</code>` : "Loading…"}</p>` };
  }
  const finished = runs.filter((r) => r.summary?.jobs_completed);
  return {
    chart: html`<h1>Experiments</h1>
      ${finished.length ? html`<h2>Average per policy</h2><div class="columns">${MEASURES.map((m) => comparison(finished, ...m))}</div>
        <p class="legend">The thin line is one standard deviation, shown when a policy has two or more runs.</p>` : ""}`,
    table: html`<h2>Runs</h2><div class="scroll"><table>
      <thead><tr><th>Run</th><th>Policy</th><th>Started</th><th class="n">Jobs done</th><th class="n">All done in</th><th class="n">Work lost</th><th class="n">Pauses</th><th class="n">Moves</th><th class="n">Work that counted</th></tr></thead>
      <tbody>${runs.map((r) => html`<tr>
        <td>${r.name}<small>${r.run_id}${r.is_active ? " · still going" : ""}</small></td><td>${r.policy}</td><td>${ago(r.started_at, state.now())}</td>
        ${r.summary ? html`<td class="n">${r.summary.jobs_completed} of ${r.summary.jobs_total}</td>
          <td class="n">${duration(r.summary.makespan_sec)}</td><td class="n">${duration(r.summary.wasted_compute_sec)}</td>
          <td class="n">${r.summary.preemptions}</td><td class="n">${r.summary.migrations}</td><td class="n">${percent(r.summary.goodput)}</td>`
          : html`<td colspan="6"></td>`}</tr>`)}</tbody></table></div>`,
  };
}

function comparison(finished, field, title, format) {
  const byPolicy = Map.groupBy(finished.filter((r) => r.summary[field] !== null), (r) => r.policy);
  const rows = [...byPolicy].sort().map(([policy, group]) => {
    const values = group.map((r) => r.summary[field]);
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    const spread = values.length > 1
      ? Math.sqrt(values.reduce((sum, v) => sum + (v - mean) ** 2, 0) / (values.length - 1)) : 0;
    const tip = `${policy}: ${format(mean)}, ${values.length} run${values.length === 1 ? "" : "s"}`;
    return { label: policy, value: mean, text: format(mean), spread, tip };
  });
  return html`<div class="panel"><h3>${title}</h3>${barChart(rows)}</div>`;
}
