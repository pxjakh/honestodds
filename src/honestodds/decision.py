"""Turn odds into an illustrative stock share, and account for the cost of following it."""

from __future__ import annotations

import numpy as np

from .config import CFG, MIXES, Config


def largest_share(prob_loss: np.ndarray, alpha: float = CFG.alpha) -> tuple[int, bool]:
    """Index of the largest stock share meeting P(loss) <= alpha, and whether any mix meets it.

    If none does, return the mix with the smallest probability.
    """
    ok = np.flatnonzero(prob_loss <= alpha)
    return (int(ok[-1]), True) if len(ok) else (int(np.argmin(prob_loss)), False)


def one_way_cost(vol12: np.ndarray, vol_ref: np.ndarray, multiple: float, cfg: Config = CFG) -> np.ndarray:
    """Cost per unit traded. Slippage scales with volatility, capped at 5x its normal level."""
    ratio = np.clip(vol12 / vol_ref, 0.5, 5.0)
    return multiple * (cfg.cost_bps + cfg.slippage_bps * ratio) / 1e4


def run_strategy(target: np.ndarray, real: np.ndarray, cost: np.ndarray, band: float = CFG.band) -> dict:
    """Hold target[i] of stocks over real[i] (stock, bond, bill simple returns).

    Row i of `real` must already be the month AFTER the trade month. Trades happen when the
    drifted stock share is more than `band` from target. The safe sleeve is reset at no charge
    beyond the stock/safe turnover, which is counted on both legs.
    """
    n = len(target)
    ret, turn, held = np.empty(n), np.zeros(n), np.empty(n)
    w = 0.0
    for i in range(n):
        if i == 0 or abs(target[i] - w) > band:
            traded = 0.0 if i == 0 else 2.0 * abs(target[i] - w)
            w = target[i]
        else:
            traded = 0.0
        turn[i], held[i] = traded, w
        safe = 0.5 * (real[i, 1] + real[i, 2])
        gross = 1.0 + w * real[i, 0] + (1.0 - w) * safe
        ret[i] = gross * (1.0 - traded * cost[i]) - 1.0
        w = w * (1.0 + real[i, 0]) / gross
    return {"returns": ret, "turnover": turn, "held": held}


def performance(ret: np.ndarray, bill: np.ndarray, turnover: np.ndarray) -> dict:
    """Annualised statistics. Sharpe and Sortino use excess return over T-bills.

    Prices are monthly averages, which hides volatility between single months. Risk is therefore
    scaled to the volatility of overlapping 12-month sums.
    """
    ex = ret - bill
    year = np.convolve(ex, np.ones(12), "valid")
    lift = year.std(ddof=1) / (np.sqrt(12) * ex.std(ddof=1))
    wealth = np.cumprod(1.0 + ret)
    peak = np.maximum.accumulate(np.r_[1.0, wealth])[1:]
    down = np.sqrt((np.minimum(ex, 0.0) ** 2).mean())
    years = len(ret) / 12.0
    return {
        "real_cagr": float(wealth[-1] ** (1.0 / years) - 1.0),
        "volatility": float(ret.std(ddof=1) * np.sqrt(12) * lift),
        "sharpe": float(ex.mean() / ex.std(ddof=1) * np.sqrt(12) / lift),
        "sortino": float(ex.mean() / down * np.sqrt(12) / lift),
        "max_drawdown": float((wealth / peak - 1.0).min()),
        "turnover_per_year": float(turnover.sum() / 2.0 / years),
    }


def share_of(index: np.ndarray) -> np.ndarray:
    return MIXES[np.asarray(index)]
