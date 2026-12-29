"""Corrupt the future and confirm that nothing computed in the past moves."""

import numpy as np
import pandas as pd
import pytest

from honestodds import service
from honestodds.config import CFG, HORIZONS, LAG
from honestodds.experts import fit_bundle, predict
from honestodds.features import build_features, last_known_return, last_matured_origin
from honestodds.pool import crps
from honestodds.walkforward import build_world, fit_month, run_pool

T = pd.Timestamp("1987-08-01")


def poisoned(panel, t):
    """Replace every value that was not yet published at the end of month t."""
    p = panel.copy()
    rng = np.random.default_rng(1)
    for col, lag in LAG.items():
        rows = np.arange(t - lag + 1, len(p))
        p.iloc[rows, p.columns.get_loc(col)] *= rng.uniform(0.3, 3.0, len(rows))
    return p


def test_features_ignore_unpublished_values(world):
    t = world.dates.get_loc(T)
    a = build_features(world.panel).iloc[: t + 1]
    b = build_features(poisoned(world.panel, t)).iloc[: t + 1]
    pd.testing.assert_frame_equal(a, b)


def test_forecast_ignores_unpublished_values(world):
    t = world.dates.get_loc(T)
    other = build_world(poisoned(world.panel, t))
    out = []
    for w in (world, other):
        b = fit_bundle(fit_month(w, t), w.X, w.Y, w.R, w.first, CFG)
        out.append(predict(b, t, w.X, w.Y, w.R, w.M))
    for h in HORIZONS:
        np.testing.assert_array_equal(out[0].cdf[h], out[1].cdf[h])


def test_poison_does_reach_later_months(world):
    """The guard above would be worthless if the poison had no effect at all."""
    t = world.dates.get_loc(T)
    other = build_world(poisoned(world.panel, t))
    assert not np.allclose(world.X[t + 1], other.X[t + 1])


@pytest.mark.parametrize("h", HORIZONS)
def test_matured_window_ends_before_last_known_return(h):
    t = 1000
    s = last_matured_origin(t, h)
    assert s + 1 + h == last_known_return(t)


def test_outcome_starts_after_the_trade_month(world):
    t = world.dates.get_loc(T)
    np.testing.assert_allclose(world.Y[12][t], world.M[t + 2 : t + 14].sum(0))


def test_pool_uses_only_matured_scores(world):
    """Scores of unfinished windows are changed; weights and corrections up to then must not move."""
    start = world.dates.get_loc(pd.Timestamp("1970-01-01"))
    origins = np.arange(start, start + 150)
    rng = np.random.default_rng(0)
    cdfs = np.sort(rng.random((150, 3, 5, 11, 301)), axis=-1).astype(np.float32)
    a = run_pool(world, origins, cdfs)
    cut = 120
    other = build_world(world.panel)
    for h in HORIZONS:
        other.Y[h][last_matured_origin(origins[cut], h) + 1 :] += 0.5
    b = run_pool(other, origins, cdfs)
    np.testing.assert_array_equal(a.weights[: cut + 1], b.weights[: cut + 1])
    np.testing.assert_array_equal(a.final[: cut + 1], b.final[: cut + 1])
    np.testing.assert_array_equal(a.earned[: cut + 1], b.earned[: cut + 1])
    assert not np.array_equal(a.weights, b.weights)


@pytest.mark.parametrize("month", ["1966-02", "1999-12", "2026-11"])
def test_app_matches_the_walk_forward(world, month):
    """The live number equals the one stored by the evaluation, so the evidence describes the app."""
    rec = service.record()
    i = list(rec["origins"]).index(month)
    for years in (1, 3, 5):
        got = service.answer(month, years, 100.0, 90.0, 0.6, 0.1, "none")["before"]["odds"]
        assert got == pytest.approx(float(rec[f"head_loss10_{years * 12}"][i, 6]), abs=2e-4)


def test_stress_panel_holds_nothing_after_the_decision_month(world):
    t = world.dates.get_loc(T)
    for s in service.SCENARIOS:
        a, n = service.stressed_panel(world.panel, t, s)
        b, _ = service.stressed_panel(poisoned(world.panel, t), t, s)
        assert len(a) == t + 1 + n
        if n:
            pd.testing.assert_frame_equal(a, b)
        else:  # untouched rows; the publication lags are applied later, in build_features
            pd.testing.assert_frame_equal(build_features(a), build_features(b))


def test_early_yields_do_not_point_at_next_january(world):
    y = world.panel["gs10"]
    for year in range(1927, 1953):
        assert y[f"{year}-01":f"{year}-12"].nunique() == 1


def test_crps_matches_closed_form():
    from scipy.stats import norm

    from honestodds.config import GRID

    mu, sd, y = 0.05, 0.2, 0.13
    z = (y - mu) / sd
    exact = sd * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / np.sqrt(np.pi))
    assert crps(norm.cdf(GRID, mu, sd), np.array(y)) == pytest.approx(exact, abs=4e-3)
