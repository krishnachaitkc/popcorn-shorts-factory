# -*- coding: utf-8 -*-
"""Channel scout: new movie-fact Shorts channels worth watching, found for free every week.

    py channel_scout.py                 # search, check the candidates, write the report; change nothing
    py channel_scout.py --apply         # also add the channels that qualify to the watch list

The watched channels (config competitors.movie_facts) feed hit_miner.py and rising_now.py. This finds
new ones the way a person would, with no API quota: YouTube searches for the kinds of titles our niche
uses (config scout.queries, through yt-dlp), keeping only Shorts (3 minutes or less), then a look at each
new channel's latest Shorts. Besides the fixed searches, the titles of our competitors' best hits
(research/hits.csv) are searched too: whoever else makes those Shorts is the competition we want.
Studio, trailer and official clip channels are clip SOURCES, not competitors, and are left out.

  * usual views: the median of its Shorts, leaving out the newest 10 that are still gaining views,
  * how much of it is our niche: the share of its titles that are a kind of moment our competitors'
    hits are made of (improvised, not ready, hidden detail, kept in, plot hole... hit_miner.KINDS),
  * enough of a record: at least `min_shorts` Shorts.

A channel joins the watch list when its usual views are at least `min_median_views`, at least
`min_movie_share` of its titles are about movies, and it isn't already watched or turned down in the
last `recheck_days`. At most `max_new_per_week` join per run, best first; the rest wait. Every decision
is kept in research/scout/state.json, so a channel is not checked again every week.

Writes research/scout/<date>.md and .json. vidIQ's deeper pass (similar channels, breakouts on channels
we don't watch) is vidiq_sweep.py.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

SCOUT = ROOT / "research" / "scout"
CONFIG = ROOT / "config.json"
SKIP_NEWEST = 10
MAX_SHORT_SECONDS = 180
MOVIE_WORDS = re.compile(
    r"\((?:19|20)\d\d\)|\b(?:movie|movies|film|films|scene|scenes|actor|actress|actors|director|cast|"
    r"behind the scenes|on set|improvis\w*|hidden detail|easter egg|deleted scene|plot hole|"
    r"marvel|dc|pixar|disney|netflix|hollywood|cinema|blockbuster|sequel|prequel|trilogy)\b", re.I)


OFFICIAL = re.compile(r"\b(official|pictures|studios?|trailers?|entertainment|netflix|hbo|disney|pixar|"
                      r"marvel|paramount|universal|warner|sony|lionsgate|a24|peacock|prime video|movieclips|"
                      r"rotten tomatoes|fandango|imdb|ign)\b", re.I)


def niche_share(titles):
    """Share of titles that are a kind of moment our niche's hits are made of (hit_miner.KINDS)."""
    import hit_miner
    if not titles:
        return 0.0
    return round(sum(1 for t in titles if hit_miner.kinds_of(t) != ["other"]) / len(titles), 2)


def hit_queries(n):
    """Search lines from the titles of our competitors' biggest hits (research/hits.csv)."""
    import csv
    path = ROOT / "research" / "hits.csv"
    if not path.exists() or n <= 0:
        return []
    with path.open(newline="", encoding="utf-8") as f:
        rows = sorted(csv.DictReader(f), key=lambda r: -float(r.get("x_median") or 0))
    out = []
    for r in rows:
        title = re.sub(r"#\w+|[^\w\s'():|-]", " ", r.get("title", ""))
        words = title.replace("|", " ").split()[:9]
        if len(words) >= 4:
            out.append(" ".join(words) + " #shorts")
        if len(out) == n:
            break
    return out


def cfg():
    s = pl.CFG.get("scout", {})
    return {"queries": s.get("queries") or ["movie facts shorts"],
            "per_query": int(s.get("per_query", 40)),
            "examine": int(s.get("examine", 12)),
            "list_limit": int(s.get("list_limit", 60)),
            "min_shorts": int(s.get("min_shorts", 30)),
            "min_median_views": int(s.get("min_median_views", 20000)),
            "min_movie_share": float(s.get("min_movie_share", 0.5)),
            "max_new_per_week": int(s.get("max_new_per_week", 2)),
            "recheck_days": int(s.get("recheck_days", 30)),
            "hit_queries": int(s.get("hit_queries", 8))}


def ytdlp(args, timeout=120):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(["yt-dlp", "--no-warnings", "--encoding", "utf-8", *args], env=env, capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    return run.stdout.splitlines()


# ---------------------------------------------------------------- the two reads (swappable in tests)

def search(query, n):
    """Shorts from one YouTube search: [{id, channel, channel_id, handle, verified, seconds, views, title}]."""
    out = []
    for line in ytdlp(["--flat-playlist", "--print",
                       "%(id)s\t%(channel)s\t%(channel_id)s\t%(uploader_id)s\t%(channel_is_verified)s\t"
                       "%(duration)s\t%(view_count)s\t%(title)s", f"ytsearch{n}:{query}"]):
        p = line.split("\t", 7)
        if len(p) < 8 or not p[2].startswith("UC"):
            continue
        try:
            seconds = float(p[5])
        except ValueError:
            continue
        if seconds > MAX_SHORT_SECONDS:
            continue                                   # long videos are another format
        out.append({"id": p[0], "channel": p[1], "channel_id": p[2],
                    "handle": p[3].lstrip("@") if p[3] not in ("NA", "") else "",
                    "verified": p[4] == "True", "seconds": seconds,
                    "views": int(p[6]) if p[6].isdigit() else 0, "title": p[7]})
    return out


HANDLES = {}                                             # channel id -> @handle seen while listing


def channel_shorts(channel_id, limit):
    """(views, title) of a channel's latest Shorts, newest first (also notes the channel's @handle)."""
    out = []
    for line in ytdlp(["--flat-playlist", "--playlist-end", str(limit), "--print",
                       "%(view_count)s\t%(playlist_uploader_id)s\t%(title)s",
                       f"https://www.youtube.com/channel/{channel_id}/shorts"]):
        views, _, rest = line.partition("\t")
        handle, _, title = rest.partition("\t")
        if handle.startswith("@"):
            HANDLES[channel_id] = handle[1:]
        if views.isdigit():
            out.append((int(views), title))
    return out


# ---------------------------------------------------------------- the judgement

def vidiq_candidates():
    """Similar channels vidiq_sweep.py found (research/scout/vidiq_candidates.json), as scout candidates."""
    path = SCOUT / "vidiq_candidates.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for c in data.get("channels") or []:
        cid = str(c.get("channel_id") or "")
        if cid.startswith("UC"):
            out.append({"channel_id": cid, "channel": c.get("title", ""), "handle": str(c.get("handle") or "").lstrip("@"),
                        "verified": False, "seen": 0, "views_seen": 0, "examples": [], "from": "vidiq"})
    return out


def watched_handles():
    return {h.lower().lstrip("@") for h in pl.CFG.get("competitors", {}).get("movie_facts", [])}


def candidates(hits, skip):
    """Channels from the search hits, most seen first, leaving out `skip` (handles and ids, lower case)."""
    by = {}
    for h in hits:
        if h["channel_id"].lower() in skip or (h["handle"] and h["handle"].lower() in skip):
            continue
        c = by.setdefault(h["channel_id"], {"channel_id": h["channel_id"], "channel": h["channel"],
                                            "handle": h["handle"], "verified": h["verified"],
                                            "seen": 0, "views_seen": 0, "examples": []})
        c["seen"] += 1
        c["views_seen"] += h["views"]
        if len(c["examples"]) < 3:
            c["examples"].append(h["title"])
    return sorted(by.values(), key=lambda c: (-c["seen"], -c["views_seen"]))


def judge(channel, shorts, rules):
    """Fill in the channel's usual views and movie share, and say whether it qualifies, and why not."""
    older = [v for v, _ in shorts[SKIP_NEWEST:]] or [v for v, _ in shorts]
    titles = [t for _, t in shorts]
    channel["shorts"] = len(shorts)
    channel["median_views"] = int(statistics.median(older)) if older else 0
    channel["movie_share"] = niche_share(titles)
    why = []
    if OFFICIAL.search(channel.get("channel", "")) or OFFICIAL.search(channel.get("handle", "")):
        why.append("a studio / trailer / official clip channel (a clip source, not a competitor)")
    if not channel["handle"]:
        why.append("no @handle to follow")
    if channel["shorts"] < rules["min_shorts"]:
        why.append(f"only {channel['shorts']} Shorts")
    if channel["median_views"] < rules["min_median_views"]:
        why.append(f"usual views {channel['median_views']:,} < {rules['min_median_views']:,}")
    if channel["movie_share"] < rules["min_movie_share"]:
        why.append(f"only {channel['movie_share']:.0%} of titles are our kind of moment")
    channel["qualifies"] = not why
    channel["why_not"] = why
    return channel


def load_state():
    try:
        data = json.loads((SCOUT / "state.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def recently_seen(state, today, days):
    """Ids and handles decided in the last `days` days (added channels are always skipped)."""
    out = set()
    for cid, row in (state.get("channels") or {}).items():
        if not isinstance(row, dict):
            continue
        try:
            when = date.fromisoformat(str(row.get("at", ""))[:10])
        except ValueError:
            when = None
        if row.get("decision") == "qualifies":
            continue                                     # waiting in line: judged again, added when its turn comes
        if row.get("decision") == "added" or (when and (today - when).days < days):
            out.add(cid.lower())
            if row.get("handle"):
                out.add(str(row["handle"]).lower())
    return out


def add_handles(handles):
    """Append handles to config competitors.movie_facts, editing only that list (bytes kept intact)."""
    if not handles:
        return []
    raw = CONFIG.read_bytes()
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    text = raw[len(bom):].decode("utf-8")
    m = re.search(r'("movie_facts"\s*:\s*\[)(.*?)(\])', text, re.S)
    if not m:
        raise pl.CardError("config.json has no competitors.movie_facts list")
    current = json.loads("[" + m.group(2) + "]")
    new = [h for h in handles if h.lower() not in {c.lower() for c in current}]
    if not new:
        return []
    inner = m.group(2).rstrip()
    sep = "," if inner.strip() else ""
    nl = "\r\n" if "\r\n" in text else "\n"
    indent = re.search(r"\n([ \t]*)\S", m.group(2))
    pad = indent.group(1) if indent else "    "
    addition = "".join(f"{sep if i == 0 else ','}{nl}{pad}{json.dumps(h)}" for i, h in enumerate(new))
    tail = m.group(2)[len(inner):]
    new_text = text[:m.start(2)] + inner + addition + tail + text[m.end(2):]
    json.loads(new_text)                                 # never write a broken config
    pl._write_atomic(CONFIG, bom + new_text.encode("utf-8"))
    pl.CFG.setdefault("competitors", {}).setdefault("movie_facts", []).extend(new)
    return new


# ---------------------------------------------------------------- the run

def scout(today=None, apply=False, search_fn=None, shorts_fn=None):
    today = today or pl.us_today()
    rules = cfg()
    search_fn, shorts_fn = search_fn or search, shorts_fn or channel_shorts
    state = load_state()
    skip = watched_handles() | recently_seen(state, today, rules["recheck_days"])
    queries = list(rules["queries"]) + hit_queries(rules["hit_queries"])
    hits = [h for q in queries for h in search_fn(q, rules["per_query"])]
    pool = candidates(hits, skip)
    known = {c["channel_id"] for c in pool}
    for cid, row in (state.get("channels") or {}).items():   # qualified earlier, still waiting for a slot
        if isinstance(row, dict) and row.get("decision") == "qualifies" and cid not in known:
            pool.insert(0, {"channel_id": cid, "channel": row.get("channel", ""), "handle": row.get("handle", ""),
                            "verified": False, "seen": 0, "views_seen": 0, "examples": [], "from": "waiting"})
            known.add(cid)
    for v in vidiq_candidates():                         # vidIQ's similar channels, judged the same way
        if v["channel_id"] not in known and v["channel_id"].lower() not in skip and                 (not v["handle"] or v["handle"].lower() not in skip):
            pool.insert(0, v)
            known.add(v["channel_id"])
    examined = []
    for c in pool[:rules["examine"]]:
        shorts = shorts_fn(c["channel_id"], rules["list_limit"])
        if not c["handle"] and HANDLES.get(c["channel_id"]):
            c["handle"] = HANDLES[c["channel_id"]]       # vidIQ sometimes gives no @handle
        if c["handle"] and c["handle"].lower() in skip:
            continue                                     # already watched
        examined.append(judge(c, shorts, rules))
    # Best first: usual views weighted by how much of the channel is our kind of moment.
    qualified = sorted((c for c in examined if c["qualifies"]), key=lambda c: -c["median_views"] * c["movie_share"])
    chosen = qualified[:rules["max_new_per_week"]]
    added = []
    if apply and chosen:
        added = add_handles([c["handle"] for c in chosen])
    channels = state.setdefault("channels", {})
    for c in examined:
        decision = ("added" if c["handle"] in added else
                    "qualifies" if c["qualifies"] else "turned down")
        channels[c["channel_id"]] = {"handle": c["handle"], "channel": c["channel"], "decision": decision,
                                     "median_views": c["median_views"], "movie_share": c["movie_share"],
                                     "why_not": c["why_not"], "at": today.isoformat()}
    report = {"date": today.isoformat(), "searched": len(hits), "queries": queries, "candidates": len(pool),
              "examined": examined, "qualified": [c["handle"] for c in qualified],
              "added": added, "applied": bool(apply), "rules": rules}
    SCOUT.mkdir(parents=True, exist_ok=True)
    pl._write_atomic(SCOUT / "state.json", (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    (SCOUT / f"{today.isoformat()}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (SCOUT / f"{today.isoformat()}.md").write_text(render(report), encoding="utf-8")
    return report


def render(r):
    lines = [f"# Channel scout: {r['date']}", "",
             f"{r['searched']} Shorts from {len(r['queries'])} searches, {r['candidates']} new channel(s), "
             f"{len(r['examined'])} checked. A channel joins at {r['rules']['min_median_views']:,}+ usual views, "
             f"{r['rules']['min_movie_share']:.0%}+ titles of our kind of moment and {r['rules']['min_shorts']}+ Shorts.", ""]
    if r["added"]:
        lines += [f"**Added to the watch list:** {', '.join('@' + h for h in r['added'])}", ""]
    elif r["qualified"]:
        lines += [f"**Qualify (not added: run with --apply):** {', '.join('@' + h for h in r['qualified'])}", ""]
    lines += ["| Channel | Usual views | Our kind of moment | Shorts | Verdict |", "|---|---|---|---|---|"]
    for c in r["examined"]:
        verdict = "qualifies" if c["qualifies"] else "; ".join(c["why_not"])
        name = f"@{c['handle']}" if c["handle"] else c["channel"]
        lines.append(f"| {name} | {c['median_views']:,} | {c['movie_share']:.0%} | {c['shorts']} | {verdict} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="add the channels that qualify to the watch list")
    args = ap.parse_args(argv)
    try:
        r = scout(apply=args.apply)
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    for c in r["examined"]:
        mark = "QUALIFIES" if c["qualifies"] else "         "
        name = f"@{c['handle']}" if c["handle"] else c["channel"]
        print(f"  {mark} {name[:28]:<28} usual {c['median_views']:>9,}  niche {c['movie_share']:>4.0%}  "
              f"{c['shorts']:>3} Shorts  {'; '.join(c['why_not'])}"[:220])
    print(("Added: " + ", ".join(r["added"])) if r["added"] else
          (f"{len(r['qualified'])} qualify; run with --apply to add them" if r["qualified"] else "No new channel qualifies."))
    print(f"Report: {SCOUT / (r['date'] + '.md')}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
