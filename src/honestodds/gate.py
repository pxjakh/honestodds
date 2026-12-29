"""Decide when the odds should not be presented as reliable."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from .config import CFG, GOALS, Config
from .features import FEATURES, LABELS


@dataclass
class Flag:
    code: str  # MISSING | STALE | UNFAMILIAR | DISAGREE | THIN | REGIME
    message: str
    blocking: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


def novelty(x: np.ndarray, train: np.ndarray) -> tuple[float, float, int]:
    """(distance, limit taken from past months, feature furthest from its past range).

    Distance is the mean gap to the 12 nearest past months in standardised units. The reference
    is the same quantity for past months themselves. Neighbours within a year never count, for
    today or for past months, because consecutive months always look alike.
    """
    mu, sd = train.mean(0), train.std(0)
    Z, z = (train - mu) / sd, (x - mu) / sd
    d = np.sort(np.sqrt(((Z[:-11] - z) ** 2).sum(1)))[:12].mean()
    pick = np.arange(0, len(Z), 6)
    D = np.sqrt(((Z[pick][:, None] - Z[None]) ** 2).sum(-1))
    near = np.abs(pick[:, None] - np.arange(len(Z))[None]) < 12
    D[near] = np.inf
    ref = np.sort(D, axis=1)[:, :12].mean(1)
    return float(d), float(np.quantile(ref, CFG.ood_pct)), int(np.argmax(np.abs(z)))


def disagreement(probs: np.ndarray) -> float:
    """Spread between the most and least optimistic expert."""
    return float(np.max(probs) - np.min(probs))


def past_spreads(stored: np.ndarray, log_growth: float, mix: int) -> np.ndarray:
    """Past disagreement for this goal and mix. stored is (month, goal, mix)."""
    pos = np.clip(np.interp(log_growth, GOALS, np.arange(len(GOALS))), 0, len(GOALS) - 1)
    lo = min(int(pos), len(GOALS) - 2)
    f = pos - lo
    return (1 - f) * stored[:, lo, mix] + f * stored[:, lo + 1, mix]


def check(
    x: np.ndarray,
    train: np.ndarray,
    expert_probs: np.ndarray,
    n_windows: int,
    h: int,
    past_spreads: np.ndarray,
    months_stale: int = 0,
    regime_shift: float = 0.0,
    cfg: Config = CFG,
) -> list[Flag]:
    flags: list[Flag] = []
    bad = ~np.isfinite(x)
    if bad.any():
        names = ", ".join(LABELS[FEATURES[i]] for i in np.flatnonzero(bad))
        return [Flag("MISSING", f"Missing or invalid input: {names}.")]
    if months_stale > 1:
        flags.append(Flag("STALE", f"Market data is {months_stale} months old."))
    d, limit, worst = novelty(x, train)
    if d > limit:
        flags.append(Flag("UNFAMILIAR", "Today's conditions have no close match in the record. "
                          f"Most unusual: {LABELS[FEATURES[worst]].lower()}."))
    spread = disagreement(expert_probs)
    limit = cfg.disagree_floor
    if len(past_spreads) >= 60:
        limit = max(limit, float(np.quantile(past_spreads, cfg.disagree_pct)))
    if spread > limit:
        flags.append(Flag("DISAGREE", f"The five models are {100 * spread:.0f} points apart "
                          f"(limit {100 * limit:.0f})."))
    if regime_shift > cfg.regime_jump:
        flags.append(Flag("REGIME", f"The market switched between calm and turbulent in the last six months "
                          f"(probability moved {100 * regime_shift:.0f} points)."))
    if n_windows / h < cfg.min_independent:
        flags.append(Flag("THIN", f"Only {n_windows / h:.1f} non-overlapping periods of this length "
                          "are available to learn from."))
    return flags
