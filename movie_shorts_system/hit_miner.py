"""Find what popped on the competitor channels, and what the hits have in common.

    py hit_miner.py                  # movie-facts competitors from config, 300 latest Shorts each
    py hit_miner.py --limit 500
    py hit_miner.py --offline        # re-analyse the last download without fetching

Writes:
    research/hits.csv        every Short: views, how many times the channel median, tags
    research/hits_report.md  posting rate, what over-performs, top hits, what is rising now

How to use it for sourcing (SOURCING.md, "Content mix"):
- proven rows: start from a top hit, then a DIFFERENT moment from the same film or actor,
  or the same kind of moment in another film. Put the hit's URL in `inspired_by`;
  preflight warns if our title is too close to a competitor title.
- trend rows: start from "Rising now" (films popping this week) and new releases.
- experiment rows: kinds of facts or films the hits do not cover yet.
"""
import argparse
import csv
import os
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import make_batch as mb  # noqa: E402

RAW = ROOT / "research" / "competitors" / "raw"
HITS_CSV = ROOT / "research" / "hits.csv"
REPORT = ROOT / "research" / "hits_report.md"
SKIP_NEWEST = 10   # still gaining views; judged in "rising now" instead
OUTLIER = 3.0      # a hit = 3x the channel's median
RISING_DAYS = 14

# Kinds of moment, matched on the lowercase title. A Short can have several.
KINDS = [
    ("unscripted / improvised", r"improvis|ad.?lib|unscripted|off.?script|not in the script|wasn.?t in the script|made (it|that) up|supposed to .* but"),
    ("actor not ready / broke character", r"not ready|wasn.?t ready|weren.?t ready|didn.?t expect|break(s|ing)? character|broke character|couldn.?t stop laugh|cracked up|caught .* off guard|prank"),
    ("on-set accident kept", r"accident|mistake|messed up|fell|dropped|ruined|slipped|forgot|stopped working|too hard|kept (it|the take|the scene|rolling)"),
    ("continuity goof", r"between shots|changes|shrinks|disappears|goof|continuity"),
    ("it was real", r"\breal\b|really|actually|genuine|no cgi|practical|for real"),
    ("casting / age / almost", r"years old|almost|was supposed to|originally|turned down|replaced|cast|audition"),
    ("hidden detail / meaning", r"detail|hidden|secret|meaning|reference|easter egg|clue|foreshadow|notice|makes (way )?more sense|missed"),
    ("plot hole / logic", r"plot hole|ignore|physics|why .* always|doesn.?t make sense|flaw"),
    ("character smart or dumb", r"smart|clever|genius|dumb|stupid|knew exactly|proves|outsmart|fool"),
    ("injury / danger", r"injur|hurt|pain|hospital|blood|danger|nearly died|almost died"),
    ("emotional", r"emotional|heartbreak|cried|tears|tribute|died|death"),
]
EMOJI = {"😂": "funny", "🤣": "funny", "😳": "shocking", "😮": "shocking", "🤯": "mind-blown", "💔": "sad",
         "🔥": "epic", "😱": "scary", "😭": "sad", "🥺": "sad", "😅": "awkward", "🤔": "curious", "😬": "awkward",
         "💀": "funny"}


def fetch(channel, limit):
    """Titles and views for the latest `limit` Shorts, plus dates and stats for the latest 30."""
    RAW.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    url = f"https://www.youtube.com/@{channel}/shorts"
    flat, dates = RAW / f"{channel}.flat.tsv", RAW / f"{channel}.dates.tsv"
    for path in (flat, dates):
        path.unlink(missing_ok=True)
    subprocess.run(["yt-dlp", "--flat-playlist", "--playlist-end", str(limit), "--no-warnings",
                    "--print-to-file", "%(id)s\t%(view_count)s\t%(title)s", str(flat), url],
                   env=env, capture_output=True, check=False)
    subprocess.run(["yt-dlp", "--skip-download", "--playlist-end", "30", "--no-warnings", "--print-to-file",
                    "%(id)s\t%(timestamp)s\t%(duration)s\t%(view_count)s\t%(like_count)s", str(dates), url],
                   env=env, capture_output=True, check=False)
    if not flat.exists():
        raise SystemExit(f"Could not read {url} (yt-dlp failed)")


def kinds_of(title):
    low = title.lower()
    return [k for k, rx in KINDS if re.search(rx, low)] or ["other"]


def emotion_of(title):
    return next((EMOJI[ch] for ch in title if ch in EMOJI), "none")


def film_of(title):
    t = re.sub(r"#\w+", "", title).strip()
    if "|" in t:
        return t.split("|")[-1].strip()
    m = re.search(r"(?:in|filming|of) ([A-Z][^|]*?\(\d{4}\))", t)
    return m.group(1).strip() if m else ""


def load(channel):
    items = []
    for line in (RAW / f"{channel}.flat.tsv").read_text(encoding="utf-8").splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[1].isdigit():
            items.append({"id": parts[0], "views": int(parts[1]), "title": parts[2]})
    stamps = {}
    dpath = RAW / f"{channel}.dates.tsv"
    if dpath.exists():
        for line in dpath.read_text(encoding="utf-8").splitlines():
            p = line.split("\t")
            if len(p) >= 5:
                stamps[p[0]] = p
    return items, stamps


def lift(rows, hits, key):
    allc, hitc = Counter(), Counter()
    for r in rows:
        for v in r[key]:
            allc[v] += 1
    for r in hits:
        for v in r[key]:
            hitc[v] += 1
    out = []
    for v, n in allc.items():
        if n >= 6:
            out.append((v, n, hitc[v], (hitc[v] / max(1, len(hits))) / (n / len(rows))))
    return sorted(out, key=lambda t: -t[3])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=300, help="latest Shorts per channel")
    ap.add_argument("--offline", action="store_true", help="use the last download")
    ap.add_argument("--channels", default="", help="comma-separated handles (default: config competitors.movie_facts)")
    args = ap.parse_args()
    channels = [c.strip() for c in args.channels.split(",") if c.strip()] or \
        mb.CFG.get("competitors", {}).get("movie_facts", [])
    now = datetime.now(timezone.utc).timestamp()

    rows, cadence, rising = [], [], []
    for ch in channels:
        if not args.offline:
            print(f"fetching {ch} ...", flush=True)
            fetch(ch, args.limit)
        items, stamps = load(ch)
        older = items[SKIP_NEWEST:]
        if not older:
            continue
        med = statistics.median(i["views"] for i in older)
        for i in older:
            rows.append({**i, "channel": ch, "x": i["views"] / med, "kinds": kinds_of(i["title"]),
                         "emotion": [emotion_of(i["title"])], "film": film_of(i["title"]),
                         "caps": ["ALL-CAPS word" if re.search(r"\b[A-Z]{3,}\b", i["title"].split("|")[0]) else "no caps"]})
        ts = sorted(int(p[1]) for p in stamps.values() if p[1].isdigit())
        if len(ts) > 1:
            days = (ts[-1] - ts[0]) / 86400
            durs = [int(p[2]) for p in stamps.values() if p[2].isdigit()]
            cadence.append((ch, len(ts) / max(days, 1e-9), statistics.median(durs), med))
        for i in items[:30]:
            p = stamps.get(i["id"])
            if p and p[1].isdigit() and now - int(p[1]) <= RISING_DAYS * 86400 and i["views"] >= 2 * med:
                age = (now - int(p[1])) / 86400
                rising.append((i["views"] / med, ch, i, age))

    hits = [r for r in rows if r["x"] >= OUTLIER]
    HITS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with HITS_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["channel", "id", "url", "views", "x_median", "hit", "kinds", "emotion", "film", "title"])
        for r in sorted(rows, key=lambda r: -r["x"]):
            w.writerow([r["channel"], r["id"], f"https://www.youtube.com/shorts/{r['id']}", r["views"],
                        f"{r['x']:.1f}", "yes" if r["x"] >= OUTLIER else "", "; ".join(r["kinds"]),
                        r["emotion"][0], r["film"], r["title"]])

    md = [f"# What pops on the competitors ({datetime.now().strftime('%Y-%m-%d')})", "",
          f"{len(rows)} Shorts from {', '.join(channels)} (newest {SKIP_NEWEST} per channel left out while they "
          f"still gain views). A hit is {OUTLIER:.0f}x the channel's median or more: {len(hits)} hits.", "",
          "## Posting rate and length (latest 30 Shorts)", "",
          "| Channel | Uploads/day | Median length | Median views |", "|---|---|---|---|"]
    md += [f"| {c} | {r:.1f} | {d:.0f} s | {m:,.0f} |" for c, r, d, m in cadence]
    md += ["", "## What over-performs", "",
           "Lift = share among hits / share among all. Above 1 means it shows up more in hits.", ""]
    for key, label in (("kinds", "Kind of moment"), ("emotion", "Emotion (title emoji)"), ("caps", "Title style")):
        md += [f"**{label}**", "", "| | Videos | Hits | Lift |", "|---|---|---|---|"]
        md += [f"| {v} | {n} | {h} | {l:.1f} |" for v, n, h, l in lift(rows, hits, key)]
        md += [""]
    md += ["## Rising now (last 14 days, already 2x the channel median)", ""]
    for x, ch, i, age in sorted(rising, key=lambda t: -t[0])[:20]:
        md.append(f"- {x:.1f}x in {age:.0f} days, {ch}: [{i['title']}](https://www.youtube.com/shorts/{i['id']})")
    if not rising:
        md.append("- nothing this week")
    md += ["", "## Top hits per channel", ""]
    for ch in channels:
        md += [f"**{ch}**", ""]
        for r in sorted([r for r in rows if r["channel"] == ch], key=lambda r: -r["x"])[:15]:
            md.append(f"- {r['x']:.0f}x, {r['views']:,} views: [{r['title']}](https://www.youtube.com/shorts/{r['id']})")
        md.append("")
    films = Counter(r["film"] for r in hits if r["film"])
    md += ["## Films with hits on more than one video", ""]
    md += [f"- {f}: {n}" for f, n in films.most_common() if n >= 2] or ["- none"]
    REPORT.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{len(rows)} Shorts, {len(hits)} hits")
    for c, r, d, m in cadence:
        print(f"  {c}: {r:.1f} uploads/day, median {d:.0f}s, median views {m:,.0f}")
    print(f"Report: {REPORT}\nTable:  {HITS_CSV}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
