"""Run the production FAST data check and audit per-symbol session candles."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from hanz_app.research.g1_fast_live_evidence import (
    FRESHNESS_SECONDS, G1_MIN_SYMBOLS, G1_UNIVERSE_SIZE, WIB, session_open, timestamp,
)
from hanz_app.research.g1_fast_recovery import validated_bar

OUTPUT = Path("artifacts/g1/fast-session.json")


def evidence_mode(now):
    if session_open(now):
        return "LIVE_WINDOW"
    local = now.astimezone(WIB)
    # The morning check also applies the configured IDX holiday calendar.
    trading_day = session_open(local.replace(hour=10, minute=0))
    minute = local.hour * 60 + local.minute
    if trading_day and 950 <= minute < 1080:
        return "AFTER_REGULAR_SESSION"
    return "OUTSIDE_SCAN_WINDOW"


def valid_for_mode(stamp, now, mode):
    if stamp is None or stamp.tzinfo is None or stamp > now or not session_open(stamp):
        return False
    if stamp.astimezone(WIB).date() != now.astimezone(WIB).date():
        return False
    if mode == "LIVE_WINDOW":
        return (now - stamp).total_seconds() <= FRESHNESS_SECONDS
    return mode == "AFTER_REGULAR_SESSION"


def verify_loaded_bars(engine, symbols, now, mode):
    bars = {}
    intervals = ((engine.INTRADAY_INTERVAL, engine.INTRADAY_PERIOD), ("5m", "5d"))
    for index, (interval, period) in enumerate(intervals):
        missing = sorted(symbols - bars.keys())
        if index and missing:
            engine.prefetch_market_data(missing, interval, period)
        for ticker in missing:
            cached = engine._cached_market_frame(ticker, interval, period)
            stamp = validated_bar(cached["frame"], now=now) if cached else None
            if valid_for_mode(stamp, now, mode):
                bars[ticker] = {"bar_at": stamp.isoformat(), "interval": interval}
    return bars


def report(symbols, bars, now, mode):
    return {
        "checked_at": now.isoformat(),
        "session_date_wib": now.astimezone(WIB).date().isoformat(),
        "mode": mode,
        "provider": "Yahoo Finance intraday OHLCV",
        "github_event": os.getenv("GITHUB_EVENT_NAME", "local"),
        "github_run_id": os.getenv("GITHUB_RUN_ID"),
        "universe": len(symbols),
        "required": G1_MIN_SYMBOLS,
        "verified": len(bars),
        "verified_1m": sum(r["interval"] == "1m" for r in bars.values()),
        "verified_5m": sum(r["interval"] == "5m" for r in bars.values()),
        "oldest_accepted_bar_at": min((r["bar_at"] for r in bars.values()), default=None),
        "newest_accepted_bar_at": max((r["bar_at"] for r in bars.values()), default=None),
        "missing_symbols": sorted(symbols - bars.keys()),
        "session_coverage_pass": len(symbols) == G1_UNIVERSE_SIZE and len(bars) >= G1_MIN_SYMBOLS,
        "bars": bars,
    }


def run(engine, run_production):
    started = datetime.now(timezone.utc)
    if evidence_mode(started) == "OUTSIDE_SCAN_WINDOW":
        return report(set(), {}, started, "OUTSIDE_SCAN_WINDOW")
    primary_error = None
    try:
        run_production()
    except RuntimeError as exc:
        primary_error = type(exc).__name__
    health = engine.supabase_request("GET", "hanz_fast_health?id=eq.bei-fast&select=last_scan_at,last_market_bar_at,data_status,symbols_monitored") or []
    symbols = set(engine.fetch_scout_universe())
    symbols.update(engine.clean_ticker(r.get("ticker")) for r in engine.fetch_watchlist())
    monitor = engine.supabase_request("GET", "hanz_swing_signal_monitor?select=ticker&limit=1000") or []
    symbols.update(engine.clean_ticker(r.get("ticker")) for r in monitor)
    symbols.difference_update({None, ""})
    now = datetime.now(timezone.utc)
    mode = evidence_mode(now)
    bars = verify_loaded_bars(engine, symbols, now, mode) if mode != "OUTSIDE_SCAN_WINDOW" else {}
    result = report(symbols, bars, now, mode)
    result["production_check_error"] = primary_error
    result["production_health"] = health[0] if health else {}
    scan = timestamp(result["production_health"].get("last_scan_at"))
    result["production_scan_verified"] = scan is not None and started <= scan <= now
    return result


def main():
    from hanz_app import fast_health_check

    result = run(fast_health_check.engine, fast_health_check.main)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print("FAST SESSION EVIDENCE: " + json.dumps({k: v for k, v in result.items() if k != "bars"}), flush=True)
    if result["mode"] != "OUTSIDE_SCAN_WINDOW" and not (
        result["session_coverage_pass"] and result["production_scan_verified"]
    ):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
