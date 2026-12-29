# Sources

Snapshots were taken on 28 December 2026. `data/raw/manifest.json` holds a checksum for each file.

| File | Contents | Origin | Terms |
|---|---|---|---|
| `sp500_monthly.csv` | S&P composite price, dividends, earnings, CPI, long rate, 1910 to Nov 2026 | Robert J. Shiller, Online Data, shillerdata.com, through github.com/datasets/s-and-p-500 | Packaging under ODC-PDDL 1.0; please credit Robert Shiller |
| `french_monthly.csv` | One-month T-bill return and US market return, Jul 1926 to Nov 2018 | Kenneth R. French Data Library, through the Python package `arch` 9.0.0 | Copyright Kenneth R. French |
| `tbill_4week_daily.csv` | 4-week T-bill yield, 2002 to Nov 2026 | US Department of the Treasury, through github.com/datasets/us-treasury-bill-rates | US public domain |

The T-bill series switches from French to Treasury data in December 2018. Over the 202 months where both exist, their
correlation is 0.995 and the mean gap is 0.008 percentage points a month. The French market return is used only as a cross-check: 12-month stock
returns here correlate 0.97 with it.

S&P 500 is a trademark of S&P Dow Jones Indices LLC, which is not connected with this project.

## Libraries

NumPy, pandas, SciPy, scikit-learn, FastAPI, Uvicorn, Matplotlib, pytest, HTTPX. The demo is recorded with Playwright and ffmpeg.

## Ideas used

- Gneiting and Raftery (2007), "Strictly Proper Scoring Rules, Prediction, and Estimation", JASA.
- Meinshausen (2006), "Quantile Regression Forests", JMLR.
- Hamilton (1989), "A New Approach to the Economic Analysis of Nonstationary Time Series and the Business Cycle", Econometrica.
- Herbster and Warmuth (1998), "Tracking the Best Expert", Machine Learning.
- Politis and Romano (1992), circular block bootstrap. [VERIFY_CITATION]
