"""Load the bundled public snapshots and build monthly real returns."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from .config import LAG, MIXES, RAW, SAMPLE_START


class DataError(ValueError):
    """Raised when an input table is missing, malformed or fails a sanity check."""


def verify_manifest() -> None:
    """Fail loudly if a bundled file differs from the snapshot used for the published results."""
    manifest = json.loads((RAW / "manifest.json").read_text())
    for name, meta in manifest["files"].items():
        digest = hashlib.sha256((RAW / name).read_bytes()).hexdigest()
        if digest != meta["sha256"]:
            raise DataError(f"{name} does not match its recorded checksum")


def validate_panel(df: pd.DataFrame) -> pd.DataFrame:
    need = {"price", "dividend", "earnings", "cpi", "gs10", "bill"}
    missing = need - set(df.columns)
    if missing:
        raise DataError(f"missing columns: {sorted(missing)}")
    if not isinstance(df.index, pd.DatetimeIndex) or df.index.has_duplicates:
        raise DataError("index must be unique month-start dates")
    if len(df) != len(pd.date_range(df.index[0], df.index[-1], freq="MS")):
        raise DataError("months are missing or out of order")
    for col in ("price", "cpi", "gs10"):
        v = df[col].to_numpy(float)
        if not np.isfinite(v).all() or (v <= 0).any():
            raise DataError(f"{col} must be finite and positive")
    if df["gs10"].max() > 30:
        raise DataError("gs10 looks malformed (percent per year expected)")
    return df


def load_panel(check: bool = True) -> pd.DataFrame:
    """Monthly panel. `bill` is the simple return of one-month T-bills earned in that month."""
    if check:
        verify_manifest()
    sp = pd.read_csv(RAW / "sp500_monthly.csv", parse_dates=["date"]).set_index("date")
    ff = pd.read_csv(RAW / "french_monthly.csv", parse_dates=["date"]).set_index("date")
    tb = pd.read_csv(RAW / "tbill_4week_daily.csv", parse_dates=["date"]).set_index("date")
    sp["gs10"] = undo_interpolation(sp["gs10"])
    sp["bill"] = splice_bills(ff["rf_pct"] / 100.0, tb["yield_4_week"]).reindex(sp.index)
    return validate_panel(sp)


def undo_interpolation(y: pd.Series, first_monthly: str = "1953-04-01") -> pd.Series:
    """Before April 1953 the source draws straight lines between January yields.

    A mid-year value on that line gives away the next January, so hold the last January instead.
    """
    out = y.copy()
    early = y.index < first_monthly
    out[early] = y[early].where(y.index[early].month == 1).ffill().bfill()
    return out


def bills_from_treasury(daily_yield: pd.Series) -> pd.Series:
    """Return earned in month m from the last 4-week yield quoted in month m - 1."""
    month_end = daily_yield.dropna().resample("MS").last()
    ret = (1.0 + month_end / 100.0) ** (1.0 / 12.0) - 1.0
    return ret.shift(1, freq="MS")


def splice_bills(rf: pd.Series, daily_yield: pd.Series) -> pd.Series:
    later = bills_from_treasury(daily_yield)
    return pd.concat([rf, later[later.index > rf.index[-1]]])


def bond_return(y_prev: np.ndarray, y_now: np.ndarray, years: float = 10.0) -> np.ndarray:
    """One-month total return of a par bond bought at yield y_prev and repriced at y_now.

    Yields are in percent, coupons semi-annual. Accrued coupon is included in the price.
    """
    c = np.asarray(y_prev, float) / 100.0
    y = np.asarray(y_now, float) / 100.0
    n = years * 2.0 - 1.0 / 6.0  # remaining half-years after one month
    k = np.arange(1, int(years * 2) + 1) - 1.0 / 6.0
    disc = (1.0 + y[..., None] / 2.0) ** (-k)
    price = (c[..., None] / 2.0 * disc).sum(-1) + (1.0 + y / 2.0) ** (-n)
    return price - 1.0


def real_returns(panel: pd.DataFrame) -> pd.DataFrame:
    """Simple real monthly returns for stocks, 10-year Treasuries and T-bills.

    Dividend income uses the last dividend figure already published in that month, so a month's
    return is known as soon as its CPI is. The effect on returns is below 0.01% a month.
    """
    p, d, cpi, y = (panel[c].to_numpy(float) for c in ("price", "dividend", "cpi", "gs10"))
    d = np.r_[np.full(LAG["dividend"], np.nan), d[: -LAG["dividend"]]]
    infl = np.r_[np.nan, cpi[1:] / cpi[:-1]]
    stock = np.r_[np.nan, (p[1:] + d[1:] / 12.0) / p[:-1]]
    bond = np.r_[np.nan, 1.0 + bond_return(y[:-1], y[1:])]
    bill = 1.0 + panel["bill"].to_numpy(float)
    out = pd.DataFrame(
        {"stock": stock / infl - 1, "bond": bond / infl - 1, "bill": bill / infl - 1},
        index=panel.index,
    )
    out.loc[out.index < SAMPLE_START] = np.nan
    return out


def mix_log_returns(real: np.ndarray, mixes: np.ndarray = MIXES) -> np.ndarray:
    """Log real return of each mix. The non-stock part is split equally: bonds and bills."""
    w = np.asarray(mixes, float)
    safe = 0.5 * (real[..., 1] + real[..., 2])
    gross = 1.0 + real[..., 0][..., None] * w + safe[..., None] * (1.0 - w)
    return np.log(gross)
