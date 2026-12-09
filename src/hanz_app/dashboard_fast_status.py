"""Publish only the aggregate FAST check evidence needed by the dashboard."""

import json
import os
from datetime import datetime, timezone
from urllib.request import Request, urlopen


def dashboard_snapshot(row):
    status = str(row.get("data_status") or "").upper()
    symbols = row.get("symbols_monitored")
    return {
        "id": "bei-fast",
        "data_status": status if status in {"FRESH", "STALE", "PARTIAL"} else "UNVERIFIED",
        "last_scan_at": row.get("last_scan_at"),
        "last_market_bar_at": row.get("last_market_bar_at"),
        "symbols_monitored": symbols if type(symbols) is int and symbols >= 0 else None,
        "published_at": datetime.now(timezone.utc).isoformat(),
    }


def main():
    base = os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/"
    key = os.environ["SUPABASE_SECRET_KEY"]
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    source = Request(
        base + "hanz_fast_health?id=eq.bei-fast&select=data_status,last_scan_at,last_market_bar_at,symbols_monitored",
        headers=headers,
    )
    with urlopen(source, timeout=20) as response:
        rows = json.load(response)
    if not isinstance(rows, list) or len(rows) != 1:
        raise RuntimeError("FAST health row unavailable")
    snapshot = dashboard_snapshot(rows[0])
    write = Request(
        base + "hanz_dashboard_fast_status?on_conflict=id",
        data=json.dumps(snapshot).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json",
                 "Prefer": "resolution=merge-duplicates,return=minimal"},
        method="POST",
    )
    with urlopen(write, timeout=20) as response:
        if response.status not in {200, 201, 204}:
            raise RuntimeError(f"FAST dashboard snapshot POST HTTP {response.status}")
    print(f"FAST DASHBOARD: {snapshot['data_status']} · scan {snapshot['last_scan_at']}")


if __name__ == "__main__":
    main()
