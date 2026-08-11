import tempfile
import unittest
from pathlib import Path

from store import Store


class StoreTests(unittest.TestCase):
    def test_paper_risk_limits_and_projection(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            store = Store(Path(directory) / "test.db")
            opportunity = {
                "id": "edge-1",
                "tier": "executable",
                "kind": "no_basket",
                "event_ticker": "TEST",
                "event_title": "Synthetic test basket",
                "all_in_cost": 0.80,
                "payout_floor": 1.00,
            }
            position = store.open_paper(opportunity, 5)
            self.assertAlmostEqual(position["projected_edge"], 1.25)
            portfolio = store.portfolio()
            self.assertEqual(portfolio["cash"], 95.0)
            self.assertEqual(portfolio["exposure"], 5.0)
            with self.assertRaises(ValueError):
                store.open_paper(opportunity, 11)

    def test_research_signal_cannot_be_papered_as_proven_edge(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            store = Store(Path(directory) / "test.db")
            opportunity = {
                "id": "gap-1",
                "tier": "research",
                "kind": "yes_gap",
                "event_ticker": "TEST",
                "event_title": "Incomplete outcome set",
                "all_in_cost": 0.5,
                "payout_floor": None,
            }
            with self.assertRaises(ValueError):
                store.open_paper(opportunity, 5)


if __name__ == "__main__":
    unittest.main()

