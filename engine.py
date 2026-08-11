"""Pure opportunity-detection and fee logic."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, ROUND_CEILING, InvalidOperation
from typing import Any, Iterable
import hashlib


ZERO = Decimal("0")
ONE = Decimal("1")
CENTICENT = Decimal("0.0001")


def dec(value: Any, default: str = "0") -> Decimal:
    try:
        if value in (None, ""):
            return Decimal(default)
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)


def taker_fee(price: Decimal, contracts: Decimal = ONE, multiplier: Decimal = ONE) -> Decimal:
    """Current general Kalshi event-contract taker fee, conservatively rounded up."""
    raw = multiplier * Decimal("0.07") * contracts * price * (ONE - price)
    return raw.quantize(CENTICENT, rounding=ROUND_CEILING)


def stable_id(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:18]


@dataclass(frozen=True)
class Opportunity:
    id: str
    kind: str
    tier: str
    event_ticker: str
    event_title: str
    category: str
    legs: int
    quoted_cost: float
    estimated_fees: float
    all_in_cost: float
    payout_floor: float | None
    gross_edge: float
    net_edge: float
    roi: float
    score: float
    explanation: str
    caveat: str
    close_time: str
    volume: float
    markets: list[dict[str, Any]]

    def json(self) -> dict[str, Any]:
        return asdict(self)


def _market_leg(market: dict[str, Any], side: str) -> dict[str, Any]:
    price = dec(market.get(f"{side}_ask_dollars"))
    return {
        "ticker": market.get("ticker", ""),
        "title": market.get("title", ""),
        "label": market.get(f"{side}_sub_title") or market.get("subtitle") or market.get("title", ""),
        "side": side.upper(),
        "price": float(price),
        "fee": float(taker_fee(price)),
    }


def _tradable_markets(markets: Iterable[dict[str, Any]], side: str) -> list[dict[str, Any]]:
    answer = []
    for market in markets:
        if market.get("status") not in (None, "active", "open"):
            continue
        price = dec(market.get(f"{side}_ask_dollars"))
        if ZERO < price < ONE:
            answer.append(market)
    return answer


def analyze_event(event: dict[str, Any], min_net_edge: Decimal = Decimal("0.0025")) -> list[Opportunity]:
    opportunities: list[Opportunity] = []
    markets = event.get("markets") or []
    title = event.get("title") or event.get("event_ticker", "Unknown event")
    ticker = event.get("event_ticker", "")
    category = event.get("category") or "Other"
    mutually_exclusive = bool(event.get("mutually_exclusive"))

    if mutually_exclusive:
        no_markets = _tradable_markets(markets, "no")
        # Every listed leg must be present. Omitting an illiquid leg could invalidate the floor.
        if len(no_markets) == len(markets) and len(no_markets) >= 2:
            legs = [_market_leg(m, "no") for m in no_markets]
            quoted = sum((dec(m["price"]) for m in legs), ZERO)
            fees = sum((dec(m["fee"]) for m in legs), ZERO)
            payout = Decimal(len(legs) - 1)
            gross = payout - quoted
            net = payout - quoted - fees
            if net >= min_net_edge:
                roi = net / (quoted + fees) if quoted + fees else ZERO
                volume = sum((dec(m.get("volume_24h_fp")) for m in no_markets), ZERO)
                opportunities.append(Opportunity(
                    id=stable_id("no-basket", ticker, ",".join(x["ticker"] for x in legs)),
                    kind="no_basket",
                    tier="executable",
                    event_ticker=ticker,
                    event_title=title,
                    category=category,
                    legs=len(legs),
                    quoted_cost=float(quoted),
                    estimated_fees=float(fees),
                    all_in_cost=float(quoted + fees),
                    payout_floor=float(payout),
                    gross_edge=float(gross),
                    net_edge=float(net),
                    roi=float(roi),
                    score=float(net * Decimal("100") + min(roi * Decimal("10"), Decimal("10"))),
                    explanation=f"Kalshi marks these {len(legs)} outcomes mutually exclusive. At most one YES can settle, so at least {len(legs)-1} NO legs pay $1.",
                    caveat="Quote-level candidate: full depth, stale quotes, partial-fill risk, event rules, and exact contract fees must be checked before execution.",
                    close_time=min((m.get("close_time", "") for m in no_markets), default=""),
                    volume=float(volume),
                    markets=legs,
                ))

        yes_markets = _tradable_markets(markets, "yes")
        if len(yes_markets) == len(markets) and len(yes_markets) >= 2:
            legs = [_market_leg(m, "yes") for m in yes_markets]
            quoted = sum((dec(m["price"]) for m in legs), ZERO)
            fees = sum((dec(m["fee"]) for m in legs), ZERO)
            gap = ONE - quoted - fees
            if gap >= Decimal("0.03"):
                volume = sum((dec(m.get("volume_24h_fp")) for m in yes_markets), ZERO)
                opportunities.append(Opportunity(
                    id=stable_id("yes-gap", ticker, ",".join(x["ticker"] for x in legs)),
                    kind="yes_gap",
                    tier="research",
                    event_ticker=ticker,
                    event_title=title,
                    category=category,
                    legs=len(legs),
                    quoted_cost=float(quoted),
                    estimated_fees=float(fees),
                    all_in_cost=float(quoted + fees),
                    payout_floor=None,
                    gross_edge=float(ONE - quoted),
                    net_edge=float(gap),
                    roi=float(gap / (quoted + fees)) if quoted + fees else 0,
                    score=float(gap * Decimal("20")),
                    explanation=f"The {len(legs)} listed YES asks total less than $1 after estimated fees. This may indicate omitted outcomes or a researchable probability gap.",
                    caveat="Not arbitrage: mutually exclusive does not prove jointly exhaustive. One of the listed outcomes is not guaranteed to win.",
                    close_time=min((m.get("close_time", "") for m in yes_markets), default=""),
                    volume=float(volume),
                    markets=legs,
                ))

    return opportunities


def analyze_spreads(events: Iterable[dict[str, Any]], limit: int = 25) -> list[Opportunity]:
    candidates: list[Opportunity] = []
    for event in events:
        for market in event.get("markets") or []:
            bid = dec(market.get("yes_bid_dollars"))
            ask = dec(market.get("yes_ask_dollars"))
            vol = dec(market.get("volume_24h_fp"))
            if bid <= ZERO or ask <= bid or ask >= ONE or vol < Decimal("25"):
                continue
            spread = ask - bid
            if spread < Decimal("0.08"):
                continue
            mid = (ask + bid) / 2
            # Activity-weighted discovery score, capped to avoid huge events dominating.
            activity = min(vol, Decimal("10000")) / Decimal("10000")
            score = spread * Decimal("10") + activity
            leg = _market_leg(market, "yes")
            leg["bid"] = float(bid)
            candidates.append(Opportunity(
                id=stable_id("spread", market.get("ticker", "")),
                kind="wide_spread",
                tier="research",
                event_ticker=event.get("event_ticker", ""),
                event_title=market.get("title") or event.get("title", ""),
                category=event.get("category") or "Other",
                legs=1,
                quoted_cost=float(ask),
                estimated_fees=float(taker_fee(ask)),
                all_in_cost=float(ask + taker_fee(ask)),
                payout_floor=None,
                gross_edge=float(spread),
                net_edge=0,
                roi=0,
                score=float(score),
                explanation=f"The displayed YES market is {float(spread)*100:.1f}¢ wide with {float(vol):,.0f} contracts of 24h volume. A fair-value model could test passive quoting inside the spread.",
                caveat="A wide spread is not free profit. Queue position, adverse selection, maker fees, cancellations, and inventory risk determine results.",
                close_time=market.get("close_time", ""),
                volume=float(vol),
                markets=[leg],
            ))
    return sorted(candidates, key=lambda x: x.score, reverse=True)[:limit]


def scan_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: list[Opportunity] = []
    for event in events:
        found.extend(analyze_event(event))
    found.extend(analyze_spreads(events))
    rank = {"executable": 0, "research": 1}
    found.sort(key=lambda item: (rank.get(item.tier, 9), -item.score))
    return [item.json() for item in found]

