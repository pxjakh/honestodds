"use strict";
/* Answers questions in the browser when there is no server (the public website).
   Follows service.py, experts.py, pool.py and gate.py; the fitted models come from scripts/build_site.py. */
const engine = (() => {
  const TYPES = { f8: Float64Array, f4: Float32Array, f2: null, i4: Int32Array, i1: Int8Array, u1: Uint8Array, u2: Uint16Array };
  const cache = new Map();
  let info, shared, G, start;

  /* ---------- files ---------- */
  function unpack(buf) {
    const size = new DataView(buf).getUint32(0, true), out = {};
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, size)));
    for (const [name, a] of Object.entries(head)) {
      const n = a.shape.reduce((p, q) => p * q, 1), at = 4 + size + a.at;
      const v = a.type === "f2" ? Float64Array.from(new Uint16Array(buf, at, n), half) : new TYPES[a.type](buf, at, n);
      out[name] = Object.assign(v, { dims: a.shape });
    }
    return out;
  }
  function half(b) {
    const s = b & 0x8000 ? -1 : 1, e = (b >> 10) & 31, m = b & 1023;
    return e === 0 ? s * m * 2 ** -24 : e === 31 ? (m ? NaN : s * Infinity) : s * (1 + m / 1024) * 2 ** (e - 15);
  }
  function load(name) {
    if (!cache.has(name)) {
      const job = fetch("data/" + name).then((r) => {
        if (!r.ok) throw new Error(name + " did not load");
        return name.endsWith(".json") ? r.json() : r.arrayBuffer().then(unpack);
      });
      job.catch(() => cache.delete(name));
      cache.set(name, job);
    }
    return cache.get(name);
  }
  function ready() {
    start ??= Promise.all([load("info.json"), load("shared.bin")]).then(([i, s]) => { info = i; shared = s; G = i.grid; })
      .catch((e) => { start = undefined; throw e; });
    return start;
  }

  /* ---------- numpy equivalents ---------- */
  const clip = (v, a, b) => Math.min(Math.max(v, a), b);
  function fixed(v, d) { // Python rounds exact ties to the even digit
    const k = v * 10 ** d, f = Math.floor(k);
    return k - f === 0.5 ? ((f % 2 ? f + 1 : f) / 10 ** d).toFixed(d) : v.toFixed(d);
  }
  function interp(x, xp, fp) {
    let lo = 0, hi = xp.length;
    if (x < xp[0]) return fp[0];
    while (lo < hi) { const m = (lo + hi) >> 1; if (xp[m] <= x) lo = m + 1; else hi = m; }
    const j = lo - 1;
    if (j >= xp.length - 1) return fp[fp.length - 1];
    return xp[j] === x ? fp[j] : fp[j] + (fp[j + 1] - fp[j]) / (xp[j + 1] - xp[j]) * (x - xp[j]);
  }
  function quantile(values, q) {
    const s = Float64Array.from(values).sort(), p = q * (s.length - 1), i = Math.floor(p);
    return i + 1 < s.length ? s[i] + (p - i) * (s[i + 1] - s[i]) : s[i];
  }
  function normal(x) { // standard normal CDF: series near zero, continued fraction in the tails
    const a = Math.abs(x), d = Math.exp(-a * a / 2) / Math.sqrt(2 * Math.PI);
    if (a > 38) return x > 0 ? 1 : 0;
    if (a < 3) {
      let term = a, sum = a;
      for (let k = 3; term > sum * 1e-17; k += 2) { term *= a * a / k; sum += term; }
      return x > 0 ? 0.5 + d * sum : 0.5 - d * sum;
    }
    let f = 0;
    for (let k = 120; k > 0; k--) f = k / (a + f);
    const tail = d / (a + f);
    return x > 0 ? 1 - tail : tail;
  }
  function valueAt(cdf, y) {
    const pos = clip((y - G[0]) / (G[1] - G[0]), 0, G.length - 1 - 1e-9), i = Math.floor(pos);
    return cdf[i] + (pos - i) * (cdf[i + 1] - cdf[i]);
  }

  /* ---------- the five models ---------- */
  function bins(y, rows, mixes) { // first grid point at or above each past outcome
    const out = new Uint16Array(rows * mixes);
    for (let i = 0; i < out.length; i++) {
      let lo = 0, hi = G.length;
      while (lo < hi) { const m = (lo + hi) >> 1; if (G[m] < y[i]) lo = m + 1; else hi = m; }
      out[i] = lo;
    }
    return out;
  }
  function weighted(bin, weights, mixes) {
    return Array.from({ length: mixes }, (_, m) => {
      const c = new Float64Array(G.length + 1);
      for (let r = 0; r < weights.length; r++) c[bin[r * mixes + m]] += weights[r];
      for (let g = 1; g < G.length; g++) c[g] += c[g - 1];
      return c.subarray(0, G.length);
    });
  }
  function similar(x, rows, share) {
    const F = x.length, X = shared.X, mu = new Float64Array(F), sd = new Float64Array(F);
    for (let f = 0; f < F; f++) {
      for (let r = 0; r < rows; r++) mu[f] += X[r * F + f] / rows;
      for (let r = 0; r < rows; r++) sd[f] += (X[r * F + f] - mu[f]) ** 2 / rows;
      sd[f] = Math.sqrt(sd[f]);
    }
    const z = x.map((v, f) => clip((v - mu[f]) / sd[f], -4, 4)), d = new Float64Array(rows);
    let least = Infinity;
    for (let r = 0; r < rows; r++) {
      for (let f = 0; f < F; f++) d[r] += ((X[r * F + f] - mu[f]) / sd[f] - z[f]) ** 2;
      least = Math.min(least, d[r]);
    }
    let lo = 1e-4, hi = 1e4, w, sum;
    for (let k = 0; k < 50; k++) {
      const mid = Math.sqrt(lo * hi);
      let sq = 0;
      sum = 0;
      w = d.map((v) => Math.exp(-mid * (v - least)));
      for (const v of w) { sum += v; sq += v * v; }
      if (sum * sum / sq > share * rows) lo = mid; else hi = mid;
    }
    return w.map((v) => v / sum);
  }
  function leaf(fit, h, tree, x, at) { // the forest was trained on 32-bit inputs
    const feature = fit["feature" + h], threshold = fit["threshold" + h], left = fit["left" + h], right = fit["right" + h];
    let n = fit["root" + h][tree];
    while (feature[n] >= 0) n = Math.fround(x[at + feature[n]]) <= threshold[n] ? left[n] : right[n];
    return n;
  }
  function forest(fit, h, x, rows) {
    const T = fit["root" + h].length, F = x.length, w = new Float64Array(rows);
    fit["leaves" + h] ??= Int32Array.from({ length: T * rows }, (_, i) => leaf(fit, h, Math.floor(i / rows), shared.X, (i % rows) * F));
    const leaves = fit["leaves" + h];
    for (let k = 0; k < T; k++) {
      const mine = leaf(fit, h, k, x, 0);
      let n = 0;
      for (let r = 0; r < rows; r++) n += leaves[k * rows + r] === mine;
      for (let r = 0; r < rows; r++) if (leaves[k * rows + r] === mine) w[r] += 1 / n / T;
    }
    return w;
  }

  /* ---------- one forecast ---------- */
  const matured = (t, h) => t - 2 - h; // latest start whose outcome is known: CPI lag 1, entry delay 1
  async function forecast(t, h, scenario) {
    const seen = scenario === "stale" ? t - 6 : t, H = info.horizons.indexOf(h), F = info.features.length, K = info.mixes.length;
    const year = info.dates[seen].slice(0, 4), fitAt = info.dates.indexOf(year + "-01"), fit = await load(year + ".bin");
    const s = Math.max(0, info.scenarios.indexOf(scenario)), [, S, width] = fit.months.dims;
    const row = fit.months.subarray(((seen - fitAt) * S + s) * width, ((seen - fitAt) * S + s + 1) * width);
    const x = Array.from(row.subarray(0, F)), mu = row.subarray(F, F + K), sd = row.subarray(F + K, F + 2 * K);
    const [calm, wild, shift, far, limit, worst] = row.subarray(F + 2 * K);
    const first = info.dates.indexOf(info.first_record), i = seen - first, E = info.experts.length;
    const at = (i * info.horizons.length + H) * E;
    const f = { x, seen, h, H, month: i, stale: scenario === "stale" ? 6 : 0, shift, wild, weights: Array.from(shared.weights.subarray(at, at + E)),
      earned: shared.earned[i * info.horizons.length + H] === 1, n: matured(seen, h) + 1, novel: far > limit, worst, cdf: null };
    if (scenario === "corrupt") {
      for (const name of ["bond_yield", "term_spread"]) x[info.features.indexOf(name)] = NaN;
      return f;
    }
    // Past outcomes, plus those that finish inside the invented months of a scenario.
    const added = [0, 3, 3, 6, 1], skip = added.slice(0, s).reduce((p, q) => p + q, 0), per = fit["extra" + h].dims[1];
    const from = ((seen - fitAt) * per + skip) * K, known = f.n + added[s];
    const y = new Float64Array(known * K);
    y.set(shared["Y" + h].subarray(0, f.n * K));
    y.set(fit["extra" + h].subarray(from, from + added[s] * K), f.n * K);
    const past = bins(y, known, K), rows = matured(fitAt, h) + 1;
    const total = info.paths, g = G.length, reg = fit.regime;
    f.cdf = [
      info.mixes.map((_, m) => Float64Array.from(G, (v) => normal((v - h * mu[m]) / (Math.sqrt(h) * sd[m])))),
      weighted(past, new Float64Array(known).fill(1 / known), K),
      weighted(past, similar(x, known, info.cfg.analog_ess_share), K),
      weighted(past, forest(fit, h, x, rows), K),
      info.mixes.map((_, m) => Float64Array.from(G, (_, k) => (calm * reg[((H * 2) * K + m) * g + k] + wild * reg[((H * 2 + 1) * K + m) * g + k]) / total)),
    ];
    f.pool = recalibrate(info.mixes.map((_, m) => Float64Array.from(G, (_, k) => f.cdf.reduce((p, c, e) => p + f.weights[e] * c[m][k], 0))), f);
    f.head = f.earned ? f.pool : f.cdf[0];
    return f;
  }
  function recalibrate(cdf, f) {
    const n = Math.max(0, matured(f.month, f.h) + 1), K = cdf.length, Hs = info.horizons.length;
    if (n === 0) return cdf;
    const lam = (n / f.h) / (n / f.h + info.cfg.recal_prior);
    const level = [0, ...Array.from({ length: n }, (_, i) => (i + 0.5) / n), 1];
    return cdf.map((c, m) => {
      const knots = [0, ...Float64Array.from({ length: n }, (_, i) => shared.pit[(i * Hs + f.H) * K + m]).sort(), 1];
      return c.map((v) => (1 - lam) * v + lam * interp(v, knots, level));
    });
  }

  /* ---------- the answer ---------- */
  function largest(p, limit) {
    const ok = p.findLastIndex((v) => v <= limit);
    return ok >= 0 ? [ok, true] : [p.indexOf(Math.min(...p)), false];
  }
  async function flags(f, probs, need, mi) {
    const out = [], c = info.cfg, name = (i) => info.labels[info.features[i]];
    const add = (code, message) => out.push({ code, message, blocking: true });
    const bad = f.x.flatMap((v, i) => (Number.isFinite(v) ? [] : [name(i)]));
    if (bad.length) { add("MISSING", `Missing or invalid input: ${bad.join(", ")}.`); return out; }
    if (f.stale > 1) add("STALE", `Market data is ${f.stale} months old.`);
    if (f.novel) add("UNFAMILIAR", `Today's conditions have no close match in the record. Most unusual: ${name(f.worst).toLowerCase()}.`);
    const { spread } = await load(`spread_${f.h}_${mi}.bin`), goals = info.goals, N = goals.length;
    const pos = clip(interp(need, goals, goals.map((_, i) => i)), 0, N - 1), lo = Math.min(Math.floor(pos), N - 2), part = pos - lo;
    const gap = Math.max(...probs) - Math.min(...probs);
    let limit = c.disagree_floor;
    if (f.month >= 60) limit = Math.max(limit, quantile(Array.from({ length: f.month }, (_, i) => (1 - part) * spread[i * N + lo] + part * spread[i * N + lo + 1]), c.disagree_pct));
    if (gap > limit) add("DISAGREE", `The five models are ${fixed(100 * gap, 0)} points apart (limit ${fixed(100 * limit, 0)}).`);
    if (f.shift > c.regime_jump) add("REGIME", `The market switched between calm and turbulent in the last six months (probability moved ${fixed(100 * f.shift, 0)} points).`);
    if (f.n / f.h < c.min_independent) add("THIN", `Only ${fixed(f.n / f.h, 1)} non-overlapping periods of this length are available to learn from.`);
    return out;
  }
  async function summarise(f, q, mi, scenario) {
    const exit = info.mixes.map((m) => (scenario === "liquidity" ? info.exit_cost * m : 0));
    const need = exit.map((c) => Math.log(q.goal / q.pot) - Math.log1p(-c));
    if (!f.cdf) return { flags: await flags(f), status: "no_number", odds: null };
    const at = (cdf) => cdf.map((c, m) => clip(valueAt(c, need[m]), 0, 1));
    const each = f.cdf.map(at), curve = at(f.head), here = each.map((p) => p[mi]);
    const found = await flags(f, here, need[mi], mi), held = found.length > 0;
    const [pick, ok] = largest(curve, q.limit), cautious = Math.min(...each.map((p) => largest(p, q.limit)[0]));
    const level = [], growth = [];
    Array.from(f.head[mi], (v) => Math.round(v * 1e10) / 1e10).forEach((v, i) => {
      if (!level.length || v > level[level.length - 1]) { level.push(v); growth.push(G[i]); }
    });
    const end = (p) => q.pot * Math.exp(interp(p, level, growth)) * (1 - exit[mi]);
    return {
      status: held ? "held_back" : "ok", flags: found, odds: curve[mi], baseline_odds: here[0], pool_odds: at(f.pool)[mi],
      low: Math.min(curve[mi], ...here), high: Math.max(curve[mi], ...here), source: f.earned ? "pool" : "textbook",
      experts: info.experts.map((e, i) => ({ ...e, odds: here[i], weight: f.weights[i] })),
      by_mix: info.mixes.map((mix, m) => ({ mix, odds: curve[m], low: Math.min(...each.map((p) => p[m])), high: Math.max(...each.map((p) => p[m])) })),
      inside_limit: { exists: ok && !held, mix: ok && !held ? info.mixes[pick] : null, cautious_mix: info.mixes[cautious] },
      ending: { p10: end(0.1), p25: end(0.25), p50: end(0.5), p75: end(0.75), p90: end(0.9) }, turbulent: f.wild,
    };
  }
  function conditions(f) {
    const F = f.x.length;
    return info.features.map((id, j) => {
      const v = f.x[j], good = Number.isFinite(v);
      let below = 0;
      for (let r = 0; r < f.seen; r++) below += shared.X[r * F + j] < v;
      return { id, label: info.labels[id], value: good ? (id === "log_cape" ? Math.exp(v) : v) : null, percentile: good ? below / f.seen : null };
    });
  }
  function outcome(t, h, q, mi) {
    if (t + 1 + h >= info.dates.length) return null;
    const K = info.mixes.length, path = [q.pot];
    let sum = 0;
    for (let i = t + 2; i < t + 2 + h; i++) { sum += shared.M[i * K + mi]; path.push(q.pot * Math.exp(sum)); }
    return { end: path[h], met: path[h] >= q.goal, path, last_month: info.dates[t + 1 + h] };
  }
  class Refused extends Error {}
  async function answer(q) {
    await ready();
    const inside = (v, a, b) => Number.isFinite(v) && v >= a && v <= b, bad = [];
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(q.as_of)) bad.push("as_of");
    for (const k of ["goal", "pot"]) if (!inside(q[k], Number.MIN_VALUE, 1e9)) bad.push(k);
    if (!inside(q.limit, 0.01, 0.5)) bad.push("limit");
    if (!inside(q.mix, 0, 1)) bad.push("mix");
    if (bad.length) throw new Refused("Please check: " + bad.sort().join(", "));
    const h = q.years * 12, t = info.dates.indexOf(q.as_of);
    if (!info.horizons.includes(h)) throw new Refused("years must be 1, 3 or 5");
    if (!info.meta.scenarios.some((s) => s.id === q.scenario)) throw new Refused("unknown scenario");
    if (!inside(q.goal / q.pot, 0.4, 2.5)) throw new Refused("The goal must be between 0.4 and 2.5 times the starting pot.");
    if (t < 0 && !(q.as_of >= info.first_month && q.as_of < info.meta.first)) throw new Refused("as_of must be a month in the data, such as 1999-12");
    if (q.as_of < info.meta.first) throw new Refused(`as_of must be ${info.meta.first} or later; earlier months were used to tune the model`);
    const far = info.mixes.map((m) => Math.abs(m - q.mix)), mi = far.indexOf(Math.min(...far));
    const calm = await forecast(t, h, "none"), now = q.scenario === "none" ? calm : await forecast(t, h, q.scenario);
    return { ...q, mix: info.mixes[mi], before: await summarise(calm, q, mi, "none"), after: await summarise(now, q, mi, q.scenario),
      conditions: conditions(now), notice: info.meta.notice, record: info.track[h], outcome: q.scenario === "none" ? outcome(t, h, q, mi) : null };
  }
  return {
    answer,
    Refused,
    meta: () => load("info.json").then((i) => i.meta),
    evidence: () => load("evidence.json"),
  };
})();
if (typeof module !== "undefined") module.exports = engine;
