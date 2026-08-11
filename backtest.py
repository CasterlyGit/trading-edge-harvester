#!/usr/bin/env python3
"""Chronological, cost-aware calibration-residual backtest.

The code deliberately returns 'insufficient evidence' far more often than it
returns a pass. It does not optimize on the blind holdout.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean, pstdev
from typing import Any, Iterable

from engine import dec, taker_fee


FILL_HAIRCUT = 0.01
COLLECTION_TARGET_OBSERVATIONS = 6_250
COLLECTION_TARGET_DATES = 20
COLLECTION_TARGET_SERIES = 5
CONFIGS = [
    {"bin_width": width, "min_history": minimum, "z": z}
    for width in (0.05, 0.10)
    for minimum in (25, 50, 100)
    for z in (1.28, 1.64, 1.96)
]


@dataclass(frozen=True)
class Trade:
    ticker: str
    series: str
    decision_ts: int
    side: str
    entry: float
    outcome_yes: int
    pnl: float


def price_bin(mid: float, width: float) -> int:
    return min(int(mid / width), int(1 / width) - 1)


def train_bins(rows: Iterable[dict[str, Any]], width: float) -> dict[int, tuple[int, int]]:
    counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for row in rows:
        mid = (float(row["yes_ask"]) + float(row["yes_bid"])) / 2
        bucket = counts[price_bin(mid, width)]
        bucket[0] += int(row["outcome_yes"])
        bucket[1] += 1
    return {key: (value[0], value[1]) for key, value in counts.items()}


def available_before(rows: Iterable[dict[str, Any]], decision_ts: int) -> list[dict[str, Any]]:
    """Purge labels whose underlying contracts had not yet settled.

    An observation's outcome is knowable only after `close_ts`. Without this
    filter, a row placed just before a validation period but settling during it
    leaks future information into the fitted calibration table.
    """
    return [row for row in rows if int(row.get("close_ts", row["decision_ts"])) < decision_ts]


def bounds(wins: int, count: int, z: float) -> tuple[float, float, float]:
    """Normal approximation over a Jeffreys-smoothed Bernoulli estimate."""
    p = (wins + 0.5) / (count + 1.0)
    se = math.sqrt(p * (1 - p) / (count + 1.0))
    return p, max(0.0, p - z * se), min(1.0, p + z * se)


def decide(row: dict[str, Any], bins: dict[int, tuple[int, int]], config: dict[str, float], haircut: float) -> Trade | None:
    ask, bid = float(row["yes_ask"]), float(row["yes_bid"])
    mid = (ask + bid) / 2
    wins, count = bins.get(price_bin(mid, float(config["bin_width"])), (0, 0))
    if count < int(config["min_history"]):
        return None
    _, low, high = bounds(wins, count, float(config["z"]))
    yes_entry = ask + float(taker_fee(dec(ask))) + haircut
    no_contract_price = 1 - bid
    no_entry = no_contract_price + float(taker_fee(dec(no_contract_price))) + haircut
    outcome = int(row["outcome_yes"])
    if low > yes_entry:
        return Trade(row["ticker"], row["series"], int(row["decision_ts"]), "YES", yes_entry, outcome, outcome - yes_entry)
    if high < 1 - no_entry:
        return Trade(row["ticker"], row["series"], int(row["decision_ts"]), "NO", no_entry, outcome, (1 - outcome) - no_entry)
    return None


def evaluate(rows: list[dict[str, Any]], model_rows: list[dict[str, Any]], config: dict[str, float], haircut: float = FILL_HAIRCUT) -> dict[str, Any]:
    bins = train_bins(model_rows, float(config["bin_width"]))
    trades = [trade for row in rows if (trade := decide(row, bins, config, haircut))]
    values = [trade.pnl for trade in trades]
    gross_win = sum(value for value in values if value > 0)
    gross_loss = -sum(value for value in values if value < 0)
    dates = {trade.decision_ts // 86400 for trade in trades}
    series_profit: dict[str, float] = defaultdict(float)
    for trade in trades:
        series_profit[trade.series] += trade.pnl
    return {
        "trade_count": len(trades),
        "mean_pnl": mean(values) if values else 0.0,
        "total_pnl": sum(values),
        "win_rate": sum(value > 0 for value in values) / len(values) if values else 0.0,
        # `None` means there were wins but no observed losses. That is not an
        # infinite, deployable profit factor; it is a small-sample warning.
        "profit_factor": gross_win / gross_loss if gross_loss else (None if gross_win else 0.0),
        "std_pnl": pstdev(values) if len(values) > 1 else 0.0,
        "decision_dates": len(dates),
        "series_count": len(series_profit),
        "largest_series_share": max((value / gross_win for value in series_profit.values() if value > 0), default=0.0),
        "trades": [asdict(trade) for trade in trades],
    }


def bootstrap_lower(trades: list[dict[str, Any]], draws: int = 2000, seed: int = 8) -> float:
    values = [float(item["pnl"]) for item in trades]
    if not values:
        return 0.0
    rng = random.Random(seed)
    means = []
    n = len(values)
    for _ in range(draws):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    return means[max(0, int(draws * 0.025) - 1)]


def dataset_coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Separate collection sufficiency from the strategy promotion decision."""
    dates = {int(row["decision_ts"]) // 86400 for row in rows}
    series = {str(row["series"]) for row in rows}
    checks = {
        "at_least_6250_usable_observations": len(rows) >= COLLECTION_TARGET_OBSERVATIONS,
        "at_least_20_decision_dates": len(dates) >= COLLECTION_TARGET_DATES,
        "at_least_5_series": len(series) >= COLLECTION_TARGET_SERIES,
    }
    return {
        "pass": all(checks.values()),
        "checks": checks,
        "usable_observations": len(rows),
        "decision_dates": len(dates),
        "series_count": len(series),
        "note": "This measures data breadth only. A passing collection still needs a positive untouched blind test after costs.",
    }


def promotion_gate(result: dict[str, Any], stressed: dict[str, Any]) -> dict[str, Any]:
    blind_lower = bootstrap_lower(result["trades"])
    checks = {
        "at_least_250_trades": result["trade_count"] >= 250,
        "at_least_20_dates": result["decision_dates"] >= 20,
        "at_least_5_series": result["series_count"] >= 5,
        "positive_mean": result["mean_pnl"] > 0,
        "positive_bootstrap_lower": blind_lower > 0,
        "profit_factor_over_1_10": result["profit_factor"] is not None and result["profit_factor"] > 1.10,
        "series_concentration_under_35pct": result["largest_series_share"] <= 0.35,
        "positive_with_double_haircut": stressed["mean_pnl"] > 0,
    }
    return {"pass": all(checks.values()), "checks": checks, "bootstrap_lower_95": blind_lower}


def run(observations: list[dict[str, Any]]) -> dict[str, Any]:
    rows = sorted(observations, key=lambda item: (item["decision_ts"], item["ticker"]))
    coverage = dataset_coverage(rows)
    n = len(rows)
    train_end, validation_end = int(n * 0.60), int(n * 0.80)
    train, validation, blind = rows[:train_end], rows[train_end:validation_end], rows[validation_end:]
    validation_start = int(validation[0]["decision_ts"]) if validation else 2**63 - 1
    blind_start = int(blind[0]["decision_ts"]) if blind else 2**63 - 1
    validation_model = available_before(train, validation_start)
    # Once configuration selection is finished, the model may absorb earlier
    # validation outcomes, but only those already settled at blind start.
    blind_model = available_before(train + validation, blind_start)
    candidates = []
    for config in CONFIGS:
        result = evaluate(validation, validation_model, config)
        result["config"] = config
        result["validation_lower_95"] = bootstrap_lower(result["trades"])
        candidates.append(result)
    eligible = [result for result in candidates if result["trade_count"] >= 25 and result["validation_lower_95"] > 0]
    if not eligible:
        empty = {
            "trade_count": 0, "mean_pnl": 0.0, "total_pnl": 0.0, "win_rate": 0.0,
            "profit_factor": 0.0, "std_pnl": 0.0, "decision_dates": 0,
            "series_count": 0, "largest_series_share": 0.0, "trades": [],
        }
        return {
            "protocol": "v1",
            "observation_count": n,
            "dataset_coverage": coverage,
            "split": {"train": len(train), "validation": len(validation), "blind": len(blind)},
            "purged_fit_counts": {"validation": len(validation_model), "blind": len(blind_model)},
            "configuration_count": len(CONFIGS),
            "eligible_validation_configurations": 0,
            "selected": None,
            "blind": {key: value for key, value in empty.items() if key != "trades"},
            "blind_trades": [],
            "stress_double_haircut": {key: value for key, value in empty.items() if key != "trades"},
            "promotion_gate": {
                "pass": False,
                "reason": "No configuration cleared the predeclared validation threshold; blind holdout remains untouched.",
                "checks": {"validation_qualified_candidate_exists": False},
                "bootstrap_lower_95": 0.0,
            },
        }
    selected = max(eligible, key=lambda item: (item["validation_lower_95"], item["mean_pnl"], item["trade_count"]))
    blind_result = evaluate(blind, blind_model, selected["config"])
    stressed = evaluate(blind, blind_model, selected["config"], haircut=FILL_HAIRCUT * 2)
    gate = promotion_gate(blind_result, stressed)
    return {
        "protocol": "v1",
        "observation_count": n,
        "dataset_coverage": coverage,
        "split": {"train": len(train), "validation": len(validation), "blind": len(blind)},
        "purged_fit_counts": {"validation": len(validation_model), "blind": len(blind_model)},
        "configuration_count": len(CONFIGS),
        "eligible_validation_configurations": len(eligible),
        "selected": {key: value for key, value in selected.items() if key != "trades"},
        "blind": {key: value for key, value in blind_result.items() if key != "trades"},
        "blind_trades": blind_result["trades"],
        "stress_double_haircut": {key: value for key, value in stressed.items() if key != "trades"},
        "promotion_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Edge Harvester protocol-v1 blind backtest")
    parser.add_argument("observations", type=Path, nargs="+", help="one or more collected observations.json files")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Batches are independently reproducible. Deduplicate by ticker before the
    # global chronological split so re-running a batch cannot inflate evidence.
    by_ticker: dict[str, dict[str, Any]] = {}
    for path in args.observations:
        for row in json.loads(path.read_text()):
            by_ticker.setdefault(str(row["ticker"]), row)
    observations = list(by_ticker.values())
    report = run(observations)
    report["input_files"] = [str(path) for path in args.observations]
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps({key: value for key, value in report.items() if key not in {"blind_trades"}}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
