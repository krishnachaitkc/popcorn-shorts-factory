"""Reddit lead miner: the most-upvoted movie posts from the subreddits where these facts
start, ranked, matched to a series and a slot type, and checked against what we already
made. Writes research/reddit_leads.csv and research/reddit_leads.md for the Scout/Writer.

Reddit is a LEAD source, never a fact source: every lead still needs two independent
sources before it becomes a video (SOURCING.md section 9). r/shittymoviedetails is
satire, so its posts are kept only as angle and humour ideas, never as facts.

Uses Reddit's public RSS feeds (no login, no API key). Top feeds are sorted by score,
so the rank is the popularity signal: top of the year/all time = proven interest,
top of the week = rising now.

  py reddit_miner.py                 # all subreddits, week/month/year/all
  py reddit_miner.py --windows week  # just what's rising
"""
import argparse
import csv
import html
import json
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "research"
CACHE = OUT_DIR / "_reddit_cache"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) moviefacts-research/0.2"
NS = {"a": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}

# kind: fact = usable lead after verification; bts = behind the scenes; joke = satire,
# ideas only; news = trend signal.
SUBS = {
    "MovieDetails": "fact",
    "Moviesinthemaking": "bts",
    "shittymoviedetails": "joke",
    "movies": "news",
}
WINDOWS = ["week", "month", "year", "all"]

SERIES_RULES = [  # first match wins; the Writer has the final say (config series._rules)
    ("real_reaction", r"\b(not ready|wasn.?t ready|broke character|break(s|ing)? character|real reaction|genuine reaction|genuinely (surprised|shocked|scared)|didn.?t (know|expect)|prank)"),
    ("they_kept_it", r"\b(kept (it|in|the take|rolling)|left in|accident|mistake|goof|continuity|(actually|really) (hit|hurt|broke|cut)|injur)"),
    ("unscripted", r"\b(improvis|ad[- ]?lib|unscripted|not in the script|off[- ]script)"),
    ("almost_cast", r"\b(originally cast|almost (played|cast)|turned down|was offered|first choice|replaced|recast|auditioned)"),
    ("movie_logic", r"\b(plot hole|physics|makes no sense|doesn.?t make sense|logic|timeline)"),
    ("how_they_did_it", r"\b(practical|no cgi|without cgi|built|miniature|prosthetic|stunt|in camera|real (car|explosion|set)|shot|filmed|trick|effect)"),
    ("hidden_detail", r"\b(detail|notice|background|foreshadow|easter egg|reference|hidden|subtle|callback|you can see)"),
]


def fetch(sub, window, limit=100, refresh=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{sub}_{window}.xml"
    fresh = path.exists() and (time.time() - path.stat().st_mtime) < 6 * 3600
    if fresh and not refresh:
        return path.read_bytes()
    url = f"https://www.reddit.com/r/{sub}/top/.rss?t={window}&limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    # Reddit allows unauthenticated feeds only slowly: pace requests and back off on 429.
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 3:
                raise
            wait = 45 * (attempt + 1)
            print(f"    rate-limited, waiting {wait}s", flush=True)
            time.sleep(wait)
    path.write_bytes(data)
    time.sleep(12)
    return data


def parse(xml_bytes):
    root = ET.fromstring(xml_bytes)
    posts = []
    for rank, e in enumerate(root.findall("a:entry", NS), 1):
        title = html.unescape((e.findtext("a:title", "", NS) or "").strip())
        link = e.find("a:link", NS)
        thumb = e.find("media:thumbnail", NS)
        posts.append({
            "rank": rank,
            "title": title,
            "link": link.get("href") if link is not None else "",
            "published": (e.findtext("a:published", "", NS) or "")[:10],
            "thumbnail": thumb.get("url") if thumb is not None else "",
        })
    return posts


QUOTED_RE = re.compile(r"[\"'“‘]([^\"'”’]{2,60})[\"'”’]\s*\((\d{4})\)")
FILM_RE = re.compile(r"\b(?:In|in)\s+(?:the\s+)?(?:movie\s+|film\s+)?([A-Z0-9][^,()]{1,60}?)\s*\((\d{4})\)")
ANY_YEAR_RE = re.compile(r"([A-Z0-9][A-Za-z0-9:'&\-. ]{1,60}?)\s*\((\d{4})\)")


def film_of(title):
    m = QUOTED_RE.search(title) or FILM_RE.search(title) or ANY_YEAR_RE.search(title)
    if not m:
        return "", ""
    return m.group(1).strip(" .:-"), m.group(2)


def series_of(title, kind):
    t = title.lower()
    for name, rx in SERIES_RULES:
        if re.search(rx, t):
            return name
    return {"bts": "how_they_did_it", "fact": "hidden_detail"}.get(kind, "")


def slot_hint(window, rank, kind):
    if kind == "joke":
        return "idea only"
    if kind == "news":
        return "trend" if window == "week" else "context"
    if window == "week" and rank <= 15:
        return "trend"
    if window in ("year", "all") or (window == "month" and rank <= 10):
        return "proven"
    return "experiment"


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def used_films():
    """Films we already made, so leads on them sink unless they are very strong."""
    used = set()
    p = ROOT / "content.csv"
    if p.exists():
        with p.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                used.add(norm(r.get("movie")))
    return used


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--windows", default=",".join(WINDOWS))
    ap.add_argument("--subs", default=",".join(SUBS))
    ap.add_argument("--refresh", action="store_true", help="ignore the 6-hour cache")
    args = ap.parse_args()
    windows = [w.strip() for w in args.windows.split(",") if w.strip()]
    subs = [s.strip() for s in args.subs.split(",") if s.strip()]

    used = used_films()
    leads, seen = [], {}
    for sub in subs:
        kind = SUBS.get(sub, "fact")
        for window in windows:
            try:
                posts = parse(fetch(sub, window, refresh=args.refresh))
            except Exception as exc:  # one blocked feed must not stop the rest
                print(f"  {sub}/{window}: failed ({exc})")
                continue
            print(f"  {sub}/{window}: {len(posts)} posts", flush=True)
            for p in posts:
                key = p["link"]
                if key in seen:  # same post in several windows: keep the strongest signal
                    seen[key]["windows"] += f",{window}"
                    continue
                film, year = film_of(p["title"])
                lead = {
                    "subreddit": sub, "kind": kind, "windows": window, "rank": p["rank"],
                    "slot_hint": slot_hint(window, p["rank"], kind),
                    "series": "" if kind in ("joke", "news") else series_of(p["title"], kind),
                    "film": film, "year": year,
                    "already_made_film": "yes" if film and norm(film) in used else "",
                    "title": p["title"], "link": p["link"], "posted": p["published"],
                    "thumbnail": p["thumbnail"],
                    "status": "idea only (satire)" if kind == "joke" else "lead: needs 2 independent sources",
                }
                seen[key] = lead
                leads.append(lead)

    order = {"proven": 0, "trend": 1, "experiment": 2, "context": 3, "idea only": 4}
    leads.sort(key=lambda r: (order.get(r["slot_hint"], 9), r["already_made_film"] == "yes", r["rank"]))

    OUT_DIR.mkdir(exist_ok=True)
    csv_path = OUT_DIR / "reddit_leads.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(leads[0].keys()) if leads else ["title"])
        w.writeheader()
        w.writerows(leads)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = [f"# Reddit leads ({stamp})", "",
          "Leads, not facts: each needs two independent sources before it is written up.",
          "r/shittymoviedetails is satire: angles and humour only.", ""]
    for hint in ("proven", "trend", "experiment", "idea only"):
        rows = [r for r in leads if r["slot_hint"] == hint and r["already_made_film"] != "yes"][:25]
        if not rows:
            continue
        md += [f"## {hint.title()} ({len(rows)} shown)", "",
               "| # | Sub / window | Series | Film | Post |", "|---|---|---|---|---|"]
        for r in rows:
            title = r["title"].replace("|", "/")[:140]
            film = f"{r['film']} ({r['year']})" if r["film"] else ""
            md.append(f"| {r['rank']} | {r['subreddit']} / {r['windows']} | {r['series']} | {film} | [{title}]({r['link']}) |")
        md.append("")
    md_path = OUT_DIR / "reddit_leads.md"
    md_path.write_text("\n".join(md), encoding="utf-8")
    counts = {h: sum(1 for r in leads if r["slot_hint"] == h) for h in order}
    print(f"\n{len(leads)} leads -> {csv_path}\n" + json.dumps(counts))
    print(f"Report: {md_path}")


if __name__ == "__main__":
    main()
