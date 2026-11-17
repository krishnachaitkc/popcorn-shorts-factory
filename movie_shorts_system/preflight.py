"""Monetization and quality gate. Runs before every upload.

Checks each content row on its own (sourcing, honesty of the package, duplicates)
and against a rolling window of recent uploads (YouTube's "templates with little
variation from video to video" test). Errors block the upload; warnings do not.

    py preflight.py                 check every row in content.csv
    py preflight.py --ids a,b,c     check only these ids

Thresholds live in LIMITS. They are starting values, not YouTube numbers: no
public source gives numeric limits. Tune them against what a human reviewer
would call "the same video again".
"""
import argparse
import csv
import hashlib
import json
import re
import statistics
import subprocess
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

import mood
import pipeline
import safe_zones

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
CONTENT = ROOT / "content.csv"
UPLOAD_LOG = ROOT / "uploads_log.csv"
QUEUE = ROOT / "out" / "upload_queue.csv"
HITS = ROOT / "research" / "hits.csv"  # written by hit_miner.py

LIMITS = {
    "window": 20,               # recent uploads + this batch that are compared
    "fact_similarity": 0.80,    # difflib ratio between two card texts
    "title_similarity": 0.85,
    "same_duration_share": 0.5, # share of the window with the same whole-second length
    "min_duration_stdev": 1.0,
    "emote_share": 0.35,
    "title_pattern_share": 0.5,
    "movie_per_window": 2,
    "min_spread_sample": 6,     # spread checks need at least this many videos
}

LOG_FIELDS = [
    "id", "video_id", "uploaded_at_utc", "publish_at_utc", "title", "movie", "year",
    "emotion", "background", "duration", "fact", "clip_md5", "fact_source_url", "clip_source",
    "emote", "outfit", "slot_type", "inspired_by",
]


def plain(text):
    return (text or "").replace("**", "").strip()


def read_csv(path):
    if not Path(path).exists():
        return []
    with Path(path).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def resolve_path(value):
    p = Path(value)
    return p if p.is_absolute() else (ROOT / p).resolve()


def file_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def media_duration(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        return float(out)
    except (subprocess.CalledProcessError, ValueError, FileNotFoundError):
        return None


def title_pattern(title):
    """Skeleton of a title: names and numbers removed, so 'X Did Y in Z (2004)'
    and 'A Did B in C (2011)' compare equal."""
    t = re.sub(r"[^\w\s]", " ", plain(title))
    words = []
    for w in t.split():
        if w.isdigit():
            words.append("#")
        elif w[:1].isupper():
            words.append("N")
        else:
            words.append(w.lower())
    collapsed = []
    for w in words:
        if not collapsed or collapsed[-1] != w or w not in ("N", "#"):
            collapsed.append(w)
    return " ".join(collapsed)


def similar(a, b):
    return SequenceMatcher(None, plain(a).lower(), plain(b).lower()).ratio()


def core_title(title):
    """A title without its '| Movie (Year)' tail, hashtags, emoji and punctuation."""
    t = re.sub(r"#\w+", " ", plain(title).split("|")[0])
    return " ".join(re.sub(r"[^\w\s]", " ", t.lower()).split())


_competitor_titles = None


def competitor_titles():
    """(core title, full title, url) of every competitor Short from the last hit_miner.py run."""
    global _competitor_titles
    if _competitor_titles is None:
        _competitor_titles = [(core_title(r["title"]), r["title"], r["url"]) for r in read_csv(HITS)]
    return _competitor_titles


def effective_duration(row):
    """Length the render will have: the rendered file if present, else the plan."""
    rendered = ROOT / "out" / f"{row['id']}.mp4"
    if rendered.exists():
        d = media_duration(rendered)
        if d:
            return d
    try:
        return float(row.get("duration") or CFG["video"]["duration"])
    except ValueError:
        return float(CFG["video"]["duration"])


def check_row(row, errors, warnings):
    rid = row["id"]
    fact, title, comment = plain(row.get("fact")), plain(row.get("title")), plain(row.get("comment"))

    if "internal test" in (row.get("notes") or "").lower():
        errors.append("notes mark this row as an INTERNAL TEST; it must never be uploaded")

    # The presenter's reaction has to fit the scene: a sad face on a joke looks fake.
    fit = mood.clash(row)
    if fit:
        (errors if fit[0] == "error" else warnings).append(fit[1])

    # Sourcing: a fact nobody can trace is the first thing an appeal reviewer asks about.
    if not (row.get("fact_source_url") or "").strip():
        errors.append("fact_source_url is empty; every fact needs a traceable source")
    if not (row.get("fact_source_2") or "").strip():
        warnings.append("fact_source_2 is empty; SOURCING.md asks for two independent sources")
    if not (row.get("clip_source") or "").strip():
        errors.append("clip_source is empty; record where the clip came from")
    elif re.search(r"youtube\.com|youtu\.be", row["clip_source"], re.I):
        official = CFG.get("official_clip_channels", {})
        names = {n.lower() for n in official.get("names", [])} | {n.lower() for n in official.get("ids", {}).values()}
        channel = (row.get("clip_channel") or "").strip().lower()
        if not channel:
            warnings.append("clip_source is a YouTube upload with no clip_channel recorded; use clip_finder.py so "
                            "an official channel can be confirmed")
        elif channel not in names:
            warnings.append(f"clip comes from '{row['clip_channel']}', not an official studio or licensed channel; "
                            "re-used uploads are the highest reuse risk")

    clip = resolve_path(row.get("clip_path") or "")
    if not (row.get("clip_path") or "").strip() or not clip.exists():
        errors.append(f"clip not found: {row.get('clip_path')}")

    # The package must add something the clip does not already show.
    if not fact:
        errors.append("fact is empty")
    else:
        movie = plain(row.get("movie"))
        rest = fact.replace(movie, "") if movie else fact
        has_number = bool(re.search(r"\d", re.sub(r"\(\d{4}\)", "", rest)))
        has_name = bool(re.search(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+", rest))
        if not (has_number or has_name):
            warnings.append("fact has no name, number or production detail; it may only describe the clip")
        if len(fact) < 90:
            warnings.append(f"fact is short ({len(fact)} chars); a one-line caption adds little value")
    if not title:
        errors.append("title is empty")
    if title and fact and similar(title, fact) > 0.9:
        errors.append("title repeats the card text")
    if comment and fact and similar(comment, fact) > 0.7:
        errors.append("comment repeats the fact instead of adding a take")
    if not comment:
        warnings.append("comment is empty; the persona's take is part of the added value")
    if len(title) > 100:
        errors.append(f"title is {len(title)} characters (max 100)")

    # Content mix (SOURCING.md section 6): every row is proven, experiment or trend.
    kinds = [k for k in CFG.get("content_mix", {}) if k != "note"]
    slot = (row.get("slot_type") or "").strip().lower()
    if kinds and not slot:
        warnings.append(f"slot_type is empty; set one of: {', '.join(kinds)}")
    elif kinds and slot not in kinds:
        errors.append(f"slot_type '{slot}' is not one of: {', '.join(kinds)}")

    # Our own version, never a copy: a title close to a competitor's reads as a re-upload.
    if title and competitor_titles():
        ours = core_title(title)
        score, theirs, url = max((SequenceMatcher(None, ours, c).ratio(), t, u) for c, t, u in competitor_titles())
        if score >= 0.85:
            errors.append(f"title is nearly the same as a competitor's Short ({url}: \"{theirs}\"); write our own")
        elif score >= 0.70:
            warnings.append(f"title is close to a competitor's Short ({url}: \"{theirs}\")")

    if row.get("disclosure", "").strip().lower() not in ("yes", "no"):
        errors.append("disclosure must be yes or no")
    if (row.get("source_ok") or "").strip().lower() != "yes":
        warnings.append("source_ok is not yes; the uploader will skip this row")


def check_batch(batch, history):
    """Return {id: {"errors": [...], "warnings": [...]}} for the batch rows.

    history: rows already uploaded (uploads_log.csv), oldest first.
    """
    report = {r["id"]: {"errors": [], "warnings": []} for r in batch}
    for row in batch:
        check_row(row, report[row["id"]]["errors"], report[row["id"]]["warnings"])

    # Retired/internal rows are checked individually but are not part of the
    # rolling upload timeline or the batch duplicate set.
    active = [r for r in batch if (r.get("status") or "").strip().lower() != "done"]

    # --- every video carries exactly one series tab (config series; on_set is the catch-all,
    # so this never stops a pick, it only catches a row the Writer forgot to label)
    series_keys = [k for k in CFG.get("series", {}) if not k.startswith("_")]
    for row in active:
        key = (row.get("series") or "").strip().lower()
        if series_keys and not key:
            report[row["id"]]["errors"].append(
                "series is empty: every video carries a series tab (use on_set when nothing else fits)")
        elif key and key not in series_keys:
            report[row["id"]]["errors"].append(f"series '{key}' is not one of: {', '.join(series_keys)}")

    # --- nothing of ours under YouTube's own buttons and text on a phone (safe_zones.py, config
    # phone_overlay): the layout once for the batch, and every emoji pin.
    layout_issues = safe_zones.layout_problems(CFG)
    for row in active:
        for level, msg in layout_issues + safe_zones.pin_problems(CFG, row.get("callouts")):
            report[row["id"]]["errors" if level == "error" else "warnings"].append(msg)

    # --- every pick shows its proof (the job card's backing; AUTOMATION_PLAN.md section 6):
    # a competitor hit at 3x+ its channel median, a rising trend, a scored lead, or a written
    # experiment hypothesis. Picks made by hand before the planner existed only warn.
    for row in active:
        try:
            card = pipeline.load(row["id"])
        except pipeline.CardError:
            report[row["id"]]["errors"].append("no job card: run py pipeline.py import, or let the planner start it")
            continue
        errs, warns = pipeline.backing_problems(card)
        report[row["id"]]["errors"].extend(errs)
        report[row["id"]]["warnings"].extend(warns)

    # --- every video carries an emoji pin (callouts.py): an emoji reacting right at the spot
    # plus a small 1-3 word label. Our own words on the footage. There is always a spot near
    # the action for it, so this never stops a pick.
    for row in active:
        raw = (row.get("callouts") or "").strip()
        e = report[row["id"]]["errors"]
        if raw == pipeline.NO_PIN:
            continue                       # no pin on purpose: a wrong one was dropped (the clip itself passed)
        try:
            items = json.loads(raw) if raw and raw.lower() not in {"none", "null"} else []
        except json.JSONDecodeError as err:
            e.append(f"callouts is not valid JSON: {err}")
            continue
        items = [c for c in (items if isinstance(items, list) else [items]) if isinstance(c, dict)]
        pins = [c for c in items if (c.get("emoji") or "").strip()]
        if not pins:
            e.append("no emoji pin on the clip: every video carries an emoji at the spot plus a small label")
            continue
        for c in pins:
            label = (c.get("label") or "").strip()
            if not label:
                e.append(f"emoji pin {c['emoji']} has no label (1-3 words)")
            elif len(label.split()) > 3:
                report[row["id"]]["warnings"].append(f"pin label '{label}' is over 3 words; keep it small")
            at_xy = c.get("at")
            if not (isinstance(at_xy, list) and len(at_xy) == 2 and 0 <= at_xy[0] <= 960 and 0 <= at_xy[1] <= 640):
                e.append(f"emoji pin {c['emoji']} needs \"at\": [x, y] inside the 960x640 clip")

    # --- duplicates against everything ever uploaded and inside the batch. The id check is the
    # double-upload guard: a row whose id is already in the log is on YouTube, so it never runs again.
    seen = [{"id": h["id"], "title": h.get("title", ""), "fact": h.get("fact", ""),
             "clip_md5": h.get("clip_md5", "")} for h in history]
    uploaded = {str(h.get("id") or "") for h in history}
    for row in active:
        e = report[row["id"]]["errors"]
        clip = resolve_path(row.get("clip_path") or "")
        md5 = file_md5(clip) if (row.get("clip_path") or "").strip() and clip.exists() else ""
        if row["id"] in uploaded:
            e.append("this id is already in uploads_log.csv (already uploaded; refusing a second upload)")
        for prev in seen:
            if prev["id"] == row["id"]:
                continue
            if md5 and md5 == prev["clip_md5"]:
                e.append(f"same clip file as {prev['id']}")
            if prev["fact"] and similar(row.get("fact"), prev["fact"]) >= LIMITS["fact_similarity"]:
                e.append(f"card text is nearly identical to {prev['id']}")
            if prev["title"] and similar(row.get("title"), prev["title"]) >= LIMITS["title_similarity"]:
                e.append(f"title is nearly identical to {prev['id']}")
        uploaded.add(row["id"])
        seen.append({"id": row["id"], "title": row.get("title", ""), "fact": row.get("fact", ""), "clip_md5": md5})

    # --- rolling window: recent uploads followed by this batch, in publish order
    rendered = {q["id"]: q for q in read_csv(QUEUE)}

    def view(r, from_history):
        background = r.get("background") or ""
        if not from_history:
            # The wall the render actually used ("auto" rows pick one when rendered).
            background = (rendered.get(r["id"]) or {}).get("background") or background
        return {
            "id": r["id"],
            # The reaction actually used ("auto" rows resolve from their text).
            "emotion": (r.get("emotion") or "").strip().lower() if from_history else mood.emotion_for(r)[0],
            "background": background.strip().lower(),
            "movie": plain(r.get("movie")).lower(),
            "pattern": title_pattern(r.get("title", "")),
            "duration": float(r["duration"]) if from_history and r.get("duration") else (
                None if from_history else effective_duration(r)),
            "new": not from_history,
        }

    timeline = [view(h, True) for h in history][-LIMITS["window"]:] + [view(r, False) for r in active]
    timeline = timeline[-max(LIMITS["window"], len(active)):]

    # three in a row that look the same
    for i in range(2, len(timeline)):
        a, b, c = timeline[i - 2], timeline[i - 1], timeline[i]
        if not c["new"]:
            continue
        if a["emotion"] == b["emotion"] == c["emotion"] and a["background"] == b["background"] == c["background"]:
            report[c["id"]]["errors"].append(
                f"third video in a row with emote '{c['emotion']}' and background '{c['background']}' "
                f"(after {a['id']}, {b['id']})")
        if a["pattern"] == b["pattern"] == c["pattern"]:
            report[c["id"]]["errors"].append(
                f"third title in a row with the same structure (after {a['id']}, {b['id']})")

    new_ids = [t["id"] for t in timeline if t["new"]]
    n = len(timeline)
    if n >= LIMITS["min_spread_sample"]:
        def flag(msg, as_error=False):
            for rid in new_ids:
                report[rid]["errors" if as_error else "warnings"].append(msg)

        durations = [t["duration"] for t in timeline if t["duration"]]
        if len(durations) >= LIMITS["min_spread_sample"]:
            rounded = [round(d) for d in durations]
            top = max(set(rounded), key=rounded.count)
            if rounded.count(top) / len(rounded) > LIMITS["same_duration_share"]:
                flag(f"{rounded.count(top)} of the last {len(rounded)} videos are {top}s long; vary the length",
                     as_error=True)
            elif statistics.pstdev(durations) < LIMITS["min_duration_stdev"]:
                flag(f"video lengths barely vary (stdev {statistics.pstdev(durations):.1f}s)")

        for key, limit, label in (("emotion", LIMITS["emote_share"], "emote"),
                                  ("pattern", LIMITS["title_pattern_share"], "title structure")):
            values = [t[key] for t in timeline if t[key]]
            if values:
                top = max(set(values), key=values.count)
                if values.count(top) / len(values) > limit:
                    flag(f"{label} '{top}' is used in {values.count(top)} of the last {len(values)} videos")

    counts = {}
    for t in timeline:
        if t["movie"]:
            counts.setdefault(t["movie"], []).append(t)
    for movie, items in counts.items():
        if len(items) > LIMITS["movie_per_window"]:
            for t in items[LIMITS["movie_per_window"]:]:
                if t["new"]:
                    report[t["id"]]["warnings"].append(
                        f"'{movie}' appears {len(items)} times in the last {len(timeline)} videos")

    # --- content mix per day: at 6 a day 3 proven, 2 experiments, 1 trend (config content_mix)
    mix = {k: v for k, v in CFG.get("content_mix", {}).items() if k != "note"}
    if mix:
        by_day = {}
        for row in active:
            by_day.setdefault((row.get("date") or "").strip(), []).append(row)
        total = sum(mix.values())
        for day, items in by_day.items():
            have = Counter((r.get("slot_type") or "").strip().lower() for r in items)
            for kind, share in mix.items():
                if len(items) * share / total >= 1 and not have[kind]:
                    for r in items:
                        report[r["id"]]["warnings"].append(
                            f"{day} has {len(items)} videos but no {kind} one (mix per 6: "
                            + ", ".join(f"{v} {k}" for k, v in mix.items()) + ")")

    # --- cadence cap
    cap = int(CFG.get("upload", {}).get("max_per_day", 0) or 0)
    if cap:
        per_day = {}
        for h in history:
            per_day.setdefault((h.get("publish_at_utc") or "")[:10], []).append(h["id"])
        for row in active:
            day = (row.get("date") or "").strip()
            per_day.setdefault(day, []).append(row["id"])
            if day and len(per_day[day]) > cap:
                report[row["id"]]["errors"].append(
                    f"{len(per_day[day])} videos on {day}; config upload.max_per_day is {cap}")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", default="", help="comma-separated content ids; default is every pending row")
    args = ap.parse_args()

    rows = read_csv(CONTENT)
    history = read_csv(UPLOAD_LOG)
    done = {h["id"] for h in history}
    if args.ids:
        wanted = [i.strip() for i in args.ids.split(",") if i.strip()]
        batch = [r for r in rows if r["id"] in wanted]
        missing = set(wanted) - {r["id"] for r in batch}
        if missing:
            print(f"Not in content.csv: {', '.join(sorted(missing))}")
            return 2
    else:
        batch = [r for r in rows if r["id"] not in done]
    if not batch:
        print("Nothing to check.")
        return 0

    report = check_batch(batch, history)
    n_err = 0
    for row in batch:
        r = report[row["id"]]
        status = "BLOCKED" if r["errors"] else ("ok, with warnings" if r["warnings"] else "ok")
        print(f"\n{row['id']}: {status}")
        for msg in r["errors"]:
            print(f"  ERROR    {msg}")
        for msg in r["warnings"]:
            print(f"  warning  {msg}")
        n_err += bool(r["errors"])
    print(f"\n{len(batch) - n_err} of {len(batch)} rows pass. History: {len(history)} uploaded videos.")
    return 1 if n_err else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
