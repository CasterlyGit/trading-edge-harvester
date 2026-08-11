# Edge Harvester Research Protocol v1

**Status:** locked before the first historical run. Any change creates a new protocol version and may not be judged on the current blind holdout.

## Decision we are trying to justify

Whether a one-contract market order, entered at a quoted historical bid/ask and held to settlement, has positive expected value after a deliberately conservative estimate of all-in costs.

This protocol does **not** validate market making, multi-leg atomic execution, or news-speed strategies. They need different data and a separate protocol.

## Dataset rules

- Source: Kalshi public historical market and candlestick endpoints. When the archive is dominated by high-frequency contracts, collection is stratified by `(series, close-date)` before deterministic sampling.
- Include only finalized, non-multivariate, binary markets with a final yes/no settlement and non-zero historical volume.
- A decision point is the latest one-minute candle at or before a predeclared number of minutes before `close_time`.
- Entry cost for YES: candle `yes_ask.close` + general taker fee + $0.01 fill haircut.
- Entry cost for NO: `1 - candle yes_bid.close` + general taker fee + $0.01 fill haircut.
- Exclude observations with missing/zero quotes or a spread above $0.25. This rejects markets whose displayed quote is too weak to treat as executable.
- Raw downloads and derived observations are timestamped and retained. The download code never uses a market's `result` as an input feature.

## Model family

The first family is a **shrunken calibration residual** model. It divides prices into coarse bins and estimates the historical outcome rate from *earlier* observations only, with a Jeffreys prior. It will buy a side only if that side's 95% lower/upper confidence bound clears the historical ask/bid after fees and the fill haircut.

This is intentionally boring. If coarse calibration cannot beat the quoted market after costs, a larger ML model has no right to be trusted yet.

## Selection and blind test

1. Sort all observations by decision timestamp.
2. Lock the last 20% as an untouched blind holdout.
3. Use the first 60% for fitting and the next 20% only to choose one configuration from the predeclared grid. Before each evaluation, purge every training observation whose contract had not settled before that evaluation period began.
4. If no configuration clears the predeclared validation threshold, **do not inspect the blind holdout at all**. Otherwise freeze the selected configuration and score the blind holdout exactly once.
5. Later research changes must use a fresh, later blind holdout.

The grid covers entry horizon, price-bin width, minimum bin history, and confidence level. The report records the number of attempted configurations because searching many variants creates false discoveries.

## Promotion gate

No strategy may move beyond research unless its untouched blind test has all of the following:

- At least **250** trades across at least **20** distinct decision dates and **5** distinct market series.
- Mean all-in P&L per contract > $0.
- 95% bootstrap lower confidence bound for mean P&L > $0.
- Profit factor > 1.10 and no single series contributes over 35% of gross profit.
- Result remains positive after doubling the $0.01 fill haircut.
- Full result, raw-data hash, configuration, and code version are retained.

Passing this gate authorizes **demo-only** execution research—not real money. A later live protocol must prove order-book depth, partial-fill handling, stale quote rejection, and kill-switch behavior.

## Automatic failure modes

- Fewer than 250 blind trades: *insufficient evidence*, not a pass.
- Any use of settlement/outcome information before the decision timestamp: *leakage failure*.
- Positive result disappears under doubled fill haircut: *execution fragility failure*.
- The selected model loses on blind data: *strategy rejected*.
