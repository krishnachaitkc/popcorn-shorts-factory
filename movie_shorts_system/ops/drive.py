# -*- coding: utf-8 -*-
"""Drive chosen videos through production to the final look, a few at a time, without the daily run's mining
and planning (Bond day, 2026-11-17). Each step is the same script the conductor runs.

    py ops/drive.py 17_batman 18_tenet ... [--workers 3]

A video stops at qc_passed, at rejected, or when two steps in a row change nothing. A usage limit on the
Claude plan is waited out (the calls are retried), never counted as a failure. Log: ops/logs/drive.log.
"""
import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ai  # noqa: E402
import pipeline as pl  # noqa: E402
from conductor import waiting_for_fix  # noqa: E402

LOG = ROOT / "ops" / "logs" / "drive.log"
PY = sys.executable
LIMIT = ("hit your", "usage limit", "rate limit")


def log(msg):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now():%H:%M:%S} {msg}"
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def run(cid, *args, timeout=7200):
    out = subprocess.run([PY, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                         errors="replace", timeout=timeout, env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    text = (out.stdout or "") + (out.stderr or "")
    log(f"{cid} {' '.join(args[:3])} -> {out.returncode} {text.strip()[-300:]!r}")
    return text


def limited(text):
    return any(s in text.lower() for s in LIMIT)


def needs_find(card):
    cand = pl.PIPE / "clips" / card["id"] / "candidates.json"
    if not cand.exists():
        return True
    found = json.loads(cand.read_text(encoding="utf-8")).get("found_at", "")
    return any(h.get("event") == "no clip" and h.get("at", "") > found for h in card.get("history") or [])


def step(card):
    """One step for this video; returns the scripts' output."""
    cid, st = card["id"], card["status"]
    if waiting_for_fix(card) and st != "fact_checked":
        return run(cid, "ai.py", "--only", cid, "maker.fix")
    if st == "idea":
        return run(cid, "ai.py", "--only", cid, "maker.write")
    if st == "drafted":
        return run(cid, "fact_report.py", "build", cid) + run(cid, "ai.py", "--only", cid, "checker.facts")
    if st == "fact_checked":
        text = run(cid, "clip_finder.py", "find", cid) if needs_find(card) else ""
        return text + run(cid, "ai.py", "--only", cid, "maker.clip")
    if st == "clip_ready":
        if not ai.clip_ok(card):
            return run(cid, "ai.py", "--only", cid, "checker.clip")
        with pl.lock(timeout=3600, path=ROOT / "ops" / "state" / "render.lock"):   # one render at a time: two
            return run(cid, "renderer.py", cid)                                      # at once ran out of memory
    if st == "rendered":
        return run(cid, "qc_sheet.py", "build", cid) + run(cid, "ai.py", "--only", cid, "checker.qc")
    return ""


def drive(cid, max_steps=40):
    still = 0
    for _ in range(max_steps):
        card = pl.load(cid)
        if card["status"] in ("qc_passed", "rejected", "scheduled", "published"):
            log(f"{cid} DONE: {card['status']}")
            return card["status"]
        before = (card["status"], len(card.get("history") or []))
        text = step(card)
        if limited(text):
            log(f"{cid} usage limit: waiting 15 min")
            time.sleep(900)
            continue
        after = pl.load(cid)
        if (after["status"], len(after.get("history") or [])) == before:
            still += 1
            if still >= 3:
                log(f"{cid} STUCK at {after['status']}")
                return "stuck:" + after["status"]
            time.sleep(30)
        else:
            still = 0
    return "steps used up"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    log(f"drive start: {' '.join(args.ids)}")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = dict(zip(args.ids, pool.map(drive, args.ids)))
    log(f"drive end: {json.dumps(results)}")
    (ROOT / "ops" / "state" / "drive_done.json").write_text(json.dumps({"at": pl.now(), "results": results}, indent=2),
                                                            encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
