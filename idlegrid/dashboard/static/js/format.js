/** Turns numbers and statuses into words. */

import { html } from "./html.js";

export function duration(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  if (seconds < 60) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ${Math.round(seconds % 60)} s`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** "12 s ago", with the exact local time on hover. `now` is the server's clock. */
export function ago(timestamp, now) {
  if (!timestamp) return "–";
  const seconds = Math.max(0, now - timestamp);
  const exact = new Date(timestamp * 1000).toLocaleString();
  const text = seconds < 60 ? `${Math.round(seconds)} s`
    : seconds < 3600 ? `${Math.floor(seconds / 60)} min`
    : seconds < 86400 ? `${Math.floor(seconds / 3600)} h`
    : `${Math.floor(seconds / 86400)} days`;
  return html`<span title="${exact}">${text} ago</span>`;
}

export function number(value, digits = 4) {
  return value === null || value === undefined ? "–" : String(Number(value.toPrecision(digits)));
}

export function percent(value) {
  return value === null || value === undefined ? "–" : `${(100 * value).toFixed(1)}%`;
}

/** Status -> [symbol, label, colour class]. Never colour alone, so it also works for colour-blind people. */
const NODE_STATUS = {
  IDLE_SAFE: ["●", "Idle, likely to stay", "good"],
  IDLE_RISKY: ["○", "Idle", "good"],
  HOST_ACTIVE: ["◆", "Owner is here", "warn"],
  HOST_BUSY: ["▲", "Owner's programs busy", "warn"],
  RUNNING_JOB: ["▶", "Running a job", "info"],
  DRAINING: ["◇", "Taking no jobs", "muted"],
  UNSCHEDULABLE: ["✕", "Can't take jobs", "bad"],
  OFFLINE: ["–", "Offline", "muted"],
};

const JOB_STATUS = {
  QUEUED: ["…", "Waiting", "muted"],
  ASSIGNED: ["→", "Starting", "info"],
  RUNNING: ["▶", "Running", "info"],
  PAUSED: ["❚❚", "Paused", "warn"],
  COMPLETED: ["✓", "Completed", "good"],
  FAILED: ["✕", "Failed", "bad"],
  TIMED_OUT: ["✕", "Over its time limit", "bad"],
  CANCELLED: ["⊘", "Cancelled", "muted"],
  MIGRATED: ["↷", "Moved to another laptop", "warn"],
  LOST: ["✕", "Laptop lost", "bad"],
};

function badge([symbol, label, colour]) {
  return html`<span class="badge ${colour}"><span aria-hidden="true">${symbol}</span> ${label}</span>`;
}

export const nodeBadge = (status) => badge(NODE_STATUS[status] ?? ["?", status, "muted"]);
export const jobBadge = (status) => badge(JOB_STATUS[status] ?? ["?", status, "muted"]);

const END_REASONS = {
  owner_active: "the owner stayed",
  node_offline: "the laptop went offline",
  agent_restarted: "the agent restarted",
  start_timeout: "it never started",
  time_limit: "time limit",
  timed_out: "time limit",
  completed: "finished",
};
export const endReason = (reason) => (reason ? END_REASONS[reason] ?? reason.replaceAll("_", " ") : "–");
