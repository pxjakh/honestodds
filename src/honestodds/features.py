"""Point-in-time state variables and forward windows with explicit availability rules."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import ENTRY_DELAY, LAG

FEATURES = ("log_cape", "bond_yield", "term_spread", "inflation", "volatility", "momentum", "drawdown")
LABELS = {
    "log_cape": "Stock valuation (CAPE)",
    "bond_yield": "10-year Treasury yield",
    "term_spread": "Yield curve slope",
    "inflation": "Inflation, 12 months",
    "volatility": "Stock volatility, 12 months",
    "momentum": "Stock price, 12 months",
    "drawdown": "Fall from 10-year high",
}


def build_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Row t uses only values published by the end of month t (see config.LAG)."""
    p = panel["price"]
    cpi = panel["cpi"].shift(LAG["cpi"])
    earn = (panel["earnings"] / panel["cpi"]).shift(LAG["earnings"])
    lp = np.log(p)
    dlp = lp.diff()
    out = pd.DataFrame(index=panel.index)
    out["log_cape"] = np.log((p / cpi) / earn.rolling(120).mean())
    out["bond_yield"] = panel["gs10"]
    out["term_spread"] = panel["gs10"] - 1200.0 * panel["bill"]
    out["inflation"] = 100.0 * np.log(cpi / cpi.shift(12))
    out["volatility"] = 100.0 * np.sqrt(12.0) * dlp.rolling(12).std()
    out["momentum"] = 100.0 * (lp - lp.shift(12))
    out["drawdown"] = 100.0 * (p / p.rolling(120).max() - 1.0)
    return out[list(FEATURES)]


def forward_sums(log_ret: np.ndarray, h: int) -> np.ndarray:
    """Outcome for origin t: the h monthly returns that follow entry at month t + ENTRY_DELAY."""
    T = log_ret.shape[0]
    out = np.full(log_ret.shape, np.nan)
    c = np.cumsum(np.vstack([np.zeros((1, log_ret.shape[1])), np.nan_to_num(log_ret)]), axis=0)
    first = ENTRY_DELAY + 1
    ok = np.isfinite(log_ret).all(1)
    bad = np.r_[0, np.cumsum(~ok)]
    for t in range(T - first - h + 1):
        a, b = t + first, t + first + h
        if bad[b] == bad[a]:
            out[t] = c[b] - c[a]
    return out


def last_known_return(t: int) -> int:
    """Latest month whose REAL return is known at the end of month t."""
    return t - LAG["cpi"]


def last_matured_origin(t: int, h: int) -> int:
    """Latest origin whose h-month outcome is fully known (CPI included) at the end of month t."""
    return t - LAG["cpi"] - ENTRY_DELAY - h
