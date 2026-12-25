/** One tuning study. */

import { get } from "../api.js";
import { barChart, trialChart } from "../charts.js";
import { duration, jobBadge, number } from "../format.js";
import { html } from "../html.js";
import { studyBadge } from "./studies.js";

let study = null;
let missing = false;

export function open() {
  study = null;
  missing = false;
}

export async function refresh(state) {
  const id = state.id;
  try {
    const found = await get(`/hpo/studies/${encodeURIComponent(id)}`);
    if (id === state.id) study = found;
  } catch (error) {
    if (error.status !== 404) throw error;
    missing = true;
  }
}

export function parts(state) {
  if (missing) return { missing: html`<p class="empty">There is no study ${state.id}.</p>` };
  if (!study) return { wait: html`<p class="empty">Loading…</p>` };
  const s = study;
  const mine = state.me?.is_admin || state.me?.user_id === s.user_id;
  const hostname = (id) => state.snapshot.nodes.find((n) => n.node_id === id)?.hostname ?? id ?? "–";
  const tile = (label, value, note) => html`<div class="tile"><span>${label}</span><b>${value}</b><small>${note}</small></div>`;
  return {
    head: html`<p class="crumb"><a href="#/hpo">Tuning</a> / ${s.study_id}</p>
      <div class="title"><h1>${s.name}</h1>${studyBadge(s.status)}<span class="buttons">
        ${mine && s.status === "RUNNING" ? html`<button class="danger" data-action="cancelStudy" data-id="${s.study_id}">Stop study</button>` : ""}</span></div>
      <div class="tiles">
        ${tile("Best value", number(s.best_value), s.best_trial_number === null ? "" : `trial ${s.best_trial_number}`)}
        ${tile("Trials done", `${s.completed} of ${s.n_trials}`, `${s.in_flight} on their way, ${s.failed} failed`)}
        ${tile("Time so far", duration(s.wall_time_sec), "")}
        ${tile("Speed-up", s.speedup_estimate ? `${s.speedup_estimate.toFixed(1)}×` : "–",
          `estimate: one after another would take ${duration(s.sequential_estimate_sec)}`)}
      </div>`,
    chart: html`<div class="columns"><div class="panel"><h2>Value of each trial</h2>
        ${trialChart(s.trials, s.direction, s.n_trials)}</div>
      <div class="panel"><h2>Finished trials per laptop</h2>${perLaptop(s, hostname)}
        <h2>Best parameters</h2>${s.best_params ? html`<dl>${Object.entries(s.best_params).map(([name, value]) => html`
          <dt>${name}</dt><dd>${typeof value === "number" ? number(value) : value}</dd>`)}</dl>` : html`<p class="empty">None yet.</p>`}
      </div></div>`,
    trials: html`<h2>Trials</h2><div class="scroll"><table>
      <thead><tr><th class="n">#</th><th>Status</th><th>Laptop</th><th class="n">Value</th><th class="n">Work</th><th class="n">Attempts</th><th>Parameters</th></tr></thead>
      <tbody>${s.trials.map((t) => html`<tr>
        <td class="n"><a href="#/jobs/${t.job_id}">${t.trial_number}</a></td><td>${jobBadge(t.status)}</td><td>${hostname(t.node_id)}</td>
        <td class="n">${number(t.value)}</td><td class="n">${duration(t.active_seconds)}</td><td class="n">${t.attempts}</td>
        <td><small>${Object.entries(t.params).map(([k, v]) => `${k}=${typeof v === "number" ? number(v, 3) : v}`).join(", ")}</small></td>
      </tr>`)}</tbody></table></div>`,
  };
}

function perLaptop(s, hostname) {
  const counts = new Map();
  for (const t of s.trials) if (t.status === "COMPLETED") counts.set(t.node_id, (counts.get(t.node_id) ?? 0) + 1);
  if (!counts.size) return html`<p class="empty">None yet.</p>`;
  const rows = [...counts].sort((a, b) => b[1] - a[1]);
  return barChart(rows.map(([id, count]) => ({ label: hostname(id), value: count, text: String(count) })));
}
