# HonestOdds

**The goal calculator that checks its own odds.** Built by Palash Jakhotia.

You have $24,000 and need $22,000 in three years. How much can sit in stocks? Most calculators answer with one
confident percentage and never show whether such percentages came true. HonestOdds gives the chance of falling
short from five models, tests all of them on every month since 1960, and holds back when the answer is shaky.

> For learning only. This is not investment advice, and nothing here promises a return.

![Odds before and after a shock](demo/charts/1_stress_delta.png)

## Try it online

**https://pxjakh.github.io/honestodds/** Nothing to install, and no account needed. The site runs in your browser with
models fitted ahead of time by the code here. `make check-site` asks it and the Python app the same questions and
compares every field.

## Run it

Needs Python 3.11 or newer. Python packages install once; after that no network, account or key is used.

```bash
git clone https://github.com/pxjakh/honestodds
cd honestodds
make run        # then open http://127.0.0.1:8000
```

| Command | What it does | Time on 4 cores |
|---|---|---|
| `make verify` | Checks data checksums, runs all tests, starts the app and asks it three questions | about 15 seconds |
| `make reproduce` | Recomputes every published number and compares it with the saved ones | about 1 minute |
| `make evaluate` | Same, and overwrites `artifacts/` | about 1 minute |
| `make charts` | Redraws `demo/charts` | seconds |
| `make site` | Builds the website into `site/` | about 30 seconds |
| `make check-site` | Compares the website with the Python app (needs Node 18 or newer) | about 1 minute |

Without `make` (for example on Windows):

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
.venv/bin/pip install -e .
.venv/bin/python -m honestodds.api
```

## What we found

Lower forecast error is better. Skill is the change in error (CRPS) against a textbook Monte Carlo calculator, with
95% block-bootstrap intervals. All figures are out of sample.

| Goal length | Decision months | Learned pool of five models | HonestOdds headline | Best single model |
|---|---|---|---|---|
| 1 year | Jan 1960 to Oct 2025 | +0.8% (-2.3 to +3.8) | -0.1% (-2.4 to +2.3) | Regime simulation, +1.7% (-1.1 to +4.1) |
| 3 years | Jan 1960 to Oct 2023 | -3.8% (-9.1 to +0.7) | -2.1% (-6.6 to +1.0) | Plain history, +0.3% (-1.9 to +2.1) |
| 5 years | Jan 1960 to Oct 2021 | -7.2% (-14.5 to -0.4) | 0.0% (it is the textbook model throughout) | Textbook |

**The learned models did not beat the textbook calculator.** At five years they were reliably worse. That result shaped
the product: the learned pool is shown only in months when its finished record is ahead, and the app always shows how
far apart the models are.

Trading on the odds did not help either. Following the 3-year rule every month from March 1960 to November 2026:

| Rule | Real return a year at 0x / 1x / 2x costs | Sharpe at 0x / 1x / 2x | Worst fall (1x) | Turnover a year |
|---|---|---|---|---|
| Textbook odds (baseline) | 3.67% / 3.65% / 3.64% | 0.469 / 0.467 / 0.464 | -32% | 6% |
| Learned pool | 3.05% / 2.96% / 2.86% | 0.340 / 0.327 / 0.315 | -43% | 31% |
| HonestOdds headline | 3.52% / 3.46% / 3.41% | 0.382 / 0.374 / 0.367 | -43% | 18% |
| Headline, holding back when flagged | 3.08% / 2.84% / 2.60% | 0.349 / 0.316 / 0.283 | -46% | 76% |
| Fixed 60% stocks | 4.85% / 4.84% / 4.83% | 0.469 / 0.468 / 0.467 | -35% | 3% |

Full tables, including results by decade and calibration: [artifacts/results.md](artifacts/results.md).

## How it works

```
public data -> only what was published by then -> five forecasters -> learned pool -> correction -> champion rule -> gate -> app
                                                       ^                    ^             ^              ^
                                                       +---- scores from finished periods only ---------+
```

| Step | File |
|---|---|
| Data, bond maths, real returns | `src/honestodds/data.py` |
| Publication lags, features, outcome windows | `src/honestodds/features.py` |
| Textbook, history, similar periods, quantile forest, regime model | `src/honestodds/experts.py` |
| Pool weights, calibration, scoring | `src/honestodds/pool.py` |
| Month-by-month walk-forward | `src/honestodds/walkforward.py` |
| When to hold back | `src/honestodds/gate.py` |
| Stock-share rule, costs, performance | `src/honestodds/decision.py` |
| Published evaluation | `src/honestodds/evaluate.py` |
| Stress scenarios, answers, web server | `src/honestodds/service.py`, `api.py` |
| The same answers without a server, for the website | `scripts/build_site.py`, `web/engine.js` |

The maths, the timing rules and a record of every change made after first seeing test results are in
[docs/method.md](docs/method.md).

## Limits and risks

- **It cannot foresee crashes.** It assumes the future resembles some part of the United States from 1926 to 2026, a market
  that survived and did unusually well.
- **Thin evidence.** 742 overlapping five-year tests are only about 12 separate periods.
- **The pool's warnings can mislead.** For three- and five-year goals, months it called riskier turned out safer.
- **Holding back is a precaution, not a proven error detector.** Held-back months had slightly higher error for one-year
  goals and lower error for three and five years.
- **Smoothed prices.** Stock prices are monthly averages. Volatility is corrected to the 12-month scale, but falls within a
  month are still softened.
- **Left out:** tax, fund fees, regular deposits, inflation-linked bonds and savings accounts.
- **Regime shifts:** 1980s forecasts were poor (pool -15% at three years) because high yields had no useful precedent.

Before relying on any number, check your own funds' holdings and fees, how they fell in 1973-74, 2008 and 2022, and what
you would do if the money came up short.

## Data and credits

See [docs/sources.md](docs/sources.md). Code is under the MIT licence; the data files keep their own terms.
