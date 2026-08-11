import unittest

from backtest import available_before, dataset_coverage, decide, evaluate, run, train_bins
from research import collection_evidence, deterministic_sample


def observation(index, outcome, ask=0.40, bid=0.38, series="KXTEST"):
    return {
        "ticker": f"T{index}",
        "series": series,
        "decision_ts": 1_700_000_000 + index,
        "close_ts": 1_700_000_000 + index + 1,
        "yes_ask": ask,
        "yes_bid": bid,
        "outcome_yes": outcome,
    }


class BacktestTests(unittest.TestCase):
    def test_model_is_fitted_on_earlier_rows_only(self):
        training = [observation(i, 1) for i in range(50)]
        bins = train_bins(training, 0.05)
        trade = decide(observation(51, 1), bins, {"bin_width": 0.05, "min_history": 25, "z": 1.28}, 0.01)
        self.assertIsNotNone(trade)
        self.assertEqual(trade.side, "YES")

    def test_no_history_means_no_trade(self):
        trade = decide(observation(1, 1), {}, {"bin_width": 0.05, "min_history": 25, "z": 1.28}, 0.01)
        self.assertIsNone(trade)

    def test_evaluation_pnl_uses_all_in_entry_cost(self):
        training = [observation(i, 1) for i in range(50)]
        result = evaluate([observation(51, 1)], training, {"bin_width": 0.05, "min_history": 25, "z": 1.28})
        self.assertEqual(result["trade_count"], 1)
        self.assertLess(result["trades"][0]["pnl"], 1 - 0.40)

    def test_run_keeps_last_fifth_as_blind(self):
        rows = [observation(i, int(i % 2 == 0)) for i in range(100)]
        report = run(rows)
        self.assertEqual(report["split"], {"train": 60, "validation": 20, "blind": 20})
        self.assertFalse(report["promotion_gate"]["pass"])
        self.assertIsNone(report["selected"])
        self.assertEqual(report["blind_trades"], [])

    def test_unopposed_wins_do_not_emit_infinite_json_metrics(self):
        training = [observation(i, 1) for i in range(50)]
        result = evaluate([observation(51, 1)], training, {"bin_width": 0.05, "min_history": 25, "z": 1.28})
        self.assertIsNone(result["profit_factor"])

    def test_sampling_is_not_dominated_by_one_busy_date(self):
        markets = [
            {"ticker": f"A-{i}", "series_ticker": "A", "close_time": "2026-01-01T00:00:00Z"} for i in range(20)
        ] + [
            {"ticker": "B-1", "series_ticker": "B", "close_time": "2026-01-02T00:00:00Z"},
            {"ticker": "C-1", "series_ticker": "C", "close_time": "2026-01-03T00:00:00Z"},
        ]
        sample = deterministic_sample(markets, 3)
        self.assertEqual({item["series_ticker"] for item in sample}, {"A", "B", "C"})

    def test_sample_offset_advances_without_reusing_first_batch(self):
        markets = [
            {"ticker": f"A-{i}", "series_ticker": "A", "close_time": "2026-01-01T00:00:00Z"} for i in range(5)
        ] + [
            {"ticker": f"B-{i}", "series_ticker": "B", "close_time": "2026-01-02T00:00:00Z"} for i in range(5)
        ]
        first = deterministic_sample(markets, 4)
        second = deterministic_sample(markets, 4, offset=4)
        self.assertTrue(set(item["ticker"] for item in first).isdisjoint(item["ticker"] for item in second))

    def test_unsettled_training_labels_are_purged(self):
        known = observation(1, 1)
        pending = observation(2, 0)
        pending["close_ts"] = 1_700_000_100
        rows = available_before([known, pending], 1_700_000_010)
        self.assertEqual(rows, [known])

    def test_small_dataset_is_not_mistaken_for_sufficient_evidence(self):
        rows = [observation(i, i % 2, series="A" if i % 2 else "B") for i in range(100)]
        self.assertFalse(dataset_coverage(rows)["pass"])
        self.assertFalse(collection_evidence(rows)["pass"])


if __name__ == "__main__":
    unittest.main()
