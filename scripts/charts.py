"""Static charts for the gallery. Reads saved metrics, except the stress chart, which runs the app logic."""

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from honestodds.service import answer  # noqa: E402

BLUE, ORANGE, GREY, INK, SOFT, GRID = "#257de0", "#f47230", "#8794a6", "#12263f", "#56657a", "#e3e8ee"
plt.rcParams.update({"font.family": ["Inter", "DejaVu Sans"], "font.size": 15, "text.color": INK, "axes.labelcolor": SOFT,
                     "xtick.color": SOFT, "ytick.color": SOFT, "axes.edgecolor": GRID, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.spines.left": False, "ytick.left": False, "xtick.bottom": False,
                     "figure.dpi": 100, "savefig.facecolor": "white"})
OUT = ROOT / "demo" / "charts"


def frame(title: str, sub: str, foot: str):
    fig = plt.figure(figsize=(16, 9))
    fig.text(0.06, 0.92, title, fontsize=28, fontweight="bold")
    fig.text(0.06, 0.872, sub, fontsize=16, color=SOFT)
    fig.text(0.06, 0.035, foot, fontsize=12.5, color=SOFT)
    return fig


def stress() -> None:
    cases = [("Volatility spike", "volatility"), ("Rate shock", "rates"), ("Inflation shock", "inflation"), ("Liquidity freeze", "liquidity")]
    fig = frame("Three of four shocks barely move the textbook model. The regime model reacts.",
                "Change in the chance of falling short, before and after each shock. Have \\$24,000, need \\$22,000 in 3 years, 60% stocks, December 1999.",
                "Educational demonstration, not advice. Scenarios are invented months added after December 1999. Status is what the app displays.")
    ax = fig.add_axes((0.2, 0.13, 0.62, 0.64))
    for i, (name, s) in enumerate(cases):
        r = answer("1999-12", 3, 24000, 22000, 0.6, 0.1, s)
        a, b = r["after"], r["before"]
        gap = {e["id"]: 100 * (e["odds"] - o["odds"]) for e, o in zip(a["experts"], b["experts"], strict=True)}
        for k, (v, c) in enumerate([(gap["gaussian"], GREY), (gap["regime"], BLUE)]):
            y = -i + 0.17 - 0.34 * k
            ax.barh(y, v, 0.3, color=c)
            ax.text(max(v, 0) + 0.12, y, f"{v:+.1f}", va="center", fontweight="bold")
        ax.text(1.06, -i, "Held back" if a["status"] == "held_back" else "Odds shown", transform=ax.get_yaxis_transform(), va="center",
                fontweight="bold", color="#8a4b00" if a["status"] == "held_back" else "#0b6b2d")
    ax.axvline(0, color=GREY, lw=1.2)
    ax.set_yticks([-i for i in range(4)], [c[0] for c in cases], fontsize=17, color=INK)
    ax.set_xlabel("Change, percentage points")
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=GREY), plt.Rectangle((0, 0), 1, 1, color=BLUE)],
              labels=["Textbook Monte Carlo (baseline)", "Regime simulation"], loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=2, frameon=False)
    fig.savefig(OUT / "1_stress_delta.png")


def calibration(m: dict) -> None:
    fig = frame("When it said X%, how often did it happen?",
                "Chance of any loss after inflation, decisions from January 1960. Dots on the dotted line would be perfect.",
                "Bins with fewer than 50 forecasts are left out. Forecasts overlap, so neighbouring months are not independent. All mixes from 10% to 100% stocks.")
    for i, h in enumerate(("12", "36", "60")):
        ax = fig.add_axes((0.07 + 0.31 * i, 0.17, 0.27, 0.56))
        r = m["horizons"][h]
        ax.plot([0, 80], [0, 80], ls=(0, (2, 3)), color=GREY, lw=1.3)
        for k, c, lw in (("gaussian", GREY, 6), ("pool", BLUE, 2.4), ("headline", ORANGE, 2.4)):
            p = [b for b in r["models"][k]["reliability"] if b["n"] >= 50]
            ax.plot([100 * b["stated"] for b in p], [100 * b["actual"] for b in p], "-o", color=c, lw=lw, ms=9, mec="white", mew=1.5,
                    alpha=0.55 if k == "gaussian" else 1)
        ax.set(xlim=(0, 80), ylim=(0, 80), xlabel="Stated chance, %")
        ax.set_title(f"{int(h) // 12} year{'s' if h != '12' else ''}   gap {100 * r['models']['gaussian']['ece']:.1f} / "
                     f"{100 * r['models']['pool']['ece']:.1f} / {100 * r['models']['headline']['ece']:.1f} pts", loc="left", fontsize=15, fontweight="bold")
        ax.grid(color=GRID)
        if i == 0:
            ax.set_ylabel("Actually happened, %")
    fig.legend(handles=[plt.Line2D([], [], color=c, marker="o", lw=3) for c in (GREY, BLUE, ORANGE)],
               labels=["Textbook (baseline)", "Learned pool", "Headline shown"], loc="upper left", bbox_to_anchor=(0.055, 0.855), ncol=3, frameon=False)
    fig.savefig(OUT / "2_calibration.png")


def costs(m: dict) -> None:
    s = m["strategy"]["rules"]
    rows = [("fixed60", "Fixed 60% stocks", INK), ("gaussian", "Textbook odds (baseline)", GREY), ("headline", "HonestOdds headline", ORANGE),
            ("gated", "Headline, holding back", "#6a4ce2"), ("pool", "Learned pool", BLUE)]
    fig = frame("Trading on the learned odds did not pay, and costs made it worse.",
                "Sharpe ratio of following the 3-year rule every month, March 1960 to November 2026, at 0x, 1x and 2x costs.",
                "1x = 10 basis points plus 5 of slippage that grows with volatility, charged on both legs. Real returns over T-bills. Vertical axis does not start at zero.")
    ax = fig.add_axes((0.08, 0.14, 0.58, 0.66))
    ends = []
    for k, name, c in rows:
        y = [s[k][x]["sharpe"] for x in ("0x", "1x", "2x")]
        ax.plot([0, 1, 2], y, "-o", color=c, lw=3, ms=10, mec="white", mew=2)
        ends.append([y[-1], f"{name}: {y[-1]:.2f} at 2x, turnover {100 * s[k]['1x']['turnover_per_year']:.0f}% a year"])
    ends.sort()
    ax.set_ylim(0.25, 0.5)
    lo, hi = ax.get_ylim()
    last = -1e9
    for y, text in ends:
        last = max(y, last + 0.05 * (hi - lo))
        ax.text(2.07, last, text, va="center", fontsize=14.5)
    ax.set_xticks([0, 1, 2], ["No costs", "1x costs", "2x costs"], fontsize=16)
    ax.set_ylabel("Sharpe ratio")
    ax.grid(axis="y", color=GRID)
    fig.savefig(OUT / "3_cost_sensitivity.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    metrics = json.loads((ROOT / "artifacts" / "metrics.json").read_text())
    stress()
    calibration(metrics)
    costs(metrics)
    print("wrote", *sorted(p.name for p in OUT.glob("*.png")))
