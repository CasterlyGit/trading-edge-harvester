#!/usr/bin/env python3
"""Build a reproducible, quote-aware historical Kalshi dataset.

This module intentionally uses only the Python standard library. Raw historical
responses are cached, so reruns are deterministic and do not needlessly hammer
the public API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kalshi import KalshiPublicClient, KalshiError


ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "research" / "runs"
COLLECTION_TARGET_OBSERVATIONS = 6_250
COLLECTION_TARGET_DATES = 20
COLLECTION_TARGET_SERIES = 5


def epoch(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())


def decimal_text(value: Any) -> str | None:
    if value in (None, "", "0", "0.0000"):
        return None
    return str(value)


class HistoricalClient(KalshiPublicClient):
    def get_historical_markets(self, pages: int, limit: int = 1000, series: list[str] | None = None) -> list[dict[str, Any]]:
        if series:
            combined: dict[str, dict[str, Any]] = {}
            for series_ticker in series:
                cursor = ""
                for _ in range(max(1, pages)):
                    params: dict[str, Any] = {"limit": min(max(1, limit), 1000), "series_ticker": series_ticker}
                    if cursor:
                        params["cursor"] = cursor
                    response = self._get("/historical/markets", params)
                    for market in response.get("markets") or []:
                        combined[market["ticker"]] = market
                    cursor = response.get("cursor") or ""
                    if not cursor:
                        break
            return list(combined.values())
        cursor = ""
        markets: list[dict[str, Any]] = []
        for _ in range(max(1, pages)):
            params: dict[str, Any] = {"limit": min(max(1, limit), 1000), "mve_filter": "exclude"}
            if cursor:
                params["cursor"] = cursor
            response = self._get("/historical/markets", params)
            markets.extend(response.get("markets") or [])
            cursor = response.get("cursor") or ""
            if not cursor:
                break
        return markets

    def get_candlesticks(self, ticker: str, start_ts: int, end_ts: int) -> list[dict[str, Any]]:
        response = self._get(
            f"/historical/markets/{ticker}/candlesticks",
            {"start_ts": start_ts, "end_ts": end_ts, "period_interval": 1},
        )
        return response.get("candlesticks") or []


def valid_market(market: dict[str, Any], horizon_minutes: int) -> bool:
    if market.get("market_type") != "binary" or market.get("mve_collection_ticker"):
        return False
    if market.get("result") not in {"yes", "no"}:
        return False
    if float(market.get("volume_fp") or 0) <= 0:
        return False
    try:
        return epoch(market["close_time"]) - epoch(market["open_time"]) > (horizon_minutes + 3) * 60
    except (KeyError, ValueError):
        return False


def market_series(market: dict[str, Any]) -> str:
    return market.get("series_ticker") or market["ticker"].split("-")[0]


def deterministic_sample(markets: list[dict[str, Any]], size: int, offset: int = 0) -> list[dict[str, Any]]:
    """Stable round-robin sample across series and close dates.

    The historical archive can be dominated by a single burst of fifteen-minute
    markets. Taking the first N (or even global hash N) would make a supposedly
    chronological test behave like one evening of one sport. This gives every
    available `(series, close-date)` stratum a chance before taking a second
    item from any stratum.
    """
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for market in markets:
        close_date = market.get("close_time", "")[:10]
        key = (market_series(market), close_date)
        groups.setdefault(key, []).append(market)
    ordered_groups = []
    for key in sorted(groups):
        ordered_groups.append(sorted(groups[key], key=lambda item: hashlib.sha256(item["ticker"].encode()).hexdigest()))
    sample: list[dict[str, Any]] = []
    requested = max(0, offset) + max(0, size)
    row = 0
    while len(sample) < requested:
        added = False
        for group in ordered_groups:
            if row < len(group):
                sample.append(group[row])
                added = True
                if len(sample) >= requested:
                    break
        if not added:
            break
        row += 1
    return sample[max(0, offset):]


def quote_before(candles: list[dict[str, Any]], decision_ts: int) -> dict[str, Any] | None:
    usable = [c for c in candles if int(c.get("end_period_ts") or 0) <= decision_ts]
    if not usable:
        return None
    candle = max(usable, key=lambda c: int(c["end_period_ts"]))
    # A quote older than ten minutes is too stale for this protocol.
    if decision_ts - int(candle["end_period_ts"]) > 10 * 60:
        return None
    ask = decimal_text((candle.get("yes_ask") or {}).get("close"))
    bid = decimal_text((candle.get("yes_bid") or {}).get("close"))
    if not ask or not bid:
        return None
    try:
        ask_float, bid_float = float(ask), float(bid)
    except ValueError:
        return None
    if not (0 < bid_float < ask_float < 1) or ask_float - bid_float > 0.25:
        return None
    return {"yes_ask": ask_float, "yes_bid": bid_float, "candle_ts": int(candle["end_period_ts"]), "candle_volume": float(candle.get("volume") or 0)}


def build_observation(market: dict[str, Any], candles: list[dict[str, Any]], horizon_minutes: int) -> dict[str, Any] | None:
    close_ts = epoch(market["close_time"])
    quote = quote_before(candles, close_ts - horizon_minutes * 60)
    if not quote:
        return None
    return {
        "ticker": market["ticker"],
        "event_ticker": market.get("event_ticker", ""),
        "series": market_series(market),
        "decision_ts": quote["candle_ts"],
        "close_ts": close_ts,
        "horizon_minutes": horizon_minutes,
        "yes_ask": quote["yes_ask"],
        "yes_bid": quote["yes_bid"],
        "candle_volume": quote["candle_volume"],
        "total_volume": float(market.get("volume_fp") or 0),
        "outcome_yes": 1 if market["result"] == "yes" else 0,
    }


def collection_evidence(observations: list[dict[str, Any]]) -> dict[str, Any]:
    """Report whether a dataset is broad enough to begin the locked evaluation.

    This is deliberately a collection gate, not a strategy pass. The target
    leaves room for a 20% blind split and a selective strategy that needs 250
    blind trades, but only the backtest promotion gate can approve a strategy.
    """
    dates = {datetime.fromtimestamp(int(row["decision_ts"]), tz=timezone.utc).date().isoformat() for row in observations}
    series = {str(row["series"]) for row in observations}
    checks = {
        "at_least_6250_usable_observations": len(observations) >= COLLECTION_TARGET_OBSERVATIONS,
        "at_least_20_decision_dates": len(dates) >= COLLECTION_TARGET_DATES,
        "at_least_5_series": len(series) >= COLLECTION_TARGET_SERIES,
    }
    return {
        "pass": all(checks.values()),
        "checks": checks,
        "usable_observations": len(observations),
        "decision_dates": len(dates),
        "series_count": len(series),
        "targets": {
            "usable_observations": COLLECTION_TARGET_OBSERVATIONS,
            "decision_dates": COLLECTION_TARGET_DATES,
            "series_count": COLLECTION_TARGET_SERIES,
        },
        "note": "Passing this collection gate only permits a blind backtest. It does not demonstrate profitability or authorize any execution.",
    }


def cache_path(cache_dir: Path, ticker: str) -> Path:
    return cache_dir / f"{hashlib.sha256(ticker.encode()).hexdigest()}.json"


def fetch_one(client: HistoricalClient, market: dict[str, Any], cache_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]] | None, str | None]:
    cache = cache_path(cache_dir, market["ticker"])
    if cache.exists():
        try:
            return market, json.loads(cache.read_text()), None
        except json.JSONDecodeError:
            cache.unlink(missing_ok=True)
    try:
        candles = client.get_candlesticks(market["ticker"], epoch(market["open_time"]), epoch(market["close_time"]))
        cache.write_text(json.dumps(candles, separators=(",", ":")))
        return market, candles, None
    except (KalshiError, ValueError) as exc:
        return market, None, str(exc)


def run(output_dir: Path, pages: int, sample_size: int, horizon_minutes: int, workers: int, series: list[str] | None = None, sample_offset: int = 0) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = output_dir / "candles"
    cache_dir.mkdir(exist_ok=True)
    client = HistoricalClient()
    raw = client.get_historical_markets(pages=pages, series=series)
    selected = deterministic_sample(
        [m for m in raw if valid_market(m, horizon_minutes)], sample_size, offset=sample_offset
    )
    (output_dir / "markets.json").write_text(json.dumps(raw, indent=2))
    observations: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
        futures = [pool.submit(fetch_one, client, market, cache_dir) for market in selected]
        for future in as_completed(futures):
            market, candles, error = future.result()
            if error:
                errors.append({"ticker": market["ticker"], "error": error})
                continue
            observation = build_observation(market, candles or [], horizon_minutes)
            if observation:
                observations.append(observation)
    observations.sort(key=lambda row: (row["decision_ts"], row["ticker"]))
    (output_dir / "observations.json").write_text(json.dumps(observations, indent=2))
    evidence = collection_evidence(observations)
    meta = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "pages_requested": pages,
        "series_filters": series or [],
        "raw_market_count": len(raw),
        "eligible_market_count": len([m for m in raw if valid_market(m, horizon_minutes)]),
        "sample_size": len(selected),
        "sample_offset": sample_offset,
        "observation_count": len(observations),
        "error_count": len(errors),
        "horizon_minutes": horizon_minutes,
        "raw_sha256": hashlib.sha256((output_dir / "markets.json").read_bytes()).hexdigest(),
        "observation_sha256": hashlib.sha256((output_dir / "observations.json").read_bytes()).hexdigest(),
        "collection_evidence": evidence,
    }
    (output_dir / "errors.json").write_text(json.dumps(errors, indent=2))
    (output_dir / "metadata.json").write_text(json.dumps(meta, indent=2))
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(description="Download a reproducible Kalshi historical decision dataset")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    parser.add_argument("--pages", type=int, default=6, help="historical-market pages, at most 1000 markets each")
    parser.add_argument("--sample-size", type=int, default=300, help="number of eligible markets for candle download")
    parser.add_argument("--sample-offset", type=int, default=0, help="skip this many deterministic sample rows for a non-overlapping batch")
    parser.add_argument("--horizon-minutes", type=int, default=10)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--series", default="", help="comma-separated historical series tickers; enables stratified multi-date sampling")
    args = parser.parse_args()
    series = [value.strip() for value in args.series.split(",") if value.strip()]
    summary = run(
        args.output, args.pages, args.sample_size, args.horizon_minutes, args.workers,
        series=series or None, sample_offset=args.sample_offset,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
