"""Check HANZ daily-bar publication and recover stalled scanner runs."""
import argparse
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request

WIB = dt.timezone(dt.timedelta(hours=7), "WIB")
UTC = dt.timezone.utc

def request(url, headers):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)

def main(*, check_only=False):
    now = dt.datetime.now(UTC)
    local = now.astimezone(WIB)
    base = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("HANZ_SUPABASE_READ_KEY" if check_only else "SUPABASE_SECRET_KEY")
    if not base or not key:
        name = "HANZ_SUPABASE_READ_KEY" if check_only else "SUPABASE_SECRET_KEY"
        raise SystemExit(f"Set SUPABASE_URL and {name} before running this check.")
    if urllib.parse.urlsplit(base).scheme != "https":
        raise SystemExit("SUPABASE_URL must use HTTPS.")
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    issues = []
    result = {"checked_at": now.isoformat(), "wib": local.isoformat(), "issues": issues}
    try:
        rows = request(base + "/rest/v1/hanz_premarket_bullish_current?select=rank,ticker,prediction_label,source_bar_at,generated_at&order=rank.asc&limit=10", headers)
        result["radar_count"] = len(rows)
        result["tickers"] = [r.get("ticker") for r in rows]
        if not rows:
            issues.append("PMR80_EMPTY")
        elif sorted(r.get("rank") for r in rows if isinstance(r.get("rank"), int)) != [1, 2, 3, 4, 5]:
            issues.append("PMR80_INVALID_RANKING")
        elif len(rows) != 5 or len(set(r.get("ticker") for r in rows)) != len(rows):
            issues.append("PMR80_INVALID_RANKING")
        if any(str(r.get("prediction_label", "")).startswith("PREDICTED_BULLISH") for r in rows):
            issues.append("PMR80_LEGACY_LABEL")
        bar_dates = [str(r.get("source_bar_at") or "")[:10] for r in rows]
        if rows and any(bar_dates) and (not all(bar_dates) or len(set(bar_dates)) != 1):
            issues.append("PMR80_MIXED_OR_MISSING_BAR_DATE")
        if bar_dates and all(bar_dates):
            result["source_bar_date"] = bar_dates[0]
            # Completed daily bars can lag the current session; flag excessive lag,
            # but never confuse daily bars with real-time quotes.
            try:
                bar_day = dt.date.fromisoformat(bar_dates[0])
                weekdays_elapsed = sum((bar_day + dt.timedelta(days=i)).weekday() < 5 for i in range(1, max(0, (local.date() - bar_day).days) + 1))
                result["weekday_bar_lag"] = weekdays_elapsed
                after_close = local.weekday() < 5 and (local.hour * 60 + local.minute) >= 16 * 60 + 15
                if weekdays_elapsed > 1 or (after_close and weekdays_elapsed >= 1):
                    issues.append("PMR80_STALE_SOURCE_BARS")
            except ValueError:
                issues.append("PMR80_INVALID_BAR_DATE")
        times = []
        for row in rows:
            raw = row.get("generated_at")
            if raw:
                times.append(dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC))
        if not times:
            issues.append("PMR80_MISSING_TIMESTAMP")
        else:
            result["oldest_publish"] = min(times).isoformat()
            result["publish_age_minutes"] = round((now - min(times)).total_seconds() / 60, 1)
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        issues.append("SUPABASE_QUERY_FAILED")
        result["error"] = str(exc)[:250]
    # Monitor must advance with the last completed IDX session too. A fresh PMR80
    # publication cannot conceal an outdated 198-symbol signal monitor.
    try:
        monitor = request(base + "/rest/v1/hanz_swing_signal_monitor?select=ticker,daily_bar_at&limit=500", headers)
        dates = [str(r.get("daily_bar_at") or "")[:10] for r in monitor]
        result["monitor_count"] = len(monitor)
        result["monitor_latest_bar"] = max(dates, default="")
        reference = result.get("source_bar_date")
        stale_rows = [row for row, date in zip(monitor, dates) if reference and date < reference]
        result["monitor_stale_count"] = len(stale_rows) if reference else None
        result["monitor_stale_tickers"] = sorted(
            str(row["ticker"]) for row in stale_rows if row.get("ticker")
        )
        if not monitor:
            issues.append("MONITOR_EMPTY")
        elif result.get("source_bar_date") and any(d < result["source_bar_date"] for d in dates):
            issues.append("MONITOR_BEHIND_PMR80")
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        issues.append("MONITOR_QUERY_FAILED")
        result["monitor_error"] = str(exc)[:250]
    # PMR80 daily-bar recovery keeps its existing weekday operating window.
    clock = local.hour * 60 + local.minute
    weekday = local.weekday() < 5
    market_window = weekday and 8 * 60 + 35 <= clock
    stale = "PMR80_STALE_SOURCE_BARS" in issues
    repairable = market_window and (stale or any(
        issue in issues for issue in (
            "PMR80_EMPTY", "PMR80_LEGACY_LABEL", "PMR80_INVALID_RANKING",
            "PMR80_MISSING_TIMESTAMP", "PMR80_MIXED_OR_MISSING_BAR_DATE",
        )
    ))

    # The scanner writes daily_bar_at. The portfolio monitor only checks exits.
    # Recover monitor lag in the scanner's closed-market maintenance windows.
    # Just after midnight, use the preceding weekday's published reference bar.
    previous = local.date() - dt.timedelta(days=1)
    completed_reference = result.get("source_bar_date")
    maintenance_window = (
        weekday and clock > 16 * 60 + 15
        and completed_reference == local.date().isoformat()
    ) or (
        previous.weekday() < 5 and clock < 8 * 60 + 35
        and completed_reference == previous.isoformat()
    )
    reliable_reference = not stale and "PMR80_MIXED_OR_MISSING_BAR_DATE" not in issues
    monitor_repairable = maintenance_window and reliable_reference and any(
        issue in issues for issue in ("MONITOR_BEHIND_PMR80", "MONITOR_EMPTY")
    )
    result["monitor_recovery_needed"] = monitor_repairable
    result["recovery_needed"] = repairable or monitor_repairable
    if result["recovery_needed"]:
        result["recovery_workflow"] = "hanz-swing-engine.yml"

    if check_only:
        print(json.dumps(result, ensure_ascii=False))
        return 2 if issues else 0

    print(json.dumps(result, ensure_ascii=False))
    if result["recovery_needed"]:
        repo = os.environ.get("GITHUB_REPOSITORY")
        token = os.environ.get("GITHUB_TOKEN")
        confirmed = False
        if repo and token:
            # One dispatch covers both issues. Cool down partial data gaps to
            # avoid repeatedly scanning the full universe for unavailable bars.
            cooldown = 60 if monitor_repairable else 15
            try:
                confirmed = recover_scanner(repo, token, now, cooldown, result)
            except (urllib.error.URLError, ValueError, KeyError) as exc:
                result["recovery_error"] = str(exc)[:250]
        if not confirmed:
            issues.append("RECOVERY_NOT_CONFIRMED")
    print("HANZ WATCHDOG FINAL: " + json.dumps(result))
    if issues:
        print("::warning::HANZ watchdog issues: " + ", ".join(issues))
    if "RECOVERY_NOT_CONFIRMED" in issues and os.environ.get("GITHUB_ACTIONS") == "true":
        raise SystemExit(1)
    return 0


def recover_scanner(repo, token, now, cooldown_minutes, result):
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    endpoint = (
        f"https://api.github.com/repos/{repo}/actions/workflows/"
        f"{result['recovery_workflow']}"
    )
    runs = request(endpoint + "/runs?branch=main&per_page=10", headers)["workflow_runs"]
    for run in runs:
        if run.get("status") in ("queued", "in_progress", "waiting", "pending", "requested"):
            result["recovery"] = "scanner already queued or running"
            return True
        if run.get("created_at") and (
            run.get("conclusion") != "failure" or cooldown_minutes >= 60
        ):
            created = dt.datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
            age = (now - created).total_seconds()
            if 0 <= age < cooldown_minutes * 60:
                result["recovery"] = "scanner cooldown"
                return True

    dispatch = urllib.request.Request(
        endpoint + "/dispatches",
        data=json.dumps({"ref": "main"}).encode(),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(dispatch, timeout=20) as response:
        result["recovery_dispatch_status"] = response.status
        return response.status == 204


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="Read monitor status without dispatching recovery.")
    raise SystemExit(main(check_only=parser.parse_args().check_only))
