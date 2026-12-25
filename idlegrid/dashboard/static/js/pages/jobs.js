/** All jobs, with filters. */

import { get } from "../api.js";
import { ago, duration, jobBadge } from "../format.js";
import { html } from "../html.js";
import { launcher } from "../launcher.js";

const FILTERS = {
  status: [["", "Any status"], ["active", "Not finished"], ["COMPLETED", "Completed"], ["FAILED", "Failed"], ["CANCELLED", "Cancelled"]],
  user: [["", "Everyone's jobs"], ["me", "My jobs"]],
  kind: [["", "All kinds"], ["plain", "Without tuning trials"]],
};
const ACTIVE = ["QUEUED", "ASSIGNED", "RUNNING", "PAUSED"];
const filter = { status: "", user: "", kind: "" };
let jobs = null;

export function setFilter(name, value) {
  filter[name] = value;
}

export async function refresh(state) {
  const query = new URLSearchParams({ limit: 200 });
  const statuses = { "": [], active: ACTIVE, FAILED: ["FAILED", "TIMED_OUT"] }[filter.status] ?? [filter.status];
  for (const status of statuses) query.append("status", status);
  if (filter.user) query.append("user", state.me.user_id);
  jobs = await get(`/jobs?${query}`);
}

export function parts(state) {
  // The live snapshot is newer than the list, so it wins where both have a job.
  const live = new Map(state.snapshot.jobs.map((j) => [j.job_id, j]));
  const shown = (jobs ?? []).map((j) => live.get(j.job_id) ?? j)
    .filter((j) => !filter.kind || j.study_id === null);
  return {
    launch: html`<h2>Start a job</h2>${launcher()}`,
    filters: html`<h2>Jobs</h2><div class="filters">${Object.entries(FILTERS).map(([name, options]) => html`
      <select data-action="filterJobs" data-id="${name}" aria-label="${name}">
        ${options.map(([value, text]) => html`<option value="${value}" ${filter[name] === value ? "selected" : ""}>${text}</option>`)}
      </select>`)}</div>`,
    table: shown.length ? table(shown, state) : html`<p class="empty">${jobs ? "No jobs here yet." : "Loading…"}</p>`,
  };
}

const table = (rows, state) => html`
  <div class="scroll"><table>
    <thead><tr><th>Job</th><th>Status</th><th>Laptop</th><th>Submitted</th>
      <th class="n">Work done</th><th class="n">Pauses</th><th class="n">Attempts</th><th class="n">Work lost</th></tr></thead>
    <tbody>${rows.map((j) => html`<tr>
      <td><a href="#/jobs/${j.job_id}">${j.job_name}</a><small>${j.job_id}</small></td>
      <td>${jobBadge(j.status)}</td>
      <td>${j.assigned_hostname ?? "–"}</td>
      <td>${ago(j.created_at, state.now())}</td>
      <td class="n">${duration(j.active_seconds)}</td>
      <td class="n">${j.pause_count}</td>
      <td class="n">${j.attempts_count}</td>
      <td class="n">${j.wasted_seconds ? duration(j.wasted_seconds) : "–"}</td>
    </tr>`)}</tbody></table></div>`;
