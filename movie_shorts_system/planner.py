# -*- coding: utf-8 -*-
"""Planner: turns the ranked idea pool into the day's job cards.

    py planner.py plan --date 2026-12-01 [--per-day 8] [--spares 2] [--kinds proven,experiment] [--dry-run]
    py planner.py promote --date 2026-12-01      # a spare takes the slot of a rejected video
    py planner.py day --date 2026-12-01          # the day's cards, slots and backing

`plan` reads research/lead_pool.csv (lead_pool.py) and starts one job card per pick, each with its
backing: the competitor hit, trend, lead or hypothesis it stands on. It never touches a card that
already exists: run it again and it only fills free slots and missing spares.

A day is planned in two halves (the owner's call, 2026-11-18). Two days ahead, `--kinds proven,experiment`
starts the proven and experiment picks and the spares, and leaves the day's trend slots open: each of
those videos gets a whole extra day of tries before its slot. The day before, a plain `plan` fills the
open slots with what the day's mix still lacks, the trends, so a trend is picked while it is fresh.

How picks are chosen (lead_pool.suggest_slate): the content mix (4 proven / 2 experiment / 2 trend
per 8, scaled to the day), one film per day, at most 2 of one series. On top of that the planner
leaves out:
  - leads with no film named (the Maker can still claim one at the pick review),
  - films with a job card within plan.repeat_film_days of the day (rejected cards don't count),
  - a competitor Short already used as backing for another card.
A competitor hit under 3x its channel median may not back a proven pick; it becomes an experiment.
The best pick gets the first free slot in plan.slot_priority (US evening first).
"""
import argparse
import csv
import sys
from datetime import date as Date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import lead_pool as lp  # noqa: E402
import pipeline as pl  # noqa: E402

POOL = ROOT / "research" / "lead_pool.csv"
CFG = pl.CFG
PLAN = CFG.get("plan", {})
KINDS = ("proven", "trend", "experiment")
SOURCE_KIND = {"competitor_hit": "hit", "competitor_rising": "hit", "vidiq_outlier": "hit", "reddit": "lead",
               "wikipedia_us": "trend", "anniversary": "trend"}
STALE_HOURS = 30


def read_pool():
    if not POOL.exists():
        raise pl.CardError(f"{POOL.name} is missing: run py lead_pool.py first")
    with POOL.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["score"] = float(r.get("score") or 0)
        try:
            r["x_median"] = float(r["x_median"]) if r.get("x_median") not in (None, "") else None
        except ValueError:
            r["x_median"] = None
    age = (datetime.now().timestamp() - POOL.stat().st_mtime) / 3600
    return rows, age


def live_cards():
    return [c for c in pl.all_cards() if c["status"] != pl.REJECTED]


def day_cards(day):
    return [c for c in live_cards() if c["content"].get("date") == day]


def slots_for(per_day):
    plan = [int(s) for s in CFG.get("slot_plan", {}).get(str(per_day), [])]
    if not plan:
        raise pl.CardError(f"config slot_plan has no entry for {per_day} a day")
    prio = [s for s in PLAN.get("slot_priority", []) if s in plan]
    return prio + [s for s in plan if s not in prio]


def taken_films(day, days):
    """Films with a live card within `days` of the day (spares without a day count too)."""
    d0 = Date.fromisoformat(day)
    out = set()
    for c in live_cards():
        when = c["content"].get("date") or ""
        try:
            near = abs((Date.fromisoformat(when) - d0).days) <= days
        except ValueError:
            near = True
        if near:
            out.add(lp.norm(c["content"].get("movie")))
    return out - {""}


def used_links():
    return {c.get("backing", {}).get("ref") for c in pl.all_cards()} - {None, ""}


FILM_CHECK = ROOT / "research" / "film_check.json"
TV_WORDS = ("television", "tv series", "sitcom", "miniseries", "web series", "streaming series", "series")


def clean_film(name):
    """'Superman (2025 film)' -> 'Superman' (Wikipedia page names carry a qualifier)."""
    import re
    return re.sub(r"\s*\((?:\d{4} )?(?:american )?film\)$", "", (name or "").strip(), flags=re.I).strip()


def _wiki_summary(title):
    import json as _json
    import urllib.error
    import urllib.parse
    import urllib.request
    url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"), safe="")
    import time
    req = urllib.request.Request(url, headers={"User-Agent": "PopcornPlanner/1.0 (movie facts research)"})
    for attempt in range(5):
        time.sleep(0.3)                  # stay well under Wikipedia's rate limit
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return _json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if e.code != 429 or attempt == 4:
                raise
            wait = e.headers.get("Retry-After", "")
            time.sleep(min(30, int(wait)) if wait.isdigit() else 2 ** (attempt + 1))


def is_film(film, year=""):
    """True if Wikipedia knows it as a film, False if it is a TV show, None if it can't tell.
    The channel is movies only; competitors also post TV moments, and their titles don't say which."""
    import json as _json
    cache = _json.loads(FILM_CHECK.read_text(encoding="utf-8")) if FILM_CHECK.exists() else {}
    key = f"{film} ({year})"
    if key in cache:
        return cache[key]
    verdict = None
    try:
        if year:
            s = _wiki_summary(f"{film} ({year} film)")
            if "film" in (s.get("description") or "").lower():
                verdict = True
        if verdict is None:
            s = _wiki_summary(film)
            desc = (s.get("description") or "").lower()
            if s and s.get("type") != "disambiguation":
                if "film" in desc and (not year or year in desc or year in (s.get("extract") or "")[:300]):
                    verdict = True
                elif any(w in desc for w in TV_WORDS):
                    verdict = False
        if verdict is None and _wiki_summary(f"{film} (TV series)").get("type") == "standard":
            verdict = False
    except Exception:
        return None                      # offline: don't cache, don't block
    cache[key] = verdict
    FILM_CHECK.parent.mkdir(parents=True, exist_ok=True)
    FILM_CHECK.write_text(_json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
    return verdict


def candidates(leads, day):
    taken, used = taken_films(day, int(PLAN.get("repeat_film_days", 14))), used_links()
    pool, skipped = [], {"no film named": 0, "film planned or made recently": 0, "Short already used": 0}
    for lead in leads:
        if lead.get("slot") not in KINDS:
            continue
        lead = {**lead, "film": clean_film(lead.get("film"))}
        if not lead["film"]:
            skipped["no film named"] += 1
            continue
        if lp.norm(lead["film"]) in taken:
            skipped["film planned or made recently"] += 1
            continue
        if lead.get("link") and lead["link"] in used:
            skipped["Short already used"] += 1
            continue
        kind = SOURCE_KIND.get(lead["source"].split(":")[0], "lead")
        if lead["slot"] == "proven" and kind == "hit" and (lead.get("x_median") or 0) < pl.PROVEN_X:
            lead = {**lead, "slot": "experiment"}
        pool.append(lead)
    pool.sort(key=lambda l: -l["score"])
    return pool, skipped


def backing_for(lead, slot_type):
    family = lead["source"].split(":")[0]
    b = {"kind": SOURCE_KIND.get(family, "lead"), "ref": lead.get("link", ""), "note": lead.get("evidence", ""),
         "source": lead["source"], "score": lead["score"], "idea": lead.get("idea", ""),
         "series_hint": lead.get("series", ""), "sources_agreeing": lead.get("sources_agreeing", "")}
    if lead.get("x_median") is not None:
        b["x_median"] = lead["x_median"]
    if family == "competitor_rising":
        b["rising"] = True
    if slot_type == "experiment":
        what = (lead.get("series") or "this kind of").replace("_", " ")
        b["hypothesis"] = (f"Untested for us: {lead.get('evidence', 'a new idea')}. If a {what} moment from "
                           f"{lead['film']} holds US viewers like our proven picks, it earns proven slots "
                           f"(beats our median twice).")
    return {k: v for k, v in b.items() if v not in (None, "")}


def per_day_for(day):
    """Videos a day for this US date: the launch ramp (config plan.ramp, the owner's call 2026-11-17: 4 a day for
    a week, then 6, then 8), else plan.per_day."""
    steps = sorted((r for r in PLAN.get("ramp", []) if r.get("from", "9999") <= day), key=lambda r: r["from"])
    return int(steps[-1]["per_day"]) if steps else int(PLAN.get("per_day", 2))


def trend_share(per_day):
    """The slots of a day kept for trend picks, which are chosen the day before (the content mix, scaled)."""
    mix = {k: v for k, v in CFG.get("content_mix", {}).items() if k in KINDS}
    total = sum(mix.values())
    return round(mix.get("trend", 0) * per_day / total) if total else 0


def plan(day, per_day=None, spares=None, dry_run=False, kinds=None, only_slots=None):
    """Start the day's missing cards. Returns (created [(card or lead, slot, spare)], notes).

    kinds: only these kinds of pick, e.g. ("proven", "experiment") two days ahead, which leaves the day's trend
    share of slots open. The open slots take what the day's whole mix still lacks, so the trends follow the
    next morning (or, with no real trend, experiments). only_slots: fill only these open slots (a refill
    during the day: the slots still far enough ahead to make a video for)."""
    Date.fromisoformat(day)
    per_day = int(per_day or per_day_for(day))
    spares = int(PLAN.get("spares", 2) if spares is None else spares)
    kinds = tuple(k for k in KINDS if k in (kinds or KINDS))
    existing = day_cards(day)
    slotted = [c for c in existing if not c.get("spare") and str(c["content"].get("slot", "")).isdigit()]
    filled = {int(c["content"]["slot"]) for c in slotted}
    open_slots = [s for s in slots_for(per_day) if s not in filled][:max(0, per_day - len(slotted))]
    # (never more than the day's videos: a day planned on an older clock holds other slots than slots_for gives)
    have = {k: sum(1 for c in slotted if c["content"].get("slot_type") == k) for k in KINDS}
    if "trend" not in kinds:                 # the day's trend slots wait for the morning before it
        open_slots = open_slots[:max(0, len(open_slots) - max(0, trend_share(per_day) - have["trend"]))]
    if only_slots is not None:
        open_slots = [s for s in open_slots if s in {int(x) for x in only_slots}]
    need_spares = max(0, spares - sum(1 for c in existing if c.get("spare")))
    notes = []
    if not open_slots and not need_spares:
        return [], [f"{day} is already planned: {len(existing)} cards"]
    leads, age = read_pool()
    if age > STALE_HOURS:
        notes.append(f"the lead pool is {age:.0f} hours old; run the idea finders and lead_pool.py first")
    pool, skipped = candidates(leads, day)
    notes += [f"left out {n} leads: {why}" for why, n in skipped.items() if n]
    want = {k: max(0, n - have.get(k, 0)) for k, n in lp.slate_mix(pool, per_day).items()}   # what the day lacks
    # Movies only: check the slate's titles on Wikipedia; a TV show drops out and the slate is redone.
    tv, unsure = [], []
    for _ in range(10):
        slate = lp.suggest_slate(pool, per_day=max(1, len(open_slots)), spares=need_spares, want=want, kinds=kinds)
        shows = [l for l in slate if is_film(l["film"], l.get("year", "")) is False]
        if not shows:
            break
        tv += [l["film"] for l in shows]
        pool = [l for l in pool if l not in shows]
    unsure = [l["film"] for l in slate if is_film(l["film"], l.get("year", "")) is None]
    if tv:
        notes.append(f"left out TV shows: {', '.join(dict.fromkeys(tv))}")
    if unsure:
        notes.append(f"could not confirm these are films (the Maker checks at the pick review): {', '.join(unsure)}")
    picks = sorted(slate[:len(open_slots)], key=lambda l: -l["score"])
    extra = slate[len(open_slots):][:need_spares]
    if len(picks) < len(open_slots) or len(extra) < need_spares:
        notes.append(f"the pool ran short: {len(picks)} of {len(open_slots)} picks, {len(extra)} of {need_spares} spares")
    plan_rows = [(lead, slot, False) for lead, slot in zip(picks, open_slots)] + [(lead, "", True) for lead in extra]
    if dry_run:
        return plan_rows, notes
    made = []
    for lead, slot, spare in plan_rows:
        slot_type = lead["slot"]
        card = pl.new(lead["film"], slot_type, backing_for(lead, slot_type), "planner", year=lead.get("year", ""),
                      spare=spare, date=day, slot=slot, note=f"lead pool score {lead['score']:g}")
        if card["backing"]["kind"] == "hit":
            pl.edit(card, {"inspired_by": lead.get("link", "")}, "planner")
            pl.save(card)
        made.append((card, slot, spare))
    return made, notes


PROMOTE_LEAD = 45 * 60   # seconds a free slot must still be ahead for a spare to take it (as the cover's PULL_LEAD)


def promote(day, per_day=None, now=None):
    """Give each free slot of the day (its video was rejected) to the best spare: the one furthest
    along, then the highest lead score. The day's slots follow the ramp (6 a day from 2026-11-18): the fallback
    plan.per_day (2) once left four of the six slots with nobody to refill them. Only slots still ahead: a spare
    put into a slot that has gone by is made a spare again by the cover, and back again, every round (review)."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    per_day = int(per_day or per_day_for(day))
    cards = day_cards(day)
    filled = {int(c["content"]["slot"]) for c in cards
              if not c.get("spare") and str(c["content"].get("slot", "")).isdigit()}
    room = max(0, per_day - len(filled))      # never more than the day's videos: a day planned on an older clock
    free = [s for s in slots_for(per_day) if s not in filled   # holds other slots than slots_for gives
            and (pl.slot_utc(day, s) - now).total_seconds() >= PROMOTE_LEAD][:room]   # (gone slots first out)
    spares = sorted((c for c in cards if c.get("spare")),
                    key=lambda c: (-pl.step_index(c["status"]), -float(c.get("backing", {}).get("score") or 0)))
    moved = []
    for slot, card in zip(free, spares):
        pl.edit(card, {"spare": False, "slot": str(slot)}, "planner", note="promoted: its slot was free")
        pl.save(card)
        moved.append((card["id"], slot))
    return moved, free[len(moved):]


def describe(lead_or_card):
    if "content" in lead_or_card:
        c, b = lead_or_card["content"], lead_or_card.get("backing", {})
        return f"{lead_or_card['id']:<16} {c['slot_type']:<10} {c['movie']} | {b.get('note', '')[:70]}"
    return (f"{lead_or_card['slot']:<10} {lead_or_card['film']} ({lead_or_card.get('year') or '?'}) "
            f"score {lead_or_card['score']:g} | {lead_or_card.get('evidence', '')[:70]}")


def print_day(day):
    times = CFG.get("schedule_us", [])
    cards = day_cards(day)
    if not cards:
        print(f"{day}: no cards")
        return
    print(f"{day}:")
    for c in sorted(cards, key=lambda c: (c.get("spare", False), int(c["content"]["slot"] or 99))):
        s = c["content"]["slot"]
        when = f"{times[int(s) - 1]} ET" if str(s).isdigit() else "spare   "
        print(f"  {when:<9} {c['status']:<12} {describe(c)}")
    mix = {k: sum(1 for c in cards if not c.get("spare") and c["content"]["slot_type"] == k) for k in KINDS}
    print("  mix: " + ", ".join(f"{k} {n}" for k, n in mix.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "promote", "day"):
        p = sub.add_parser(name)
        p.add_argument("--date", default=(datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d"))
        if name != "day":
            p.add_argument("--per-day", type=int)
        if name == "plan":
            p.add_argument("--spares", type=int)
            p.add_argument("--kinds", default="", help="only these kinds, e.g. proven,experiment (two days ahead)")
            p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
            wrong = [k for k in kinds if k not in KINDS]
            if wrong:
                raise pl.CardError(f"--kinds takes {', '.join(KINDS)}; not {', '.join(wrong)}")
            rows, notes = plan(args.date, args.per_day, args.spares, args.dry_run, kinds=kinds or None)
            for n in notes:
                print(f"note: {n}")
            times = CFG.get("schedule_us", [])
            print(("Would start" if args.dry_run else "Started") + f" {len(rows)} card(s) for {args.date}:")
            for item, slot, spare in rows:
                when = "spare   " if spare else f"{times[slot - 1]} ET"
                print(f"  {when:<9} {describe(item)}")
            if not args.dry_run and rows:
                print("Next: the Maker's pick review, then writing (py pipeline.py list --status idea).")
        elif args.cmd == "promote":
            moved, still_free = promote(args.date, args.per_day)
            for cid, slot in moved:
                print(f"  {cid} takes slot {slot}")
            if still_free:
                print(f"  no spare left for slot(s) {', '.join(map(str, still_free))}: fewer videos that day")
            if not moved and not still_free:
                print("Every slot has its video.")
        else:
            print_day(args.date)
    except (pl.CardError, ValueError) as e:
        print(f"refused: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
