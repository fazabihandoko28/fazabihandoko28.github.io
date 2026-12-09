import unittest
from datetime import datetime
from unittest.mock import patch

from hanz_app.research import fast_session_evidence as fast


class FastSessionEvidenceTests(unittest.TestCase):
    def test_after_close_requires_the_current_regular_session(self):
        now = datetime.fromisoformat("2026-12-09T16:10:00+07:00")
        self.assertEqual(fast.evidence_mode(now), "AFTER_REGULAR_SESSION")
        for timestamp, expected in (
            ("2026-12-09T15:48:00+07:00", True),
            ("2026-12-08T15:48:00+07:00", False),
            ("2026-12-09T12:15:00+07:00", False),
            ("2026-12-09T16:01:00+07:00", False),
            ("2026-12-09T16:20:00+07:00", False),
        ):
            self.assertEqual(fast.valid_for_mode(datetime.fromisoformat(timestamp), now,
                                                "AFTER_REGULAR_SESSION"), expected)

    def test_live_requires_30_minute_freshness(self):
        now = datetime.fromisoformat("2026-12-09T14:00:00+07:00")
        self.assertEqual(fast.evidence_mode(now), "LIVE_WINDOW")
        self.assertTrue(fast.valid_for_mode(datetime.fromisoformat("2026-12-09T13:30:00+07:00"),
                                           now, "LIVE_WINDOW"))
        self.assertFalse(fast.valid_for_mode(datetime.fromisoformat("2026-12-09T11:50:00+07:00"),
                                            now, "LIVE_WINDOW"))

    def test_holiday_is_skipped(self):
        with patch.dict("os.environ", {"HANZ_IDX_HOLIDAYS": "2026-12-09"}):
            self.assertEqual(fast.evidence_mode(datetime.fromisoformat("2026-12-09T16:10:00+07:00")),
                             "OUTSIDE_SCAN_WINDOW")

    def test_coverage_requires_190_actual_symbols_in_the_fixed_universe(self):
        now = datetime.fromisoformat("2026-12-09T16:10:00+07:00")
        mode = fast.evidence_mode(now)
        symbols = {f"S{i}" for i in range(198)}
        bars = {f"S{i}": {"bar_at": "2026-12-09T08:45:00+00:00", "interval": "1m"}
                for i in range(189)}
        self.assertFalse(fast.report(symbols, bars, now, mode)["session_coverage_pass"])
        bars["S189"] = {"bar_at": "2026-12-09T08:45:00+00:00", "interval": "5m"}
        self.assertTrue(fast.report(symbols, bars, now, mode)["session_coverage_pass"])
        self.assertFalse(fast.report(symbols | {"EXTRA"}, bars, now, mode)["session_coverage_pass"])


if __name__ == "__main__":
    unittest.main()
