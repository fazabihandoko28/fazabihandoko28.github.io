"""Show recorded workflow outcomes without credentials or dispatch rights."""

import json
import sys
from urllib.error import URLError
from urllib.request import Request, urlopen


API = "https://api.github.com/repos/fazabihandoko28/fazabihandoko28.github.io/actions/workflows"
WORKFLOWS = (
    ("Watchdog", "hanz-autonomous-watchdog.yml"),
    ("Swing scanner", "hanz-swing-engine.yml"),
    ("FAST evidence", "hanz-fast-health.yml"),
    ("G2 research", "hanz-g2-production-top5.yml"),
)


def latest_run(workflow):
    request = Request(
        f"{API}/{workflow}/runs?branch=main&per_page=1",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "HANZCUAN-CMD"},
    )
    with urlopen(request, timeout=10) as response:
        runs = json.load(response)["workflow_runs"]
    return runs[0] if runs else None


def main():
    print("HANZCUAN | Status eksekusi workflow (waktu UTC)")
    errors = False
    for label, workflow in WORKFLOWS:
        try:
            run = latest_run(workflow)
            if run:
                state = run["conclusion"] or run["status"]
                print(f"{label}: {state.upper()} | {run['created_at']} | {run['html_url']}")
            else:
                print(f"{label}: belum ada run di main")
        except (OSError, URLError, ValueError, KeyError) as exc:
            print(f"{label}: status tidak tersedia ({exc})", file=sys.stderr)
            errors = True
    print("Status workflow tidak mengesahkan data LIVE atau sinyal BUY.")
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
