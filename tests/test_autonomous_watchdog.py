import datetime as dt
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from hanz_app import autonomous_watchdog as watchdog

class WatchdogTest(unittest.TestCase):
    def check_rows(self, rows):
        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 10, 12, 6, 42, tzinfo=dt.timezone.utc)
        with patch.object(watchdog.dt, 'datetime', Clock), patch.object(watchdog, 'request', side_effect=lambda url, headers: ([{'daily_bar_at':'2026-10-09'}] * 5 if 'hanz_swing_signal_monitor' in url else rows)), patch.dict(os.environ, {'SUPABASE_URL':'https://example.com', 'SUPABASE_SECRET_KEY':'test'}, clear=True), redirect_stdout(io.StringIO()) as output:
            watchdog.main()
        return json.loads(output.getvalue().splitlines()[0])

    def rows(self):
        return [{'rank':i+1,'ticker':f'T{i}', 'prediction_label':'RADAR_CANDIDATE','source_bar_at':'2026-10-09T00:00:00Z','generated_at':'2026-10-12T06:40:00Z'} for i in range(5)]

    def test_fresh_complete_ranking(self):
        self.assertFalse(self.check_rows(self.rows())['recovery_needed'])

    def test_one_stale_row_requires_recovery(self):
        rows=self.rows(); rows[0]['source_bar_at']='2026-10-08T00:00:00Z'
        self.assertTrue(self.check_rows(rows)['recovery_needed'])

    def test_incomplete_ranking_requires_recovery(self):
        result=self.check_rows(self.rows()[:4])
        self.assertIn('PMR80_INVALID_RANKING',result['issues'])
        self.assertTrue(result['recovery_needed'])


class MonitorRecoveryTest(unittest.TestCase):
    def run_watchdog(self, *, hour=17, minute=3, check_only=False, runs=(), dispatch_status=204):
        now = dt.datetime(2026, 12, 8, hour, minute, tzinfo=dt.timezone.utc)

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now

        def get(url, headers):
            if "/hanz_premarket_bullish_current?" in url:
                return [
                    {"rank": rank, "ticker": f"T{rank}", "source_bar_at": "2026-12-08",
                     "generated_at": "2026-12-08T12:27:04Z"}
                    for rank in range(1, 6)
                ]
            if "/hanz_swing_signal_monitor?" in url:
                return [
                    {"ticker": f"T{index:03}", "daily_bar_at": "2026-12-07" if index < 10 else "2026-12-08"}
                    for index in range(198)
                ]
            if "hanz-swing-engine.yml/runs?branch=main" in url:
                return {"workflow_runs": list(runs)}
            raise AssertionError(url)

        env = {
            "SUPABASE_URL": "https://example.com", "SUPABASE_SECRET_KEY": "test",
            "HANZ_SUPABASE_READ_KEY": "test-read-only",
            "GITHUB_TOKEN": "test", "GITHUB_REPOSITORY": "example/example",
            "GITHUB_ACTIONS": "true",
        }
        with (
            patch.object(watchdog.dt, "datetime", Clock),
            patch.object(watchdog, "request", side_effect=get),
            patch.object(watchdog.urllib.request, "urlopen") as send,
            patch.dict(os.environ, env, clear=True),
            redirect_stdout(io.StringIO()) as output,
        ):
            send.return_value.__enter__.return_value.status = dispatch_status
            if dispatch_status != 204 and not check_only:
                with self.assertRaises(SystemExit) as exit_error:
                    watchdog.main()
                self.assertEqual(exit_error.exception.code, 1)
            else:
                self.assertEqual(watchdog.main(check_only=check_only), 2 if check_only else 0)

        lines = output.getvalue().splitlines()
        data = lines[0] if check_only else next(
            line.removeprefix("HANZ WATCHDOG FINAL: ") for line in lines
            if line.startswith("HANZ WATCHDOG FINAL: ")
        )
        return json.loads(data), send

    def test_after_midnight_lag_dispatches_scanner_once(self):
        result, send = self.run_watchdog()
        self.assertIn("MONITOR_BEHIND_PMR80", result["issues"])
        self.assertEqual(result["monitor_stale_tickers"], [f"T{index:03}" for index in range(10)])
        self.assertEqual(result["recovery_dispatch_status"], 204)
        send.assert_called_once()
        dispatch = send.call_args.args[0]
        self.assertIn("/hanz-swing-engine.yml/dispatches", dispatch.full_url)
        self.assertEqual(json.loads(dispatch.data), {"ref": "main"})

    def test_research_check_never_dispatches_even_with_token(self):
        result, send = self.run_watchdog(check_only=True)
        self.assertTrue(result["monitor_recovery_needed"])
        send.assert_not_called()

    def test_running_scanner_is_never_dispatched_twice(self):
        result, send = self.run_watchdog(runs=[{"status": "in_progress"}])
        self.assertEqual(result["recovery"], "scanner already queued or running")
        send.assert_not_called()

    def test_recent_failed_scanner_is_cooled_down_for_monitor_lag(self):
        result, send = self.run_watchdog(runs=[
            {"status": "completed", "conclusion": "failure", "created_at": "2026-12-08T16:25:00Z"}
        ])
        self.assertEqual(result["recovery"], "scanner cooldown")
        send.assert_not_called()

    def test_no_scanner_retry_during_live_session(self):
        result, send = self.run_watchdog(hour=6, minute=0)
        self.assertFalse(result["monitor_recovery_needed"])
        self.assertEqual(result["monitor_stale_count"], 10)
        send.assert_not_called()

    def test_unconfirmed_request_is_in_final_evidence(self):
        result, _ = self.run_watchdog(dispatch_status=400)
        self.assertIn("RECOVERY_NOT_CONFIRMED", result["issues"])
