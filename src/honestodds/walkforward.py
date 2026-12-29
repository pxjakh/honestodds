"""Expanding-window walk-forward: refit every January, forecast every month, learn with delay."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial

import numpy as np
import pandas as pd

from .config import CFG, EXPERTS, FIRST_ORIGIN, GRID, HORIZONS, MIXES, SAMPLE_START, Config
from .data import load_panel, mix_log_returns, real_returns
from .experts import Bundle, fit_bundle, predict
from .features import build_features, forward_sums, last_matured_origin
from .pool import cdf_at, crps, recalibrate, update_weights

MIN_RECORD = 24  # matured origins needed before the pool can replace the textbook model


@dataclass
class World:
    """Arrays derived from one panel. Row i of every array is month `dates[i]`."""

    dates: pd.DatetimeIndex
    X: np.ndarray
    R: np.ndarray
    M: np.ndarray
    Y: dict
    first: int
    panel: pd.DataFrame


def build_world(panel: pd.DataFrame | None = None) -> World:
    panel = load_panel() if panel is None else panel
    real = real_returns(panel)
    R = real.to_numpy(float)
    M = mix_log_returns(R)
    X = build_features(panel).to_numpy(float)
    Y = {h: forward_sums(M, h) for h in HORIZONS}
    return World(panel.index, X, R, M, Y, panel.index.get_loc(pd.Timestamp(SAMPLE_START)), panel)


def fit_month(world: World, t: int) -> int:
    """Models used at month t were last refitted at the end of the most recent January."""
    d = world.dates[t]
    return world.dates.get_loc(pd.Timestamp(d.year if d.month >= 1 else d.year - 1, 1, 1))


def _year(t_fit: int, cfg: Config, T: int) -> tuple:
    world = build_world()
    b: Bundle = fit_bundle(t_fit, world.X, world.Y, world.R, world.first, cfg)
    out, regimes = [], []
    for t in range(t_fit, min(t_fit + 12, T)):
        f = predict(b, t, world.X, world.Y, world.R, world.M)
        out.append(np.stack([f.cdf[h] for h in HORIZONS]).astype(np.float32))
        regimes.append(np.r_[f.regime, f.regime_shift])
    return t_fit, np.stack(out), np.stack(regimes)


def expert_cdfs(world: World, cfg: Config = CFG, workers: int = 4, last: str | None = None) -> tuple:
    """(origins, cdf[origin, horizon, expert, mix, grid], regime[origin, states + shift])."""
    start = world.dates.get_loc(pd.Timestamp(FIRST_ORIGIN))
    T = len(world.dates) if last is None else world.dates.get_loc(pd.Timestamp(last)) + 1
    fits = list(range(start, T, 12))
    with ProcessPoolExecutor(workers) as ex:
        parts = sorted(ex.map(partial(_year, cfg=cfg, T=T), fits), key=lambda p: p[0])
    return np.arange(start, T), np.concatenate([p[1] for p in parts]), np.concatenate([p[2] for p in parts])


@dataclass
class PoolRun:
    weights: np.ndarray  # (origin, horizon, expert) used at that origin
    raw: np.ndarray  # pooled CDF before recalibration (origin, horizon, mix, grid)
    final: np.ndarray  # after recalibration
    loss: np.ndarray  # CRPS by expert (origin, horizon, expert, mix), nan until matured
    pit: np.ndarray  # PIT of the pooled CDF (origin, horizon, mix), nan until matured
    pool_loss: np.ndarray  # CRPS of `final` (origin, horizon, mix), nan until matured
    earned: np.ndarray  # True where the learned pool had beaten the textbook model so far


def run_pool(world: World, origins: np.ndarray, cdfs: np.ndarray, cfg: Config = CFG) -> PoolRun:
    """Sequential pass. At origin t only outcomes with origin <= last_matured_origin(t, h) are used."""
    n, H, K = len(origins), len(HORIZONS), len(EXPERTS)
    m, g = len(MIXES), len(GRID)
    W = np.empty((n, H, K))
    raw = np.empty((n, H, m, g), np.float32)
    final = np.empty_like(raw)
    loss = np.full((n, H, K, m), np.nan)
    pit = np.full((n, H, m), np.nan)
    pool_loss = np.full((n, H, m), np.nan)
    earned = np.zeros((n, H), bool)
    for hi, h in enumerate(HORIZONS):
        w = np.full(K, 1.0 / K)
        done = 0
        for i, t in enumerate(origins):
            matured = max(0, last_matured_origin(int(t), h) - origins[0] + 1)
            while done < matured:
                L = loss[done, hi].mean(1)
                scale = h * loss[: done + 1, hi, 1].mean()
                w = update_weights(w, L, scale, cfg)
                done += 1
            W[i, hi] = w
            raw[i, hi] = np.tensordot(w, cdfs[i, hi], axes=1)
            final[i, hi] = recalibrate(raw[i, hi].astype(float), pit[:done, hi], h, cfg)
            # Champion rule: the learned pool is shown only while its matured record is better.
            if done >= MIN_RECORD:
                earned[i, hi] = pool_loss[:done, hi].mean() < loss[:done, hi, 0].mean()
            y = world.Y[h][t]
            if np.isfinite(y).all():  # stored now, read only once matured
                loss[i, hi] = crps(cdfs[i, hi].astype(float), np.broadcast_to(y, (K, m)))
                pit[i, hi] = cdf_at(raw[i, hi].astype(float), y)
                pool_loss[i, hi] = crps(final[i, hi].astype(float), y)
    return PoolRun(W, raw, final, loss, pit, pool_loss, earned)


def headline(run: PoolRun, cdfs: np.ndarray) -> np.ndarray:
    """The CDF a user would have seen: the pool where it had earned it, else the textbook model."""
    return np.where(run.earned[:, :, None, None], run.final, cdfs[:, :, 0])
