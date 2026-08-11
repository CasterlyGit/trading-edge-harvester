# Research status — protocol v1

**Decision:** no strategy is approved for demo or live execution.

## Completed runs

### Calibration residual (`protocol-v1-stratified`)

- Data source: 5,000 archived Kalshi markets from five specified series, sampled across series and close dates.
- Historical candles downloaded: 360 contracts; usable pre-close quote observations: 251.
- Decision point: latest one-minute quote at or before 10 minutes to close.
- Cost model: displayed ask/bid, general Kalshi taker fee, and a $0.01 per-leg fill haircut.
- Selection: 150 chronological training observations, 50 validation observations, 51 locked blind observations; outcome labels unavailable at evaluation start were purged.
- Predeclared calibration configurations: 18.
- Result: **zero validation-qualified configurations**. The blind holdout was therefore not evaluated.

This is not evidence of failure of all prediction-market strategies. It is evidence that the first simple calibration-residual hypothesis has not earned a blind test, much less deployment.

### Structural NO-basket replay

- Historical events requested: 24.
- Mutually exclusive events loaded: 17.
- Events with all required contemporaneous quotes: 12.
- Fee/haircut-adjusted structural candidates: **0**.
- Best observed net edge: **−$0.041 per basket**.

The structural logic itself remains valid; this sample simply found no historical price dislocation large enough to survive fees and conservative execution cost.

### Synchronized structural replay (`structural-v2`)

- Same requested sample: 24 archived events; 17 were marked mutually exclusive.
- Execution safeguard: every leg had to have a valid bid/ask in one shared
  one-minute historical candle before the earliest contract close. Events with
  missing/invalid shared quotes were rejected instead of being forward-filled.
- Result: 12 fully synchronized events, **0** fee/haircut-adjusted candidates,
  and the best net edge remained **−$0.041 per basket**.

This is a falsification of the opportunity in this sample, not evidence that
the strategy works. It also leaves the protocol-v1 calibration blind holdout
unread.

## What the system now prevents

- Treating a lucky handful of trades as proof.
- Choosing a model on the blind set.
- Using labels that had not settled at the moment of a simulated decision.
- Letting one high-frequency date dominate the sample.
- Interpreting an infinite profit factor from a tiny sample as a usable metric.
- Combining different-minute quotes from separate legs into a structural
  basket that could never have been submitted simultaneously.
- Combining different-minute quotes from separate legs into a structural
  basket that could never have been submitted simultaneously.

## Required next evidence

The written promotion gate requires at least 250 blind trades across 20 decision dates and five series, a positive 95% bootstrap lower bound after costs, controlled series concentration, and survival under doubled execution haircuts. Until then the correct system behavior is to keep collecting evidence and reject non-robust hypotheses.
