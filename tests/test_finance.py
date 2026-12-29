import numpy as np
import pytest

from honestodds.config import CFG, MIXES
from honestodds.data import DataError, bond_return, load_panel, mix_log_returns, validate_panel, verify_manifest
from honestodds.decision import largest_share, one_way_cost, performance, run_strategy


def test_bond_earns_its_yield_when_rates_hold():
    r = bond_return(np.array([6.0]), np.array([6.0]))[0]
    assert r == pytest.approx(1.03 ** (1 / 6) - 1, abs=1e-6)


def test_bond_loses_about_duration_when_rates_jump():
    r = bond_return(np.array([4.0]), np.array([5.0]))[0]
    assert -0.082 < r < -0.074


def test_mix_endpoints():
    real = np.array([[0.10, 0.02, 0.00]])
    m = np.exp(mix_log_returns(real))[0]
    assert m[-1] == pytest.approx(1.10)
    assert m[0] == pytest.approx(1.01)


def test_return_inputs_are_sane(world):
    r = world.R[world.first : -1]
    assert np.isfinite(r).all()
    assert abs(r).max() < 0.6
    assert 0.05 < 12 * r[:, 0].mean() < 0.11


def test_costs_scale_and_zero_means_free():
    vol, ref = np.array([15.0, 60.0]), np.array([15.0, 15.0])
    assert (one_way_cost(vol, ref, 0) == 0).all()
    one, two = one_way_cost(vol, ref, 1), one_way_cost(vol, ref, 2)
    np.testing.assert_allclose(two, 2 * one)
    assert one[0] == pytest.approx((CFG.cost_bps + CFG.slippage_bps) / 1e4)
    assert one[1] > one[0]


def test_higher_costs_never_help_and_do_not_change_turnover():
    rng = np.random.default_rng(3)
    real = rng.normal(0.004, 0.04, (240, 3))
    target = rng.choice(MIXES, 240)
    runs = [run_strategy(target, real, np.full(240, c)) for c in (0.0, 0.0015, 0.003)]
    end = [np.prod(1 + r["returns"]) for r in runs]
    assert end[0] > end[1] > end[2]
    np.testing.assert_allclose(runs[0]["turnover"], runs[2]["turnover"])


def test_extreme_costs_stay_finite():
    rng = np.random.default_rng(4)
    real = rng.normal(0, 0.05, (60, 3))
    r = run_strategy(rng.choice(MIXES, 60), real, np.full(60, 0.25))
    stats = performance(r["returns"], real[:, 2], r["turnover"])
    assert all(np.isfinite(v) for v in stats.values())


def test_buy_and_hold_has_no_turnover():
    real = np.random.default_rng(5).normal(0, 0.05, (60, 3))
    assert run_strategy(np.ones(60), real, np.full(60, 0.01))["turnover"].sum() == 0


def test_largest_share_rule():
    assert largest_share(np.array([0.01, 0.05, 0.09, 0.2]), 0.1) == (2, True)
    assert largest_share(np.array([0.3, 0.2, 0.25, 0.4]), 0.1) == (1, False)


def test_known_drawdown():
    p = performance(np.array([0.1, -0.5, 0.2]), np.zeros(3), np.zeros(3))
    assert p["max_drawdown"] == pytest.approx(-0.5)


def test_bundled_files_match_their_checksums():
    verify_manifest()


@pytest.mark.parametrize("change", [
    lambda p: p.drop(columns="cpi"),
    lambda p: p.drop(index=p.index[50]),
    lambda p: p.assign(price=-p["price"]),
    lambda p: p.assign(gs10=p["gs10"] * 100),
])
def test_malformed_tables_are_rejected(change):
    with pytest.raises(DataError):
        validate_panel(change(load_panel()))


def test_regime_simulation_keeps_the_yearly_volatility(world):
    """12-month spread of simulated all-stock returns should match history, not exceed it."""
    from honestodds.config import GRID
    from honestodds.experts import fit_bundle

    t = len(world.dates) - 11
    b = fit_bundle(t, world.X, world.Y, world.R, world.first)
    pi = np.linalg.matrix_power(b.hmm.trans, 5000)[0]
    pdf = np.diff(np.tensordot(pi, b.regime_cdf[12], axes=1)[10])
    mid = (GRID[1:] + GRID[:-1]) / 2
    sd = np.sqrt((pdf * mid**2).sum() - (pdf * mid).sum() ** 2)
    c = np.cumsum(np.r_[0, world.M[world.first : t, 10]])
    assert sd == pytest.approx((c[12:] - c[:-12]).std(), rel=0.05)
