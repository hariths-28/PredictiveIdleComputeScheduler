/** Home page: every laptop, live. */

import { get } from "../api.js";
import { ago, duration, nodeBadge } from "../format.js";
import { html } from "../html.js";
import { launcher } from "../launcher.js";

const OS = { Windows: ["⊞", "Windows"], Darwin: ["⌘", "macOS"], Linux: ["›_", "Linux"] };
const NO_INPUT = { NONE: "Keyboard and mouse can't be read", COARSE: "Owner's input is read only roughly" };
let totals = null;

export async function refresh() {
  totals = await get("/metrics/summary");
}

export function parts(state) {
  const { nodes, jobs } = state.snapshot;
  const online = nodes.filter((n) => n.status !== "OFFLINE");
  const free = online.filter((n) => n.status.startsWith("IDLE"));
  const count = (...statuses) => jobs.filter((j) => statuses.includes(j.status)).length;
  return {
    tiles: html`<div class="tiles">
      ${tile("Laptops online", online.length, `of ${nodes.length}`)}
      ${tile("Free right now", free.length, "waiting for a job")}
      ${tile("Jobs on laptops", count("RUNNING", "PAUSED", "ASSIGNED"), `${count("QUEUED")} waiting`)}
      ${tile("Work lost, last 24 hours", duration(totals?.wasted_compute_sec), "by jobs that had to start again")}
    </div>`,
    launch: html`<h2>Start a job</h2>${launcher()}`,
    laptops: html`<h2>Laptops</h2>
      ${nodes.length
        ? html`<div class="cards">${nodes.map((n) => card(n, state))}</div>`
        : html`<p class="empty">No laptop has connected yet. Start the agent on one with: idlegrid-agent run</p>`}`,
  };
}

const tile = (label, value, note) =>
  html`<div class="tile"><span>${label}</span><b>${value}</b><small>${note}</small></div>`;

function card(n, state) {
  const [icon, os] = OS[n.os] ?? ["▢", n.os];
  const paused = n.current_attempt_status === "PAUSED";
  const offline = n.status === "OFFLINE";
  return html`
    <article class="card ${offline ? "offline" : ""}">
      <header>
        <div><h3>${n.hostname}</h3>
          <small><span aria-hidden="true">${icon}</span> ${os} · ${n.owner_name}</small></div>
        ${nodeBadge(n.status)}
      </header>
      ${offline ? "" : html`
        ${meter("CPU", n.metrics?.cpu_percent)}
        ${meter("Memory", n.metrics?.ram_percent)}`}
      ${n.current_job_id ? html`
        <p class="job-line ${paused ? "paused" : ""}">
          ${paused ? "❚❚ Paused for the owner:" : "▶ Working on"}
          <a href="#/jobs/${n.current_job_id}">${jobName(state, n.current_job_id)}</a></p>` : ""}
      ${prediction(n)}
      <dl>
        <dt>Power</dt><dd>${power(n.power)}</dd>
        <dt>Speed</dt><dd title="1.0 is the coordinator">${n.perf_score?.toFixed(2) ?? "–"}×</dd>
        <dt>Heard from</dt><dd>${ago(n.last_heartbeat_at, state.now())}</dd>
      </dl>
      ${NO_INPUT[n.input_precision] ? html`<p class="warning">▲ ${NO_INPUT[n.input_precision]}</p>` : ""}
      ${buttons(n, state)}
    </article>`;
}

function meter(label, percent) {
  if (percent === undefined) return "";
  return html`<div class="meter"><span>${label}</span>
    <span class="track"><span style="width:${Math.min(100, percent)}%"></span></span><b>${Math.round(percent)}%</b></div>`;
}

function power(p) {
  if (!p || p.on_ac_power === null) return "No battery found";
  const battery = p.battery_percent === null ? "" : `, ${Math.round(p.battery_percent)}%`;
  return (p.on_ac_power ? "Plugged in" : "On battery") + battery;
}

const jobName = (state, id) => state.snapshot.jobs.find((j) => j.job_id === id)?.job_name ?? id;

/** Two values on one scale of two hours: a careful guess (q20) and a typical one (q50). */
function prediction(n) {
  const p = n.prediction;
  if (!n.status.startsWith("IDLE") || !p || p.method === "none") return "";
  const minutes = (sec) => Math.round(sec / 60);
  const width = (sec) => Math.min(100, sec / 72);
  const source = p.method === "model" ? "" : ` (${p.method.replaceAll("_", " ")})`;
  return html`<div class="prediction" data-tip="4 times out of 5 it stays free longer than ${minutes(p.q20_sec)} min">
    <span>Likely free for ${minutes(p.q20_sec)} to ${minutes(p.q50_sec)} min${source}</span>
    <span class="track"><span class="typical" style="width:${width(p.q50_sec)}%"></span>
      <span class="careful" style="width:${width(p.q20_sec)}%"></span></span></div>`;
}

function buttons(n, state) {
  const mine = state.me?.is_admin || state.me?.user_id === n.owner_user_id;
  const simulated = n.node_id.startsWith("node-sim-") && n.status !== "OFFLINE";
  if (!mine && !simulated) return "";
  const here = n.host_state === "ACTIVE";
  return html`<footer>
    ${simulated ? html`<button data-action="${here ? "ownerLeaves" : "ownerReturns"}" data-id="${n.node_id}">
      ${here ? "Owner leaves" : "Owner comes back"}</button>` : ""}
    ${mine ? html`<button class="quiet" data-action="${n.accepting_jobs ? "drainNode" : "undrainNode"}" data-id="${n.node_id}">
      ${n.accepting_jobs ? "Give no new jobs" : "Give jobs again"}</button>` : ""}
  </footer>`;
}
