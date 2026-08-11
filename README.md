# Edge Harvester

Edge Harvester is a local-first research terminal for Kalshi prediction markets. It scans the public live feed for deterministic structural signals, records every scan, and lets you paper-trade candidates before any real-money integration is enabled.

## What works now

- Pulls live open events and nested market quotes from Kalshi's public API.
- Detects **mutually-exclusive NO baskets**: if at most one outcome can settle YES, buying NO on every listed outcome pays at least `N - 1` dollars per basket. A candidate is only shown as executable when quoted cost plus conservative taker fees is below that guaranteed floor.
- Detects **YES-basket probability gaps** as research signals. These are not labelled arbitrage because mutually exclusive does not necessarily mean exhaustive.
- Ranks unusually wide, liquid spreads for potential maker/research strategies.
- Uses the current general Kalshi taker-fee formula as a conservative default: `ceil(0.07 × C × P × (1-P))` to the nearest $0.0001. Some series have lower/zero/special fees; the scanner intentionally does not assume those reductions.
- Persists scans, opportunities, paper positions, and equity snapshots in SQLite.
- Includes a $100 paper account, one-click paper baskets, risk limits, search/filtering, and a readable explanation of every signal.
- Never places a live order. There is no live-order endpoint in this build.

## Run it

Requires Python 3.10+ and no third-party packages.

```bash
cd edge-harvester
python3 app.py
```

Open <http://127.0.0.1:8787>. The dashboard starts a live scan automatically. To use a different port:

```bash
python3 app.py --port 9000
```

Run tests:

```bash
python3 -m unittest discover -s tests -v
```

## Signal semantics

### `NO basket · executable`

For `N` contracts Kalshi explicitly marks mutually exclusive, at most one YES can win. Therefore at least `N - 1` NO contracts pay $1. The engine compares:

```text
guaranteed payout floor = N - 1
all-in quoted cost       = sum(NO ask) + estimated taker fees
net edge                 = payout floor - all-in cost
```

The public nested-market feed is quote-level rather than a full multi-leg atomic execution guarantee. Before real trading, every leg must be depth-checked and the basket must be protected against partial fills. The UI calls this out explicitly.

### `YES basket · research`

When YES asks sum below $1, the listed outcomes may be underpriced as a group. This is only arbitrage if the outcomes are jointly exhaustive as well as mutually exclusive. The API field used here proves mutual exclusivity, not exhaustiveness, so these remain research candidates.

### `Wide spread · maker research`

This is not expected value by itself. It identifies markets whose spread and activity may justify a separate fair-value model or passive maker experiment.

## Paper-account rules

- Starting cash: $100.
- Maximum paper stake per candidate: $10.
- Maximum concurrent exposure: $25.
- Paper fills use displayed asks plus estimated taker fees.
- Structural baskets are marked at their guaranteed payout floor for the projected edge view; this is not a claim that capital is immediately liquid.
- Resetting the paper account is recoverable only by keeping a copy of `data/edge_harvester.db`.

## Why Kalshi first

Kalshi has an official demo environment, public market data, authenticated order APIs, and is listed by the CFTC as a designated contract market. That does not make every contract available in every state or account context. Real execution should remain disabled until the account, location, contract type, API terms, and risk limits are verified.

## Research loop

The system now includes a separate, leakage-resistant historical research pipeline. It is deliberately more demanding than the dashboard's paper account:

```bash
python3 research.py --pages 12 --sample-size 600 --series KXMLBGAME,KXATPCHALLENGERMATCH,KXITFMATCH,KXITFWMATCH,KXHYPE15M --output research/runs/first
python3 backtest.py research/runs/first/observations.json --output research/runs/first/report.json
python3 basket_backtest.py research/runs/first/markets.json --output research/runs/first/basket-report.json
```

Read `research_protocol.md` before interpreting a result. A positive in-sample result, or a positive validation result, is not a promotion. The last 20% of observations remains an untouched chronological blind test. If the result does not clear the written gate, the strategy is rejected or marked insufficient—not deployed.

The separate NO-basket replay follows `research_protocol_structural_v2.md`.
It requires every basket leg to have a valid quote at the same one-minute
historical candle boundary, preventing an apparent edge from asynchronous
prices.

### Evidence before an algorithm claim

The collector now records a `collection_evidence` gate in `metadata.json` and
the backtest repeats it as `dataset_coverage`. A collection must contain at
least 6,250 usable quote observations across 20 decision dates and five series
before it is broad enough to *start* evaluating a selective strategy. This is
not a profitability result: the existing locked blind-test gate still requires
250 blind trades, a positive 95% bootstrap lower bound after costs, controlled
series concentration, and a doubled-haircut stress pass.

Collect in deterministic, non-overlapping batches when a single request is too
large for the public endpoint. Keep each run directory, then give every
`observations.json` file to one chronological backtest; duplicate tickers are
discarded before the split:

```bash
python3 research.py --pages 10 --sample-size 1200 --sample-offset 0 --series KXMLBGAME,KXATPCHALLENGERMATCH,KXITFMATCH,KXITFWMATCH,KXHYPE15M --output research/runs/batch-000
python3 research.py --pages 10 --sample-size 1200 --sample-offset 1200 --series KXMLBGAME,KXATPCHALLENGERMATCH,KXITFMATCH,KXITFWMATCH,KXHYPE15M --output research/runs/batch-001
python3 backtest.py research/runs/batch-000/observations.json research/runs/batch-001/observations.json --output research/runs/combined-report.json
```

## Roadmap to live-capable (not enabled yet)

1. Add authenticated **demo** API support using RSA-PSS request signing.
2. Validate each candidate against full order-book depth and simulate partial fills.
3. Persist historical quote snapshots and report walk-forward results, calibration, drawdown, and turnover.
4. Add contract-specific fee lookup rather than conservative general fees.
5. Require an explicit kill switch, daily loss cap, stale-quote rejection, idempotent client order IDs, and two-step live activation.
6. Only then add tiny live positions with a hard dollar ceiling.

## Important

This is experimental research software, not investment advice or a promise of profit. Structural logic can still fail operationally through stale quotes, insufficient depth, partial fills, rule interpretation, exchange changes, fees, or settlement details.
