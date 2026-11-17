# -*- coding: utf-8 -*-
"""Bond day: upload each video as soon as it passes the final look (publisher.py publish --live every 10
minutes), until every card of the day is scheduled or dropped, or the deadline passes. Log: ops/logs/upload_loop.log.

    py ops/upload_loop.py 2026-11-17 --until "2026-11-18 08:30"
"""
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

LOG = ROOT / "ops" / "logs" / "upload_loop.log"


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%H:%M:%S} {msg}\n")


def main():
    day = sys.argv[1]
    until = datetime.strptime(sys.argv[sys.argv.index("--until") + 1], "%Y-%m-%d %H:%M")
    while datetime.now() < until:
        cards = [c for c in pl.all_cards() if c["content"].get("date") == day]
        left = [c["id"] for c in cards if c["status"] not in ("scheduled", "published", "rejected")]
        ready = [c["id"] for c in cards if c["status"] == "qc_passed"]
        if ready:
            out = subprocess.run([sys.executable, "publisher.py", "publish", "--live"], cwd=ROOT, capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", timeout=3600)
            log(f"publish for {ready}: {out.returncode} {(out.stdout + out.stderr).strip()[-400:]!r}")
        if not left:
            log("every card of the day is scheduled or dropped")
            return 0
        time.sleep(600)
    log("deadline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
