# -*- coding: utf-8 -*-
"""Knowledge library: what the team knows about YouTube, kept fresh (AUTOMATION_PLAN.md section 7b).

    py library_miner.py weekly            # Friday: new uploads + transcripts, policy pages, rules, playbook, changelog
    py library_miner.py pages             # policy pages only (cheap; the conductor may run it daily)
    py library_miner.py rules             # no network: re-date the rules, rebuild playbook.md
    py library_miner.py inbox             # new videos waiting for the weekly review
    py library_miner.py read <video_id>   # the Maker has judged it
    py library_miner.py add --area packaging --applies shorts --tier creator --source "..." --rule "..."
    py library_miner.py confirm R012 --source "..." [--tier creators]
    py library_miner.py retire R055 --why "..."

Files in knowledge/:
    sources.json   the watch list: YouTube's own channels, vidIQ, strategy creators, your playlist, policy pages
    rules.csv      one claim per line: where it applies, how strong the evidence is, when it was last confirmed
    playbook.md    rebuilt from the rules; what the Maker and the Checker read
    changelog.md   what changed, newest first; what you read (also in the Friday digest)
    inbox/         transcripts of new videos, waiting for the Maker's weekly review
    pages/         a snapshot of each policy page every time its text changes

Evidence: our own numbers > YouTube's own statements > data studies > several creators > one creator.
Only "own" and "youtube" rules are binding; "data" and "creators" are advice to test; one creator alone is
"watch" until something else confirms it. A rule not confirmed for 120 days goes stale and is re-checked.
A changed policy page raises a red alert (a pop-up) the same day.
"""
import argparse
import csv
import difflib
import hashlib
import html
import io
import json
import re
import shutil
import sys
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pipeline as pl  # noqa: E402
from clip_finder import parse_vtt, ytdlp  # noqa: E402

ROOT = pl.ROOT
KNOW = ROOT / "knowledge"
SOURCES = KNOW / "sources.json"
RULES = KNOW / "rules.csv"
PLAYBOOK = KNOW / "playbook.md"
CHANGELOG = KNOW / "changelog.md"
STATE = KNOW / "state.json"
INBOX = KNOW / "inbox"
PAGES = KNOW / "pages"

FIELDS = ["id", "area", "applies", "rule", "tier", "status", "sources", "first_seen", "last_confirmed", "note"]
TIERS = ["own", "youtube", "data", "creators", "creator"]           # strongest first
BASE_STATUS = {"own": "binding", "youtube": "binding", "data": "advice", "creators": "advice", "creator": "watch"}
STATUSES = ("binding", "advice", "watch", "stale", "retired")
AREAS = ("policy", "monetization", "algorithm", "packaging", "format", "audience", "growth", "analytics", "rights",
         "workflow")
APPLIES = ("shorts", "long", "both")
TIER_WORDS = {"own": "our own numbers", "youtube": "YouTube's own statement", "data": "data study",
              "creators": "several creators", "creator": "one creator"}
PAGE_NOISE = {"Was this helpful?", "Yes No", "Yes", "No", "Submit", "How can we improve it?", "Need more help?",
              "Try these next steps:", "Send feedback", "true", "false"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


class LibraryError(Exception):
    pass


def today_str(today=None):
    return (today or date.today()).isoformat()


def _json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_text(path, text):
    pl._write_atomic(path, text.encode("utf-8"))


def load_sources():
    src = _json(SOURCES, None)
    if not isinstance(src, dict):
        raise LibraryError(f"{SOURCES} is missing or not JSON")
    return src


def load_state():
    state = _json(STATE, {})
    for key in ("seen", "inbox", "pages", "rules", "fails"):
        state.setdefault(key, {})
    return state


def save_state(state):
    _write_text(STATE, json.dumps(state, indent=2, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- rules

def load_rules():
    if not RULES.exists():
        return []
    with open(RULES, newline="", encoding="utf-8") as f:
        return [{k: (r.get(k) or "").strip() for k in FIELDS} for r in csv.DictReader(f)]


def save_rules(rules):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    for r in rules:
        w.writerow({k: r.get(k, "") for k in FIELDS})
    _write_text(RULES, buf.getvalue())


def _as_date(text):
    try:
        return date.fromisoformat(text[:10])
    except (TypeError, ValueError):
        return None


def status_of(rule, today, stale_days):
    if rule.get("status") == "retired":
        return "retired"
    seen = _as_date(rule.get("last_confirmed")) or _as_date(rule.get("first_seen"))
    if seen is None or (today - seen).days > stale_days:
        return "stale"
    return BASE_STATUS.get(rule.get("tier"), "watch")


def refresh(rules, today, stale_days):
    """Work each rule's status out from its tier and its date; returns [(id, old, new)]."""
    changes = []
    for r in rules:
        new = status_of(r, today, stale_days)
        if new != r.get("status"):
            changes.append((r["id"], r.get("status") or "-", new))
            r["status"] = new
    return changes


def _check(value, allowed, what):
    if value not in allowed:
        raise LibraryError(f"{what} must be one of {', '.join(allowed)}, not {value!r}")


def find_rule(rules, rid):
    for r in rules:
        if r["id"].upper() == (rid or "").upper():
            return r
    raise LibraryError(f"no rule {rid!r} in {RULES.name}")


def add_rule(rules, area, applies, tier, source, rule, note="", today=None):
    _check(area, AREAS, "area")
    _check(applies, APPLIES, "applies")
    _check(tier, TIERS, "tier")
    text = re.sub(r"\s+", " ", rule or "").strip()
    if len(text) < 12 or not (source or "").strip():
        raise LibraryError("a rule needs its words (12+ characters) and where it came from (--source)")
    if any(r["rule"].lower() == text.lower() for r in rules):
        raise LibraryError("that rule is already in the library: confirm it instead")
    num = max([int(r["id"][1:]) for r in rules if re.fullmatch(r"R\d+", r["id"])] or [0]) + 1
    day = today_str(today)
    new = {"id": f"R{num:03d}", "area": area, "applies": applies, "rule": text, "tier": tier, "status": "",
           "sources": source.strip(), "first_seen": day, "last_confirmed": day, "note": (note or "").strip()}
    rules.append(new)
    return new


def confirm_rule(rules, rid, source, tier=None, today=None):
    r = find_rule(rules, rid)
    if r["status"] == "retired":
        raise LibraryError(f"{rid} is retired; add a new rule if it holds again")
    if tier:
        _check(tier, TIERS, "tier")
        if TIERS.index(tier) < TIERS.index(r["tier"]):         # only ever stronger
            r["tier"] = tier
    if source and source.strip() not in r["sources"]:
        r["sources"] = f"{r['sources']}; {source.strip()}" if r["sources"] else source.strip()
    r["last_confirmed"] = today_str(today)
    if r["status"] == "stale":
        r["status"] = ""
    return r


def retire_rule(rules, rid, why, today=None):
    if not (why or "").strip():
        raise LibraryError("say why the rule is retired (--why), for example the newer YouTube statement")
    r = find_rule(rules, rid)
    r["status"] = "retired"
    stamp = f"Retired {today_str(today)}: {why.strip()}"
    r["note"] = f"{r['note']} {stamp}".strip()
    return r


def counts(rules):
    c = {s: 0 for s in STATUSES}
    for r in rules:
        c[r.get("status") or "watch"] = c.get(r.get("status") or "watch", 0) + 1
    return c


def build_playbook(rules, today=None):
    """What the Maker and the Checker read: Shorts rules only, strongest first."""
    use = [r for r in rules if r["applies"] in ("shorts", "both")]
    c = counts(use)
    out = [f"# Playbook ({today_str(today)})", "",
           "Built by `library_miner.py` from `rules.csv`; do not edit by hand.",
           f"{c['binding']} rules we follow, {c['advice']} pieces of advice to test, {c['watch']} claims we watch, "
           f"{c['stale']} to re-check.", ""]
    sections = [
        ("binding", "Rules we follow", "From YouTube itself or from our own numbers. Breaking one is a failed gate."),
        ("advice", "Advice to test", "From data studies or several creators agreeing. Use it; an experiment slot "
                                     "can prove or drop it."),
        ("stale", "To re-check", "Not confirmed for a long time. Re-check before leaning on it."),
        ("watch", "Watching", "One creator's claim. Do not change how we work because of it."),
    ]
    for status, title, about in sections:
        rows = [r for r in use if r["status"] == status]
        if not rows:
            continue
        out += [f"## {title}", "", about, ""]
        for area in AREAS:
            area_rows = [r for r in rows if r["area"] == area]
            if not area_rows:
                continue
            out.append(f"**{area.capitalize()}**")
            for r in area_rows:
                note = f" *{r['note']}*" if r["note"] else ""
                out.append(f"- {r['rule']} ({r['id']}, {TIER_WORDS.get(r['tier'], r['tier'])}){note}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def rule_changes(rules, snapshot):
    """What changed since the last changelog: added, removed, status moves, reworded."""
    now = {r["id"]: r for r in rules}
    lines = []
    for rid, r in now.items():
        old = snapshot.get(rid)
        if old is None:
            lines.append(f"New rule {rid} ({r['status']}, {TIER_WORDS.get(r['tier'], r['tier'])}): {r['rule']}")
        elif old.get("status") != r["status"]:
            lines.append(f"{rid} {old.get('status')} -> {r['status']}: {r['rule']}")
        elif old.get("rule") != r["rule"]:
            lines.append(f"{rid} reworded: {r['rule']}")
    for rid, old in snapshot.items():
        if rid not in now:
            lines.append(f"{rid} removed: {old.get('rule', '')}")
    return lines


def snapshot_of(rules):
    return {r["id"]: {"status": r["status"], "rule": r["rule"]} for r in rules}


# ---------------------------------------------------------------- YouTube: new uploads and transcripts

def list_videos(url, limit):
    rows = []
    for line in ytdlp(["--flat-playlist", "--playlist-end", str(limit), "--print",
                       "%(id)s|%(duration)s|%(channel)s|%(title)s", url], timeout=180):
        parts = line.split("|", 3)
        if len(parts) == 4 and re.fullmatch(r"[A-Za-z0-9_-]{11}", parts[0]):
            secs = float(parts[1]) if re.fullmatch(r"\d+(\.\d+)?", parts[1]) else None
            rows.append({"id": parts[0], "seconds": secs, "channel": "" if parts[2] == "NA" else parts[2],
                         "title": parts[3]})
    return rows


def vtt_text(raw):
    """Plain text from a VTT file. YouTube's auto-captions roll: each new line repeats the last one, and only
    the lines with word timings carry new words, so those are the ones kept."""
    if "<c>" in raw:
        parts = [re.sub(r"<[^>]+>", "", line).strip() for line in raw.splitlines() if "<c>" in line]
    else:
        parts = [c["text"] for c in parse_vtt(raw)]
    words = re.sub(r"\s+", " ", " ".join(parts)).strip().split(" ")
    return "\n".join(" ".join(words[i:i + 120]) for i in range(0, len(words), 120)) if words != [""] else ""


def transcript(vid):
    """(meta, text) for one video, or (meta, "") when it has no English captions."""
    folder = KNOW / "_subs"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        out = ytdlp(["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en.*,en",
                     "--sub-format", "vtt", "--no-simulate", "--print", "%(upload_date)s|%(channel)s|%(title)s",
                     "-o", str(folder / f"{vid}.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"], timeout=180)
        meta = {}
        for line in out:
            p = line.split("|", 2)
            if len(p) == 3 and re.fullmatch(r"\d{8}|NA", p[0]):
                meta = {"uploaded": p[0], "channel": p[1], "title": p[2]}
        files = sorted(folder.glob(f"{vid}*.vtt"), key=lambda f: ("orig" not in f.name, f.name))
        text = vtt_text(files[0].read_text(encoding="utf-8", errors="replace")) if files else ""
        return meta, text
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _already_read(src):
    folder = ROOT / src["already_read"] if src.get("already_read") else None
    if not folder or not folder.is_dir():
        return set()
    return {p.stem for p in folder.glob("*.txt") if re.fullmatch(r"[A-Za-z0-9_-]{11}", p.stem)}


def mine(sources, state, today=None, list_fn=list_videos, transcript_fn=transcript):
    """New uploads from the watch list into knowledge/inbox/. The first sight of a channel only remembers what
    is already there (no backlog flood); the playlist starts from the transcripts we already have."""
    day = today_str(today)
    report = {"sources": [], "fetched": [], "no_captions": []}
    limit = int(sources.get("list_limit", 15))
    watched = sources.get("channels", []) + sources.get("playlists", [])
    for book in ("seen", "fails"):                              # a source taken off the list is forgotten
        for key in [k for k in state[book] if k not in {s["url"] for s in watched}]:
            del state[book][key]
    for src in watched:
        key = src["url"]
        entry = {"name": src["name"], "new": 0, "baseline": False, "error": ""}
        report["sources"].append(entry)
        listing = list_fn(key, int(src.get("list_limit", limit)))
        if not listing:
            fails = state["fails"].get(key, 0) + 1
            state["fails"][key] = fails
            entry["error"] = "could not list its videos"
            if fails == 3:
                pl.alert("yellow", "library", f"The library cannot read {src['name']}",
                         f"{key} gave no videos three runs in a row; the channel may have moved.")
            continue
        state["fails"].pop(key, None)
        first_time = key not in state["seen"]
        seen = set(state["seen"].get(key, []))
        if first_time:
            if src.get("already_read"):
                seen = _already_read(src)
            else:
                seen = {v["id"] for v in listing}
                entry["baseline"] = True
        todo = []
        for v in listing:
            if v["id"] in seen:
                continue
            if not src.get("all_new") and v["seconds"] is not None and v["seconds"] < float(sources.get("min_seconds", 90)):
                seen.add(v["id"])                               # a Short: nothing to learn from its captions
                continue
            todo.append(v)
        for v in todo[: int(src.get("max_new", sources.get("max_new_per_source", 3)))]:
            meta, text = transcript_fn(v["id"])
            seen.add(v["id"])
            title = meta.get("title") or v["title"]
            channel = meta.get("channel") or v["channel"] or src["name"]
            if not text:
                report["no_captions"].append(v["id"])
                continue
            INBOX.mkdir(parents=True, exist_ok=True)
            _write_text(INBOX / f"{v['id']}.txt",
                        f"VIDEO: {title}\nCHANNEL: {channel}\nID: {v['id']}\nUPLOADED: {meta.get('uploaded', 'NA')}\n"
                        f"SOURCE: {src['name']} ({src.get('tier', 'creators')})\n\n{text}\n")
            state["inbox"][v["id"]] = {"title": title, "channel": channel, "source": src["name"],
                                       "tier": src.get("tier", "creators"), "fetched": day, "read": None}
            report["fetched"].append(v["id"])
            entry["new"] += 1
        state["seen"][key] = sorted(seen)
    return report


# ---------------------------------------------------------------- policy pages

def page_lines(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en"})
    raw = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace")
    m = re.search(r"<article\b.*?</article>", raw, re.S)
    body = m.group(0) if m else raw
    body = re.sub(r"(?is)<(script|style|noscript|svg|template)\b.*?</\1>", " ", body)
    body = re.sub(r"(?i)<(br|/p|/li|/h\d|/tr|/div|/section|/td)\b[^>]*>", "\n", body)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.splitlines()]
    return [ln for ln in lines if ln and ln not in PAGE_NOISE]


def _hash(lines):
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def check_pages(sources, state, today=None, page_fn=page_lines):
    """Compare each policy page with its last snapshot. A change saves a new snapshot and raises a red alert."""
    day = today_str(today)
    report = {"checked": 0, "changed": [], "errors": []}
    for page in sources.get("pages", []):
        slug, prev = page["slug"], state["pages"].get(page["slug"], {})
        try:
            lines = page_fn(page["url"])
            if len(lines) < 5:
                raise LibraryError("the page came back nearly empty")
        except Exception as exc:  # noqa: BLE001 - a page that will not load is reported, never fatal
            fails = prev.get("fails", 0) + 1
            state["pages"][slug] = {**prev, "fails": fails}
            report["errors"].append(f"{page['name']}: {exc}")
            if fails == 3:
                pl.alert("yellow", "library", f"Policy page unreadable: {page['name']}",
                         f"{page['url']} failed three checks in a row: {exc}")
            continue
        report["checked"] += 1
        digest = _hash(lines)
        folder = PAGES / slug
        if prev.get("hash") == digest:
            state["pages"][slug] = {**prev, "checked": day, "fails": 0}
            continue
        old_file = folder / f"{prev['snapshot']}.txt" if prev.get("snapshot") else None
        old = old_file.read_text(encoding="utf-8").splitlines() if old_file and old_file.exists() else None
        _write_text(folder / f"{day}.txt", "\n".join(lines) + "\n")
        state["pages"][slug] = {"hash": digest, "snapshot": day, "checked": day, "fails": 0, "url": page["url"]}
        if old is None:
            continue                                            # first snapshot: nothing to compare with yet
        diff = [d for d in difflib.ndiff(old, lines) if d[:2] in ("+ ", "- ")]
        added = [d[2:] for d in diff if d.startswith("+ ")]
        removed = [d[2:] for d in diff if d.startswith("- ")]
        change = {"name": page["name"], "url": page["url"], "added": added[:8], "removed": removed[:8],
                  "n_added": len(added), "n_removed": len(removed), "before": prev["snapshot"], "after": day}
        report["changed"].append(change)
        sample = (added or removed or [""])[0][:220]
        pl.alert("red", "library", f"YouTube changed a policy page: {page['name']}",
                 f"{len(added)} lines added, {len(removed)} removed since {prev['snapshot']}. First change: {sample} "
                 f"Snapshots in knowledge/pages/{slug}/. The Maker reviews the rules it touches.")
    return report


# ---------------------------------------------------------------- changelog

def changelog_entry(day, mined, pages, rule_lines, rules, inbox_waiting):
    out = [f"## {day}", ""]
    if mined is not None:
        got = [s for s in mined["sources"] if s["new"]]
        if got:
            out.append("- New videos read into the inbox: " + ", ".join(f"{s['name']} {s['new']}" for s in got) + ".")
        else:
            out.append("- No new videos on the watch list.")
        base = [s["name"] for s in mined["sources"] if s["baseline"]]
        if base:
            out.append("- Started watching: " + ", ".join(base) + " (their older videos are skipped).")
        bad = [f"{s['name']} ({s['error']})" for s in mined["sources"] if s["error"]]
        if bad:
            out.append("- Could not read: " + ", ".join(bad) + ".")
        if mined["no_captions"]:
            out.append(f"- {len(mined['no_captions'])} new video(s) had no English captions.")
    if pages is not None:
        if pages["changed"]:
            for c in pages["changed"]:
                first = (c["added"] or c["removed"] or [""])[0][:200]
                out.append(f"- **Policy page changed: {c['name']}** (+{c['n_added']} / -{c['n_removed']} lines): {first}")
        else:
            out.append(f"- Policy pages: {pages['checked']} checked, no change.")
        if pages["errors"]:
            out.append("- Policy pages not reachable: " + "; ".join(pages["errors"]) + ".")
    for line in rule_lines:
        out.append(f"- {line}")
    c = counts(rules)
    out.append(f"- Library: {c['binding']} rules, {c['advice']} advice, {c['watch']} watch, {c['stale']} stale, "
               f"{c['retired']} retired. {inbox_waiting} video(s) waiting for the weekly review.")
    return "\n".join(out) + "\n"


def write_changelog(entry):
    head = "# Knowledge changelog\n\nWhat the library learned or changed, newest first.\n"
    old = CHANGELOG.read_text(encoding="utf-8") if CHANGELOG.exists() else ""
    body = (old[len(head):] if old.startswith(head) else old).strip("\n")
    _write_text(CHANGELOG, head + "\n" + entry + ("\n" + body + "\n" if body else ""))


def waiting(state):
    return [vid for vid, v in state["inbox"].items() if not v.get("read")]


# ---------------------------------------------------------------- runs

def run(mode, today=None, list_fn=list_videos, transcript_fn=transcript, page_fn=page_lines):
    """mode: weekly (everything), pages (policy pages only) or rules (offline)."""
    today = today or date.today()
    sources, state = load_sources(), load_state()
    mined = mine(sources, state, today, list_fn, transcript_fn) if mode == "weekly" else None
    pages = check_pages(sources, state, today, page_fn) if mode in ("weekly", "pages") else None
    rules = load_rules()
    refresh(rules, today, int(sources.get("stale_days", 120)))
    save_rules(rules)
    _write_text(PLAYBOOK, build_playbook(rules, today))
    lines = rule_changes(rules, state["rules"]) if state["rules"] else []
    if not state["rules"]:
        lines = [f"Library started with {len(rules)} rules from your research playlist."]
    if mode == "weekly" or lines or (pages and pages["changed"]):
        write_changelog(changelog_entry(today.isoformat(), mined, pages, lines, rules, len(waiting(state))))
        state["rules"] = snapshot_of(rules)
    state["last_" + mode] = today.isoformat()
    if pages is not None:
        state["last_pages"] = today.isoformat()
    save_state(state)
    return {"mined": mined, "pages": pages, "rule_changes": lines, "counts": counts(rules),
            "waiting": waiting(state)}


def summary():
    """For the control room: counts, the inbox and the newest changelog entry."""
    state, rules = load_state(), load_rules()
    latest = ""
    if CHANGELOG.exists():
        parts = re.split(r"(?m)^## ", CHANGELOG.read_text(encoding="utf-8"), maxsplit=2)
        latest = ("## " + parts[1]).strip() if len(parts) > 1 else ""
    return {"counts": counts(rules), "rules": len(rules), "waiting": len(waiting(state)),
            "last_weekly": state.get("last_weekly"), "last_pages": state.get("last_pages"),
            "pages": len(state["pages"]), "latest": latest}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("weekly", "pages", "rules", "inbox"):
        sub.add_parser(name)
    rd = sub.add_parser("read")
    rd.add_argument("video_id")
    rd.add_argument("--rules", default="", help="rule ids it added or confirmed, for the record")
    ad = sub.add_parser("add")
    ad.add_argument("--area", required=True, choices=AREAS)
    ad.add_argument("--applies", required=True, choices=APPLIES)
    ad.add_argument("--tier", required=True, choices=TIERS)
    ad.add_argument("--source", required=True)
    ad.add_argument("--rule", required=True)
    ad.add_argument("--note", default="")
    cf = sub.add_parser("confirm")
    cf.add_argument("rule_id")
    cf.add_argument("--source", required=True)
    cf.add_argument("--tier", choices=TIERS)
    rt = sub.add_parser("retire")
    rt.add_argument("rule_id")
    rt.add_argument("--why", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd in ("weekly", "pages", "rules"):
            out = run(a.cmd)
            c = out["counts"]
            if out["mined"]:
                for s in out["mined"]["sources"]:
                    print(f"  {s['name']}: " + (s["error"] or ("started watching" if s["baseline"] else f"{s['new']} new")))
            if out["pages"]:
                p = out["pages"]
                print(f"  policy pages: {p['checked']} checked, {len(p['changed'])} changed, {len(p['errors'])} errors")
            for line in out["rule_changes"]:
                print("  " + line)
            print(f"{c['binding']} rules, {c['advice']} advice, {c['watch']} watch, {c['stale']} stale, "
                  f"{c['retired']} retired; {len(out['waiting'])} video(s) waiting for review")
            return 0
        state = load_state()
        if a.cmd == "inbox":
            for vid in waiting(state):
                v = state["inbox"][vid]
                print(f"{vid}  {v['source']} ({v['tier']})  {v['title']}  -> knowledge/inbox/{vid}.txt")
            print(f"{len(waiting(state))} waiting")
            return 0
        if a.cmd == "read":
            if a.video_id not in state["inbox"]:
                raise LibraryError(f"{a.video_id} is not in the inbox")
            state["inbox"][a.video_id].update(read=today_str(), rules=a.rules)
            save_state(state)
            print(f"{a.video_id} marked read")
            return 0
        rules = load_rules()
        if a.cmd == "add":
            r = add_rule(rules, a.area, a.applies, a.tier, a.source, a.rule, a.note)
        elif a.cmd == "confirm":
            r = confirm_rule(rules, a.rule_id, a.source, a.tier)
        else:
            r = retire_rule(rules, a.rule_id, a.why)
        refresh(rules, date.today(), int(load_sources().get("stale_days", 120)))
        save_rules(rules)
        _write_text(PLAYBOOK, build_playbook(rules))
        print(f"{r['id']} {r['status']}: {r['rule']}")
        return 0
    except (LibraryError, pl.CardError) as exc:
        print(f"library: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
