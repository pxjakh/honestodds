import numpy as np

from honestodds import gate
from honestodds.config import CFG
from honestodds.pool import recalibrate, update_weights

RNG = np.random.default_rng(7)
TRAIN = RNG.normal(size=(600, 7))
CALM = np.array([0.20, 0.22, 0.21, 0.19, 0.20])


def codes(x=TRAIN[300], probs=CALM, n=600, h=36, **k):
    return [f.code for f in gate.check(x, TRAIN, probs, n, h, np.full(200, 0.05), **k)]


def test_ordinary_month_passes():
    assert codes() == []


def test_strange_conditions_are_flagged():
    assert codes(x=np.full(7, 6.0)) == ["UNFAMILIAR"]


def test_disagreement_is_flagged():
    assert codes(probs=np.array([0.1, 0.2, 0.5, 0.3, 0.2])) == ["DISAGREE"]


def test_thin_evidence_is_flagged():
    assert codes(n=100, h=60) == ["THIN"]


def test_regime_switch_and_stale_data_are_flagged():
    assert codes(regime_shift=0.9, months_stale=4) == ["STALE", "REGIME"]


def test_infinite_or_missing_input_blocks_everything():
    for v in (np.nan, np.inf, -np.inf):
        x = TRAIN[0].copy()
        x[2] = v
        assert codes(x=x, months_stale=9) == ["MISSING"]


def test_weights_stay_a_distribution_and_never_hit_zero():
    w = np.full(5, 0.2)
    for _ in range(2000):
        w = update_weights(w, np.array([0, 1, 5, 9, 50.0]), 1.0)
    assert np.isclose(w.sum(), 1) and w.min() >= CFG.share / 5 * 0.999


def test_recalibration_is_monotone_and_bounded():
    cdf = np.sort(RNG.random((11, 301)), axis=1)
    out = recalibrate(cdf, RNG.beta(3, 1, (400, 11)), 36)
    assert (np.diff(out, axis=1) >= -1e-12).all() and out.min() >= 0 and out.max() <= 1
