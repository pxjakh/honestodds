# Method

## The question

For horizon *h* months and stock share *w*, estimate P(W < G / P), where P is the pot today, G the goal in today's money and
W the real growth of the mix. The non-stock part is half 10-year Treasuries and half T-bills, rebalanced monthly.

## Timing

At the end of month *t* the models may use prices and yields through *t*, consumer prices through *t-1*, dividends through
*t-3* and earnings through *t-6*. The trade happens at the average price of month *t+1*, so the outcome is the sum of log real
returns for months *t+2* to *t+1+h*. An outcome from decision month *s* can teach the models only when *s + h + 2 <= t*.

`tests/test_no_lookahead.py` replaces every unpublished value with noise and checks that features, forecasts, weights,
corrections and stress scenarios do not move by a single bit.

Before April 1953 the source draws straight lines between January bond yields. A point on such a line reveals the next
January, so the last January value is held instead.

## Returns

- Stocks: (P_t + D/12) / P_(t-1), with the latest published trailing-year dividend D.
- 10-year Treasuries: a par bond bought at last month's yield, repriced one month later at the new yield.
- T-bills: one-month return.
- All are divided by the change in consumer prices.

Stock prices are monthly averages. That lowers month-to-month volatility, so every simulated model, including the baseline,
is scaled to the volatility of overlapping 12-month sums. Without this the baseline would have been unfairly weak.

## Five forecasters

1. **Textbook Monte Carlo (baseline).** Independent lognormal months, mean and variance from all months known so far. The
   distribution is computed exactly rather than sampled.
2. **Plain history.** Every finished *h*-month window counts equally.
3. **Similar periods.** Finished windows weighted by a Gaussian kernel on seven standardised conditions. The bandwidth is
   solved so that the effective sample is 35% of the windows.
4. **Quantile regression forest.** 200 trees on the same conditions. Each finished window's weight is how often it shares a
   leaf with today (Meinshausen, 2006).
5. **Regime simulation.** A two-state Gaussian hidden Markov model on monthly stock, bond and bill returns, fitted by EM.
   From the filtered state it simulates 2,000 paths, drawing real past months in proportion to their state membership.

Forest and regime models are refitted each January. The rest update monthly.

## Pool, correction, champion rule

- **Pool.** Weights follow exponential weights with fixed share: w <- (1 - a) * w * exp(-eta * loss / scale) / sum + a / 5, with
  CRPS as the loss, applied only when an outcome is finished.
- **Correction.** The pooled CDF F becomes (1 - k) F + k G(F), G being the empirical CDF of past PIT values. k = m / (m + 30), and
  m is the number of non-overlapping periods seen.
- **Champion rule.** The pool is shown only if its average finished CRPS is below the baseline's. It was shown in 51%, 43% and
  0% of test months for 1, 3 and 5 years.

## Holding back

| Flag | Condition |
|---|---|
| Missing | An input is blank or not finite. No number is given. |
| Stale | Data is more than one month old. |
| Unfamiliar | Mean distance to the 12 closest past months, a year or more away, exceeds the 95th percentile of the same measure for past months. |
| Disagree | The gap between models exceeds 15 points and the 90th percentile of past gaps for the same goal and mix. |
| Regime | The probability of the turbulent state moved more than 50 points in six months. |
| Thin | Fewer than six non-overlapping periods to learn from. |

A flagged answer is shown as a range with the reason, and no stock share is given.

## Evaluation

- Settings were chosen on decisions from 1945 whose outcomes were finished by December 1959. Test decisions start January 1960.
- Scores: CRPS, Brier scores for three thresholds, calibration error, interval coverage. Intervals use a circular block
  bootstrap with blocks of *h* + 12 months. With about 12 five-year periods, those intervals are probably still too narrow.
- **Stock-share rule:** the largest share with a stated chance of 10% or less of losing more than 10% after inflation. If no share
  qualifies, the share with the smallest chance.
- **Costs at 1x:** 10 basis points plus 5 of slippage scaled by volatility relative to its past median (0.5 to 5 times), on both legs.
  The rule trades only when more than 5 points from target. Rebalancing inside the bond and bill half is not charged.
- Sharpe and Sortino use real returns over T-bills, scaled to 12-month volatility.

## Changes after test results were first seen

Being open about this matters, because each look at test data weakens it as evidence.

1. Settings were frozen and the test period was run. The learned pool lost to the baseline at three and five years.
2. The champion rule was then added. Its month-by-month choices use only finished outcomes, but the *idea* came after seeing the
   result. Treat the headline's scores as exploratory and the pool's as the original test.
3. The regime flag was added, and the unfamiliar flag, which had never fired, was fixed and its limit lowered from the 99th to the
   95th percentile.
4. A review found errors, which were corrected without choosing settings again: interpolated early yields, the regime model
   counting persistence twice, disagreement limits that did not match the user's goal, and unpublished figures entering stress
   scenarios. Pool skill changed from +0.5 / -4.3 / -8.6% to +0.8 / -3.8 / -7.2% for 1 / 3 / 5 years.
5. Volatility, Sharpe and Sortino were rescaled for smoothed prices, which lowered every Sharpe ratio.

## Known gaps

- The series are today's versions, not what was printed at the time. Consumer prices are barely revised, but index dividends and earnings
  before 1957 were rebuilt later by researchers.
- October 2025 consumer prices were never collected because of the US government shutdown; the source fills that month in.
  [VERIFY_CITATION]
- Nobody could cheaply buy this index before the 1970s, and trading costs were then far above our 1x level.
