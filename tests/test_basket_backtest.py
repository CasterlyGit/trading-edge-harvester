import unittest

from basket_backtest import analyze_quotes, synchronized_quotes


def market(ticker, close="2026-01-01T12:10:00Z"):
    return {"ticker": ticker, "open_time": "2026-01-01T12:00:00Z", "close_time": close}


def candle(timestamp, bid="0.40", ask="0.42"):
    return {"end_period_ts": timestamp, "yes_bid": {"close": bid}, "yes_ask": {"close": ask}, "volume": "2"}


class BasketBacktestTests(unittest.TestCase):
    def test_only_common_candle_timestamp_is_used(self):
        # Ten minutes before 12:10 UTC. Both legs have the same one-minute
        # candle, even though leg A also has a newer (but non-common) quote.
        target = 1767268800  # 2026-01-01T12:00:00Z
        event = {"markets": [market("A"), market("B")]}
        quotes, reason = synchronized_quotes(
            event,
            {"A": [candle(target), candle(target + 60)], "B": [candle(target)]},
            horizon_minutes=10,
        )
        self.assertIsNone(reason)
        self.assertEqual(quotes["A"]["candle_ts"], target)
        self.assertEqual(quotes["B"]["candle_ts"], target)

    def test_no_common_timestamp_is_rejected(self):
        target = 1767268800
        event = {"markets": [market("A"), market("B")]}
        quotes, reason = synchronized_quotes(
            event,
            {"A": [candle(target)], "B": [candle(target - 60)]},
            horizon_minutes=10,
        )
        self.assertIsNone(quotes)
        self.assertEqual(reason, "no_common_timestamp")

    def test_analysis_rejects_manually_misaligned_quotes(self):
        event = {
            "event": {"mutually_exclusive": True, "event_ticker": "E", "title": "test"},
            "markets": [market("A"), market("B")],
        }
        result = analyze_quotes(
            event,
            {
                "A": {"yes_bid": 0.40, "candle_ts": 100},
                "B": {"yes_bid": 0.40, "candle_ts": 160},
            },
        )
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
