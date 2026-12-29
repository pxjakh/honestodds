"""Frozen settings. Everything tunable lives here so an evaluation is one config + one seed."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
ARTIFACTS = ROOT / "artifacts"

HORIZONS = (12, 36, 60)
MIXES = np.round(np.linspace(0.0, 1.0, 11), 2)
# Grid of log real returns on which every predictive CDF is stored.
GRID = np.round(np.arange(-2.0, 2.5 + 1e-9, 0.015), 4)
# Goal growth levels (log) at which past disagreement between experts is stored for the app.
GOALS = np.round(np.linspace(np.log(0.4), np.log(2.5), 23), 4)
EXPERTS = ("gaussian", "history", "analog", "forest", "regime")

SAMPLE_START = "1926-07-01"
FIRST_ORIGIN = "1940-01-01"
DEV_START = "1945-01-01"
TEST_START = "1960-01-01"

# Publication lags in months: at the end of month t the user can see row t - lag.
LAG = {"price": 0, "gs10": 0, "bill": 0, "cpi": 1, "dividend": 3, "earnings": 6}
# Trades happen at the average price of month t + 1, never at the price that formed the signal.
ENTRY_DELAY = 1


@dataclass(frozen=True)
class Config:
    seed: int = 20270110
    # analog expert: kernel bandwidth is solved so the effective sample is this share of windows
    analog_ess_share: float = 0.35
    # quantile forest
    trees: int = 200
    min_leaf: int = 36
    max_features: float = 0.5
    # regime expert
    states: int = 2
    em_iters: int = 30
    paths: int = 2000
    # online pool (exponential weights with fixed share)
    eta: float = 0.5
    share: float = 0.02
    # PIT recalibration: pseudo-count of the uniform prior, in independent windows
    recal_prior: float = 30.0
    # abstention gate
    ood_pct: float = 0.95
    disagree_pct: float = 0.90
    disagree_floor: float = 0.15
    min_independent: float = 6.0
    regime_jump: float = 0.5
    # decision rule: largest stock share whose P(real loss > tolerance) <= alpha
    alpha: float = 0.10
    tolerance: float = 0.10
    policy_horizon: int = 36
    band: float = 0.05
    # one-way trading cost, basis points, plus slippage that scales with volatility
    cost_bps: float = 10.0
    slippage_bps: float = 5.0


CFG = Config()
