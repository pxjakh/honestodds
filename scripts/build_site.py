"""Build the public website: the same app with no server, for GitHub Pages or any static host.

The slow part (fitting forests and regimes) is done here and saved. web/engine.js does the rest in
the browser, following service.py step by step. scripts/check_site.py compares the two.

python scripts/build_site.py [--out site] [--workers 4]
"""

import argparse
import json
import shutil
import struct
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from honestodds import api, gate, service
from honestodds.config import CFG, EXPERTS, GOALS, GRID, HORIZONS, MIXES, ROOT
from honestodds.experts import annual_scale
from honestodds.features import FEATURES, LABELS, last_known_return, last_matured_origin
from honestodds.walkforward import build_world, fit_month

SCENARIOS = ("none", "volatility", "rates", "inflation", "liquidity")  # stale and corrupt reuse "none"
FIRST_FIT = 1959  # "stale data" in early 1960 looks back into 1959


def pack(path: Path, arrays: dict) -> None:
    """Header length (uint32), JSON header, then raw little-endian arrays on 8-byte boundaries."""
    head, blobs, at = {}, [], 0
    for name, a in arrays.items():
        a = np.ascontiguousarray(a)
        a = a.astype(a.dtype.newbyteorder("<"))
        raw = a.tobytes()
        raw += b"\0" * (-len(raw) % 8)
        head[name] = {"type": a.dtype.str[1:], "shape": a.shape, "at": at}
        blobs.append(raw)
        at += len(raw)
    text = json.dumps(head).encode()
    text += b" " * (-(len(text) + 4) % 8)
    path.write_bytes(struct.pack("<I", len(text)) + text + b"".join(blobs))


def trees(forest) -> dict:
    """All trees of one forest laid end to end. Leaves have feature -1."""
    parts = [e.tree_ for e in forest.estimators_]
    size = np.array([p.node_count for p in parts])
    root = np.r_[0, np.cumsum(size)[:-1]]
    leaf = [p.children_left < 0 for p in parts]
    return {
        "root": root.astype("i4"),
        "feature": np.concatenate([np.where(k, -1, p.feature) for p, k in zip(parts, leaf, strict=True)]).astype("i1"),
        "threshold": np.concatenate([p.threshold for p in parts]).astype("f8"),
        "left": np.concatenate([np.where(k, 0, p.children_left + r) for p, k, r in zip(parts, leaf, root, strict=True)]).astype("i4"),
        "right": np.concatenate([np.where(k, 0, p.children_right + r) for p, k, r in zip(parts, leaf, root, strict=True)]).astype("i4"),
    }


def month(b, t: int) -> tuple[list, dict]:
    """What predict() works out from the market data alone, for each scenario at month t."""
    base = service.world()
    rows, extra = [], {h: [] for h in HORIZONS}
    for s in SCENARIOS:
        panel, added = service.stressed_panel(base.panel, t, s)
        w = build_world(panel) if added else base
        now = t + added
        past = w.M[b.first : last_known_return(now) + 1]
        probs, _ = b.hmm.filter(np.log1p(w.R[b.first : last_known_return(now) + 1]))
        far, limit, worst = gate.novelty(w.X[now], base.X[base.first : t])
        rows.append(np.r_[w.X[now], past.mean(0), past.std(0, ddof=1) * annual_scale(past), probs[-1],
                          abs(probs[-1, -1] - probs[-7, -1]), far, limit, worst])
        for h in HORIZONS:
            old, new = last_matured_origin(t, h) + 1, last_matured_origin(now, h) + 1
            if not (np.array_equal(w.Y[h][b.first : old], base.Y[h][b.first : old])
                    and np.array_equal(w.X[b.first : new], base.X[b.first : new])):
                raise AssertionError("a scenario changed the past")
            extra[h].append(w.Y[h][old:new])
    return rows, {h: np.concatenate(v) for h, v in extra.items()}


def year(t_fit: int, out: Path) -> str:
    w = service.world()
    b = service.bundle(t_fit)
    months = [month(b, t) for t in range(t_fit, min(t_fit + 12, len(w.dates)))]
    counts = np.rint(np.stack([b.regime_cdf[h] for h in HORIZONS]) * CFG.paths)
    arrays = {"months": np.array([m[0] for m in months]), "regime": counts.astype("u2")}
    for h in HORIZONS:
        arrays[f"extra{h}"] = np.stack([m[1][h] for m in months])
        arrays |= {f"{k}{h}": v for k, v in trees(b.forests[h]).items()}
    name = f"{w.dates[t_fit].year}.bin"
    pack(out / name, arrays)
    return name


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "site")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    data = a.out / "data"
    data.mkdir(parents=True, exist_ok=True)
    w, r = service.world(), service.record()

    fits = [t for t in range(w.first, len(w.dates)) if fit_month(w, t) == t and w.dates[t].year >= FIRST_FIT]
    with ProcessPoolExecutor(a.workers) as ex:
        list(ex.map(year, fits, [data] * len(fits)))

    shared = {"X": w.X[w.first :], "M": w.M[w.first :], "weights": r["weights"].astype(float),
              "pit": r["pit"].astype(float), "earned": r["earned"].astype("u1")}
    pack(data / "shared.bin", shared | {f"Y{h}": w.Y[h][w.first :] for h in HORIZONS})
    for i, h in enumerate(HORIZONS):
        for m in range(len(MIXES)):
            pack(data / f"spread_{h}_{m}.bin", {"spread": r["spreads"][:, i, :, m]})

    info = {
        "meta": api.meta(), "horizons": HORIZONS, "mixes": MIXES.tolist(), "grid": GRID.tolist(), "goals": GOALS.tolist(),
        "features": FEATURES, "labels": LABELS, "experts": [{"id": e, "name": service.EXPERT_NAMES[e]} for e in EXPERTS],
        "scenarios": SCENARIOS, "exit_cost": service.EXIT_COST, "paths": CFG.paths,
        "dates": [str(d.date())[:7] for d in w.dates[w.first :]], "first_month": str(w.dates[0].date())[:7],
        "first_record": str(r["origins"][0])[:7],
        "cfg": {k: getattr(CFG, k) for k in ("analog_ess_share", "recal_prior", "disagree_pct", "disagree_floor",
                                             "min_independent", "regime_jump")},
        "track": {h: service.track_record(h) for h in HORIZONS},
    }
    (data / "info.json").write_text(json.dumps(info))
    (data / "evidence.json").write_text(json.dumps(service.metrics()))
    for f in ("app.js", "engine.js", "style.css", "logo.svg"):
        shutil.copy(ROOT / "web" / f, a.out / f)
    page = (ROOT / "web" / "index.html").read_text()
    tag = '<script src="app.js"></script>'
    if page.count(tag) != 1:
        raise SystemExit("index.html no longer loads app.js as expected")
    (a.out / "index.html").write_text(page.replace(tag, '<script src="engine.js"></script>\n' + tag))
    (a.out / ".nojekyll").touch()
    files = [p for p in a.out.rglob("*") if p.is_file()]
    print(f"{len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB in {a.out}")


if __name__ == "__main__":
    main()
