"""Freeze prospective paper cohorts and settle them against completed IDX bars."""

import math
import re
from datetime import date, datetime, time, timezone
from urllib.parse import urlencode

from hanz_app.research.g1_execution_cost_model import ExecutionCosts
from hanz_app.research.g2_monitor_adapter import _parse_timestamp
from hanz_app.swing_trading_engine import (
    IDX_CALENDAR_YEARS,
    JAKARTA_TZ,
    idx_trading_day,
    next_idx_trading_day,
    previous_idx_trading_day,
    supabase_request,
)


PLAN = "hanz_g2_paper_plan"
ENTRY = "hanz_g2_paper_entry"
RESULT = "hanz_g2_paper_result"
SESSION_OPEN = time(9)
SESSION_COMPLETE = time(16, 15)
# Same assumptions as the G1 research replay. These are simulated costs.
PAPER_RULES = {
    "hold_sessions": 5,
    "buy_fee_rate": 0.0015,
    "sell_fee_rate": 0.0025,
    "buy_slippage_rate": 0.001,
    "sell_slippage_rate": 0.001,
}
_COST_FIELDS = tuple(name for name in PAPER_RULES if name.endswith("_rate"))


def first_entry_session(at):
    local = at.astimezone(JAKARTA_TZ)
    if local.year not in IDX_CALENDAR_YEARS:
        return None
    if local.time() < SESSION_OPEN and idx_trading_day(local.date())[0]:
        return local.date()
    return next_idx_trading_day(local.date())


def build_plan(captures, *, now):
    entry_session = first_entry_session(now)
    if entry_session is None:
        return None
    previous = previous_idx_trading_day(entry_session)
    exit_session = entry_session
    for _ in range(PAPER_RULES["hold_sessions"]):
        exit_session = next_idx_trading_day(exit_session)
        if exit_session is None:
            return None
    if previous is None:
        return None
    eligible_after = datetime.combine(previous, SESSION_COMPLETE, JAKARTA_TZ)
    for capture in captures:
        captured = _parse_timestamp(capture.get("captured_at"))
        recorded = _parse_timestamp(capture.get("recorded_at"))
        if not captured or not recorded or not eligible_after <= captured <= recorded <= now:
            continue
        if first_entry_session(captured) != entry_session:
            continue
        verified_dates = {
            row["ticker"] for row in capture["ranks"]
            if row.get("eligible") is True
            and str(row.get("daily_bar_at") or "")[:10] == previous.isoformat()
        }
        tickers = [ticker for ticker in capture["selected"]
                   if ticker in verified_dates and re.fullmatch(r"[A-Z0-9]{1,12}", ticker)]
        if tickers:
            return {
                "capture_id": capture["capture_id"], "planned_at": now.isoformat(),
                "entry_session": entry_session.isoformat(), "exit_session": exit_session.isoformat(),
                "tickers": tickers, **PAPER_RULES,
            }
    return None


def bar_price(candles, session, field):
    if not isinstance(candles, list):
        return None
    matches = [bar for bar in candles if isinstance(bar, dict) and bar.get("time") == session]
    if len(matches) != 1:
        return None
    bar = matches[0]
    try:
        if any(isinstance(bar[key], bool) for key in ("open", "high", "low", "close", "volume")):
            return None
        o, h, low, c, volume = (float(bar[k]) for k in ("open", "high", "low", "close", "volume"))
        if not all(math.isfinite(x) for x in (o, h, low, c, volume)):
            return None
        if not (0 < low <= min(o, c) <= max(o, c) <= h and volume > 0):
            return None
        return float(bar[field])
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def completed_at(session):
    return datetime.combine(date.fromisoformat(session), SESSION_COMPLETE, JAKARTA_TZ)


def entry_observations(plan, entries, charts, *, now):
    session = plan["entry_session"]
    closed_at = completed_at(session)
    if now <= closed_at:
        return []
    observations = []
    for ticker in plan["tickers"]:
        if ticker in entries:
            continue
        chart = charts.get(ticker) or {}
        stamp = _parse_timestamp(chart.get("updated_at"))
        chart_session = str(chart.get("source_bar_at") or "")[:10]
        if not stamp or not closed_at <= stamp <= now or chart_session < session:
            continue
        entry = bar_price(chart.get("candles"), session, "open")
        if entry is not None:
            observations.append({"entry_session": session, "ticker": ticker, "open_price": entry,
                                 "chart_session": chart_session, "chart_updated_at": stamp.isoformat()})
    return observations


def evaluate_plan(plan, entries, charts, *, now):
    exit_completed = completed_at(plan["exit_session"])
    if now <= exit_completed:
        return None
    costs = ExecutionCosts(**{key: float(plan[key]) for key in _COST_FIELDS})
    trades = []
    for ticker in plan["tickers"]:
        locked = entries.get(ticker)
        if not locked or locked.get("entry_session") != plan["entry_session"]:
            return None
        chart = charts.get(ticker) or {}
        stamp = _parse_timestamp(chart.get("updated_at"))
        if not stamp or not exit_completed <= stamp <= now or str(chart.get("source_bar_at") or "")[:10] < plan["exit_session"]:
            return None
        entry = float(locked["open_price"])
        exit_price = bar_price(chart.get("candles"), plan["exit_session"], "close")
        if not math.isfinite(entry) or entry <= 0 or exit_price is None:
            return None
        buy_outlay = entry * (1 + costs.buy_slippage_rate) * (1 + costs.buy_fee_rate)
        sell_proceeds = exit_price * (1 - costs.sell_slippage_rate) * (1 - costs.sell_fee_rate)
        trades.append({"ticker": ticker, "entry_open": entry, "exit_close": exit_price,
                       "entry_recorded_at": locked["recorded_at"],
                       "chart_updated_at": stamp.isoformat(),
                       "gross_return_pct": round((exit_price / entry - 1) * 100, 6),
                       "net_return_pct": round((sell_proceeds / buy_outlay - 1) * 100, 6)})
    return trades


def read_entries(session):
    rows = supabase_request("GET", f"{ENTRY}?" + urlencode({
        "select": "ticker,entry_session,open_price,recorded_at",
        "entry_session": f"eq.{session}",
    }))
    return {row["ticker"]: row for row in rows}


def main():
    now = datetime.now(timezone.utc)
    entry = first_entry_session(now)
    previous = previous_idx_trading_day(entry) if entry else None
    if previous:
        since = datetime.combine(previous, SESSION_COMPLETE, JAKARTA_TZ)
        captures = supabase_request("GET", "hanz_g2_point_in_time_archive?" + urlencode({
            "select": "capture_id,captured_at,recorded_at,ranks,selected",
            "captured_at": f"gte.{since.isoformat()}", "order": "captured_at.asc,capture_id.asc", "limit": 30,
        }))
        plan = build_plan(captures, now=now)
        if plan:
            receipt = supabase_request("POST", f"{PLAN}?on_conflict=entry_session&select=entry_session", plan,
                                       "resolution=ignore-duplicates,return=representation")
            status = "frozen" if receipt else "already frozen"
            print(f"G2 PAPER PLAN: {plan['entry_session']} {status}, {len(plan['tickers'])} proposed paper trades")

    pending = supabase_request("GET", f"{PLAN}?" + urlencode({
        "select": "*,hanz_g2_paper_result()", "hanz_g2_paper_result": "is.null",
        "entry_session": f"lte.{now.astimezone(JAKARTA_TZ).date().isoformat()}", "order": "entry_session.asc",
    }))
    awaiting = 0
    settled = 0
    entries_added = 0
    for plan in pending:
        session = plan["entry_session"]
        if now <= completed_at(session):
            continue
        entries = read_entries(session)
        due = now > completed_at(plan["exit_session"])
        if not due and all(ticker in entries for ticker in plan["tickers"]):
            continue
        charts = supabase_request("GET", "hanz_swing_chart_data?" + urlencode({
            "select": "ticker,source_bar_at,updated_at,candles", "ticker": f"in.({','.join(plan['tickers'])})",
        }))
        chart_by_ticker = {chart["ticker"]: chart for chart in charts}
        observations = entry_observations(plan, entries, chart_by_ticker, now=now)
        if observations:
            written = supabase_request("POST", f"{ENTRY}?on_conflict=entry_session,ticker&select=ticker",
                                       observations, "resolution=ignore-duplicates,return=representation")
            entries_added += len(written)
            entries = read_entries(session)
        if not due:
            continue
        trades = evaluate_plan(plan, entries, chart_by_ticker, now=now)
        if trades is None:
            awaiting += 1
            continue
        supabase_request("POST", f"{RESULT}?on_conflict=entry_session", {
            "entry_session": plan["entry_session"], "evaluated_at": now.isoformat(), "trades": trades,
        }, "resolution=ignore-duplicates,return=minimal")
        settled += 1
    print(f"G2 PAPER ENTRIES: {entries_added} new opening prices stored")
    print(f"G2 PAPER RESULTS: {settled} completed, {awaiting} awaiting complete bars")


if __name__ == "__main__":
    main()
