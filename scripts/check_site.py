"""Ask the website and the Python app the same questions and compare every field of every answer.

Needs Node 18 or newer. Run scripts/build_site.py first.
python scripts/check_site.py [--site site] [--per-year 8] [--workers 4]
"""

import argparse
import json
import math
import random
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from honestodds import service
from honestodds.config import ROOT

NODE = """
const fs = require("fs"), path = require("path"), site = process.argv[1];
globalThis.fetch = async (u) => {
  const b = fs.readFileSync(path.join(site, u));
  return { ok: true, json: async () => JSON.parse(b), arrayBuffer: async () => b.buffer.slice(b.byteOffset, b.byteOffset + b.length) };
};
const engine = require(path.join(site, "engine.js"));
(async () => {
  const out = [];
  for (const q of JSON.parse(fs.readFileSync(0))) {
    try { out.push(await engine.answer(q)); }
    catch (e) { if (!(e instanceof engine.Refused)) throw e; out.push({ refused: e.message }); }
  }
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def differences(a, b, at: str = "") -> list[str]:
    """Fields that differ. Numbers may differ by one part in a billion, everything else must match."""
    if isinstance(a, dict) and isinstance(b, dict):
        if a.keys() != b.keys():
            return [f"{at}: keys {sorted(a.keys() ^ b.keys())}"]
        return [d for k in a for d in differences(a[k], b[k], f"{at}.{k}")]
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{at}: length {len(a)} and {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b, strict=True)) for d in differences(x, y, f"{at}[{i}]")]
    number = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (a, b))
    # The app rounds the real path to cents, so that field is compared to half a cent.
    near = number and math.isclose(a, b, rel_tol=1e-9, abs_tol=0.00501 if ".path" in at else 1e-9)
    return [] if near or (not number and type(a) is type(b) and a == b) else [f"{at}: {a} and {b}"]


def compare(site: str, asks: list[dict]) -> tuple[list[str], int, dict]:
    r = subprocess.run(["node", "-e", NODE, site], input=json.dumps(asks), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:])
    bad, seen = [], {}
    for q, web in zip(asks, json.loads(r.stdout), strict=True):
        try:
            app = service.answer(**q)
        except service.RequestError as e:
            app = {"refused": str(e)}
        kind = app.get("after", {}).get("status", "refused")
        seen[kind] = seen.get(kind, 0) + 1
        for f in app.get("after", {}).get("flags", []):
            seen[f["code"]] = seen.get(f["code"], 0) + 1
        for side in ("before", "after"):
            # With no mix inside the limit, this is a tie between near-equal odds and is never shown.
            if side in app and not app[side].get("inside_limit", {}).get("exists", True) and side in web:
                app[side]["inside_limit"].pop("cautious_mix")
                web[side]["inside_limit"].pop("cautious_mix")
        found = differences(app, web)
        bad += [f"{q} {d}" for d in found[:3]]
    return bad, len(asks), seen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", type=Path, default=ROOT / "site")
    ap.add_argument("--per-year", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    rng = random.Random(1)
    months = [str(d.date())[:7] for d in service.world().dates]
    years = sorted({m[:4] for m in months if m >= "1960"})
    scenarios, jobs = list(service.SCENARIOS), [[] for _ in range(a.workers * 4)]
    for n, y in enumerate(years):
        for k in range(a.per_year):
            pot = rng.choice([500, 24000, 1e6, round(rng.uniform(100, 1e5), 2)])
            jobs[n * len(jobs) // len(years)].append({
                "as_of": rng.choice([m for m in months if m[:4] == y]), "years": rng.choice([1, 3, 5]), "pot": pot,
                "goal": round(pot * rng.uniform(0.42, 2.48) if k % 2 else pot * rng.uniform(0.8, 1.2), 2),
                "mix": rng.choice([m / 10 for m in range(11)]), "limit": rng.choice([0.01, 0.05, 0.1, 0.25, 0.4]),
                "scenario": scenarios[(n + k) % len(scenarios)]})
    base = {"as_of": "1999-12", "years": 3, "pot": 24000, "goal": 22000, "mix": 0.6, "limit": 0.1, "scenario": "none"}
    jobs[0] += [{**base, **c} for c in ({"as_of": "2031-01"}, {"as_of": "1950-01"}, {"as_of": "1901-01"}, {"years": 7},
                                       {"goal": 1}, {"scenario": "aliens"})]
    jobs[1] += [{**base, "as_of": m, "years": 5} for m in ("1960-01", "1960-02", "1961-01")]  # thin evidence
    bad, total, seen = [], 0, {}
    with ProcessPoolExecutor(a.workers) as ex:
        for b, n, s in ex.map(compare, [str(a.site.resolve())] * len(jobs), jobs):
            bad, total = bad + b, total + n
            for k, v in s.items():
                seen[k] = seen.get(k, 0) + v
    print("\n".join(bad[:30]))
    print(f"{total} questions, {len(bad)} differences. Coverage: {dict(sorted(seen.items()))}")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    main()
