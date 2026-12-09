import unittest
from datetime import datetime

from hanz_app.research.g2_paper_replay import build_plan, evaluate_plan


def at(value):
    return datetime.fromisoformat(value)


class G2PaperReplayTest(unittest.TestCase):
    capture = {
        "capture_id": "10:1", "captured_at": "2026-12-09T00:38:00+00:00",
        "recorded_at": "2026-12-09T00:38:01+00:00", "selected": ["AA", "BB"],
        "ranks": [
            {"ticker": "AA", "eligible": True, "daily_bar_at": "2026-12-08"},
            {"ticker": "BB", "eligible": True, "daily_bar_at": "2026-12-07"},
            {"ticker": "CC", "eligible": True, "daily_bar_at": "2026-12-08"},
        ],
    }

    def test_freezes_only_an_original_selection_with_current_source_bars(self):
        plan = build_plan([self.capture], now=at("2026-12-09T00:45:00+00:00"))
        self.assertEqual(plan["tickers"], ["AA"])
        self.assertEqual(plan["entry_session"], "2026-12-09")
        self.assertEqual(plan["exit_session"], "2026-12-16")
        self.assertEqual(plan["hold_sessions"], 5)

    def test_cannot_backfill_a_plan_after_entry_open_or_before_the_capture(self):
        self.assertIsNone(build_plan([self.capture], now=at("2026-12-09T02:00:00+00:00")))
        self.assertIsNone(build_plan([self.capture], now=at("2026-12-09T00:38:00+00:00")))

    def test_requires_the_exact_completed_exit_bar_and_prices_both_cost_sides(self):
        plan = build_plan([self.capture], now=at("2026-12-09T00:45:00+00:00"))
        bar = {"open": 100, "high": 111, "low": 98, "close": 110, "volume": 10000}
        charts = {"AA": {
            "source_bar_at": "2026-12-16", "updated_at": "2026-12-16T10:02:00+00:00",
            "candles": [{**bar, "time": "2026-12-09"}, {**bar, "time": "2026-12-16"}],
        }}
        self.assertIsNone(evaluate_plan(plan, charts, now=at("2026-12-16T08:00:00+00:00")))
        trades = evaluate_plan(plan, charts, now=at("2026-12-16T11:00:00+00:00"))
        expected = (110 * .999 * .9975 / (100 * 1.001 * 1.0015) - 1) * 100
        self.assertEqual(trades[0]["gross_return_pct"], 10.0)
        self.assertAlmostEqual(trades[0]["net_return_pct"], expected, places=6)
        charts["AA"]["candles"][-1]["volume"] = 0
        self.assertIsNone(evaluate_plan(plan, charts, now=at("2026-12-16T11:00:00+00:00")))
