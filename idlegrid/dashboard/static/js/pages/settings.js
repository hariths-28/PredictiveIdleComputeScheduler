/** Login, and the admin's switches. */

import { get } from "../api.js";
import { html } from "../html.js";

const POLICIES = [
  ["predictive", "Predictive: fits each job into the predicted free time"],
  ["reactive_longest_idle", "Reactive: the laptop that has been idle longest"],
  ["fifo_any", "First come, first served: any idle laptop"],
  ["random", "Random idle laptop"],
];
let config = null;

export function open() {
  config = null;
}

export async function refresh(state) {
  if (state.me?.is_admin && !config) config = await get("/admin/config");
}

export function parts(state) {
  const active = state.snapshot?.active_policy ?? config?.scheduler.policy;
  return {
    you: html`<h1>Settings</h1><div class="panel"><h2>You</h2>
      <dl><dt>Logged in as</dt><dd>${state.me?.display_name}${state.me?.is_admin ? " (admin)" : ""}</dd>
        <dt>Coordinator</dt><dd>${location.origin}</dd></dl>
      <button data-action="logOut">Log out</button></div>`,
    policy: html`<div class="panel"><h2>Scheduling policy</h2>
      ${state.me?.is_admin ? html`<select data-action="setPolicy" data-id="policy" aria-label="Scheduling policy">
        ${POLICIES.map(([name, text]) => html`<option value="${name}" ${name === active ? "selected" : ""}>${text}</option>`)}</select>`
        : html`<p>${POLICIES.find(([name]) => name === active)?.[1] ?? active}</p>`}</div>`,
    ...(config && { runtime: html`<form class="panel" data-action="setRuntime"><h2>Waiting times</h2>
      <p>Shorter times make a live demo easier to follow.</p>
      <label>Move a paused job after <input name="migrate_after_sec" type="number" min="5" value="${config.scheduler.migrate_after_sec}"> seconds</label>
      <label>Resume once the owner is away for <input name="resume_after_idle_sec" type="number" min="3" value="${config.scheduler.resume_after_idle_sec}"> seconds</label>
      <button class="primary">Save</button></form>` }),
  };
}
