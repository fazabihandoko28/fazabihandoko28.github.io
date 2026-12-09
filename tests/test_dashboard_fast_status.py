import unittest

from hanz_app.dashboard_fast_status import dashboard_snapshot


class FastDashboardSnapshotTest(unittest.TestCase):
    def test_projects_only_public_aggregate_evidence(self):
        row = {"data_status": "STALE", "last_scan_at": "2026-12-08T12:53:40Z",
               "last_market_bar_at": "2026-12-07T08:42:00Z", "symbols_monitored": 191,
               "last_error": "private provider details", "tickers": ["ABC"]}
        snapshot = dashboard_snapshot(row)
        self.assertEqual(snapshot["data_status"], "STALE")
        self.assertEqual(snapshot["symbols_monitored"], 191)
        self.assertEqual(set(snapshot), {"id", "data_status", "last_scan_at", "last_market_bar_at",
                                         "symbols_monitored", "published_at"})

    def test_missing_or_unknown_provider_status_fails_closed(self):
        snapshot = dashboard_snapshot({"data_status": "unknown", "symbols_monitored": True})
        self.assertEqual(snapshot["data_status"], "UNVERIFIED")
        self.assertIsNone(snapshot["symbols_monitored"])
