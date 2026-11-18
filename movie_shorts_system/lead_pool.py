"""One ranked idea pool from every source, plus a suggested daily slate.

Sources (each written by its own miner; any can be missing or stale and the rest still work):
  research/hits.csv          hit_miner.py     competitor Shorts and how far they beat their channel median
  research/reddit_leads.csv  reddit_miner.py  top posts on r/MovieDetails, r/Moviesinthemaking, ...
  research/trend_leads.csv   trend_miner.py   films US viewers are looking up now + anniversaries
  research/rising_leads.csv  rising_now.py    competitor Shorts breaking out right now (up to 7 days old)
  (vidIQ Instagram/TikTok outliers can be added later as one more CSV in the same shape.)

How a lead is scored (0-100), and why this is strategic rather than random:
  1. Demand: how strong its own signal is (a 50x competitor hit beats a 3x one; a top post of
     all time beats a top post of the week).
  2. Convergence: the same film showing up in several independent sources (a competitor hit
     AND a Wikipedia spike AND a Reddit detail) is the strongest sign of all, so the film's
     other signals add a bonus.
  3. Source weight (config lead_sources): how well each source's ideas actually performed for
     us. The Friday review raises or lowers these, so the pool learns which sources pay off.
  4. Freshness: a film we covered in the last 14 days sinks (never removed).
Virality decides; the series and callouts never filter anything out.

  py lead_pool.py            # writes research/lead_pool.csv and research/lead_pool.md
"""
import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RES = ROOT / "research"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))

KIND_SERIES = {
    "unscripted / improvised": "unscripted", "actor not ready / broke character": "real_reaction",
    "on-set accident kept": "they_kept_it", "it was real": "how_they_did_it",
    "injury / danger": "they_kept_it", "hidden detail / meaning": "hidden_detail",
    "continuity goof": "they_kept_it", "plot hole / logic": "movie_logic",
    "character smart or dumb": "movie_logic", "casting / age / almost": "almost_cast",
}
# Which kind names the series when a title matches several ("X was NOT ready for Y's improvised
# line" is about X's reaction). Broad kinds come last. Only a hint: the Writer has the final say.
SERIES_PRIORITY = [
    "actor not ready / broke character", "on-set accident kept", "continuity goof",
    "unscripted / improvised", "plot hole / logic", "character smart or dumb",
    "casting / age / almost", "injury / danger", "it was real", "hidden detail / meaning",
]
FILM_IN_TITLE = [
    re.compile(r"[\"'“‘]([^\"'”’]{2,60})[\"'”’]\s*\((\d{4})\)"),
    re.compile(r"\b[Ii]n\s+(?:the\s+)?([A-Z0-9][^,()]{1,60}?)\s*\((\d{4})\)"),
    re.compile(r"([A-Z0-9][A-Za-z0-9:'&\-. ]{1,60}?)\s*\((\d{4})\)"),
]


def norm(s):
    s = re.sub(r"\((?:19|20)\d{2}(?: film)?\)|\(film\)", "", (s or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


PLAIN_WORDS = {"bond", "alien", "furious", "creed", "scream", "frozen", "halloween", "joker", "rocky", "wicked",
               "titanic", "predator", "avatar", "inside out", "the flash", "thor", "hulk", "dune"}


def big_bonus(film, idea="", cfg=None):
    """The owner's lean toward films people already want (2026-11-19): config big_films.bonus when the film's
    name holds one of big_films.names as whole words ("Spider-Man: No Way Home" holds "Spider-Man"). A lead with
    no film is matched on its idea text, but only on names that are not also everyday words ("he was furious")."""
    cfg = CFG.get("big_films", {}) if cfg is None else cfg
    names = [n for n in (norm(x) for x in cfg.get("names", [])) if n]
    if norm(film):
        key = f" {norm(film)} "
    else:
        key, names = f" {norm(idea)} ", [n for n in names if n not in PLAIN_WORDS]
    if not key.strip():
        return 0.0
    return float(cfg.get("bonus", 0) or 0) if any(f" {n} " in key for n in names) else 0.0


def film_from_title(title):
    for rx in FILM_IN_TITLE:
        m = rx.search(title or "")
        if m:
            return m.group(1).strip(" .:-"), m.group(2)
    return "", ""


def read(name):
    p = RES / name
    if not p.exists():
        return [], None
    with p.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    age_h = (datetime.now().timestamp() - p.stat().st_mtime) / 3600
    return rows, age_h


def leads_from_hits(rows):
    out = []
    for r in rows:
        x = float(r.get("x_median") or 0)
        if x < 2:
            continue
        film = r.get("film", "")
        year = ""
        m = re.match(r"(.+?)\s*\((\d{4})\)$", film)
        if m:
            film, year = m.group(1), m.group(2)
        if not film:
            film, year = film_from_title(r.get("title"))
        kinds = [k.strip() for k in (r.get("kinds") or "").split(";")]
        series = next((KIND_SERIES[k] for k in SERIES_PRIORITY if k in kinds), "")
        out.append({
            "source": "competitor_hit", "film": film, "year": year,
            "demand": 20 * math.log2(1 + x),     # 3x -> 40, 10x -> 69, 30x -> 99, 200x -> 153
            "slot": "proven", "series": series,
            "evidence": f"{r.get('channel')}: {int(float(r.get('views') or 0)):,} views, {x:g}x its median",
            "idea": r.get("title", ""), "link": r.get("url", ""), "x_median": x,
        })
    return out


def leads_from_rising(rows):
    """Competitor Shorts breaking out right now (rising_now.py): a trend lead, ranked like a hit
    plus a bonus while it is under 3 days old. The hot lane may use one the same day."""
    out = []
    for r in rows:
        x = float(r.get("x_median") or 0)
        age = float(r.get("age_days") or 0)
        film, year = r.get("film", ""), ""
        m = re.match(r"(.+?)\s*\((\d{4})\)$", film)
        if m:
            film, year = m.group(1), m.group(2)
        if not film:
            film, year = film_from_title(r.get("title"))
        kinds = [k.strip() for k in (r.get("kinds") or "").split(";")]
        gain = f", still +{int(float(r['gain_per_day'])):,}/day" if r.get("gain_per_day") not in (None, "") else ""
        out.append({
            "source": "competitor_rising", "film": film, "year": year,
            "demand": 20 * math.log2(1 + x) + (10 if age <= 3 else 0),
            "slot": "trend", "series": next((KIND_SERIES[k] for k in SERIES_PRIORITY if k in kinds), ""),
            "evidence": f"{r.get('channel')}: {int(float(r.get('views') or 0)):,} views in {age:g} days, "
                        f"{x:g}x its median{gain}",
            "idea": r.get("title", ""), "link": r.get("url", ""), "x_median": x,
        })
    return out


def leads_from_vidiq(rows):
    """Breakouts vidIQ found on channels we may not watch (vidiq_sweep.py). Under 7 days old: a trend
    (still rising); older with a breakout score of 3x or more: proven; the rest: an experiment."""
    out = []
    for r in rows:
        x = float(r.get("x_median") or 0)
        age = float(r["age_days"]) if str(r.get("age_days", "")).strip() not in ("", "None") else 99
        film, year = r.get("film", ""), ""
        m = re.match(r"(.+?)\s*\((\d{4})\)$", film)
        if m:
            film, year = m.group(1), m.group(2)
        if not film:
            film, year = film_from_title(r.get("title"))
        kinds = [k.strip() for k in (r.get("kinds") or "").split(";")]
        slot = "trend" if age <= 7 else ("proven" if x >= 3 else "experiment")
        out.append({
            "source": "vidiq_outlier", "film": film, "year": year,
            "demand": 20 * math.log2(1 + max(x, 1)) + (10 if age <= 3 else 0),
            "slot": slot, "series": next((KIND_SERIES[k] for k in SERIES_PRIORITY if k in kinds), ""),
            "evidence": f"vidIQ: {r.get('channel')}: {int(float(r.get('views') or 0)):,} views"
                        + (f", {x:g}x its channel's usual" if x else "") + (f", {age:g} days old" if age < 99 else ""),
            "idea": r.get("title", ""), "link": r.get("url", ""), "x_median": x or None,
        })
    return out


def leads_from_reddit(rows):
    out = []
    for r in rows:
        if r.get("kind") == "joke":
            continue  # satire: angles only, never a fact lead
        rank = int(r.get("rank") or 50)
        windows = r.get("windows", "")
        base = 90 if ("all" in windows or "year" in windows) else 75 if "month" in windows else 70
        out.append({
            "source": f"reddit:{r.get('subreddit')}", "film": r.get("film", ""), "year": r.get("year", ""),
            "demand": max(20, base - 2.5 * (rank - 1)),
            # Crowd-proven on Reddit (top of the year / all time) = proven; anything else is a
            # fresh idea nobody has made into a Short yet = experiment. Trends come from what
            # US viewers are looking up now (trend_miner), not from Reddit.
            "slot": "proven" if ("all" in windows or "year" in windows) else "experiment",
            "series": r.get("series", ""),
            "evidence": f"r/{r.get('subreddit')} top of {windows}, #{rank}",
            "idea": r.get("title", ""), "link": r.get("link", ""),
        })
    return out


def leads_from_trends(rows):
    out = []
    for r in rows:
        kind = r.get("kind", "")
        if r.get("source") == "anniversary":
            demand, slot = (70 if "round" in kind else 45), "trend"
            ev = f"anniversary: {r.get('description')}"
        else:
            spike = float(r.get("spike") or 1)
            views = float(r.get("us_views") or 0)
            demand = min(100, 40 + 12 * math.log2(max(1, spike)) + 6 * math.log10(max(1, views / 1000)))
            # Upcoming films: attention is real but there are no verified production facts or
            # official scenes yet, so they only add heat to a film, never stand alone.
            slot = "trend" if kind in ("classic", "new release") else "context"
            ev = f"Wikipedia US: {int(views):,} views, {spike:g}x usual ({kind})"
        out.append({
            "source": r.get("source"), "film": r.get("film", ""), "year": r.get("year", ""),
            "demand": demand, "slot": slot, "series": "",
            "evidence": ev, "idea": "", "link": r.get("link", ""),
        })
    return out


def recent_films(days=14):
    """Films with a job card from `days` ago on (planned, made or live; spares count too).
    Rejected cards don't count: a film whose video was dropped can come back."""
    cut = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    films = set()
    try:
        import pipeline
        for c in pipeline.all_cards():
            if c["status"] != pipeline.REJECTED and (c["content"].get("date") or "9999-99-99") >= cut:
                films.add(norm(c["content"].get("movie")))
    except Exception as e:                       # the pool still works without the cards
        print(f"  (job cards not read: {e})")
    p = ROOT / "content.csv"
    if p.exists():
        with p.open(encoding="utf-8", newline="") as f:
            films |= {norm(r.get("movie")) for r in csv.DictReader(f) if (r.get("date") or "") >= cut}
    return films - {""}


def main():
    weights = {k: v for k, v in CFG.get("lead_sources", {}).items() if not k.startswith("_")}
    hits, h_age = read("hits.csv")
    reddit, r_age = read("reddit_leads.csv")
    trends, t_age = read("trend_leads.csv")
    rising, ri_age = read("rising_leads.csv")
    vidiq, vq_age = read("vidiq_leads.csv")
    rising_leads = leads_from_rising(rising)
    rising_links = {l["link"] for l in rising_leads}
    # A Short in both lists counts once, as rising: it is still climbing.
    vidiq_leads = [l for l in leads_from_vidiq(vidiq) if l["link"] not in rising_links]
    leads = ([l for l in leads_from_hits(hits) if l["link"] not in rising_links] + rising_leads + vidiq_leads
             + leads_from_reddit(reddit) + leads_from_trends(trends))
    status = {"competitor hits": h_age, "rising now": ri_age, "vidiq": vq_age, "reddit": r_age, "trends": t_age}

    # Convergence: every film's signals by source family.
    by_film = defaultdict(lambda: defaultdict(float))
    for l in leads:
        if l["film"]:
            fam = l["source"].split(":")[0]
            key = norm(l["film"])
            by_film[key][fam] = max(by_film[key][fam], l["demand"])
    recent = recent_films()

    for l in leads:
        fam = l["source"].split(":")[0]
        w = float(weights.get(fam, 1.0))
        key = norm(l["film"])
        others = [v for f, v in by_film.get(key, {}).items() if f != fam] if key else []
        bonus = min(30, 0.25 * sum(others))          # other sources agreeing on this film
        fresh = 0.5 if key and key in recent else 1.0
        l["sources_agreeing"] = 1 + len(others)
        l["score"] = round((l["demand"] * w + bonus + big_bonus(l["film"], l.get("idea", ""))) * fresh, 1)
        l["covered_recently"] = "yes" if fresh < 1 else ""

    leads.sort(key=lambda l: -l["score"])
    fields = ["score", "slot", "series", "film", "year", "sources_agreeing", "source", "evidence",
              "idea", "link", "covered_recently", "demand", "x_median"]
    with (RES / "lead_pool.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for l in leads:
            l["demand"] = round(l["demand"], 1)
            w.writerow(l)

    slate = suggest_slate(leads)
    write_report(leads, slate, status)
    print(f"{len(leads)} leads; slate: " + ", ".join(f"{s['slot']}={s['film'] or s['idea'][:30]}" for s in slate))


def per_day_target():
    """Videos a day the content mix is written for (8 since 2026-11-14)."""
    mix = CFG.get("content_mix", {})
    return sum(v for k, v in mix.items() if k in ("proven", "experiment", "trend")) or 8


def slate_mix(leads, per_day):
    """How many of each kind a day of `per_day` videos runs. Proven keeps its share (4 of 8); experiment + trend
    share the rest: 2+2 normally, one more trend when there are more strong rising trends than trend slots, all
    experiments without a real trend."""
    mix = {k: v for k, v in CFG.get("content_mix", {}).items() if k in ("proven", "experiment", "trend")}
    strong_trends = [l for l in leads if l["slot"] == "trend" and l["score"] >= 75 and l["film"]]
    want = dict(mix)
    if len({norm(l["film"]) for l in strong_trends}) > mix.get("trend", 0) and mix.get("experiment", 0) > 1:
        want["trend"], want["experiment"] = mix.get("trend", 0) + 1, mix["experiment"] - 1
    elif not [l for l in leads if l["slot"] == "trend" and l["film"]]:
        want["experiment"] += want.get("trend", 0)
        want["trend"] = 0
    total = sum(want.values()) or per_day
    scale = per_day / total
    return {k: round(v * scale) for k, v in want.items()}


def suggest_slate(leads, per_day=None, spares=2, want=None, kinds=("proven", "trend", "experiment")):
    """The day's mix (slate_mix), or `want`: what a day still lacks, from the planner. `kinds` limits the picks:
    proven and experiment picks are planned a day before the trends. One film per day; no more than 2 of one
    series."""
    per_day = per_day or per_day_target()
    want = slate_mix(leads, per_day) if want is None else want

    chosen, films, series_n = [], set(), defaultdict(int)

    def take(pool, n):
        for l in pool:
            if n <= 0:
                return
            key = norm(l["film"]) or l["idea"]
            if not key or key in films or (l["series"] and series_n[l["series"]] >= 2):
                continue
            chosen.append(l)
            films.add(key)
            if l["series"]:
                series_n[l["series"]] += 1
            n -= 1

    for slot in ("proven", "trend", "experiment"):
        if slot in kinds:
            take([l for l in leads if l["slot"] == slot], want.get(slot, 0))
    take([l for l in leads if l["slot"] in kinds], per_day + spares - len(chosen))
    return chosen


def write_report(leads, slate, status):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    md = [f"# Lead pool ({stamp})", ""]
    md.append("Source freshness: " + ", ".join(
        f"{k} {'missing' if v is None else f'{v:.0f}h old'}" for k, v in status.items()))
    per_day = per_day_target()
    md += ["", f"## Suggested slate ({per_day} + {max(0, len(slate) - per_day)} spares)", "",
           "| # | Slot | Score | Film | Series | Agreeing sources | Backing |", "|---|---|---|---|---|---|---|"]
    for i, l in enumerate(slate, 1):
        film = f"{l['film']} ({l['year']})" if l["year"] else (l["film"] or l["idea"][:60])
        tag = " (spare)" if i > per_day else ""
        md.append(f"| {i}{tag} | {l['slot']} | {l['score']} | {film} | {l['series']} | {l['sources_agreeing']} | "
                  f"[{l['evidence']}]({l['link']}) |")
    md += ["", "Each pick still needs two independent fact sources, an official clip, and the usual gates. "
           "A proven pick that came from a competitor hit is a starting point: tell a different moment from "
           "that film, or the same kind of moment in another film (preflight blocks near-copies of their titles).", ""]

    hot = defaultdict(list)
    for l in leads:
        if l["film"]:
            hot[norm(l["film"])].append(l)
    multi = sorted((v for v in hot.values() if len({x["source"].split(':')[0] for x in v}) >= 2),
                   key=lambda v: -max(x["score"] for x in v))[:15]
    if multi:
        md += ["## Films several sources agree on", "", "| Film | Signals |", "|---|---|"]
        for v in multi:
            name = v[0]["film"]
            sig = "; ".join(sorted({x["evidence"] for x in v}))[:300]
            md.append(f"| {name} | {sig} |")
        md.append("")

    for slot in ("proven", "trend", "experiment"):
        rows = [l for l in leads if l["slot"] == slot][:15]
        if not rows:
            continue
        md += [f"## Top {slot}", "", "| Score | Film | Series | Source | Idea / evidence |", "|---|---|---|---|---|"]
        for l in rows:
            idea = (l["idea"] or l["evidence"]).replace("|", "/")[:120]
            md.append(f"| {l['score']} | {l['film']} | {l['series']} | {l['source']} | [{idea}]({l['link']}) |")
        md.append("")
    (RES / "lead_pool.md").write_text("\n".join(md), encoding="utf-8")


if __name__ == "__main__":
    main()
