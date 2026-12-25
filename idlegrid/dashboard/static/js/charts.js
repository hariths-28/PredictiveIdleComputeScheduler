/** Small SVG charts. Every mark has a tooltip, and the same numbers are in a table on the page. */

import { number } from "./format.js";
import { html } from "./html.js";

/** About `count` round numbers covering low..high. */
export function ticks(low, high, count = 4) {
  if (low === high) return [low];
  const rough = (high - low) / count;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= rough);
  const values = [];
  for (let v = Math.ceil(low / step) * step; v <= high + step / 1e6; v += step) values.push(Number(v.toPrecision(12)));
  return values;
}

/** Each trial as a dot, and the best value so far as a stepped line. */
export function trialChart(trials, direction, total) {
  const done = trials.filter((t) => t.value !== null);
  if (!done.length) return html`<p class="empty">The chart appears when the first trial is done.</p>`;
  const [W, H, left, right, top, bottom] = [600, 260, 60, 90, 12, 40];
  const values = done.map((t) => t.value);
  let [low, high] = [Math.min(...values), Math.max(...values)];
  const pad = (high - low || Math.abs(high) || 1) * 0.08;
  [low, high] = [low - pad, high + pad];
  const x = (n) => left + ((W - left - right) * n) / Math.max(1, total - 1);
  const y = (v) => top + (H - top - bottom) * (1 - (v - low) / (high - low));
  const better = direction === "maximize" ? Math.max : Math.min;

  let best = done[0].value;
  let path = "";
  for (const t of done) {
    best = better(best, t.value);
    path += path ? `H${x(t.trial_number)}V${y(best)}` : `M${x(t.trial_number)},${y(best)}`;
  }
  const last = done.at(-1).trial_number;
  const trialTicks = ticks(0, total - 1, 6).filter(Number.isInteger);
  return html`
    <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Value of each trial and the best value so far">
      ${ticks(low, high, 5).map((v) => html`
        <line class="grid" x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}"/>
        <text class="tick" x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${number(v)}</text>`)}
      ${trialTicks.map((n) => html`<text class="tick" x="${x(n)}" y="${H - bottom + 18}" text-anchor="middle">${n}</text>`)}
      <text class="tick" x="${(left + W - right) / 2}" y="${H - 4}" text-anchor="middle">Trial</text>
      <path class="best-line" d="${path}"/>
      ${done.map((t) => html`
        <g tabindex="0" data-tip="Trial ${t.trial_number}: ${number(t.value, 6)}">
          <circle class="hit" cx="${x(t.trial_number)}" cy="${y(t.value)}" r="12"/>
          <circle class="dot" cx="${x(t.trial_number)}" cy="${y(t.value)}" r="4.5"/>
        </g>`)}
      <text class="label" x="${x(last) + 10}" y="${y(best) + 4}">best ${number(best)}</text>
    </svg>
    <p class="legend"><span class="key dot-key"></span> one trial <span class="key line-key"></span> best so far</p>`;
}

/** Horizontal bars. rows: [{label, value, text, tip, spread?}]; spread is one standard deviation. */
export function barChart(rows) {
  const largest = Math.max(...rows.map((r) => r.value + (r.spread ?? 0)), 1e-9);
  const width = (v) => `${(100 * Math.max(0, v)) / largest}%`;
  return html`<div class="bars">${rows.map((r) => html`
    <span class="bar-label">${r.label}</span>
    <span class="bar-track" tabindex="0" data-tip="${r.tip ?? `${r.label}: ${r.text}`}">
      <span class="bar" style="width:${width(r.value)}"></span>
      ${r.spread ? html`<span class="whisker" style="left:${width(r.value - r.spread)};right:calc(100% - ${width(r.value + r.spread)})"></span>` : ""}
    </span>
    <span class="bar-value">${r.text}</span>`)}</div>`;
}
