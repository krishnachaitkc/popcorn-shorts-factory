# -*- coding: utf-8 -*-
"""The Friday review: what won, what lost, and the small changes next week runs on.

    py friday.py                      # the report; nothing in config.json changes
    py friday.py --apply              # also write the proposed lead_sources weights into config.json
    py friday.py --date 2026-11-20    # review as if it were that Friday

Reads the cards' d7 snapshots (metrics_pull.py keeps them), never YouTube. A video's score is its d7
engaged views (plays where people kept watching; raw d7 views when a snapshot lacks them); only videos published in the last 28 days are compared (the same window as the channel
median), and the On Set share looks at the last 7 days.

The rules (AUTOMATION_PLAN.md section 7):

  * Experiments are grouped by an experiment key: series + "/" + the lead source family (the text
    before ":" in backing.source, e.g. "reddit:MovieDetails" -> "reddit"). A key that beat the
    median twice is promoted to proven; one that missed three times is dropped. Both decisions are
    kept in research/friday/state.json, so a later review does not propose them again.
  * Series: median d7 views and US share each. A series under 0.6x the channel median over 5 or
    more videos is flagged "retire?". If On Set is more than 1 in 5 videos in the last 7 days, a new
    series should be split out of it.
  * Lead sources: a family's median against the channel median, multiplied by its US share against
    the channel's when both are known. The config weight moves by at most 10% a week and stays
    inside 0.5-1.5 (old x clamp(ratio, 0.9, 1.1), clamped again).
  * Mix: the proven / experiment / trend medians.

Writes research/friday/<date>.md (readable), research/friday/<date>.json (machine form) and, once
there are enough videos, strategy.md (what the planner and the Maker read every morning). Under 5
videos with d7 numbers it writes the report only, says "not enough data yet", and changes nothing.

`--apply` edits the numbers inside config.json's lead_sources block and nowhere else: the file is
read and written as bytes, so CRLF line endings, a UTF-8 BOM, emojis and every key's order survive.
Only a line that starts with the key is touched (`(?m)^(\\s*"key"\\s*:\\s*)number`), never a mention
inside "_note". The report is written BEFORE config.json, so a locked config still leaves the week's
report behind, and at most one apply lands per 7 days (research/friday/state.json records the day).
"""
import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

MIN_VIDEOS = 5
WINDOW_DAYS = 28
SHORT_WINDOW_DAYS = 7
RETIRE_RATIO = 0.6
RETIRE_MIN = 5
ON_SET_SHARE = 0.2
STEP = 0.1
WEIGHT_MIN, WEIGHT_MAX = 0.5, 1.5
APPLY_DAYS = 7
BOM = b"\xef\xbb\xbf"

FRIDAY = ROOT / "research" / "friday"
STRATEGY = ROOT / "strategy.md"
CONFIG = ROOT / "config.json"
CFG = pl.CFG


# ---------------------------------------------------------------- small helpers

def _dict(value):
    return value if isinstance(value, dict) else {}


def median(values):
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def mean(values):
    vals = [float(v) for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def _int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _num(value, places=0):
    return "-" if value is None else f"{value:,.{places}f}"


def publish_date(card):
    """The card's US slot day, else the upload time in Pacific time: the same day metrics_pull
    files the numbers under, never a UTC date."""
    import metrics_pull
    return metrics_pull.publish_date(card)


def family(backing):
    """The lead source family: the text before ':' ("reddit:MovieDetails" -> "reddit")."""
    raw = str(_dict(backing).get("source") or _dict(backing).get("kind") or "unknown")
    return raw.split(":", 1)[0].strip() or "unknown"


def as_day(value):
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------- the data

def load_videos(cards=None, notes=None):
    """Every card with a d7 snapshot, oldest first, with the few fields the review needs."""
    out = []
    for card in (cards if cards is not None else pl.all_cards()):
        try:
            if not isinstance(card, dict):
                continue
            metrics = _dict(card.get("metrics"))
            snap = metrics.get("d7")
            if not isinstance(snap, dict) or snap.get("views") is None:
                continue                              # no view count: skip, never a false 0
            content = _dict(card.get("content"))
            try:
                share = float(snap.get("us_share")) if snap.get("us_share") is not None else None
            except (TypeError, ValueError):
                share = None
            published = publish_date(card)
            out.append({
                "id": str(card.get("id") or ""),
                "movie": content.get("movie", ""),
                "title": content.get("title") or content.get("movie") or "",
                "series": content.get("series") or "none",
                "slot_type": content.get("slot_type") or "unknown",
                "source": family(card.get("backing")),
                "views": _int(snap.get("views")),           # the score (engaged views when all have them)
                "plays": _int(snap.get("views")),
                "engaged": None if snap.get("engaged_views") is None else _int(snap.get("engaged_views")),
                "basis": "views",
                "us_share": share,
                "avg_view_percentage": snap.get("avg_view_percentage"),
                "published": published.isoformat() if published else "",
                "date": content.get("date", ""),
            })
        except Exception as e:                       # one strange card never stops the review
            if notes is not None:
                cid = str(card.get("id") or "?") if isinstance(card, dict) else "?"
                notes.append(f"{cid}: skipped in the review ({type(e).__name__}: {e})")
    # Scored on engaged views (plays where people kept watching) once every video has them: raw plays count every
    # swipe, so on 2026-11-18 Casino Royale (2,015 plays, 3% stayed) outscored Pattinson (1,358 plays, 39% stayed).
    # Mixed snapshots are never compared: then all are scored on plays.
    if out and all(v["engaged"] is not None for v in out):
        for v in out:
            v["views"], v["basis"] = v["engaged"], "engaged views"
    return sorted(out, key=lambda v: (v["published"] or "9999", v["id"]))


def window(videos, day, days):
    """The videos published in the last `days` days, which is the only window the rules compare in."""
    cut, today = (day - timedelta(days=days)).isoformat(), day.isoformat()
    return [v for v in videos if v["published"] and cut <= v["published"] <= today]


def channel_stats(videos, day):
    """The median d7 views (and US share) of the videos published in the last 28 days."""
    used = window(videos, day, WINDOW_DAYS)
    return {"median_d7_views": median([v["views"] for v in used]),
            "basis": videos[0].get("basis", "views") if videos else "views",
            "us_share": mean([v["us_share"] for v in used]),
            "videos": len(used), "window_days": WINDOW_DAYS,
            "window": f"the last {WINDOW_DAYS} days",
            "from": min((v["published"] for v in used), default=""),
            "to": max((v["published"] for v in used), default="")}


def experiments(videos, channel_median, state=None):
    """Experiments by series/source family: two beats promote, three misses drop."""
    state = _dict(state)
    promoted = set(state.get("promoted") or {})
    dropped = set(state.get("dropped") or {})
    groups = {}
    for video in videos:
        if video["slot_type"] != "experiment":
            continue
        groups.setdefault(f"{video['series']}/{video['source']}", []).append(video)
    rows = []
    for key, group in sorted(groups.items()):
        beats = sum(1 for v in group if channel_median is not None and v["views"] > channel_median)
        misses = sum(1 for v in group if channel_median is not None and v["views"] < channel_median)
        verdict = "promote to proven" if beats >= 2 else "drop" if misses >= 3 else "watch"
        if key in promoted:
            verdict = "already promoted"
        elif key in dropped:
            verdict = "already dropped"
        rows.append({"key": key, "videos": len(group), "beats": beats, "misses": misses,
                     "median_d7_views": median([v["views"] for v in group]), "verdict": verdict})
    return rows


def series_stats(videos, channel):
    """Each series' median, its US share, and whether it should be retired."""
    groups = {}
    for video in videos:
        groups.setdefault(video["series"], []).append(video)
    rows = []
    for key, group in sorted(groups.items()):
        med = median([v["views"] for v in group])
        ratio = (med / channel["median_d7_views"]) if channel["median_d7_views"] else None
        rows.append({"series": key, "videos": len(group), "median_d7_views": med,
                     "us_share": mean([v["us_share"] for v in group]), "ratio": ratio,
                     "retire": bool(len(group) >= RETIRE_MIN and ratio is not None and ratio < RETIRE_RATIO)})
    return rows


def on_set_check(videos):
    """The last 7 days only: more than 1 in 5 On Set videos asks for a new series."""
    count = sum(1 for v in videos if v["series"] == "on_set")
    share = count / len(videos) if videos else 0.0
    return {"videos": count, "of": len(videos), "share": round(share, 4),
            "split": bool(videos) and share > ON_SET_SHARE, "window_days": SHORT_WINDOW_DAYS}


def source_stats(videos, channel, weights):
    """Lead source families against the channel median, US-weighted, with the proposed weight."""
    groups = {}
    for video in videos:
        groups.setdefault(video["source"], []).append(video)
    rows = []
    for key, group in sorted(groups.items()):
        med = median([v["views"] for v in group])
        ratio = (med / channel["median_d7_views"]) if channel["median_d7_views"] else None
        share = mean([v["us_share"] for v in group])
        us_factor = (share / channel["us_share"]) if (share is not None and channel["us_share"]) else None
        weighted = (ratio * us_factor) if (ratio is not None and us_factor is not None) else ratio
        old = weights.get(key)
        proposed = None
        if old is not None and weighted is not None:
            step = min(max(weighted, 1 - STEP), 1 + STEP)
            proposed = round(min(max(old * step, WEIGHT_MIN), WEIGHT_MAX), 2)
        rows.append({"source": key, "videos": len(group), "median_d7_views": med,
                     "us_share": share, "ratio": ratio, "weighted_ratio": weighted,
                     "old": old, "proposed": proposed,
                     "move": ("up" if proposed is not None and proposed > old else
                              "down" if proposed is not None and proposed < old else "hold")})
    return rows


def mix_stats(videos):
    groups = {}
    for video in videos:
        groups.setdefault(video["slot_type"], []).append(video)
    return {key: {"videos": len(group), "median_d7_views": median([v["views"] for v in group])}
            for key, group in sorted(groups.items())}


def usable_weights():
    return {key: float(value) for key, value in _dict(CFG.get("lead_sources")).items()
            if not key.startswith("_") and isinstance(value, (int, float))}


# ---------------------------------------------------------------- research/friday/state.json

def state_path():
    return FRIDAY / "state.json"


def load_state():
    """The review's memory: the last apply day and the decisions already made."""
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state):
    FRIDAY.mkdir(parents=True, exist_ok=True)
    pl._write_atomic(state_path(), (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def record_decisions(state, rows, day):
    """Keep this week's promote/drop verdicts so a later review does not propose them again."""
    promoted = state.get("promoted") if isinstance(state.get("promoted"), dict) else {}
    dropped = state.get("dropped") if isinstance(state.get("dropped"), dict) else {}
    added = []
    for row in rows:
        if row["verdict"] == "promote to proven" and row["key"] not in promoted:
            promoted[row["key"]] = day.isoformat()
            added.append(f"promoted {row['key']}")
        elif row["verdict"] == "drop" and row["key"] not in dropped:
            dropped[row["key"]] = day.isoformat()
            added.append(f"dropped {row['key']}")
    state["promoted"], state["dropped"] = promoted, dropped
    return added


def apply_allowed(state, day):
    """At most one --apply per 7 days; (True, '') when it may run."""
    last = as_day(_dict(state).get("lead_sources_updated_at"))
    if last and 0 <= (day - last).days < APPLY_DAYS:
        return False, (f"config.json is unchanged: the weights were applied on {last.isoformat()}, "
                       f"and --apply runs at most once per {APPLY_DAYS} days")
    return True, ""


# ---------------------------------------------------------------- config.json (only lead_sources)

def _block(text, key):
    """The [start, end) of the {...} that follows "key": in text, by matching braces."""
    match = re.search(r'"%s"\s*:\s*\{' % re.escape(key), text)
    if not match:
        return None
    start = match.end() - 1
    depth = 0
    i = start
    while i < len(text):
        char = text[i]
        if char == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return start, i + 1
        i += 1
    return None


def _set_number(block, key, value):
    """Replace one key's number only when the key starts its line: never text inside "_note"."""
    pattern = re.compile(r'(?m)^([ \t]*"%s"[ \t]*:[ \t]*)(-?\d+(?:\.\d+)?)' % re.escape(key))
    return pattern.subn(lambda m: m.group(1) + json.dumps(round(float(value), 2)), block, count=1)


def apply_weights(proposed):
    """Write the new numbers into config.json's lead_sources block and nowhere else.

    The file is handled as bytes: a UTF-8 BOM, CRLF line endings, emojis and every key's order come
    out exactly as they went in, because only the matched number is replaced. The result is parsed
    again before it is written, so a broken config can never land. Returns the changes written.
    """
    if not proposed or not CONFIG.exists():
        return []
    raw = CONFIG.read_bytes()
    bom = BOM if raw.startswith(BOM) else b""
    text = raw[len(bom):].decode("utf-8")
    old = _dict(json.loads(text).get("lead_sources"))
    span = _block(text, "lead_sources")
    if span is None:
        return []
    start, end = span
    block, changes = text[start:end], []
    for key, value in proposed.items():
        if not isinstance(old.get(key), (int, float)) or old[key] is True:
            continue
        if abs(float(old[key]) - float(value)) < 1e-9:
            continue
        block, count = _set_number(block, key, value)
        if count:
            changes.append({"key": key, "old": old[key], "new": round(float(value), 2)})
    if not changes:
        return []
    new_text = text[:start] + block + text[end:]
    json.loads(new_text)                             # never write a broken config
    pl._write_atomic(CONFIG, bom + new_text.encode("utf-8"))
    CFG.setdefault("lead_sources", {}).update({c["key"]: c["new"] for c in changes})
    return changes


# ---------------------------------------------------------------- the review

def review(day=None, apply=False):
    """Work out the week and write the report. Returns the machine form (also saved as JSON)."""
    day = as_day(day) or pl.us_today()
    notes = []
    videos = load_videos(notes=notes)
    report = {"date": day.isoformat(), "generated_at": pl.now(), "videos": len(videos),
              "enough_data": len(videos) >= MIN_VIDEOS, "applied": False, "changes": [],
              "notes": notes}
    if not report["enough_data"]:
        report["message"] = (f"not enough data yet: {len(videos)} video(s) with d7 numbers, "
                             f"{MIN_VIDEOS} are needed")
        write_report(report)
        return report

    recent = window(videos, day, WINDOW_DAYS)
    last_week = window(videos, day, SHORT_WINDOW_DAYS)
    channel = channel_stats(videos, day)
    state = load_state()
    weights = usable_weights()
    exp = experiments(recent, channel["median_d7_views"], state)
    series = series_stats(recent, channel)
    sources = source_stats(recent, channel, weights)
    on_set = on_set_check(last_week)
    mix = mix_stats(recent)
    ranked = sorted(recent, key=lambda v: (-v["views"], v["id"]))
    propose = {s["source"]: s["proposed"] for s in sources
               if s["proposed"] is not None and s["proposed"] != s["old"]}
    report.update({
        "channel": channel,
        "window": {"days": WINDOW_DAYS, "videos": len(recent),
                   "short_days": SHORT_WINDOW_DAYS, "short_videos": len(last_week)},
        "best": ranked[:3],
        "worst": ranked[::-1][:3],
        "experiments": exp,
        "series": series,
        "on_set": on_set,
        "sources": sources,
        "mix": mix,
        "proposed": {
            "lead_sources": propose,
            "promote": [e["key"] for e in exp if e["verdict"] == "promote to proven"],
            "drop": [e["key"] for e in exp if e["verdict"] == "drop"],
            "retire": [s["series"] for s in series if s["retire"]],
            "split_on_set": on_set["split"],
        },
        "rules": rule_lines(channel),
        "proposals": proposal_lines(exp, series, sources, on_set, propose),
    })
    decisions = record_decisions(state, exp, day)
    if decisions:
        report["decisions"] = decisions
        save_state(state)                         # a done decision is never proposed again
    write_report(report)                          # the report lands even if config.json is locked
    if apply:
        allowed, note = apply_allowed(state, day)
        if not allowed:
            report["apply_note"] = note
            report["proposals"].append(note)
        else:
            try:
                changes = apply_weights(propose)
            except pl.CardError as e:             # a locked config is an answer, not a crash
                report["apply_error"] = str(e)
                report["proposals"].append(f"config.json was not written: {e}")
                changes = []
            report["changes"] = changes
            report["applied"] = bool(changes)
            if "apply_error" not in report:        # a locked config may be retried; a done apply waits 7 days
                state["lead_sources_updated_at"] = day.isoformat()
                save_state(state)
            if changes:
                report["proposals"] = report["proposals"] + [
                    "config.json written: " + ", ".join(
                        f"{c['key']} {c['old']} -> {c['new']}" for c in changes)]
        write_report(report)
    elif propose:
        report["proposals"].append(
            "config.json is unchanged; run py friday.py --apply to write these weights.")
        write_report(report)
    return report


def rule_lines(channel):
    return [
        f"Channel median: {_num(channel['median_d7_views'])} d7 {channel.get('basis', 'views')} "
        f"({channel['videos']} video(s) from {channel['window']}).",
        "Only videos published in the last 28 days are compared: experiments, series and lead "
        "sources all use that same window.",
        f"An experiment beats when its d7 {channel.get('basis', 'views')} are above the median; two beats "
        "promote it to proven, "
        "three misses drop it, and a decision is not proposed again.",
        f"A series under {RETIRE_RATIO:g}x the channel median over {RETIRE_MIN}+ videos is flagged retire?.",
        f"On Set above 1 in 5 of the last {SHORT_WINDOW_DAYS} days asks for a new series split out of it.",
        f"A lead source's weight moves by at most {STEP:.0%} a week and stays inside "
        f"{WEIGHT_MIN:g}-{WEIGHT_MAX:g}, by its median ratio to the channel (US-weighted).",
    ]


def proposal_lines(exp, series, sources, on_set, propose):
    lines = []
    for e in exp:
        if e["verdict"] == "promote to proven":
            lines.append(f"promote to proven: {e['key']} (beat the median {e['beats']} time(s) "
                         f"in {e['videos']} video(s))")
        elif e["verdict"] == "drop":
            lines.append(f"drop: {e['key']} (missed the median {e['misses']} time(s) "
                         f"in {e['videos']} video(s))")
    for s in series:
        if s["retire"]:
            lines.append(f"retire? {s['series']}: {_num(s['median_d7_views'])} d7 views, "
                         f"{s['ratio']:.2f}x the channel median over {s['videos']} videos")
    if on_set["split"]:
        lines.append(f"split a new series out of On Set: {on_set['videos']} of {on_set['of']} videos "
                     f"({on_set['share']:.0%}) in the last {SHORT_WINDOW_DAYS} days")
    for s in sources:
        if s["proposed"] is None or s["proposed"] == s["old"]:
            continue
        lines.append(f"weight {s['move']} {s['source']}: {s['old']} -> {s['proposed']} "
                     f"(ratio {s['weighted_ratio']:.2f})")
    if not lines:
        lines.append("nothing to change this week")
    return lines


# ---------------------------------------------------------------- the outputs

def write_report(report):
    FRIDAY.mkdir(parents=True, exist_ok=True)
    stem = report["date"]
    (FRIDAY / f"{stem}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    (FRIDAY / f"{stem}.md").write_text(render_md(report), encoding="utf-8")
    if report.get("enough_data"):
        STRATEGY.write_text(render_strategy(report), encoding="utf-8")


def _video_row(v):
    share = f"{float(v['us_share']) * 100:.0f}%" if v["us_share"] is not None else "-"
    avg = (f"{float(v['avg_view_percentage']):.1f}%"
           if v["avg_view_percentage"] is not None else "-")
    title = str(v["title"]).replace("|", "/")[:60]
    return f"| {v['id']} {title} | {v['series']} | {v['views']:,} | {avg} | {share} |"


def render_md(report):
    md = [f"# Friday report: {report['date']}", ""]
    if not report.get("enough_data"):
        md += [f"**{report['message']}.**", "",
               "A video counts once its d7 snapshot is in (metrics_pull.py keeps it the first time a "
               "video is 7 days old). Nothing was changed: no config weight, no experiment, no "
               "strategy.md.", ""]
        return "\n".join(md)
    channel = report["channel"]
    md += [f"{report['videos']} video(s) with d7 numbers · channel median "
           f"**{_num(channel['median_d7_views'])}** d7 {channel.get('basis', 'views')} ({channel['videos']} from "
           f"{channel['window']})", ""]
    if report.get("notes"):
        md += [f"- {line}" for line in report["notes"]] + [""]
    for title, rows in (("Best 3", report["best"]), ("Worst 3", report["worst"])):
        md += [f"## {title}", "",
               f"| Video | Series | d7 {channel.get('basis', 'views')} | Avg % viewed | US share |",
               "|---|---|---|---|---|"]
        md += [_video_row(v) for v in rows]
        md.append("")
    md += ["## Rules applied", ""] + [f"- {line}" for line in report["rules"]] + [""]
    md += ["## Proposed changes", ""] + [f"- {line}" for line in report["proposals"]]
    if report.get("applied"):
        md += ["", "Already applied to config.json."]
    md += ["", "## Experiments", "", "| Experiment | Videos | Beats | Misses | Verdict |",
           "|---|---|---|---|---|"]
    md += [f"| {e['key']} | {e['videos']} | {e['beats']} | {e['misses']} | {e['verdict']} |"
           for e in report["experiments"]] or ["| (none) | | | | |"]
    md += ["", "## Series", "", "| Series | Videos | d7 median | US share | Ratio | Flag |",
           "|---|---|---|---|---|---|"]
    for s in report["series"]:
        share = f"{s['us_share'] * 100:.0f}%" if s["us_share"] is not None else "-"
        ratio = f"{s['ratio']:.2f}x" if s["ratio"] is not None else "-"
        md.append(f"| {s['series']} | {s['videos']} | {_num(s['median_d7_views'])} | {share} | "
                  f"{ratio} | {'retire?' if s['retire'] else ''} |")
    md += ["", "## Lead sources", "",
           "| Source | Videos | d7 median | US share | Ratio | Weight | Proposed |",
           "|---|---|---|---|---|---|---|"]
    for s in report["sources"]:
        share = f"{s['us_share'] * 100:.0f}%" if s["us_share"] is not None else "-"
        ratio = f"{s['weighted_ratio']:.2f}" if s["weighted_ratio"] is not None else "-"
        md.append(f"| {s['source']} | {s['videos']} | {_num(s['median_d7_views'])} | {share} | "
                  f"{ratio} | {s['old'] if s['old'] is not None else '-'} | "
                  f"{s['proposed'] if s['proposed'] is not None else '-'} |")
    mix = report["mix"]
    md += ["", "## Mix", "", "| Kind | Videos | d7 median |", "|---|---|---|"]
    md += [f"| {key} | {val['videos']} | {_num(val['median_d7_views'])} |" for key, val in mix.items()]
    md += ["", f"On Set: {report['on_set']['videos']} of {report['on_set']['of']} videos "
               f"in the last {SHORT_WINDOW_DAYS} days ({report['on_set']['share']:.0%}).", ""]
    return "\n".join(md)


def render_strategy(report):
    """The short page the planner and the Maker read every morning."""
    mix = report["mix"]
    target = {k: v for k, v in _dict(CFG.get("content_mix")).items()
              if not k.startswith("_") and isinstance(v, int)}
    channel = report["channel"]
    series = report["series"]
    sources = report["sources"]
    push = [s["series"] for s in series
            if s["videos"] >= 2 and s["ratio"] is not None and s["ratio"] >= 1.2]
    retire = [s for s in series if s["retire"]]
    up = [s for s in sources if s["move"] == "up"]
    down = [s for s in sources if s["move"] == "down"]
    lines = [f"# Strategy (Friday {report['date']})", "",
             f"Channel median: {_num(channel['median_d7_views'])} d7 {channel.get('basis', 'views')} "
             f"({channel['window']}).", "",
             "## This week's mix", ""]
    for key in ("proven", "experiment", "trend"):
        val = mix.get(key)
        goal = f" (config {target[key]})" if key in target else ""
        lines.append(f"- {key}: {val['videos'] if val else 0} video(s)"
                     + (f", median {_num(val['median_d7_views'])} d7 {channel.get('basis', 'views')}" if val else "")
                     + goal + ".")
    lines += ["", "## Series", ""]
    lines.append(f"- Push: {', '.join(push)}." if push else "- Push: none clear yet.")
    lines.append("- Retire: " + "; ".join(
        f"{s['series']} ({s['ratio']:.2f}x the channel median over {s['videos']} videos)"
        for s in retire) + "." if retire else "- Retire: none.")
    if report["on_set"]["split"]:
        lines.append(f"- Split a new series out of On Set: {report['on_set']['videos']} of "
                     f"{report['on_set']['of']} videos in the last {SHORT_WINDOW_DAYS} days "
                     f"({report['on_set']['share']:.0%}).")

    def fmt(rows):
        return ", ".join(f"{s['source']} {s['old']} -> {s['proposed']}" for s in rows)

    lines += ["", "## Lead sources", ""]
    lines.append(f"- Up: {fmt(up)}." if up else "- Up: none.")
    lines.append(f"- Down: {fmt(down)}." if down else "- Down: none.")
    lines += ["", "## Experiments", "",
              f"- Promoted to proven: {', '.join(report['proposed']['promote']) or 'none'}.",
              f"- Dropped: {', '.join(report['proposed']['drop']) or 'none'}.", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- command line

def print_review(report):
    print(report.get("message") or
          f"{report['videos']} video(s); channel median "
          f"{_num(report['channel']['median_d7_views'])} d7 {report['channel'].get('basis', 'views')}")
    if report.get("enough_data"):
        for line in report["proposals"]:
            print(f"  {line}")
        if report["changes"]:
            print(f"config.json: {len(report['changes'])} weight(s) written")
        elif report.get("apply_note"):
            pass                                     # already in the proposals, word for word
        else:
            print("config.json unchanged (add --apply to write the proposed weights)")
    print(f"Report: {FRIDAY / (report['date'] + '.md')}")
    if report.get("enough_data"):
        print(f"Strategy: {STRATEGY}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the proposed lead_sources weights into config.json")
    ap.add_argument("--date", default="", help="the Friday to review (YYYY-MM-DD); default today")
    args = ap.parse_args(argv)
    if args.date and as_day(args.date) is None:
        print("refused: --date must be YYYY-MM-DD")
        return 1
    report = review(day=args.date or None, apply=args.apply)
    print_review(report)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
