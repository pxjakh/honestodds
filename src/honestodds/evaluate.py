"""Reproduce every published number: python -m honestodds.evaluate"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import asdict

import numpy as np
import pandas as pd

from . import gate
from .config import ARTIFACTS, CFG, DEV_START, EXPERTS, GOALS, HORIZONS, LAG, MIXES, TEST_START
from .decision import largest_share, one_way_cost, performance, run_strategy
from .features import last_matured_origin
from .pool import cdf_at, crps
from .walkforward import build_world, expert_cdfs, headline, run_pool

NAMES = {
    "gaussian": "Textbook Monte Carlo (baseline)", "history": "Plain history (baseline)",
    "analog": "Similar periods", "forest": "Quantile forest", "regime": "Regime simulation",
    "pool": "Learned pool, all five", "headline": "HonestOdds headline",
}
RISKY = slice(1, None)  # the all-safe mix is excluded from averages of forecast scores
WINDOWS = [(1960, 1969), (1970, 1979), (1980, 1989), (1990, 1999), (2000, 2009), (2010, 2019), (2020, 2026)]


def prob_below(cdf: np.ndarray, log_growth: float) -> np.ndarray:
    """P(real growth < threshold). cdf (n, mixes, grid) -> (n, mixes)."""
    return cdf_at(cdf.astype(float), np.full(cdf.shape[:-1], log_growth))


def block_bootstrap(diff: np.ndarray, block: int, reps: int = 2000, seed: int = CFG.seed) -> list[float]:
    """95% interval for a mean of overlapping, serially dependent values (circular blocks)."""
    rng = np.random.default_rng(seed)
    n = len(diff)
    k = int(np.ceil(n / block))
    start = rng.integers(0, n, (reps, k))
    idx = (start[:, :, None] + np.arange(block)) % n
    means = diff[idx.reshape(reps, -1)[:, :n]].mean(1)
    return [float(v) for v in np.quantile(means, [0.025, 0.975])]


def reliability(p: np.ndarray, hit: np.ndarray, edges: np.ndarray) -> tuple[list[dict], float]:
    p, hit = p.ravel(), hit.ravel().astype(float)
    b = np.clip(np.digitize(p, edges) - 1, 0, len(edges) - 2)
    rows, ece = [], 0.0
    for j in range(len(edges) - 1):
        m = b == j
        if m.sum():
            rows.append({"stated": float(p[m].mean()), "actual": float(hit[m].mean()), "n": int(m.sum())})
            ece += m.mean() * abs(p[m].mean() - hit[m].mean())
    return rows, float(ece)


def evaluate(workers: int = 4) -> tuple[dict, dict]:
    world = build_world()
    origins, cdfs, regimes = expert_cdfs(world, workers=workers)
    run = run_pool(world, origins, cdfs)
    head = headline(run, cdfs)
    dates = world.dates[origins]
    tol = np.log(1.0 - CFG.tolerance)
    edges = np.array([0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 1.0001])
    out: dict = {"config": asdict(CFG), "test_start": TEST_START[:7], "names": NAMES,
                 "data_end": str(world.dates[-1].date())[:7], "horizons": {}}
    store = {"origins": np.array([d.strftime("%Y-%m") for d in dates]), "weights": run.weights,
             "pit": run.pit, "earned": run.earned, "regimes": regimes}
    spreads = np.empty((len(origins), len(HORIZONS), len(GOALS), len(MIXES)), np.float32)
    for hi, h in enumerate(HORIZONS):
        y = world.Y[h][origins]
        done = np.isfinite(y).all(1)
        test = done & (dates >= TEST_START)
        cut = last_matured_origin(world.dates.get_loc(pd.Timestamp(TEST_START)) - 1, h)
        dev = done & (dates >= DEV_START) & (origins <= cut)
        models = {e: cdfs[:, hi, k] for k, e in enumerate(EXPERTS)}
        models |= {"pool": run.final[:, hi], "headline": head[:, hi]}
        res: dict = {"test_first": str(dates[test][0].date())[:7], "test_last": str(dates[test][-1].date())[:7],
                     "n_origins": int(test.sum()), "independent_periods": round(float(test.sum() / h), 1),
                     "models": {}, "headline_uses_pool": float(run.earned[test, hi].mean()),
                     "pool_active_now": bool(run.earned[-1, hi])}
        score = {}
        for name, F in models.items():
            F = F.astype(float)
            c = crps(F[done], y[done])[:, RISKY].mean(1)
            score[name] = np.full(len(done), np.nan)
            score[name][done] = c
            row = {"crps": float(score[name][test].mean()), "crps_dev": float(score[name][dev].mean())}
            for tag, growth in (("loss10", 0.9), ("loss0", 1.0), ("miss10", 1.1)):
                p = prob_below(F[test], np.log(growth))[:, RISKY]
                hit = y[test][:, RISKY] < np.log(growth)
                row[f"brier_{tag}"] = float(((p - hit) ** 2).mean())
                if tag == "loss0":
                    row["reliability"], row["ece"] = reliability(p, hit, edges)
            u = cdf_at(F[test], y[test])[:, RISKY]
            row["coverage80"] = float(((u > 0.1) & (u < 0.9)).mean())
            row["coverage90"] = float(((u > 0.05) & (u < 0.95)).mean())
            res["models"][name] = row
        base = score["gaussian"]
        for name, row in res["models"].items():
            d = (base - score[name])[test]
            row["skill_pct"] = float(100 * d.mean() / base[test].mean())
            row["skill_ci"] = [100 * v / float(base[test].mean()) for v in block_bootstrap(d, h + 12)]
        res["windows"] = []
        for a, b in WINDOWS:
            m = test & (dates.year >= a) & (dates.year <= b)
            if m.sum():
                res["windows"].append({"period": f"{a}-{b}", "n": int(m.sum()), "crps_baseline": float(base[m].mean()),
                    **{f"skill_{k}": float(100 * (1 - score[k][m].mean() / base[m].mean()))
                       for k in ("history", "pool", "headline")}})

        # ----- decision rule: largest stock share with P(real loss > 10%) <= 10%
        P = {k: prob_below(F, tol) for k, F in models.items()}
        choice = {k: np.array([largest_share(p)[0] for p in P[k]]) for k in ("gaussian", "history", "pool", "headline")}
        E = np.stack([P[e] for e in EXPERTS], 1)
        n = len(origins)
        pick = E[np.arange(n), :, choice["headline"]]
        for gi, g in enumerate(GOALS):
            by = np.stack([prob_below(cdfs[:, hi, k], g) for k in range(len(EXPERTS))])
            spreads[:, hi, gi] = by.max(0) - by.min(0)
        codes = []
        for i, t in enumerate(origins):
            rows = last_matured_origin(int(t), h) - world.first + 1
            codes.append([f.code for f in gate.check(world.X[t], world.X[world.first : t], pick[i], rows, h,
                                                      gate.past_spreads(spreads[:i, hi], tol, int(choice["headline"][i])), regime_shift=float(regimes[i, -1]))])
        held = np.array([bool(c) for c in codes])
        res["disagree_by_goal"] = {f"{g:.2f}": disagree_rate(cdfs[:, hi], spreads[:, hi], np.log(g), dates)
                                   for g in (0.9, 1.0, 1.1, 1.25)}
        cautious = np.stack([[largest_share(E[i, k])[0] for k in range(5)] for i in range(n)]).min(1)
        choice["gated"] = np.where(held, cautious, choice["headline"])
        choice |= {"fixed60": np.full(n, 6), "stocks": np.full(n, 10)}
        res["promise"] = {}
        for k, ix in choice.items():
            v = y[np.arange(n), ix][test]
            hit = (v < tol).astype(float)
            res["promise"][k] = {"breach": float(hit.mean()), "breach_ci": block_bootstrap(hit, h + 12),
                                 "avg_share": float(MIXES[ix[test]].mean()), "median_growth": float(np.exp(np.median(v))),
                                 "p5_growth": float(np.exp(np.quantile(v, 0.05)))}
        briers = ((P["headline"] - (y < tol)) ** 2)[:, RISKY].mean(1)
        res["gate"] = {
            "abstain_rate": float(held[test].mean()),
            "by_reason": {c: float(np.mean([c in x for x, m in zip(codes, test, strict=True) if m]))
                          for c in ("UNFAMILIAR", "DISAGREE", "THIN", "REGIME")},
            "brier_shown": float(briers[test & ~held].mean()),
            "brier_held_back": float(briers[test & held].mean()) if (test & held).any() else None,
            "n_held_back": int((test & held).sum()),
        }
        if h == CFG.policy_horizon:
            out["strategy"], curves = strategies(world, origins, dates, choice)
        out["horizons"][str(h)] = res
        store[f"head_loss10_{h}"] = P["headline"]
    store["spreads"] = spreads
    return out, store | curves


def disagree_rate(cdf: np.ndarray, spread: np.ndarray, log_growth: float, dates, mix: int = 6) -> float:
    """Share of test months in which the app would report disagreement for this goal, 60% stocks."""
    p = np.stack([prob_below(cdf[:, k], log_growth)[:, mix] for k in range(cdf.shape[1])])
    now = p.max(0) - p.min(0)
    limit = [max(CFG.disagree_floor, np.quantile(gate.past_spreads(spread[:i], log_growth, mix), CFG.disagree_pct))
             for i in range(60, len(now))]
    return float((now[60:] > np.array(limit))[dates[60:] >= TEST_START].mean())


def strategies(world, origins, dates, choice) -> tuple[dict, dict]:
    """Follow each rule month by month. Signal at t, trade at t+1 average, earn from t+2."""
    use = (dates >= TEST_START) & (origins + 2 < len(world.dates))
    t = origins[use]
    real, vol = world.R[t + 2], world.X[t + 1, 4]
    ref = np.array([np.median(world.X[world.first : i + 1, 4]) for i in t])
    out = {"first": str(world.dates[t[0] + 2].date())[:7], "last": str(world.dates[t[-1] + 2].date())[:7], "rules": {}}
    curves = {"strategy_dates": np.array([world.dates[i + 2].strftime("%Y-%m") for i in t])}
    for k, ix in choice.items():
        rows = {}
        for mult in (0, 1, 2):
            r = run_strategy(MIXES[ix[use]], real, one_way_cost(vol, ref, mult))
            rows[f"{mult}x"] = performance(r["returns"], real[:, 2], r["turnover"])
            if mult == 1:
                curves[f"curve_{k}"] = np.cumprod(1 + r["returns"])
        out["rules"][k] = rows
    return out, curves


RULES = {"gaussian": "Rule on textbook odds (baseline)", "history": "Rule on plain history",
         "pool": "Rule on learned pool", "headline": "Rule on HonestOdds headline",
         "gated": "HonestOdds headline + hold-back gate", "fixed60": "Fixed 60% stocks", "stocks": "100% stocks"}


def tables(m: dict) -> str:
    L = ["# Results", "", "Generated by `make evaluate`. All values are out of sample and come from this run.", ""]
    for h, r in m["horizons"].items():
        L += [f"## {int(h) // 12}-year goals", "",
              f"Decision months {r['test_first']} to {r['test_last']} ({r['n_origins']} overlapping, about "
              f"{r['independent_periods']} independent periods).", "",
              "| Forecaster | CRPS (lower is better) | Skill vs textbook, 95% interval | Brier: any real loss | "
              "Brier: loss over 10% | Calibration error | 80% range held |", "|---|---|---|---|---|---|---|"]
        for k, v in r["models"].items():
            L.append(f"| {NAMES[k]} | {v['crps']:.4f} | {v['skill_pct']:+.1f}% ({v['skill_ci'][0]:+.1f} to "
                     f"{v['skill_ci'][1]:+.1f}) | {v['brier_loss0']:.3f} | {v['brier_loss10']:.3f} | "
                     f"{100 * v['ece']:.1f} pts | {100 * v['coverage80']:.0f}% |")
        L += ["", "Skill vs textbook by window of decision months:", "",
              "| Window | Months | Plain history | Learned pool | Headline |", "|---|---|---|---|---|"]
        for w in r["windows"]:
            L.append(f"| {w['period']} | {w['n']} | {w['skill_history']:+.1f}% | {w['skill_pool']:+.1f}% | "
                     f"{w['skill_headline']:+.1f}% |")
        L += ["", "Promise check: pick the largest stock share with a stated chance of 10% or less of losing more than "
              "10% after inflation. How often did it lose that much?", "",
              "| Rule | Actual rate, 95% interval | Average stock share | Median real growth | Worst 5% |",
              "|---|---|---|---|---|"]
        for k, v in r["promise"].items():
            L.append(f"| {RULES[k]} | {100 * v['breach']:.1f}% ({100 * v['breach_ci'][0]:.0f} to "
                     f"{100 * v['breach_ci'][1]:.0f}) | {100 * v['avg_share']:.0f}% | {v['median_growth']:.2f}x | "
                     f"{v['p5_growth']:.2f}x |")
        g = r["gate"]
        L += ["", f"Held back in {100 * g['abstain_rate']:.1f}% of months. Brier score when shown {g['brier_shown']:.3f}, "
              + (f"when held back {g['brier_held_back']:.3f} ({g['n_held_back']} months)." if g["n_held_back"] else "never held back."),
              "", "Reasons: " + ", ".join(f"{k.lower()} {100 * v:.1f}%" for k, v in g["by_reason"].items())
              + ". Share of months flagged for disagreement at other goals (goal / pot, 60% stocks): "
              + ", ".join(f"{k}: {100 * v:.0f}%" for k, v in r["disagree_by_goal"].items()) + ".", ""]
    s = m["strategy"]
    L += ["## Following the 3-year rule every month, after costs", "", f"{s['first']} to {s['last']}, real returns.", "",
          "| Rule | Costs | Real return a year | Volatility | Sharpe | Sortino | Worst fall | Turnover a year |",
          "|---|---|---|---|---|---|---|---|"]
    for k, rows in s["rules"].items():
        for mult, v in rows.items():
            L.append(f"| {RULES[k]} | {mult} | {100 * v['real_cagr']:.2f}% | {100 * v['volatility']:.1f}% | {v['sharpe']:.3f} | "
                     f"{v['sortino']:.3f} | {100 * v['max_drawdown']:.1f}% | {100 * v['turnover_per_year']:.1f}% |")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--check", action="store_true", help="recompute and compare with saved metrics, write nothing")
    a = ap.parse_args()
    t0 = time.time()
    metrics, store = evaluate(a.workers)
    if a.check:
        saved = json.loads((ARTIFACTS / "metrics.json").read_text())
        worst = compare(saved, json.loads(json.dumps(metrics)))
        print(f"largest difference from saved metrics: {worst:.2e} ({time.time() - t0:.0f}s)")
        raise SystemExit(0 if worst < 1e-3 else 1)
    ARTIFACTS.mkdir(exist_ok=True)
    (ARTIFACTS / "metrics.json").write_text(json.dumps(metrics, indent=1))
    (ARTIFACTS / "results.md").write_text(tables(metrics))
    np.savez_compressed(ARTIFACTS / "walkforward.npz",
                        **{k: v.astype(np.float32) if v.dtype == np.float64 else v for k, v in store.items()})
    print(tables(metrics))
    print(f"done in {time.time() - t0:.0f}s; publication lags used: {LAG}")


def compare(a, b) -> float:
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return float("inf")
        return max([compare(a[k], b[k]) for k in a], default=0.0)
    if isinstance(a, list):
        return max([compare(x, y) for x, y in zip(a, b, strict=True)], default=0.0)
    if isinstance(a, (int, float)) and not isinstance(a, bool):
        return abs(a - b)
    return 0.0 if a == b else float("inf")


if __name__ == "__main__":
    main()
