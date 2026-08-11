import unittest
from decimal import Decimal

from engine import analyze_event, scan_events, taker_fee
from basket_backtest import analyze_quotes


def market(ticker, yes_ask, yes_bid, no_ask, volume="100"):
    return {
        "ticker": ticker,
        "title": ticker,
        "status": "active",
        "yes_ask_dollars": str(yes_ask),
        "yes_bid_dollars": str(yes_bid),
        "no_ask_dollars": str(no_ask),
        "volume_24h_fp": volume,
        "close_time": "2027-01-01T00:00:00Z",
    }


class FeeTests(unittest.TestCase):
    def test_fee_rounds_up_to_centicient(self):
        self.assertEqual(taker_fee(Decimal("0.50")), Decimal("0.0175"))
        self.assertEqual(taker_fee(Decimal("0.10")), Decimal("0.0063"))


class EngineTests(unittest.TestCase):
    def test_mutually_exclusive_no_basket_has_floor(self):
        event = {
            "event_ticker": "TEST",
            "title": "Who wins?",
            "category": "Test",
            "mutually_exclusive": True,
            "markets": [
                market("A", ".60", ".58", ".40"),
                market("B", ".60", ".58", ".40"),
            ],
        }
        found = analyze_event(event)
        executable = [x for x in found if x.kind == "no_basket"]
        self.assertEqual(len(executable), 1)
        self.assertEqual(executable[0].payout_floor, 1.0)
        self.assertGreater(executable[0].net_edge, 0)

    def test_no_basket_requires_every_listed_leg(self):
        event = {
            "event_ticker": "TEST",
            "title": "Who wins?",
            "mutually_exclusive": True,
            "markets": [market("A", ".6", ".58", ".4"), market("B", ".4", ".38", "0")],
        }
        self.assertFalse(any(x.kind == "no_basket" for x in analyze_event(event)))

    def test_yes_gap_is_research_not_arbitrage(self):
        event = {
            "event_ticker": "TEST",
            "title": "Who wins?",
            "mutually_exclusive": True,
            "markets": [market("A", ".30", ".20", ".80"), market("B", ".30", ".20", ".80")],
        }
        yes_gap = next(x for x in analyze_event(event) if x.kind == "yes_gap")
        self.assertEqual(yes_gap.tier, "research")
        self.assertIsNone(yes_gap.payout_floor)

    def test_spread_signal_is_research(self):
        event = {
            "event_ticker": "S",
            "title": "Spread",
            "category": "Test",
            "mutually_exclusive": False,
            "markets": [market("S1", ".60", ".40", ".60", "500")],
        }
        result = scan_events([event])
        self.assertEqual(result[0]["kind"], "wide_spread")
        self.assertEqual(result[0]["tier"], "research")

    def test_mutually_exclusive_basket_uses_guaranteed_no_floor(self):
        event = {
            "event": {"event_ticker": "E", "title": "Two outcomes", "mutually_exclusive": True},
            "markets": [{"ticker": "A"}, {"ticker": "B"}],
        }
        # Each NO costs 40 cents plus fee/haircut; the $1 payout floor survives.
        result = analyze_quotes(event, {"A": {"yes_bid": .60, "candle_ts": 1}, "B": {"yes_bid": .60, "candle_ts": 1}})
        self.assertTrue(result["candidate"])
        self.assertGreater(result["net_edge"], 0)


if __name__ == "__main__":
    unittest.main()
