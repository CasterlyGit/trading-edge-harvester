# Edge Harvester structural-basket protocol v2

**Status:** locked before the synchronized historical replay. It is separate
from `research_protocol.md`; it does not alter or inspect the protocol-v1
single-contract blind holdout.

## Hypothesis

For an event whose YES contracts are explicitly marked mutually exclusive,
buying every NO leg can have a guaranteed settlement floor of `N - 1` dollars
for `N` legs. The hypothesis is falsified for any sampled event where the
contemporaneous all-in cost, including fees and a conservative fill haircut,
does not fall below that floor.

## Simultaneous-quote rule

The replay uses Kalshi one-minute historical candlesticks. A basket is
eligible only when all legs have a valid displayed YES bid and ask at the **same
`end_period_ts`**, at or before the predeclared decision time (ten minutes
before the earliest leg close) and no more than ten minutes stale. The NO cost
for each leg is `1 - YES bid`, plus the documented general taker fee and a
`$0.01` per-leg fill haircut.

The system rejects a basket if a leg is missing, invalid, stale, or has no
common candle boundary with every other leg. It never forward-fills a leg or
mixes different minute timestamps. This protects against a false arbitrage
created by stitching together quotes that were not simultaneously observable.

## What a pass would mean—and not mean

A positive historical candidate is only a research lead. It does not establish
that the legs can be filled atomically, that displayed size is sufficient, or
that cancellations/latency will not erase the edge. Any future demo protocol
must model those execution risks before a live-money decision.
