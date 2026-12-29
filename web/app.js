"use strict";
const $ = (id) => document.getElementById(id);
const pct = (v, d = 0) => (v < 0 ? "\u2212" : "") + Math.abs(100 * v).toFixed(d) + "%";
const usd = (v) => "$" + Math.round(v).toLocaleString("en-US");
const signed = (v, d = 1) => (v > 0 ? "+" : v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(d);
const month = (s) => new Date(s + "-15").toLocaleDateString("en-US", { month: "short", year: "numeric" });
const SHORT = { gaussian: "Textbook", history: "Plain history", analog: "Similar periods", forest: "Forest", regime: "Regime" };
const state = { years: 3, scenario: "none", recYears: 3 };
let meta, evidence, timer, ticket = 0;

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "class" ? (n.className = v) : n.setAttribute(k, v);
  n.append(...kids.filter((k) => k !== null));
  return n;
}
function svg(w, h, label) {
  const root = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  root.setAttribute("viewBox", `0 0 ${w} ${h}`);
  root.setAttribute("role", "img");
  root.setAttribute("aria-label", label);
  root.add = (tag, attrs, text, tip) => {
    const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (text !== undefined && text !== null) n.textContent = text;
    if (tip) hover(n, tip);
    root.append(n);
    return n;
  };
  return root;
}
function hover(n, text) {
  const tip = $("tip");
  n.addEventListener("pointermove", (e) => {
    tip.textContent = typeof text === "function" ? text(e) : text;
    tip.hidden = false;
    tip.style.left = Math.min(e.clientX + 14, innerWidth - 270) + "px";
    tip.style.top = e.clientY + 16 + "px";
  });
  n.addEventListener("pointerleave", () => (tip.hidden = true));
}
const line = (pts) => pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join("");

/* ---------- where answers come from: the local server, or engine.js on the public website ---------- */
const local = {
  meta: () => fetch("/api/meta").then((r) => r.json()),
  evidence: () => fetch("/api/evidence").then((r) => r.json()),
  async odds(q) {
    const r = await fetch("/api/odds", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(q) });
    const d = await r.json();
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Please check the amounts and the month.");
    return d;
  },
};
const online = typeof engine !== "undefined";
const source = online ? { meta: engine.meta, evidence: engine.evidence, odds: engine.answer } : local;

/* ---------- goal view ---------- */
function question() {
  return { as_of: $("asof").value, years: state.years, pot: +$("pot").value, goal: +$("goal").value,
    mix: +$("mix").value / 100, limit: +$("limit").value / 100, scenario: state.scenario };
}
async function ask() {
  const mine = ++ticket;
  $("mixOut").textContent = $("mix").value + "%";
  $("limitOut").textContent = $("limit").value + "%";
  let d;
  try {
    d = await source.odds(question());
  } catch (e) {
    if (mine === ticket) $("hero").replaceChildren(el("p", { class: "error" }, e.message));
    return;
  }
  if (mine !== ticket) return;
  draw(d);
}
const later = () => { clearTimeout(timer); timer = setTimeout(ask, 120); };

function draw(d) {
  hero(d); delta(d); mixChart(d); pathChart(d); conditions(d.conditions);
  document.body.dataset.ready = ticket;
}
function hero(d) {
  const a = d.after, box = $("hero");
  const badge = { ok: "\u2713 Odds shown", held_back: "\u25B2 Held back: treat as a range", no_number: "\u2715 No number" }[a.status];
  const left = el("div", {}, el("span", { class: "badge " + a.status, id: "badge" }, badge));
  if (a.status === "no_number") {
    left.append(el("p", { class: "big" }, "No odds"), el("p", { class: "say" }, "An input is missing, so any number would be a guess."));
  } else {
    left.append(el("p", { class: "big", id: "odds" }, a.status === "ok" ? pct(a.odds) : `${pct(a.low)} to ${pct(a.high)}`),
      el("p", { class: "say" }, `chance of having less than ${usd(d.goal)} in ${d.years} year${d.years > 1 ? "s" : ""}`));
  }
  if (a.flags.length) left.append(el("ul", { class: "reasons" }, ...a.flags.map((f) => el("li", {}, f.message))));
  else left.append(el("p", { class: "muted" }, a.source === "pool"
    ? "This is the learned pool. Its finished record was ahead of the textbook model at this date."
    : "This is the textbook model. The learned pool had not beaten it at this date."));
  const right = el("div", {});
  if (a.odds !== null) {
    right.append(el("h2", {}, "What each model says"), expertStrip(a, d.before));
    if (a.status === "ok") right.append(el("p", { class: "muted" }, a.inside_limit.exists
      ? `At or under your ${pct(d.limit)} limit, the most this estimate allows is ${pct(a.inside_limit.mix)} in stocks. The most cautious model allows ${pct(a.inside_limit.cautious_mix)}.`
      : `No mix here gets the chance down to ${pct(d.limit)}. A smaller goal, more savings or more time would.`));
  }
  box.replaceChildren(el("div", { class: "herogrid" }, left, right));
}
function expertStrip(a) {
  const W = 480, rowH = 27, x0 = 118, x1 = 440, top = Math.max(0.3, Math.ceil(a.high * 10 + 0.2) / 10);
  const s = svg(W, rowH * a.experts.length + 26, "Chance of falling short according to each model");
  const x = (v) => x0 + (x1 - x0) * v / top;
  for (let v = 0; v <= top + 1e-9; v += 0.1) {
    s.add("line", { x1: x(v), x2: x(v), y1: 0, y2: rowH * 5, stroke: "var(--grid)" });
    s.add("text", { x: x(v), y: rowH * 5 + 18, "text-anchor": "middle" }, pct(v));
  }
  a.experts.forEach((e, i) => {
    const y = rowH * (i + 0.5);
    s.add("text", { x: 0, y: y + 4.5 }, SHORT[e.id]);
    s.add("circle", { cx: x(e.odds), cy: y, r: 6.5, class: "dot", fill: e.id === "gaussian" ? "var(--grey)" : "var(--blue)", stroke: "var(--card)", "stroke-width": 2 });
    s.add("text", { x: x(e.odds) + 12, y: y + 4.5, class: "ink" }, pct(e.odds));
    s.add("rect", { x: 0, y: y - rowH / 2, width: W, height: rowH, fill: "transparent" }, null, `${e.name}: ${pct(e.odds, 1)}. Weight in the pool: ${pct(e.weight)}`);
  });
  return s;
}
function delta(d) {
  const sc = meta.scenarios.find((s) => s.id === state.scenario);
  $("stressDetail").textContent = sc.detail;
  if (state.scenario === "none") return $("delta").replaceChildren();
  const b = d.before, a = d.after;
  const cell = (cls, name, big, small) => el("div", { class: cls }, el("small", {}, name), el("b", {}, big), el("small", {}, small));
  const range = (r) => r.odds === null ? "no number" : `${pct(r.low)} to ${pct(r.high)}`;
  const diff = (k) => a.odds === null ? "no number" : signed(100 * (a[k] - b[k])) + " points";
  $("delta").replaceChildren(el("div", { class: "delta" },
    cell("", "Before", range(b), "range across models"), cell("now", "After", range(a), "range across models"),
    cell("", "Textbook model", diff("baseline_odds"), "change in its odds"), cell("", "Learned pool", diff("pool_odds"), "change in its odds")));
}
function mixChart(d) {
  const a = d.after, box = $("mixChart");
  if (a.odds === null) return box.replaceChildren(el("p", { class: "muted" }, "No curve while an input is missing."));
  const W = 600, H = 300, L = 54, R = 24, T = 14, B = 44;
  const top = Math.max(0.3, Math.ceil(Math.max(...a.by_mix.map((m) => m.high)) * 10) / 10);
  const x = (v) => L + (W - L - R) * v, y = (v) => H - B - (H - T - B) * v / top;
  const s = svg(W, H, "Chance of falling short for each stock share");
  for (let v = 0; v <= top + 1e-9; v += 0.1) {
    s.add("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--grid)" });
    s.add("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, pct(v));
  }
  [0, 0.2, 0.4, 0.6, 0.8, 1].forEach((v) => s.add("text", { x: x(v), y: H - B + 20, "text-anchor": "middle" }, pct(v)));
  s.add("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle" }, "Share in stocks");
  const up = a.by_mix.map((m) => [x(m.mix), y(m.high)]), lo = a.by_mix.map((m) => [x(m.mix), y(m.low)]).reverse();
  s.add("path", { d: line([...up, ...lo]) + "Z", fill: "var(--blue)", opacity: 0.16 });
  if (d.limit <= top) {
    s.add("line", { x1: L, x2: W - R, y1: y(d.limit), y2: y(d.limit), stroke: "var(--orange)", "stroke-width": 1.5, "stroke-dasharray": "5 4" });
  }
  s.add("path", { d: line(a.by_mix.map((m) => [x(m.mix), y(m.odds)])), fill: "none", stroke: "var(--blue)", "stroke-width": 2.5, "stroke-linejoin": "round" });
  s.add("circle", { cx: x(d.mix), cy: y(a.odds), r: 7, fill: "var(--blue)", stroke: "var(--card)", "stroke-width": 2 });
  a.by_mix.forEach((m) => s.add("rect", { x: x(m.mix) - 25, y: T, width: 50, height: H - T - B, fill: "transparent" }, null,
    `${pct(m.mix)} stocks: ${pct(m.odds)}. Models range from ${pct(m.low)} to ${pct(m.high)}`));
  box.replaceChildren(el("div", { class: "legend" }, key("var(--blue)", "Estimate shown"), key("color-mix(in srgb,var(--blue) 25%,var(--card))", "Range across models"), key("var(--orange)", "Your limit")), s);
}
const key = (c, t) => el("span", {}, el("i", { style: `background:${c}` }), t);

function pathChart(d) {
  const box = $("pathChart"), o = d.outcome, a = d.after;
  $("pathTitle").textContent = o ? "What happened next" : "Range of endings";
  if (a.odds === null) return box.replaceChildren(el("p", { class: "muted" }, "No range while an input is missing."));
  const W = 600, H = 300, L = 82, R = 88, T = 14, B = 44, n = d.years * 12, e = a.ending;
  const vals = [e.p10, e.p90, d.goal, d.pot, ...(o ? o.path : [])];
  const lo = Math.min(...vals) * 0.96, hi = Math.max(...vals) * 1.04;
  const x = (i) => L + (W - L - R) * i / n, y = (v) => H - B - (H - T - B) * (v - lo) / (hi - lo);
  const s = svg(W, H, "Range of ending amounts in today's money");
  const raw = (hi - lo) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw);
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    s.add("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--grid)" });
    s.add("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, usd(v));
  }
  for (let k = 0; k <= n; k += n > 36 ? 12 : n / 3) s.add("text", { x: x(k), y: H - B + 20, "text-anchor": "middle" }, k + (k === n ? " months" : ""));
  const fan = (p, q, op) => s.add("path", { d: `M${x(0)} ${y(d.pot)}L${x(n)} ${y(p)}V${y(q)}Z`, fill: "var(--blue)", opacity: op });
  fan(e.p10, e.p90, 0.13); fan(e.p25, e.p75, 0.18);
  s.add("line", { x1: L, x2: W - R, y1: y(d.goal), y2: y(d.goal), stroke: "var(--orange)", "stroke-width": 1.5, "stroke-dasharray": "5 4" });
  s.add("text", { x: W - R + 8, y: y(d.goal) + 4 }, "Goal");
  if (o) {
    s.add("path", { d: line(o.path.map((v, i) => [x(i), y(v)])), fill: "none", stroke: "var(--ink)", "stroke-width": 2 });
    s.add("circle", { cx: x(n), cy: y(o.end), r: 5, fill: "var(--ink)", stroke: "var(--card)", "stroke-width": 2 });
    const clash = Math.abs(y(o.end) - y(d.goal)) < 16 ? (y(o.end) <= y(d.goal) ? -12 : 14) : 0;
    s.add("text", { x: W - R + 8, y: y(o.end) + 4 + clash, class: "ink" }, usd(o.end));
  }
  const hit = s.add("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
  hover(hit, (ev) => {
    const b = s.getBoundingClientRect(), i = Math.max(0, Math.min(n, Math.round(((ev.clientX - b.left) / b.width * W - L) / (W - L - R) * n)));
    return o ? `Month ${i}: ${usd(o.path[i])}` : `8 in 10 endings between ${usd(e.p10)} and ${usd(e.p90)}`;
  });
  const text = state.scenario !== "none" ? "Invented scenario, so there is no real outcome to compare."
    : o ? `${o.met ? "The goal was met" : "The goal was missed"}: ${usd(o.end)} in ${month(o.last_month)}, after inflation. One outcome cannot prove the odds right or wrong.`
      : `This period has not finished. 8 in 10 estimated endings fall between ${usd(e.p10)} and ${usd(e.p90)}.`;
  box.replaceChildren(el("div", { class: "legend" }, key("color-mix(in srgb,var(--blue) 40%,var(--card))", "Middle half"), key("color-mix(in srgb,var(--blue) 18%,var(--card))", "8 in 10 endings"), ...(o ? [key("var(--ink)", "Actual path")] : [])), s, el("p", { class: "muted" }, text));
}
function conditions(rows) {
  const unit = { log_cape: (v) => v.toFixed(1), momentum: (v) => signed(v, 0) + "%", drawdown: (v) => signed(v, 0) + "%", term_spread: (v) => signed(v) + " pts" };
  $("conditions").replaceChildren(el("div", { class: "cond" }, ...rows.map((r) => {
    const v = r.value === null ? "missing" : (unit[r.id] || ((n) => n.toFixed(1) + "%"))(r.value);
    const bar = el("div", { class: "bar" });
    if (r.percentile !== null) bar.append(el("i", { style: `left:${100 * r.percentile}%` }));
    return el("div", {}, el("b", {}, v), r.label, bar, el("small", {}, r.percentile === null ? "Not usable" : `Higher than ${pct(r.percentile)} of earlier months`));
  })));
}

/* ---------- track record ---------- */
const ROWS = ["gaussian", "history", "analog", "forest", "regime", "pool", "headline"];
function record() {
  const r = evidence.horizons[state.recYears * 12], root = $("record");
  const v = { 1: "Over one year, nothing clearly beat the textbook model.", 3: "Over three years, extra complexity mostly made the odds worse.", 5: "Over five years, nothing beat the textbook model." }[state.recYears];
  const seg = el("div", { class: "seg", id: "recYears" }, ...[1, 3, 5].map((y) => {
    const b = el("button", { type: "button", "aria-pressed": y === state.recYears }, y + " year" + (y > 1 ? "s" : ""));
    b.onclick = () => { state.recYears = y; record(); };
    return b;
  }));
  root.replaceChildren(el("div", { class: "rec" },
    el("div", { class: "rechead" }, el("div", {}, el("h1", {}, v), el("p", { class: "muted" },
      `Tested on decisions from ${month(r.test_first)} to ${month(r.test_last)}: ${r.n_origins} overlapping months, about ${r.independent_periods.toFixed(0)} separate periods. The baseline is the textbook Monte Carlo.`)), seg),
    el("div", { class: "two" },
      el("section", { class: "panel" }, el("h2", {}, "Accuracy compared with the baseline"), skillChart(r), el("p", { class: "muted" }, `Change in forecast error (CRPS). Lines are 95% intervals. Right of zero is better. The headline used the learned pool in ${pct(r.headline_uses_pool)} of these months and the textbook model in the rest.`)),
      el("section", { class: "panel" }, el("h2", {}, "When it said X%, how often did it happen?"), calChart(r), el("p", { class: "muted" }, `Chance of any loss after inflation. Average gap: headline ${(100 * r.models.headline.ece).toFixed(1)} points, baseline ${(100 * r.models.gaussian.ece).toFixed(1)} points.`))),
    el("section", { class: "panel" }, el("h2", {}, "Accuracy by decade, compared with the baseline"), table(["Decisions made in", "Months", "Plain history", "Learned pool", "Headline shown"],
      r.windows.map((w) => [w.period.replace("-", " to "), w.n, ...["history", "pool", "headline"].map((k) => signed(w["skill_" + k]) + "%")]))),
    costs(), promise(r)));
}
function table(head, rows, own = () => false) {
  return el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { scope: "col" }, h)))),
    el("tbody", {}, ...rows.map((r, i) => el("tr", own(i) ? { class: "own" } : {}, ...r.map((c) => el("td", {}, String(c))))))));
}
function skillChart(r) {
  const W = 600, rh = 34, L = 158, R = 62, rows = ROWS.slice(1);
  const min = Math.min(-10, ...rows.map((k) => r.models[k].skill_ci[0])), max = Math.max(5, ...rows.map((k) => r.models[k].skill_ci[1]));
  const x = (v) => L + (W - L - R) * (v - min) / (max - min), s = svg(W, rh * rows.length + 28, "Skill against the baseline with 95% intervals");
  const step = max - min > 30 ? 10 : 5;
  for (let v = Math.ceil(min / step) * step; v <= max; v += step) {
    s.add("line", { x1: x(v), x2: x(v), y1: 0, y2: rh * rows.length, stroke: v === 0 ? "var(--grey)" : "var(--grid)", "stroke-width": v === 0 ? 1.5 : 1 });
    s.add("text", { x: x(v), y: rh * rows.length + 20, "text-anchor": "middle" }, signed(v, 0) + "%");
  }
  const names = { history: "Plain history", analog: "Similar periods", forest: "Quantile forest", regime: "Regime simulation", pool: "Learned pool", headline: "Headline shown" };
  rows.forEach((k, i) => {
    const m = r.models[k], y = rh * (i + 0.5), c = k === "headline" ? "var(--orange)" : "var(--blue)";
    s.add("text", { x: 0, y: y + 4.5, ...(k === "headline" ? { class: "ink" } : {}) }, names[k]);
    s.add("line", { x1: x(m.skill_ci[0]), x2: x(m.skill_ci[1]), y1: y, y2: y, stroke: c, "stroke-width": 2, "stroke-linecap": "round" });
    s.add("circle", { cx: x(m.skill_pct), cy: y, r: 6, fill: c, stroke: "var(--card)", "stroke-width": 2 });
    s.add("text", { x: W, y: y + 4.5, "text-anchor": "end", class: "ink" }, signed(m.skill_pct) + "%");
    s.add("rect", { x: 0, y: y - rh / 2, width: W, height: rh, fill: "transparent" }, null, `${names[k]}: ${signed(m.skill_pct)}%, interval ${signed(m.skill_ci[0])}% to ${signed(m.skill_ci[1])}%`);
  });
  return s;
}
function calChart(r) {
  const W = 600, H = 300, L = 48, R = 16, T = 10, B = 42, top = 0.7, s = svg(W, H, "Stated chance against actual frequency");
  const x = (v) => L + (W - L - R) * v / top, y = (v) => H - B - (H - T - B) * v / top;
  for (let v = 0; v <= top + 1e-9; v += 0.1) {
    s.add("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--grid)" });
    s.add("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, pct(v));
    s.add("text", { x: x(v), y: H - B + 19, "text-anchor": "middle" }, pct(v));
  }
  s.add("text", { x: (L + W - R) / 2, y: H - 3, "text-anchor": "middle" }, "Stated chance");
  s.add("line", { x1: x(0), y1: y(0), x2: x(top), y2: y(top), stroke: "var(--grey)", "stroke-dasharray": "3 4" });
  for (const [k, c, rad] of [["gaussian", "var(--grey)", 7], ["headline", "var(--orange)", 5]]) {
    const p = r.models[k].reliability.filter((b) => b.n >= 50 && b.stated <= top && b.actual <= top);
    s.add("path", { d: line(p.map((b) => [x(b.stated), y(b.actual)])), fill: "none", stroke: c, "stroke-width": 2 });
    p.forEach((b) => s.add("circle", { cx: x(b.stated), cy: y(b.actual), r: rad, fill: c, stroke: "var(--card)", "stroke-width": 2 }, null, `Said ${pct(b.stated)}, happened ${pct(b.actual)} (${b.n} forecasts)`));
  }
  return el("div", {}, el("div", { class: "legend" }, key("var(--orange)", "Headline shown"), key("var(--grey)", "Textbook baseline"), el("span", {}, "Dotted line: perfect")), s);
}
const RULE = { gaussian: "Textbook odds (baseline)", history: "Plain history", pool: "Learned pool", headline: "Headline shown", gated: "Headline, holding back when flagged", fixed60: "Fixed 60% stocks", stocks: "100% stocks" };
function costs() {
  const s = evidence.strategy;
  return el("section", { class: "panel", id: "costs" }, el("h2", {}, "Following the 3-year rule every month, after trading costs"),
    el("p", { class: "muted" }, `${month(s.first)} to ${month(s.last)}. The rule holds the largest stock share with a stated chance of 10% or less of losing over 10%. 1x cost is ${meta.cost_bps} basis points plus ${meta.slippage_bps} of slippage, more when markets are wild.`),
    table(["Rule", "Return at 0x", "at 1x", "at 2x", "Sharpe at 1x", "Sortino at 1x", "Worst fall", "Turnover a year"], Object.keys(RULE).map((k) => {
      const v = s.rules[k];
      return [RULE[k], ...["0x", "1x", "2x"].map((c) => pct(v[c].real_cagr, 2)), v["1x"].sharpe.toFixed(2), v["1x"].sortino.toFixed(2), pct(v["1x"].max_drawdown), pct(v["1x"].turnover_per_year)];
    }), (i) => i === 3), el("p", { class: "muted", style: "margin-top:10px" }, "Returns are after inflation. The learned rules traded more and did worse for their risk than the textbook rule or a fixed 60% mix."));
}
function promise(r) {
  const g = r.gate;
  return el("section", { class: "panel" }, el("h2", {}, "It promised 10% or less. What happened?"),
    table(["Rule", "Lost over 10%", "95% interval", "Average in stocks", "Median result"], Object.keys(RULE).map((k) => {
      const v = r.promise[k];
      return [RULE[k], pct(v.breach, 1), `${pct(v.breach_ci[0])} to ${pct(v.breach_ci[1])}`, pct(v.avg_share), v.median_growth.toFixed(2) + "x"];
    }), (i) => i === 3),
    el("p", { class: "muted", style: "margin-top:10px" }, `The tool held back in ${pct(g.abstain_rate, 1)} of months. Error (Brier) was ${g.brier_shown.toFixed(3)} when it answered` + (g.brier_held_back === null ? "." : ` and ${g.brier_held_back.toFixed(3)} when it held back` + (g.brier_held_back > g.brier_shown ? "." : ", so holding back did not single out harder months."))));
}

/* ---------- start ---------- */
function tab(name) {
  document.querySelectorAll(".tab").forEach((t) => (t.hidden = t.id !== "tab-" + name));
  document.querySelectorAll("nav button").forEach((b) => b.dataset.tab === name ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  scrollTo(0, 0);
}
function press(group, value) { group.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === String(value))); }
function buttons(id, items, pick) {
  $(id).replaceChildren(...items.map(([v, label]) => {
    const b = el("button", { type: "button", "data-v": v }, label);
    b.onclick = () => pick(v);
    return b;
  }));
}
async function start() {
  [meta, evidence] = await Promise.all([source.meta(), source.evidence()]);
  $("asof").min = meta.first; $("asof").max = meta.last; $("asof").value = meta.last;
  buttons("years", meta.years.map((y) => [y, y + (y > 1 ? " years" : " year")]), (y) => { state.years = +y; press($("years"), y); ask(); });
  buttons("jump", [["1972-12", "Dec 1972"], ["1999-12", "Dec 1999"], ["2007-10", "Oct 2007"], [meta.last, "Latest"]], (v) => { $("asof").value = v; ask(); });
  buttons("stress", meta.scenarios.map((s) => [s.id, s.label]), (v) => { state.scenario = v; press($("stress"), v); ask(); });
  press($("years"), 3); press($("stress"), "none");
  for (const id of ["pot", "goal", "mix", "limit", "asof"]) $(id).addEventListener("input", later);
  $("controls").addEventListener("submit", (e) => e.preventDefault());
  document.querySelectorAll("nav button").forEach((b) => (b.onclick = () => tab(b.dataset.tab)));
  document.querySelector(".brand").onclick = (e) => { e.preventDefault(); tab("goal"); };
  record();
  tab(["goal", "record", "method"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "goal");
  await ask();
}
start().catch(() => $("hero").replaceChildren(el("p", { class: "error" }, online ? "The page did not load fully. Check your connection and reload." : "The local server did not answer. Start it again and reload.")));
