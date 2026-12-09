"""Append actual G2 ranking inputs and their outcome for future research replay."""

import json
import os
import re
from urllib.request import Request, urlopen

from hanz_app.research.g2_monitor_adapter import monitor_rank_inputs


def archive_snapshot(rows, report, *, as_of):
    run_id = os.environ["GITHUB_RUN_ID"]
    attempt = os.environ["GITHUB_RUN_ATTEMPT"]
    commit = os.environ["GITHUB_SHA"]
    if not all(re.fullmatch(r"[0-9]+", value) for value in (run_id, attempt)):
        raise ValueError("Valid Actions run and attempt IDs required")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Valid Actions commit SHA required")
    inputs = sorted(monitor_rank_inputs(rows, as_of=as_of), key=lambda row: row["ticker"])
    if not inputs or len(inputs) != report["source_rows"]:
        raise ValueError("Archive inputs do not match the production G2 report")
    if report.get("buy_authorized") is not False or report.get("research_only") is not True:
        raise ValueError("Research-only G2 evidence required")

    capture_id = f"{run_id}:{attempt}"
    snapshot = {
        "capture_id": capture_id,
        "captured_at": as_of,
        "commit_sha": commit,
        "source_latest_at": report["source_latest_at_cutoff"],
        "rows_read": len(rows),
        "ranks": inputs,
        "selected": report["selected"],
    }
    base = os.environ["SUPABASE_URL"].rstrip("/")
    key = os.environ["SUPABASE_SECRET_KEY"]
    request = Request(
        f"{base}/rest/v1/hanz_g2_point_in_time_archive?on_conflict=capture_id&select=capture_id",
        data=json.dumps(snapshot, allow_nan=False).encode("utf-8"),
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Prefer": "resolution=ignore-duplicates,return=representation",
        },
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
    if result == []:
        print(f"G2 PIT ARCHIVE: {capture_id} already stored")
    elif result == [{"capture_id": capture_id}]:
        print(f"G2 PIT ARCHIVE: {capture_id} stored ({len(inputs)}/{len(rows)} ranked rows)")
    else:
        raise RuntimeError("Missing G2 archive receipt")
