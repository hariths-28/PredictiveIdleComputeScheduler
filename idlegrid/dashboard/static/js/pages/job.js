/** One job: its attempts on a time line, and its output as it appears. */

import { get } from "../api.js";
import { ago, duration, endReason, jobBadge } from "../format.js";
import { html } from "../html.js";

const FINISHED = ["COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"];
const LOG_MS = 1000;
let job = null;
let missing = false;

export function open(state) {
  job = null;
  missing = false;
  followLog(state, state.id);
}

export async function refresh(state) {
  const id = state.id;
  try {
    const found = await get(`/jobs/${encodeURIComponent(id)}`);
    if (id === state.id) job = found;
  } catch (error) {
    if (error.status !== 404) throw error;
    missing = true;
  }
}

/** Fetches new log text by offset and adds it, until the job is done or the page is left. */
async function followLog(state, id) {
  let offset = 0;
  const here = () => state.id === id && location.hash.startsWith("#/jobs/");
  while (here()) {
    const chunk = await get(`/jobs/${encodeURIComponent(id)}/logs?offset=${offset}`).catch(() => null);
    const box = document.getElementById("log");
    if (!here()) return;
    if (chunk && box) {
      const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      if (offset === 0 && chunk.text) box.textContent = "";
      box.append(chunk.text);
      offset = chunk.next_offset;
      if (atBottom) box.scrollTop = box.scrollHeight;
      if (chunk.complete) {
        if (offset === 0) box.textContent = "The job printed nothing.";
        return;
      }
      if (chunk.text) continue;
    }
    await new Promise((done) => setTimeout(done, LOG_MS));
  }
}

// The parts keep their names while loading, or the log box would be replaced and lose its text.
export function parts(state) {
  if (missing) return { head: html`<p class="empty">There is no job ${state.id}.</p>` };
  if (!job) return { head: html`<p class="empty">Loading…</p>`, timeline: "", log: LOG };
  return { head: head(state), timeline: timeline(state), log: LOG };
}

const LOG = html`<h2>Output</h2><pre id="log" class="log" tabindex="0">Waiting for output…</pre>`;

function head(state) {
  const mine = state.me?.is_admin || state.me?.user_id === job.user_id;
  const button = (action, text, style = "") => html`<button class="${style}" data-action="${action}" data-id="${job.job_id}">${text}</button>`;
  return html`
    <p class="crumb"><a href="#/jobs">Jobs</a> / ${job.job_id}</p>
    <div class="title"><h1>${job.job_name}</h1>${jobBadge(job.status)}
      <span class="buttons">
        ${mine && job.status === "RUNNING" ? button("pauseJob", "Pause") : ""}
        ${mine && job.status === "PAUSED" ? button("resumeJob", "Resume") : ""}
        ${mine && !FINISHED.includes(job.status) ? button("cancelJob", "Cancel job", "danger") : ""}
        ${job.artifact_files.length ? button("downloadResult", "Download result", "primary") : ""}
      </span></div>
    ${job.error_message ? html`<p class="warning">✕ ${job.error_message}</p>` : ""}
    <div class="tiles">
      ${fact("Laptop", job.assigned_hostname ?? "–")}
      ${fact("Work done", duration(job.active_seconds))}
      ${fact("Paused", `${job.pause_count}×`, duration(job.total_pause_duration_sec))}
      ${fact("Work lost", duration(job.wasted_seconds), `${job.attempts_count} attempt${job.attempts_count === 1 ? "" : "s"}`)}
      ${fact("Submitted", ago(job.created_at, state.now()))}
    </div>`;
}

const fact = (label, value, note = "") => html`<div class="tile"><span>${label}</span><b>${value}</b><small>${note}</small></div>`;

/** One bar per attempt on a shared time axis. We know how long it was paused in total, not when. */
function timeline(state) {
  if (!job.attempts.length) return html`<h2>Attempts</h2><p class="empty">Waiting for a free laptop.</p>`;
  const start = job.attempts[0].assigned_at;
  const end = Math.max(...job.attempts.map((a) => a.ended_at ?? state.now()));
  const scale = 100 / Math.max(1, end - start);
  const row = (a) => {
    const stop = a.ended_at ?? state.now();
    const waiting = (a.started_at ?? stop) - a.assigned_at;
    const paused = Math.min(a.total_pause_duration_sec, stop - a.assigned_at - waiting);
    const segment = (kind, text, seconds) => seconds > 0 && html`
      <span class="${kind}" tabindex="0" style="flex-grow:${seconds.toFixed(1)}" data-tip="${text}: ${duration(seconds)}"></span>`;
    return html`<tr>
      <td>${a.attempt_no}</td><td>${a.hostname}</td><td>${jobBadge(a.status)}</td>
      <td class="lane"><div style="margin-left:${(a.assigned_at - start) * scale}%;width:${Math.max(1, (stop - a.assigned_at) * scale)}%">
        ${segment("waiting", "Starting", waiting)}
        ${segment("working", "Running", stop - a.assigned_at - waiting - paused)}
        ${segment("paused", "Paused in total", paused)}</div></td>
      <td class="n">${duration(a.active_seconds)}</td><td class="n">${a.pause_count}</td><td>${endReason(a.end_reason)}</td></tr>`;
  };
  return html`<h2>Attempts</h2>
    <div class="scroll"><table class="timeline">
      <thead><tr><th>#</th><th>Laptop</th><th>Status</th><th>From start to end: ${duration(end - start)}</th>
        <th class="n">Work</th><th class="n">Pauses</th><th>Ended because</th></tr></thead>
      <tbody>${job.attempts.map(row)}</tbody></table></div>
    <p class="legend"><span class="key waiting"></span> starting <span class="key working"></span> running
      <span class="key paused"></span> paused (all pauses added up, shown at the end of the bar)</p>`;
}
