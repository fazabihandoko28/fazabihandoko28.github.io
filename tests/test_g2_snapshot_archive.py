import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from hanz_app.research import g2_snapshot_archive as archive
from hanz_app.research.g2_monitor_adapter import select_monitor_top_five


class SnapshotArchiveTest(unittest.TestCase):
    cutoff = "2026-12-09T00:34:00+00:00"
    environment = {
        "GITHUB_RUN_ID": "99", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": "a" * 40,
        "SUPABASE_URL": "https://example.com", "SUPABASE_SECRET_KEY": "mock",
    }

    def test_archives_only_as_of_rank_inputs_and_ignores_repeat_inserts(self):
        rows = [
            {"ticker": "EDGE", "updated_at": "2026-12-08T22:16:00+00:00",
             "daily_bar_at": "2026-12-03T00:00:00+00:00", "score": 70},
            {"ticker": "LATE", "updated_at": "2026-12-09T00:35:00+00:00", "score": 99},
        ]
        functions = SimpleNamespace(_eligible=lambda _: True, _rank=lambda row: row["score"])
        with patch.dict("sys.modules", {
            "hanz_app.research.generate_top5_5y_backtest": functions,
        }):
            report = select_monitor_top_five(rows, as_of=self.cutoff)
            report["source_latest_at_cutoff"] = rows[0]["updated_at"]
            with (
                patch.dict(os.environ, self.environment, clear=True),
                patch.object(archive, "urlopen", side_effect=[
                    io.BytesIO(b'[{"capture_id":"99:1"}]'), io.BytesIO(b'[]')
                ]) as send,
            ):
                archive.archive_snapshot(rows, report, as_of=self.cutoff)
                archive.archive_snapshot(rows, report, as_of=self.cutoff)

        self.assertEqual(send.call_count, 2)
        first = send.call_args_list[0].args[0]
        second = send.call_args_list[1].args[0]
        self.assertEqual(first.data, second.data)
        self.assertIn("resolution=ignore-duplicates", first.get_header("Prefer"))
        body = json.loads(first.data)
        self.assertEqual(body["selected"], ["EDGE"])
        self.assertEqual(body["rows_read"], 2)
        self.assertEqual(body["ranks"], [{
            "ticker": "EDGE", "snapshot_date": "2026-12-08", "eligible": True,
            "rank_score": 70, "daily_bar_at": rows[0]["daily_bar_at"],
            "source_updated_at": rows[0]["updated_at"],
        }])

    def test_refuses_snapshot_with_authorized_buy(self):
        report = {"source_rows": 1, "research_only": True, "buy_authorized": True}
        with (
            patch.dict(os.environ, self.environment, clear=True),
            patch.object(archive, "monitor_rank_inputs", return_value=[{"ticker": "EDGE"}]),
            patch.object(archive, "urlopen") as send,
        ):
            with self.assertRaisesRegex(ValueError, "Research-only"):
                archive.archive_snapshot([], report, as_of=self.cutoff)
            send.assert_not_called()
