"""Trend finder: which films US viewers are paying attention to right now, from free,
official, fast data (no login, no keys):

1. Wikipedia US page views (Wikimedia's top-per-country list): films Americans looked up
   in the last few days, with a spike ratio against their usual level. A classic film
   spiking (a TV airing, an anniversary, a sequel trailer) is the best trend slot: the
   audience is primed and there are years of verified facts and official clips.
2. Release anniversaries (Wikidata): famous US films whose release anniversary falls in
   the next days ("30 years ago this week").

Writes research/trend_leads.csv and research/trend_leads.md.

  py trend_miner.py               # last 3 days of US views + anniversaries in the next 8 days
  py trend_miner.py --days 7
"""
import argparse
import csv
import json
import time
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT_DIR = ROOT / "research"
UA = {"User-Agent": "moviefacts-research/0.2 (personal research script)"}
WM = "https://wikimedia.org/api/rest_v1/metrics/pageviews"
NOT_FILMS = ("actor", "actress", "director", "filmmaker", "producer", "series", "franchise",
             "list of", "television", "tv ", "soundtrack", "novel", "video game", "comedian", "singer")


def get_json(url, timeout=30):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))  # Wikimedia asks clients to slow down: back off


def us_top(day):
    d = day.strftime("%Y/%m/%d")
    try:
        data = get_json(f"{WM}/top-per-country/US/all-access/{d}")
    except Exception as exc:
        print(f"  US top list for {day}: not available yet ({exc})")
        return {}
    views = {}
    for a in data["items"][0]["articles"]:
        t = a["article"]
        if ":" in t or t == "Main_Page":
            continue
        views[t] = a.get("views_ceil", 0)
    return views


def descriptions(titles):
    out = {}
    titles = list(titles)
    for i in range(0, len(titles), 50):
        q = urllib.parse.urlencode({"action": "query", "format": "json", "prop": "description",
                                    "titles": "|".join(titles[i:i + 50]), "formatversion": 2,
                                    "redirects": 1})
        data = get_json("https://en.wikipedia.org/w/api.php?" + q)
        norm = {n["to"]: n["from"] for n in data["query"].get("normalized", [])}
        for p in data["query"]["pages"]:
            key = norm.get(p["title"], p["title"]).replace(" ", "_")
            out[key] = p.get("description", "")
        time.sleep(0.3)
    return out


def is_film(desc):
    d = desc.lower()
    return "film" in d and not any(w in d for w in NOT_FILMS)


def baseline(title, end, days=30):
    """Average daily US+world views over the month before the window (spike reference)."""
    start = end - timedelta(days=days)
    url = (f"{WM}/per-article/en.wikipedia/all-access/user/{urllib.parse.quote(title, safe='')}/daily/"
           f"{start:%Y%m%d}/{end:%Y%m%d}")
    try:
        items = get_json(url)["items"]
    except Exception:
        return None, None
    vals = [i["views"] for i in items]
    if len(vals) < 10:
        return None, None
    recent, before = vals[-3:], vals[:-3]
    return sum(recent) / len(recent), sum(before) / max(1, len(before))


def wiki_trends(days):
    today = datetime.now(timezone.utc).date()
    totals = {}
    for k in range(1, days + 1):
        for t, v in us_top(today - timedelta(days=k)).items():
            totals[t] = totals.get(t, 0) + v
        time.sleep(0.3)
    if not totals:
        return []
    ranked = sorted(totals, key=totals.get, reverse=True)[:400]
    desc = descriptions(ranked)
    films = [t for t in ranked if is_film(desc.get(t, ""))]
    leads = []
    for t in films[:40]:
        recent, before = baseline(t, today - timedelta(days=1))
        spike = round(recent / before, 1) if recent and before else None
        d = desc.get(t, "")
        m = re.search(r"\b(?:19|20)\d{2}\b", d) or re.search(r"\((?:19|20)\d{2} film\)", t.replace("_", " "))
        year = re.search(r"(?:19|20)\d{2}", m.group(0)).group(0) if m else ""
        age = (today.year - int(year)) if year else None
        if "upcoming" in d.lower():
            age = -1
        leads.append({
            "source": "wikipedia_us", "film": t.replace("_", " "), "year": year,
            "description": d, "us_views": totals[t], "spike": spike,
            # Released films with history = facts and clips exist; unreleased ones are
            # trend context only (pre-release "facts" are rumours).
            "kind": ("classic" if age is not None and age >= 3
                     else "new release" if age is not None and age >= 0
                     else "upcoming" if age == -1 else "unknown"),
            "link": f"https://en.wikipedia.org/wiki/{t}",
        })
        time.sleep(1.0)
    return leads


def anniversaries(days_ahead=8, min_links=60):
    today = datetime.now(timezone.utc).date()
    pairs = [(today + timedelta(days=i)) for i in range(days_ahead)]
    cond = " || ".join(f"(MONTH(?date) = {d.month} && DAY(?date) = {d.day})" for d in pairs)
    q = f"""SELECT ?film ?label (MIN(?date) AS ?first) (MAX(?links) AS ?l) WHERE {{
      ?film wdt:P31 wd:Q11424; wdt:P577 ?date; wikibase:sitelinks ?links; wdt:P495 wd:Q30.
      FILTER(?links > {min_links})
      FILTER({cond})
      ?film rdfs:label ?label. FILTER(LANG(?label) = "en")
    }} GROUP BY ?film ?label ORDER BY DESC(?l) LIMIT 40"""
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q, "format": "json"})
    try:
        rows = get_json(url, timeout=90)["results"]["bindings"]
    except Exception as exc:
        print(f"  anniversaries: failed ({exc})")
        return []
    leads = []
    for b in rows:
        if re.fullmatch(r"Q\d+", b["label"]["value"]):
            continue  # no English title on Wikidata
        first = b["first"]["value"][:10]
        y = int(first[:4])
        years = today.year - y
        if years <= 0:
            continue
        round_year = years % 5 == 0
        leads.append({
            "source": "anniversary", "film": b["label"]["value"], "year": str(y),
            "description": f"released {first}; {years} years" + (" (round number)" if round_year else ""),
            "us_views": "", "spike": "", "kind": "anniversary" + (" round" if round_year else ""),
            "link": b["film"]["value"],
        })
    leads.sort(key=lambda r: ("round" not in r["kind"],))
    return leads


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3, help="days of US page views to add up")
    ap.add_argument("--ahead", type=int, default=8, help="anniversary window in days")
    args = ap.parse_args()

    t0 = time.time()
    wiki = wiki_trends(args.days)
    print(f"  Wikipedia US: {len(wiki)} films")
    anni = anniversaries(args.ahead)
    print(f"  anniversaries: {len(anni)} films")
    leads = wiki + anni

    OUT_DIR.mkdir(exist_ok=True)
    fields = ["source", "film", "year", "kind", "spike", "us_views", "description", "link"]
    with (OUT_DIR / "trend_leads.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in fields} for r in leads)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = [f"# Trend leads ({stamp})", "",
          "What US viewers are looking up now, and famous US films with an anniversary this week.", "",
          "## Spiking in the US (Wikipedia, last few days)", "",
          "| Film | Kind | Spike vs usual | US views | Description |", "|---|---|---|---|---|"]
    for r in sorted(wiki, key=lambda r: -(r["spike"] or 0)):
        md.append(f"| [{r['film']}]({r['link']}) | {r['kind']} | {r['spike'] or '?'}x | {r['us_views']:,} | {r['description']} |")
    md += ["", "## Release anniversaries this week (US films)", "", "| Film | Year | Note |", "|---|---|---|"]
    for r in anni:
        md.append(f"| {r['film']} | {r['year']} | {r['description']} |")
    (OUT_DIR / "trend_leads.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{len(leads)} trend leads in {time.time() - t0:.0f}s -> research/trend_leads.md")


if __name__ == "__main__":
    main()
