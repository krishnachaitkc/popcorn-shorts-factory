# -*- coding: utf-8 -*-
"""Rising-now check: competitor Shorts breaking out right now, while they are still climbing.

hit_miner.py (Mondays) judges Shorts once they have settled; it leaves out each channel's newest
10. This check looks at exactly those: Shorts up to 7 days old that already have 2x or more their
channel's usual (median) views. Run twice a day; each run also records every newest Short's views,
so the next run knows how fast each one is still gaining.

    py rising_now.py               # watched channels from config competitors.movie_facts
    py rising_now.py --channels Memelogyz

Writes research/rising_leads.csv, which lead_pool.py reads as the source "competitor_rising".
Cheap to repeat: view counts come from one fast listing per channel; upload dates are fetched
once per Short and remembered in research/rising/seen.csv.
"""
import argparse
import csv
import os
import statistics
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import hit_miner  # noqa: E402  (kinds_of, film_of, and the competitor list in config)

DIR = ROOT / "research" / "rising"
SEEN = DIR / "seen.csv"              # id, channel, timestamp (upload time)
SNAP = DIR / "snapshots.csv"         # checked_at, channel, id, views
OUT = ROOT / "research" / "rising_leads.csv"
LIST_LIMIT = 100                     # latest Shorts read per channel (views only; fast)
SKIP_NEWEST = 10                     # the channel median leaves out Shorts still gaining views
NEWEST = 30                          # how many of the newest Shorts get an upload date
MAX_AGE_DAYS = 7
MIN_X = 2.0                          # listed from 2x the channel median
HOT_X = 3.0                          # a breakout from 3x: the hot lane may use it
KEEP_DAYS = 14
FIELDS = ["channel", "id", "url", "title", "film", "views", "median", "x_median", "age_days", "views_per_day",
          "gain_per_day", "kinds", "hot"]


def ytdlp(args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(["yt-dlp", "--no-warnings", "--encoding", "utf-8", *args], env=env, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=False)
    return run.stdout.splitlines()


def listing(channel):
    """(id, views, title) of the latest Shorts, newest first."""
    out = []
    for line in ytdlp(["--flat-playlist", "--playlist-end", str(LIST_LIMIT), "--print",
                       "%(id)s\t%(view_count)s\t%(title)s", f"https://www.youtube.com/@{channel}/shorts"]):
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[1].isdigit():
            out.append({"id": parts[0], "views": int(parts[1]), "title": parts[2]})
    return out


def upload_times(ids):
    times = {}
    if ids:
        for line in ytdlp(["--skip-download", "--print", "%(id)s\t%(timestamp)s",
                           *[f"https://www.youtube.com/shorts/{i}" for i in ids]]):
            parts = line.split("\t")
            if len(parts) == 2 and parts[1].isdigit():
                times[parts[0]] = int(parts[1])
    return times


def read_rows(path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_rows(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def breakouts(channel, items, uploaded, previous, now):
    """The channel's newest Shorts that are young and already well above its median.
    `previous`: {id: (checked_at_ts, views)} from the last run, for the gain since then."""
    older = items[SKIP_NEWEST:] or items
    if len(older) < 5:
        return [], 0
    med = statistics.median(i["views"] for i in older) or 1
    found = []
    for i in items[:NEWEST]:
        ts = uploaded.get(i["id"])
        if not ts:
            continue
        age = (now - ts) / 86400
        x = i["views"] / med
        if age > MAX_AGE_DAYS or x < MIN_X:
            continue
        gain = ""
        if i["id"] in previous:
            then, views_then = previous[i["id"]]
            hours = (now - then) / 3600
            if hours >= 1:
                gain = round((i["views"] - views_then) / hours * 24)
        film = hit_miner.film_of(i["title"])
        found.append({
            "channel": channel, "id": i["id"], "url": f"https://www.youtube.com/shorts/{i['id']}",
            "title": i["title"], "film": film, "views": i["views"], "median": round(med),
            "x_median": round(x, 1), "age_days": round(age, 1), "views_per_day": round(i["views"] / max(age, 0.25)),
            "gain_per_day": gain, "kinds": "; ".join(hit_miner.kinds_of(i["title"])),
            "hot": "yes" if x >= HOT_X else "",
        })
    return found, med


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--channels", default="", help="comma-separated handles (default: config competitors.movie_facts)")
    args = ap.parse_args(argv)
    channels = [c.strip() for c in args.channels.split(",") if c.strip()] or \
        hit_miner.mb.CFG.get("competitors", {}).get("movie_facts", [])
    now = datetime.now(timezone.utc).timestamp()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    seen = {r["id"]: r for r in read_rows(SEEN)}
    snaps = read_rows(SNAP)
    previous = {}
    for s in snaps:                      # the latest earlier reading of each Short
        t = datetime.strptime(s["checked_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        if s["id"] not in previous or t > previous[s["id"]][0]:
            previous[s["id"]] = (t, int(s["views"]))

    found, new_snaps, failed = [], [], []
    for ch in channels:
        items = listing(ch)
        if not items:
            failed.append(ch)
            print(f"  {ch}: could not read the channel (yt-dlp); skipped", flush=True)
            continue
        need = [i["id"] for i in items[:NEWEST] if i["id"] not in seen]
        for vid, ts in upload_times(need).items():
            seen[vid] = {"id": vid, "channel": ch, "timestamp": ts}
        uploaded = {k: int(v["timestamp"]) for k, v in seen.items() if str(v.get("timestamp", "")).isdigit()}
        rows, med = breakouts(ch, items, uploaded, previous, now)
        found += rows
        new_snaps += [{"checked_at": stamp, "channel": ch, "id": i["id"], "views": i["views"]} for i in items[:NEWEST]]
        print(f"  {ch}: median {med:,.0f} views, {len(need)} new dates, {len(rows)} rising", flush=True)

    cut = now - KEEP_DAYS * 86400
    write_rows(SEEN, ["id", "channel", "timestamp"],
               [r for r in seen.values() if str(r.get("timestamp", "")).isdigit() and int(r["timestamp"]) >= cut - 30 * 86400])
    keep = [s for s in snaps if datetime.strptime(s["checked_at"], "%Y-%m-%dT%H:%M:%SZ")
            .replace(tzinfo=timezone.utc).timestamp() >= cut]
    write_rows(SNAP, ["checked_at", "channel", "id", "views"], keep + new_snaps)
    found.sort(key=lambda r: -r["x_median"])
    if failed and not found and len(failed) == len(channels):
        print("No channel could be read; research/rising_leads.csv was left as it was.")
        return 1
    write_rows(OUT, FIELDS, found)
    print(f"{len(found)} rising Shorts ({sum(1 for r in found if r['hot'])} breakouts at {HOT_X:g}x+) -> {OUT}")
    for r in found[:10]:
        gain = f", +{r['gain_per_day']:,}/day now" if r["gain_per_day"] != "" else ""
        print(f"  {r['x_median']}x in {r['age_days']} days{gain} | {r['channel']}: {r['title'][:80]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
