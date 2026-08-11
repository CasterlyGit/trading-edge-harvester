# Research status — protocol v1

**Decision:** no strategy is approved for demo or live execution.

## Completed runs

### Historical collection coverage check (`protocol-v1`)

- Data source: 10 historical-market pages each from the five predeclared
  series: `KXMLBGAME`, `KXATPCHALLENGERMATCH`, `KXITFMATCH`,
  `KXITFWMATCH`, and `KXHYPE15M`.
- Dataset: 44,308 raw markets; 1,200 deterministic sample candidates; 536
  usable pre-close quote observations across 201 decision dates and five
  series. Public endpoint failures rejected 297 candle downloads rather than
  inventing or forward-filling quotes.
- Dataset hash: raw `985b457f21d5a7d254a99581d9f957b44cb7738075ce8224df7e799b46db1f43`;
  observations `2ade90448145936100786d60a3b5ac7d1b9327bdab606266eee7aa4ebdea79b`.
- Result: the new collection gate failed because 536 usable observations is
  below the 6,250-observation threshold. All 18 predeclared configurations
  also failed validation, so the 108-observation blind holdout was not read.
- Decision: **insufficient evidence**. No strategy is approved for demo or
  live execution, and this run does not establish that the system can recover
  its invested capital.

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

## Required next evidence

The written promotion gate requires at least 250 blind trades across 20 decision dates and five series, a positive 95% bootstrap lower bound after costs, controlled series concentration, and survival under doubled execution haircuts. Until then the correct system behavior is to keep collecting evidence and reject non-robust hypotheses.
