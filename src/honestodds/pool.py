"""Learn which expert to trust, then correct the pooled odds, using matured outcomes only."""

from __future__ import annotations

import numpy as np

from .config import CFG, GRID, Config


def crps(cdf: np.ndarray, y: np.ndarray, grid: np.ndarray = GRID) -> np.ndarray:
    """Continuous ranked probability score. cdf (..., g), y (...)."""
    step = (grid >= y[..., None]).astype(float)
    return ((cdf - step) ** 2).sum(-1) * (grid[1] - grid[0])


def cdf_at(cdf: np.ndarray, y: np.ndarray, grid: np.ndarray = GRID) -> np.ndarray:
    """Linear interpolation of cdf (..., g) at y (...)."""
    pos = np.clip((y - grid[0]) / (grid[1] - grid[0]), 0, len(grid) - 1 - 1e-9)
    i = pos.astype(int)
    f = pos - i
    lo = np.take_along_axis(cdf, i[..., None], -1)[..., 0]
    hi = np.take_along_axis(cdf, i[..., None] + 1, -1)[..., 0]
    return lo + f * (hi - lo)


def update_weights(w: np.ndarray, loss: np.ndarray, scale: float, cfg: Config = CFG) -> np.ndarray:
    """One exponential-weights step with fixed share, so no expert is ever written off."""
    v = w * np.exp(-cfg.eta * (loss - loss.min()) / scale)
    v /= v.sum()
    return (1 - cfg.share) * v + cfg.share / len(v)


def recalibrate(cdf: np.ndarray, pits: np.ndarray, h: int, cfg: Config = CFG) -> np.ndarray:
    """Map F to G(F), G being the empirical CDF of past PITs shrunk towards uniform.

    cdf (m, g), pits (n, m). Overlapping windows are counted as n / h independent ones.
    """
    n = len(pits)
    if n == 0:
        return cdf
    lam = (n / h) / (n / h + cfg.recal_prior)
    out = np.empty_like(cdf)
    for j in range(cdf.shape[0]):
        s = np.sort(pits[:, j])
        # piecewise-linear empirical CDF keeps the map continuous and monotone
        knots = np.r_[0.0, s, 1.0]
        level = np.r_[0.0, (np.arange(n) + 0.5) / n, 1.0]
        out[j] = (1 - lam) * cdf[j] + lam * np.interp(cdf[j], knots, level)
    return out
