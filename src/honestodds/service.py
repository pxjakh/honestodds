"""Answer one question: how likely is this pot to fall short of this goal, and can we trust that?"""

from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
import pandas as pd

from . import gate
from .config import ARTIFACTS, CFG, EXPERTS, GRID, HORIZONS, LAG, MIXES, TEST_START
from .decision import largest_share
from .experts import predict, fit_bundle
from .features import FEATURES, LABELS, last_matured_origin
from .pool import cdf_at, recalibrate
from .walkforward import World, build_world, fit_month

NOTICE = "For learning only. These are estimates from past US data, not advice and not a promise."
EXPERT_NAMES = {
    "gaussian": "Textbook Monte Carlo", "history": "Plain history", "analog": "Similar periods",
    "forest": "Quantile forest", "regime": "Regime simulation",
}

# Each scenario writes invented months after the chosen date and re-runs the whole pipeline on them.
SCENARIOS = {
    "none": {"label": "No stress", "detail": "Data exactly as it stood."},
    "volatility": {"label": "Volatility spike", "detail": "Three wild months: stocks fall 14%, bounce 9%, fall 16%."},
    "rates": {"label": "Rate shock", "detail": "10-year yield up 3 points in three months; stocks slip 4% a month."},
    "inflation": {"label": "Inflation shock", "detail": "Prices rise 1.5% a month for six months; yields up 2 points."},
    "liquidity": {"label": "Liquidity freeze", "detail": "Stocks fall 10%, and selling at the goal date costs 5% of the stock part."},
    "stale": {"label": "Stale data", "detail": "The market feed stopped updating six months ago."},
    "corrupt": {"label": "Broken feed", "detail": "The bond yield arrives blank."},
}
EXIT_COST = 0.05


class RequestError(ValueError):
    """The question cannot be answered as asked."""


@lru_cache(maxsize=1)
def world() -> World:
    return build_world()


@lru_cache(maxsize=1)
def record() -> dict:
    with np.load(ARTIFACTS / "walkforward.npz", allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


@lru_cache(maxsize=1)
def metrics() -> dict:
    return json.loads((ARTIFACTS / "metrics.json").read_text())


@lru_cache(maxsize=32)
def bundle(t_fit: int):
    w = world()
    return fit_bundle(t_fit, w.X, w.Y, w.R, w.first, CFG)


def stressed_panel(panel: pd.DataFrame, t: int, scenario: str) -> tuple[pd.DataFrame, int]:
    """Panel cut at the last visible month, with invented months added. Nothing after t survives."""
    p = panel.iloc[: t + 1].copy()
    if scenario in ("none", "stale", "corrupt"):
        if scenario == "corrupt":
            p.iloc[-1, p.columns.get_loc("gs10")] = np.nan
        return p, 0
    n = {"volatility": 3, "rates": 3, "inflation": 6, "liquidity": 1}[scenario]
    price = {"volatility": [0.86, 1.09, 0.84], "rates": [0.96] * 3, "inflation": [0.985] * 6, "liquidity": [0.90]}[scenario]
    rate = {"volatility": 0.0, "rates": 1.0, "inflation": 2 / 6, "liquidity": 0.0}[scenario]
    cpi_step = 1.015 if scenario == "inflation" else (p["cpi"].iloc[-1 - LAG["cpi"]] / p["cpi"].iloc[-13 - LAG["cpi"]]) ** (1 / 12)
    # Figures not yet published at month t must not become "published" as invented months pass.
    for col, lag in LAG.items():
        if lag > 0:
            p.iloc[-lag:, p.columns.get_loc(col)] = np.nan
    for k in range(LAG["cpi"], 0, -1):
        p.iloc[-k, p.columns.get_loc("cpi")] = p["cpi"].iloc[-k - 1] * cpi_step
    p = p.ffill()
    last = p.iloc[-1]
    rows = []
    for k in range(n):
        new = (rows[-1] if rows else last).copy()
        new["price"] *= price[k]
        new["cpi"] *= cpi_step
        new["gs10"] += rate
        new["bill"] += rate / 1200.0
        rows.append(new)
    extra = pd.DataFrame(rows, index=pd.date_range(p.index[-1], periods=n + 1, freq="MS")[1:])
    return pd.concat([p, extra]), n


def _month(as_of: str) -> int:
    dates = world().dates
    try:
        t = dates.get_loc(pd.Timestamp(as_of + "-01"))
    except (KeyError, ValueError) as e:
        raise RequestError("as_of must be a month in the data, such as 1999-12") from e
    if dates[t] < pd.Timestamp(TEST_START):
        raise RequestError(f"as_of must be {TEST_START[:7]} or later; earlier months were used to tune the model")
    return t


def _state(t: int, h: int) -> dict:
    """What the walk-forward had learned by month t."""
    r, hi = record(), HORIZONS.index(h)
    i = t - (world().dates.get_loc(pd.Timestamp(str(r["origins"][0]) + "-01")))
    first = t - i
    done = max(0, last_matured_origin(t, h) - first + 1)
    return {"weights": r["weights"][i, hi].astype(float), "pit": r["pit"][:done, hi].astype(float),
            "earned": bool(r["earned"][i, hi]), "spreads": r["spreads"][:i, hi].astype(float)}


def forecast(t: int, h: int, scenario: str) -> dict:
    """All CDFs for horizon h from month t under one scenario."""
    base = world()
    seen = t - 6 if scenario == "stale" else t
    panel, extra = stressed_panel(base.panel, seen, scenario)
    w = build_world(panel) if extra else base
    t_now = seen + extra
    x = w.X[t_now].copy()
    state = _state(seen, h)
    if scenario == "corrupt":
        x[[FEATURES.index("bond_yield"), FEATURES.index("term_spread")]] = np.nan
    train = base.X[base.first : seen]
    if not np.isfinite(x).all():
        return {"x": x, "train": train, "state": state, "cdf": None, "h": h, "stale": 0, "n": 0, "regime": None, "shift": 0.0}
    f = predict(bundle(fit_month(base, seen)), t_now, w.X, w.Y, w.R, w.M)
    cdfs = f.cdf[h]
    pooled = np.tensordot(state["weights"], cdfs, axes=1)
    pool = recalibrate(pooled, state["pit"], h, CFG)
    head = pool if state["earned"] else cdfs[0]
    return {"x": x, "train": train, "state": state, "cdf": cdfs, "pool": pool, "head": head, "h": h,
            "stale": 6 if scenario == "stale" else 0, "regime": f.regime, "shift": f.regime_shift,
            "n": last_matured_origin(seen, h) - base.first + 1}


def summarise(f: dict, pot: float, goal: float, mix: float, limit: float, scenario: str) -> dict:
    mi = int(np.argmin(np.abs(MIXES - mix)))
    exit_cost = EXIT_COST * MIXES if scenario == "liquidity" else np.zeros(len(MIXES))
    need = np.log(goal / pot) - np.log1p(-exit_cost)  # growth needed before selling costs
    out: dict = {"flags": [], "status": "ok"}
    if f["cdf"] is None:
        flags = gate.check(f["x"], f["train"], np.zeros(1), 0, f["h"], np.zeros(0))
        return {**out, "status": "no_number", "flags": [g.as_dict() for g in flags], "odds": None}
    at = lambda F: np.clip(cdf_at(F, need), 0.0, 1.0)  # noqa: E731
    by_expert = np.stack([at(c) for c in f["cdf"]])
    curve = at(f["head"])
    flags = gate.check(f["x"], f["train"], by_expert[:, mi], f["n"], f["h"],
                       gate.past_spreads(f["state"]["spreads"], float(need[mi]), mi), f["stale"], f["shift"])
    pick, ok = largest_share(curve, limit)
    cautious = min(largest_share(p, limit)[0] for p in by_expert)
    q = np.interp([0.1, 0.25, 0.5, 0.75, 0.9], *_increasing(f["head"][mi]))
    held = any(g.blocking for g in flags)
    out |= {
        "status": "held_back" if held else "ok",
        "flags": [g.as_dict() for g in flags],
        "odds": float(curve[mi]),
        "baseline_odds": float(by_expert[0, mi]),
        "pool_odds": float(at(f["pool"])[mi]),
        "low": float(min(curve[mi], by_expert[:, mi].min())),
        "high": float(max(curve[mi], by_expert[:, mi].max())),
        "source": "pool" if f["state"]["earned"] else "textbook",
        "experts": [{"id": e, "name": EXPERT_NAMES[e], "odds": float(p), "weight": float(v)}
                    for e, p, v in zip(EXPERTS, by_expert[:, mi], f["state"]["weights"], strict=True)],
        "by_mix": [{"mix": float(m), "odds": float(a), "low": float(lo), "high": float(up)}
                   for m, a, lo, up in zip(MIXES, curve, by_expert.min(0), by_expert.max(0), strict=True)],
        "inside_limit": {"exists": bool(ok) and not held, "mix": float(MIXES[pick]) if ok and not held else None,
                         "cautious_mix": float(MIXES[cautious])},
        "ending": {k: float(pot * np.exp(v) * (1 - exit_cost[mi]))
                   for k, v in zip(("p10", "p25", "p50", "p75", "p90"), q, strict=True)},
        "turbulent": float(f["regime"][-1]),
    }
    return out


def _increasing(cdf: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    c, i = np.unique(np.round(cdf, 10), return_index=True)
    return c, GRID[i]


def conditions(f: dict) -> list[dict]:
    rows = []
    for j, name in enumerate(FEATURES):
        v, past = f["x"][j], f["train"][:, j]
        good = bool(np.isfinite(v))
        rows.append({"id": name, "label": LABELS[name],
                     "value": (float(np.exp(v)) if name == "log_cape" else float(v)) if good else None,
                     "percentile": float((past < v).mean()) if good else None})
    return rows


def answer(as_of: str, years: int, pot: float, goal: float, mix: float, limit: float, scenario: str) -> dict:
    h = years * 12
    if h not in HORIZONS:
        raise RequestError("years must be 1, 3 or 5")
    if scenario not in SCENARIOS:
        raise RequestError("unknown scenario")
    if not (np.isfinite(pot) and np.isfinite(goal) and pot > 0 and goal > 0 and 0.4 <= goal / pot <= 2.5):
        raise RequestError("The goal must be between 0.4 and 2.5 times the starting pot.")
    if not 0 <= mix <= 1 or not 0.01 <= limit <= 0.5:
        raise RequestError("mix must be 0 to 1 and limit 0.01 to 0.5")
    mix = float(MIXES[np.argmin(np.abs(MIXES - mix))])  # answers exist for steps of 10%
    t = _month(as_of)
    calm = forecast(t, h, "none")
    now = calm if scenario == "none" else forecast(t, h, scenario)
    res = {"as_of": as_of, "years": years, "pot": pot, "goal": goal, "mix": mix, "limit": limit, "scenario": scenario,
           "before": summarise(calm, pot, goal, mix, limit, "none"),
           "after": summarise(now, pot, goal, mix, limit, scenario),
           "conditions": conditions(now), "notice": NOTICE, "record": track_record(h)}
    res["outcome"] = outcome(t, h, pot, goal, mix) if scenario == "none" else None
    return res


def outcome(t: int, h: int, pot: float, goal: float, mix: float) -> dict | None:
    """What a buyer at that date really ended with. Shown after the odds, never used in them."""
    w = world()
    if t + 1 + h >= len(w.dates):
        return None
    mi = int(np.argmin(np.abs(MIXES - mix)))
    path = np.r_[0.0, np.cumsum(w.M[t + 2 : t + 2 + h, mi])]
    wealth = pot * np.exp(path)
    return {"end": float(wealth[-1]), "met": bool(wealth[-1] >= goal), "path": [round(float(v), 2) for v in wealth],
            "last_month": str(w.dates[t + 1 + h].date())[:7]}


def track_record(h: int) -> dict:
    m = metrics()["horizons"][str(h)]
    return {"first": m["test_first"], "last": m["test_last"], "independent": m["independent_periods"],
            "ece": m["models"]["headline"]["ece"], "pool_skill": m["models"]["pool"]["skill_pct"],
            "pool_ci": m["models"]["pool"]["skill_ci"]}
