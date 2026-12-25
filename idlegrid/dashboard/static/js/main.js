/** Starts the dashboard: login, live connection, and switching between pages. */

import { clearToken, get, getToken, setToken } from "./api.js";
import { actions } from "./actions.js";
import { html } from "./html.js";
import * as experiments from "./pages/experiments.js";
import * as job from "./pages/job.js";
import * as jobs from "./pages/jobs.js";
import * as nodes from "./pages/nodes.js";
import * as settings from "./pages/settings.js";
import * as studies from "./pages/studies.js";
import * as study from "./pages/study.js";

// A page has parts(state), returning {name: html}, and optionally open(state, id) and refresh(state).
const PAGES = { nodes, jobs, hpo: studies, experiments, settings };
const DETAIL_PAGES = { jobs: job, hpo: study };
const REFRESH_MS = 3000;

const state = { snapshot: null, me: null, id: null, now: () => Date.now() / 1000 };
const pageElement = document.getElementById("page");
let page = null;
let socket = null;
let pointerDown = false;
let visit = 0;

// ── Drawing ──
/** Each part is replaced only when its HTML changed, so open menus and scroll positions survive. */
function draw() {
  if (!page || pointerDown) return;
  const parts = state.snapshot || page === settings ? page.parts(state) : { wait: html`<p class="empty">Loading…</p>` };
  const names = Object.keys(parts);
  const shown = [...pageElement.children].map((element) => element.dataset.part);
  if (names.join() !== shown.join()) {
    pageElement.replaceChildren(...names.map((name) => {
      const section = document.createElement("section");
      section.dataset.part = name;
      return section;
    }));
  }
  for (const section of pageElement.children) {
    const text = String(parts[section.dataset.part]);
    if (section.shownHtml === text) continue;
    const focus = section.contains(document.activeElement) ? document.activeElement.dataset : null;
    section.innerHTML = text;
    section.shownHtml = text;
    if (focus?.action) {
      section.querySelector(`[data-action="${focus.action}"][data-id="${CSS.escape(focus.id ?? "")}"]`)?.focus();
    }
  }
}

// ── Pages ──
async function refresh() {
  const thisVisit = visit;
  try {
    await page?.refresh?.(state);
  } catch (error) {
    if (error.status === 401) return logOut();
    if (thisVisit === visit && error.status) toast(error.message);
  }
  if (thisVisit === visit) draw();
}

function openPage() {
  if (!getToken()) return showLogin();
  const [, name, id] = location.hash.split("/");
  page = (id && DETAIL_PAGES[name]) || PAGES[name] || nodes;
  visit += 1;
  state.id = id ? decodeURIComponent(id) : null;
  for (const link of document.querySelectorAll("#nav a")) {
    link.toggleAttribute("aria-current", link.hash === `#/${PAGES[name] ? name : "nodes"}`);
  }
  pageElement.replaceChildren();
  page.open?.(state);
  draw();
  refresh();
}

function showLogin() {
  page = null;
  document.getElementById("connection").textContent = "";
  pageElement.innerHTML = html`
    <form class="panel login" id="login">
      <h1>Log in</h1>
      <p>Paste the token you got from the admin. It is kept only in this browser.</p>
      <label>Token <input name="token" type="password" autocomplete="off" required autofocus></label>
      <button class="primary">Log in</button>
    </form>`;
}

async function logIn(token) {
  setToken(token.trim());
  try {
    state.me = await get("/me");
  } catch (error) {
    clearToken();
    showLogin();
    return toast(error.status === 401 ? "That token is not known" : error.message);
  }
  connect();
  openPage();
}

function logOut() {
  clearToken();
  state.snapshot = state.me = null;
  socket?.close();
  showLogin();
}

// ── Live connection ──
function connect() {
  socket?.close();
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const current = new WebSocket(`${scheme}://${location.host}/ws/v1/telemetry?token=${encodeURIComponent(getToken())}`);
  socket = current;
  current.onmessage = (event) => {
    if (socket !== current) return;
    state.snapshot = JSON.parse(event.data);
    // Ages use the coordinator's clock, because this computer's clock may be wrong.
    const offset = state.snapshot.server_time - Date.now() / 1000;
    state.now = () => Date.now() / 1000 + offset;
    showConnection(true);
    draw();
  };
  current.onclose = (event) => {
    if (socket !== current || !getToken()) return;
    if (event.code === 4401) return logOut();
    showConnection(false);
    setTimeout(() => socket === current && connect(), 2000);
  };
}

function showConnection(live) {
  const element = document.getElementById("connection");
  element.className = `connection ${live ? "live" : "lost"}`;
  element.textContent = live ? "● Live" : "✕ Connection lost, trying again…";
}

// ── Messages and events ──
let toastTimer;
function toast(message) {
  const element = document.getElementById("toast");
  element.textContent = message;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 6000);
}

/** Runs the action named in data-action, e.g. <button data-action="cancelJob" data-id="job_1">. */
async function act(element, event) {
  try {
    const message = await actions[element.dataset.action](element.dataset, element, event);
    if (message) toast(message);
    await refresh();
  } catch (error) {
    if (error.status === 401) return logOut();
    toast(error.message);
  }
}

document.addEventListener("click", (event) => {
  const element = event.target.closest("button[data-action]");
  if (element?.dataset.action === "logOut") logOut();
  else if (element) act(element, event);
});
document.addEventListener("change", (event) => {
  if (event.target.matches("input[data-action], select[data-action]")) act(event.target, event);
});
document.addEventListener("submit", (event) => {
  event.preventDefault();
  if (event.target.id === "login") logIn(new FormData(event.target).get("token"));
  else if (event.target.dataset.action) act(event.target, event);
});
document.addEventListener("dragover", (event) => {
  if (event.target.closest?.("[data-drop]")) event.preventDefault();
});
document.addEventListener("drop", (event) => {
  const zone = event.target.closest?.("[data-drop]");
  if (!zone) return;
  event.preventDefault();
  const input = zone.querySelector("input[type=file]");
  act(input, event);
});
// Redrawing between press and release would swallow the click.
document.addEventListener("pointerdown", () => { pointerDown = true; });
for (const name of ["pointerup", "pointercancel"]) {
  document.addEventListener(name, () => setTimeout(() => { pointerDown = false; }, 0));
}

const tooltip = document.getElementById("tooltip");
function showTip(event) {
  const target = event.target.closest?.("[data-tip]");
  tooltip.hidden = !target;
  if (!target) return;
  tooltip.textContent = target.dataset.tip;
  const box = target.getBoundingClientRect();
  const left = Math.min(box.left + box.width / 2, innerWidth - tooltip.offsetWidth - 8);
  tooltip.style.left = `${Math.max(8, left)}px`;
  tooltip.style.top = `${Math.max(8, box.top - tooltip.offsetHeight - 8)}px`;
}
document.addEventListener("pointerover", showTip);
document.addEventListener("focusin", showTip);

window.addEventListener("hashchange", openPage);
setInterval(() => page && refresh(), REFRESH_MS);
if (getToken()) logIn(getToken());
else showLogin();
