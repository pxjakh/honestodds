"""Five forecasters of the h-month real return distribution, one per modelling belief.

Each returns a CDF on config.GRID for every stock/safe mix. All of them receive only windows
that had matured, and monthly returns that had been published, at the fit date.

gaussian  textbook Monte Carlo: iid lognormal months (closed form). This is the BASELINE.
history   every past window counts equally (what "historical back-test" calculators do).
analog    past windows weighted by how similar the starting conditions were (kernel).
forest    quantile regression forest: leaf co-membership gives the window weights.
regime    Gaussian hidden Markov model, simulated with regime-weighted resampled months.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.special import ndtr
from sklearn.ensemble import RandomForestRegressor

from .config import CFG, GRID, HORIZONS, MIXES, Config
from .features import last_known_return, last_matured_origin


def weighted_cdf(samples: np.ndarray, weights: np.ndarray, grid: np.ndarray = GRID) -> np.ndarray:
    """CDF of weighted samples. samples (n, m), weights (n,) or (q, n) -> (m, g) or (q, m, g)."""
    w = np.atleast_2d(weights)
    q, m, g = w.shape[0], samples.shape[1], len(grid)
    out = np.empty((q, m, g))
    for j in range(m):
        idx = np.searchsorted(grid, samples[:, j], side="left")  # first grid point >= sample
        for i in range(q):
            out[i, j] = np.cumsum(np.bincount(idx, weights=w[i], minlength=g + 1)[:g])
    return out if np.ndim(weights) == 2 else out[0]


# ---------------------------------------------------------------- hidden Markov model


@dataclass
class HMM:
    start: np.ndarray
    trans: np.ndarray
    mean: np.ndarray
    cov: np.ndarray

    def logpdf(self, x: np.ndarray) -> np.ndarray:
        out = np.empty((len(x), len(self.mean)))
        for k, (m, c) in enumerate(zip(self.mean, self.cov, strict=True)):
            L = np.linalg.cholesky(c)
            z = np.linalg.solve(L, (x - m).T)
            out[:, k] = -0.5 * (z**2).sum(0) - np.log(np.diag(L)).sum() - 0.5 * x.shape[1] * np.log(2 * np.pi)
        return out

    def filter(self, x: np.ndarray, prior: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Filtered (past-only) state probabilities and per-step scaling constants."""
        lp = self.logpdf(x)
        top = lp.max(1, keepdims=True)
        b = np.exp(lp - top)
        a = np.empty_like(b)
        c = np.empty(len(x))
        p = self.start if prior is None else prior @ self.trans
        for t in range(len(x)):
            v = p * b[t]
            c[t] = v.sum()
            a[t] = v / c[t]
            p = a[t] @ self.trans
        return a, np.log(c) + top[:, 0]


def fit_hmm(x: np.ndarray, k: int, iters: int) -> tuple[HMM, np.ndarray]:
    """EM with a deterministic start (months sorted into tiers by trailing turbulence)."""
    n, d = x.shape
    base = np.cov(x.T)
    turb = np.convolve(np.abs(x[:, 0] - x[:, 0].mean()), np.ones(6) / 6, mode="same")
    tier = np.searchsorted(np.quantile(turb, np.linspace(0, 1, k + 1)[1:-1]), turb)
    gamma = np.full((n, k), 0.1 / k)
    gamma[np.arange(n), tier] += 0.9
    trans = np.full((k, k), 0.05 / (k - 1))
    np.fill_diagonal(trans, 0.95)
    model = None
    for _ in range(iters):
        nk = gamma.sum(0)
        mean = (gamma.T @ x + 5 * x.mean(0)) / (nk[:, None] + 5)
        cov = np.empty((k, d, d))
        for j in range(k):
            r = x - mean[j]
            cov[j] = ((gamma[:, j, None] * r).T @ r + 5 * base) / (nk[j] + 5)
        model = HMM(gamma[0] / gamma[0].sum(), trans, mean, cov)
        a, _ = model.filter(x)
        lp = model.logpdf(x)
        b = np.exp(lp - lp.max(1, keepdims=True))
        beta = np.ones(k)
        gamma = np.empty((n, k))
        gamma[-1] = a[-1]
        xi = np.zeros((k, k))
        for t in range(n - 2, -1, -1):
            m = trans * (a[t][:, None] * (b[t + 1] * beta))
            s = m.sum()
            xi += m / s
            beta = trans @ (b[t + 1] * beta)
            g = a[t] * beta
            gamma[t] = g / g.sum()
            beta /= beta.sum()
        trans = xi + 1.0 + 20.0 * np.eye(k) / k  # weak sticky prior
        trans /= trans.sum(1, keepdims=True)
    order = np.argsort([c[0, 0] for c in model.cov])
    model = HMM(model.start[order], model.trans[np.ix_(order, order)], model.mean[order], model.cov[order])
    return model, gamma[:, order]


# ---------------------------------------------------------------- fitted bundle


@dataclass
class Bundle:
    """Models fitted with information available at the end of month `t_fit`."""

    t_fit: int
    first: int
    cfg: Config
    forests: dict = field(default_factory=dict)
    leaves: dict = field(default_factory=dict)
    train_rows: dict = field(default_factory=dict)
    hmm: HMM | None = None
    regime_cdf: dict = field(default_factory=dict)


def fit_bundle(t_fit: int, X: np.ndarray, Y: dict, R: np.ndarray, first: int, cfg: Config = CFG) -> Bundle:
    """X features (T, f), Y[h] window outcomes (T, m), R monthly real returns (T, 3)."""
    b = Bundle(t_fit, first, cfg)
    for h in HORIZONS:
        rows = np.arange(first, last_matured_origin(t_fit, h) + 1)
        target = Y[h][rows][:, [0, 5, 10]]
        target = (target - target.mean(0)) / target.std(0)
        rf = RandomForestRegressor(
            n_estimators=cfg.trees, min_samples_leaf=cfg.min_leaf, max_features=cfg.max_features,
            max_samples=0.5, random_state=cfg.seed + h, n_jobs=1,
        ).fit(X[rows], target)
        b.forests[h], b.train_rows[h] = rf, rows
        b.leaves[h] = rf.apply(X[rows])
    past = R[first : last_known_return(t_fit) + 1]
    b.hmm, gamma = fit_hmm(np.log1p(past), cfg.states, cfg.em_iters)
    b.regime_cdf = _simulate(b.hmm, gamma, past, cfg, t_fit)
    return b


def _simulate(hmm: HMM, gamma: np.ndarray, past: np.ndarray, cfg: Config, t_fit: int) -> dict:
    """Simulate from each current state; draw actual months in proportion to state membership."""
    from .data import mix_log_returns

    rng = np.random.default_rng([cfg.seed, t_fit])
    monthly = mix_log_returns(past)
    # Shiller prices are monthly averages, which hides some volatility; restore the yearly scale.
    centre = monthly.mean(0)
    monthly = centre + (monthly - centre) * annual_scale(monthly) / persistence_scale(monthly, gamma, hmm.trans)
    cum_g = np.cumsum(gamma / gamma.sum(0), axis=0)
    cum_t = np.cumsum(hmm.trans, axis=1)
    n, k, H = cfg.paths, cfg.states, max(HORIZONS)
    total = np.zeros((k, n, monthly.shape[1]))
    out = {h: np.empty((k, monthly.shape[1], len(GRID))) for h in HORIZONS}
    # State probabilities are filtered at the last known month, so the path must first cross
    # the publication and entry gap before outcome months start to count.
    gap = 2
    for s0 in range(k):
        state = np.full(n, s0)
        for step in range(gap + H):
            u = rng.random(n)
            state = np.minimum((u[:, None] > cum_t[state]).sum(1), k - 1)
            if step < gap:
                continue
            v = rng.random(n)
            pick = np.empty(n, int)
            for s in range(k):
                m = state == s
                pick[m] = np.searchsorted(cum_g[:, s], v[m])
            total[s0] += monthly[np.minimum(pick, len(monthly) - 1)]
            if step + 1 - gap in out:
                out[step + 1 - gap][s0] = weighted_cdf(total[s0], np.full(n, 1.0 / n))
    return out


def annual_scale(monthly: np.ndarray) -> np.ndarray:
    """Ratio of volatility implied by 12-month sums to that implied by single months."""
    c = np.cumsum(np.vstack([np.zeros((1, monthly.shape[1])), monthly]), axis=0)
    year = c[12:] - c[:-12]
    return year.std(0, ddof=1) / (np.sqrt(12.0) * monthly.std(0, ddof=1))


def persistence_scale(monthly: np.ndarray, gamma: np.ndarray, trans: np.ndarray) -> np.ndarray:
    """How much state persistence alone raises 12-month volatility above sqrt(12) months.

    Dividing by this stops the simulation counting the same autocorrelation twice.
    """
    prob = gamma / gamma.sum(0)
    mean = prob.T @ monthly  # state means, (states, mixes)
    pi = np.linalg.matrix_power(trans, 5000)[0]
    centre = pi @ mean
    var1 = pi @ (prob.T @ monthly**2) - centre**2
    var12, step = 12.0 * var1, np.eye(len(trans))
    for k in range(1, 12):
        step = step @ trans
        var12 = var12 + 2 * (12 - k) * (np.einsum("i,im,ij,jm->m", pi, mean, step, mean) - centre**2)
    return np.sqrt(var12 / (12.0 * var1))


def analog_weights(x: np.ndarray, train: np.ndarray, share: float) -> np.ndarray:
    """Gaussian-kernel weights whose effective sample size is `share` of the training windows."""
    mu, sd = train.mean(0), train.std(0)
    d2 = (((train - mu) / sd - np.clip((x - mu) / sd, -4, 4)) ** 2).sum(1)
    d2 -= d2.min()
    lo, hi = 1e-4, 1e4
    for _ in range(50):
        mid = np.sqrt(lo * hi)
        w = np.exp(-mid * d2)
        if w.sum() ** 2 / (w**2).sum() > share * len(train):
            lo = mid
        else:
            hi = mid
    return w / w.sum()


def forest_weights(b: Bundle, h: int, x: np.ndarray) -> np.ndarray:
    leaf = b.forests[h].apply(x[None])[0]
    same = b.leaves[h] == leaf
    return (same / same.sum(0)).mean(1)


@dataclass
class Forecast:
    cdf: dict  # h -> (experts, mixes, grid)
    weights: dict  # h -> {"analog": w, "forest": w}; rows = matured windows used
    regime: np.ndarray
    regime_shift: float  # change in P(turbulent) over the last six months


def predict(b: Bundle, t: int, X: np.ndarray, Y: dict, R: np.ndarray, M: np.ndarray) -> Forecast:
    """Forecast from the end of month t. M holds monthly log real returns of each mix."""
    known = last_known_return(t) + 1
    past = M[b.first : known]
    mu, sd = past.mean(0), past.std(0, ddof=1) * annual_scale(past)
    probs, _ = b.hmm.filter(np.log1p(R[b.first : known]))
    regime = probs[-1]
    cdf, weights = {}, {}
    for h in HORIZONS:
        rows = np.arange(b.first, last_matured_origin(t, h) + 1)
        y = Y[h][rows]
        out = np.empty((5, len(MIXES), len(GRID)))
        out[0] = ndtr((GRID - h * mu[:, None]) / (np.sqrt(h) * sd[:, None]))
        wa = analog_weights(X[t], X[rows], b.cfg.analog_ess_share)
        wf = forest_weights(b, h, X[t])
        out[1:3] = weighted_cdf(y, np.vstack([np.full(len(rows), 1.0 / len(rows)), wa]))
        out[3] = weighted_cdf(Y[h][b.train_rows[h]], wf)
        out[4] = np.tensordot(regime, b.regime_cdf[h], axes=1)
        cdf[h] = out
        weights[h] = {"analog": wa, "forest": wf}
    return Forecast(cdf, weights, regime, float(abs(probs[-1, -1] - probs[-7, -1])))
