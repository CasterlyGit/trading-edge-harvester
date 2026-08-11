#!/usr/bin/env python3
"""Historical test for mutually-exclusive NO-basket payout floors.

This is a structural test, not a forecast: for N mutually-exclusive YES
contracts, at least N-1 NO contracts settle at $1. A candidate is reported only
when the historical top-of-book-derived cost plus fees and an execution haircut
is below that floor.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from engine import dec, taker_fee
from research import HistoricalClient, epoch


HAIRCUT = 0.01


def choose_events(markets: list[dict[str, Any]], limit: int) -> list[str]:
    unique = {market.get("event_ticker") for market in markets if market.get("event_ticker")}
    return sorted(unique, key=lambda ticker: hashlib.sha256(ticker.encode()).hexdigest())[:limit]


def analyze_quotes(event: dict[str, Any], quotes: dict[str, dict[str, Any]], haircut: float = HAIRCUT) -> dict[str, Any] | None:
    markets = event.get("markets") or []
    metadata = event.get("event") or {}
    if not metadata.get("mutually_exclusive") or len(markets) < 2:
        return None
    if any(market.get("ticker") not in quotes for market in markets):
        return None
    # A basket only exists if all legs could have been submitted from one
    # observable market state. Combining a 10:00 quote for one leg with a
    # 10:01 quote for another leg can fabricate an opportunity that never
    # existed for a trader.
    if len({int(quotes[market["ticker"]]["candle_ts"]) for market in markets}) != 1:
        return None
    legs = []
    for market in markets:
        quote = quotes[market["ticker"]]
        no_price = 1 - float(quote["yes_bid"])
        if not 0 < no_price < 1:
            return None
        fee = float(taker_fee(dec(no_price)))
        legs.append({"ticker": market["ticker"], "no_price": no_price, "fee": fee, "quote_ts": quote["candle_ts"]})
    floor = len(legs) - 1
    all_in = sum(leg["no_price"] + leg["fee"] + haircut for leg in legs)
    return {
        "event_ticker": metadata.get("event_ticker", ""),
        "title": metadata.get("title", ""),
        "legs": legs,
        "payout_floor": floor,
        "all_in_cost": all_in,
        "net_edge": floor - all_in,
        "candidate": floor - all_in > 0,
    }


def event_data(client: HistoricalClient, event_ticker: str) -> dict[str, Any] | None:
    try:
        return client._get(f"/events/{event_ticker}", {})
    except Exception:
        return None


def candles_for_market(client: HistoricalClient, market: dict[str, Any]) -> tuple[str, list[dict[str, Any]] | None]:
    try:
        candles = client.get_candlesticks(market["ticker"], epoch(market["open_time"]), epoch(market["close_time"]))
        return market["ticker"], candles
    except Exception:
        return market["ticker"], None


def quote_at(candles: list[dict[str, Any]], timestamp: int) -> dict[str, Any] | None:
    """Return an executable historical quote only at an exact candle boundary."""
    matching = [candle for candle in candles if int(candle.get("end_period_ts") or 0) == timestamp]
    if not matching:
        return None
    candle = matching[-1]
    ask = (candle.get("yes_ask") or {}).get("close")
    bid = (candle.get("yes_bid") or {}).get("close")
    try:
        ask_float, bid_float = float(ask), float(bid)
    except (TypeError, ValueError):
        return None
    if not (0 < bid_float < ask_float < 1) or ask_float - bid_float > 0.25:
        return None
    return {
        "yes_ask": ask_float,
        "yes_bid": bid_float,
        "candle_ts": timestamp,
        "candle_volume": float(candle.get("volume") or 0),
    }


def synchronized_quotes(
    event: dict[str, Any],
    candle_sets: dict[str, list[dict[str, Any]]],
    horizon_minutes: int,
) -> tuple[dict[str, dict[str, Any]] | None, str | None]:
    """Find the latest valid, shared one-minute quote for every event leg.

    The Kalshi archive provides one-minute candles with an `end_period_ts`.
    For a simultaneous basket trade, every leg must expose its bid/ask at the
    same boundary, before the earliest leg closes.  We deliberately reject an
    event instead of forward-filling a missing leg; the latter would understate
    staleness and turn a research scan into an infeasible execution assumption.
    """
    markets = event.get("markets") or []
    if not markets:
        return None, "no_markets"
    if any(market.get("ticker") not in candle_sets for market in markets):
        return None, "missing_candles"
    try:
        target_ts = min(epoch(market["close_time"]) for market in markets) - horizon_minutes * 60
    except (KeyError, ValueError):
        return None, "invalid_close_time"
    timestamps: list[set[int]] = []
    for market in markets:
        available = {
            int(candle.get("end_period_ts") or 0)
            for candle in candle_sets[market["ticker"]]
            if 0 < int(candle.get("end_period_ts") or 0) <= target_ts
        }
        timestamps.append(available)
    common = set.intersection(*timestamps) if timestamps else set()
    if not common:
        return None, "no_common_timestamp"
    quote_ts = max(common)
    # This mirrors the single-market protocol's maximum tolerated quote age.
    if target_ts - quote_ts > 10 * 60:
        return None, "stale_common_timestamp"
    quotes: dict[str, dict[str, Any]] = {}
    for market in markets:
        quote = quote_at(candle_sets[market["ticker"]], quote_ts)
        if not quote:
            return None, "invalid_common_quote"
        quotes[market["ticker"]] = quote
    return quotes, None


def run(markets: list[dict[str, Any]], event_limit: int, horizon_minutes: int, workers: int) -> dict[str, Any]:
    client = HistoricalClient()
    selected = choose_events(markets, event_limit)
    events = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futures = [pool.submit(event_data, client, ticker) for ticker in selected]
        for future in as_completed(futures):
            response = future.result()
            if response:
                events.append(response)
    structural = [event for event in events if (event.get("event") or {}).get("mutually_exclusive")]
    all_markets = [market for event in structural for market in event.get("markets") or []]
    candle_sets: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futures = [pool.submit(candles_for_market, client, market) for market in all_markets]
        for future in as_completed(futures):
            ticker, candles = future.result()
            if candles:
                candle_sets[ticker] = candles
    analyzed = []
    rejected: dict[str, int] = {}
    for event in structural:
        quotes, reason = synchronized_quotes(event, candle_sets, horizon_minutes)
        if not quotes:
            rejected[reason or "unknown"] = rejected.get(reason or "unknown", 0) + 1
            continue
        candidate = analyze_quotes(event, quotes)
        if candidate:
            analyzed.append(candidate)
    candidates = [candidate for candidate in analyzed if candidate["candidate"]]
    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "event_count_requested": len(selected),
        "event_count_loaded": len(events),
        "mutually_exclusive_event_count": len(structural),
        "fully_quoted_event_count": len(analyzed),
        "rejected_event_reasons": dict(sorted(rejected.items())),
        "candidate_count": len(candidates),
        "horizon_minutes": horizon_minutes,
        "candidates": sorted(candidates, key=lambda item: item["net_edge"], reverse=True),
        "best_non_candidate": max(analyzed, key=lambda item: item["net_edge"], default=None),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Historical mutually-exclusive NO-basket scan")
    parser.add_argument("markets", type=Path, help="raw historical markets JSON produced by research.py")
    parser.add_argument("--event-limit", type=int, default=60)
    parser.add_argument("--horizon-minutes", type=int, default=10)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(json.loads(args.markets.read_text()), args.event_limit, args.horizon_minutes, args.workers)
    args.output.write_text(json.dumps(result, indent=2))
    print(json.dumps({key: value for key, value in result.items() if key not in {"candidates", "best_non_candidate"}}, indent=2))
    if result["best_non_candidate"]:
        print("best_net_edge", round(result["best_non_candidate"]["net_edge"], 6))


if __name__ == "__main__":
    main()
