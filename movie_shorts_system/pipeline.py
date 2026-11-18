# -*- coding: utf-8 -*-
"""Job cards: one file per video, pipeline/videos/<id>.json.

A card moves one step at a time:

    idea -> drafted -> fact_checked -> clip_ready -> rendered -> qc_passed -> scheduled -> published -> measured

or to rejected, always with the reason. Every step has one owner, and a card only moves on
once the fields that step needs are filled in. Changing something a gate already checked
sends the card back to before that gate, so a pass never covers content the gate did not see.

content.csv (what the renderer and preflight read) is written only by `merge`, from the cards,
and so are the approvals in out/upload_queue.csv. Edit the card, then merge. Merge refuses to
overwrite a content.csv that was changed by hand.

    py pipeline.py list [--status S] [--date YYYY-MM-DD]
    py pipeline.py show <id or number>
    py pipeline.py new --movie "Jurassic Park" --year 1993 --slot-type proven --backing-kind hit --backing-ref URL --by planner
    py pipeline.py set <id> field=value [field=value ...] --by maker
    py pipeline.py record <id> facts '{"verdict": "pass", "claims": [...]}' --by checker
    py pipeline.py advance <id> <status> --by <role> [--note TEXT]
    py pipeline.py reject <id> --reason TEXT --by <role>
    py pipeline.py reopen <id> <status> --note TEXT --by t3
    py pipeline.py merge [--force] [--dry-run]
    py pipeline.py sync
    py pipeline.py check
    py pipeline.py summary [--json]
    py pipeline.py import [--ids a,b]

Roles: planner, maker, checker, renderer, uploader, numbers, conductor, you, t3 (the workshop,
which may do any step by hand; its name stays in the history).
"""
import argparse
import contextlib
import csv
import hashlib
import io
import json
import os
import re
import secrets
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
# The YouTube login files live outside the project, where no AI harness working in this folder can come
# across them (only Claude Code can hard-block a file; the others are only told not to read it).
SECRETS_DIR = Path(os.environ.get("POPCORN_SECRETS")
                   or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PopcornBuddies" / "secrets")


def secret_path(name):
    """Where a login file is: the private folder, or the project folder if it was never moved."""
    private = SECRETS_DIR / name
    return private if private.exists() or not (ROOT / name).exists() else ROOT / name
PIPE = ROOT / "pipeline"
CARDS = PIPE / "videos"
STATE = PIPE / "merge_state.json"
BACKUPS = PIPE / "backups"
CONTENT = ROOT / "content.csv"
QUEUE = ROOT / "out" / "upload_queue.csv"
UPLOAD_LOG = ROOT / "uploads_log.csv"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

STEPS = ["idea", "drafted", "fact_checked", "clip_ready", "rendered", "qc_passed", "scheduled", "published", "measured"]
REJECTED = "rejected"
ROLES = ("planner", "maker", "checker", "renderer", "uploader", "numbers", "conductor", "you", "t3")

# Who may move a card INTO each status.
OWNER = {
    "idea": {"planner", "maker"},       # the planner proposes; the Maker's pick review may swap in a better lead
    "drafted": {"maker"},
    "fact_checked": {"checker"},
    "clip_ready": {"maker"},            # the Maker picks the moment and the emoji spot on the clip finder's frames
    "rendered": {"renderer"},
    "qc_passed": {"checker"},           # the final look, like a viewer
    "scheduled": {"uploader"},
    "published": {"uploader"},
    "measured": {"numbers"},
}
REJECT_BY = {"planner", "maker", "checker", "renderer", "uploader", "conductor", "you", "t3"}

# Who may change a card's content. The Checker never edits what it checks.
EDIT_BY = {"planner", "maker", "conductor", "t3"}
PLAN_FIELDS = {"date", "slot", "slot_type", "inspired_by", "notes", "spare"}   # all the planner and conductor may touch

# What each gate vouches for. Changing one of these after the gate passed sends the card back.
FACT_FIELDS = {"movie", "year", "fact", "highlight", "title", "comment", "description",
               "fact_source_url", "fact_source_2"}
LOOK_FIELDS = {"clip_path", "clip_crop", "clip_source", "clip_channel", "duration", "callouts", "emotion", "background", "outfit",
               "top_emoji", "comment_emoji", "cta_caption", "cta_emoji", "series", "disclosure", "look"}

# Results are written by their owner, and only at the step that produces them.
SECTION_OWNER = {"backing": {"planner", "maker"}, "facts": {"checker"}, "preflight": {"renderer"},
                 "render": {"renderer"}, "qc": {"checker"}, "upload": {"uploader"}, "metrics": {"numbers"}}
SECTION_AT = {"backing": {"idea"}, "facts": {"drafted"}, "preflight": {"clip_ready"}, "render": {"clip_ready"},
              "qc": {"rendered"}, "upload": {"qc_passed", "scheduled", "published"},
              "metrics": {"published", "measured"}}
CHECK_SECTIONS = {"facts", "preflight", "qc"}

# Why a lead was picked: a competitor hit (3x+ its channel's median), a rising trend, a scored lead
# from the pool, a written experiment hypothesis, or by hand (before launch only).
BACKING_KINDS = ("hit", "trend", "lead", "hypothesis", "manual")

CSV_FIELDS = ["id", "date", "slot", "movie", "year", "fact", "highlight", "title", "comment", "emotion",
              "background", "clip_path", "clip_crop", "status", "source_ok", "disclosure", "notes", "top_emoji",
              "comment_emoji", "duration", "fact_source_url", "fact_source_2", "clip_source", "description",
              "cta_caption", "cta_emoji", "outfit", "slot_type", "inspired_by", "series", "callouts", "clip_channel", "look"]
DERIVED = ("id", "status", "source_ok")          # merge works these out from the card
CONTENT_FIELDS = [f for f in CSV_FIELDS if f not in DERIVED]
KEEP_BACKUPS = 10


class CardError(Exception):
    pass


# ---------------------------------------------------------------- files

def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


ALERTS = ROOT / "ops" / "alerts.jsonl"


def alert(level, source, title, detail=""):
    """Note something for you: one JSON line per alert in ops/alerts.jsonl.

    level is "red" (needs you: the health monitor turns it into a Windows pop-up) or "yellow"
    (worth knowing: the control room and the Commentator show it).
    """
    if level not in ("red", "yellow"):
        raise CardError(f"alert level must be red or yellow, not {level!r}")
    rec = {"at": now(), "level": level, "source": source, "title": title, "detail": detail}
    ALERTS.parent.mkdir(parents=True, exist_ok=True)
    with open(ALERTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def card_path(cid):
    if not re.fullmatch(r"\d{2,}_[a-z0-9]+", cid or ""):
        raise CardError(f"bad card id {cid!r}: use <number>_<film word>, for example 09_titanic")
    return CARDS / f"{cid}.json"


def _write_atomic(path, data):
    """Write a whole file or nothing: a unique temp name beside it, then a rename.

    The temp name carries a random suffix, so two writers can never land on the same temp file,
    and `os.replace` is atomic: a reader sees the old file or the new one, never half of each.
    A closed or locked file (Excel, a syncing folder) turns into a plain CardError.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise CardError(f"{path.name} is open in another program (Excel?); close it and run again")
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise CardError(f"could not write {path.name}: {type(e).__name__}: {e}")


LOCK_STALE = 10 * 60        # a lock not touched for this long belongs to a run that died
LOCK_HEARTBEAT = 60         # how often a live holder touches its lock file
LOCK_WAIT = 60              # how long a writer waits for the lock before refusing


def _lock_token():
    return f"{os.getpid()} {secrets.token_hex(8)} {now()}"


@contextlib.contextmanager
def lock(timeout=None, path=None):
    """One writer at a time across the pipeline: pipeline/.lock, claimed exclusively.

    A command from the control room and a background upload run must never edit the same card
    at once. The file holds a token only the owner knows (pid + random hex), and while it is
    held a background thread keeps the file's mtime fresh, so a live run never looks stale:
    a lock whose mtime is older than 10 minutes belongs to a run that died, and it is taken
    over (a stop never means deleting a file by hand). On exit the file is removed only if it
    still holds our token, so a takeover's lock is never deleted by the run it replaced.
    """
    path = Path(path) if path else PIPE / ".lock"     # the conductor keeps its own lock file
    wait = LOCK_WAIT if timeout is None else timeout
    deadline, fd = time.monotonic() + max(0, wait), None
    path.parent.mkdir(parents=True, exist_ok=True)
    token = _lock_token()
    while fd is None:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                stale = time.time() - path.stat().st_mtime > LOCK_STALE
            except FileNotFoundError:
                continue                                  # released between our open and stat
            except OSError:
                stale = False                             # a permission blip: keep waiting, and time out normally
            if stale:
                try:
                    path.unlink()
                except FileNotFoundError:
                    continue
                except OSError:
                    pass                                  # Windows: an open file cannot be unlinked; keep waiting
                else:
                    continue                              # taken over: try the exclusive create again
        except OSError as e:
            raise CardError(f"could not take the pipeline lock: {type(e).__name__}: {e}")
        if time.monotonic() >= deadline:
            raise CardError("the pipeline is busy; try again in a moment")
        time.sleep(0.05)
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(LOCK_HEARTBEAT):
            try:
                if path.read_text(encoding="utf-8").strip() != token:
                    return                                # not ours any more: stop touching it
                os.utime(path)
            except Exception:
                return                                    # gone or unreadable; the body will find out
    try:
        os.write(fd, token.encode("utf-8"))
        threading.Thread(target=heartbeat, name="pipeline-lock-heartbeat", daemon=True).start()
        yield path
    finally:
        stop.set()
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            if path.read_text(encoding="utf-8").strip() == token:
                path.unlink(missing_ok=True)
        except Exception:
            pass                                          # never mask the body's exception


def load(cid):
    path = card_path(cid)
    if not path.exists():
        raise CardError(f"no card {cid}")
    return json.loads(path.read_text(encoding="utf-8"))


def save(card):
    _write_atomic(card_path(card["id"]), (json.dumps(card, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _num(cid):
    return int(cid.split("_", 1)[0])


def _order(card):
    """Sort key that survives a stray file: a card whose id is not well formed goes last."""
    cid = str(card.get("id") or "")
    try:
        return (_num(cid), cid)
    except ValueError:
        return (float("inf"), cid)


def all_cards():
    """Every card in pipeline/videos. A stray file is skipped, never a crash.

    A file that is not a JSON object with a usable id and status ({}, [], a half-written file) is
    not a card: the dashboard and the summary read this list, so one stray file must not 500 them.
    """
    if not CARDS.exists():
        return []
    cards = []
    for path in CARDS.glob("*.json"):
        try:
            card = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if not isinstance(card, dict):
            continue
        if not str(card.get("id") or "").strip() or not str(card.get("status") or "").strip():
            continue
        cards.append(card)
    return sorted(cards, key=_order)


def resolve(ref):
    """A full id or just its number: '7', '07' and '07_raiders' all find 07_raiders."""
    ref = (ref or "").strip().lower()
    if re.fullmatch(r"\d+", ref):
        hits = [p.stem for p in CARDS.glob("*.json") if _num(p.stem) == int(ref)] if CARDS.exists() else []
        if len(hits) == 1:
            return hits[0]
        raise CardError(f"no card numbered {ref}" if not hits else f"several cards numbered {ref}: {', '.join(hits)}")
    card_path(ref)
    return ref


def slug(movie):
    words = re.findall(r"[a-z0-9]+", (movie or "").lower())
    while len(words) > 1 and words[0] in ("the", "a", "an"):
        words = words[1:]
    return (words[0] if words else "film")[:14]


def next_id(movie):
    nums = [_num(p.stem) for p in CARDS.glob("*.json")] if CARDS.exists() else []
    return f"{(max(nums) + 1 if nums else 1):02d}_{slug(movie)}"


def resolve_file(value):
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_csv(path):
    if not path.exists():
        return [], []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return list(reader), list(reader.fieldnames or [])


def csv_bytes(rows, fields):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in fields})
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------- rules

def step_index(status):
    return STEPS.index(status) if status in STEPS else -1


def check_role(by):
    if by not in ROLES:
        raise CardError(f"unknown role {by!r}; one of: {', '.join(ROLES)}")


def log(card, by, event, note="", **extra):
    entry = {"at": now(), "by": by, "event": event}
    entry.update({k: v for k, v in extra.items() if v not in (None, "", [])})
    if note:
        entry["note"] = note
    card.setdefault("history", []).append(entry)


SCENE = re.compile(r"(?:^|\|)\s*scene:\s*([^|]*)")


def scene_of(content):
    """The moment on screen the Maker last described (notes "... | scene: ..."): the newest one counts."""
    found = SCENE.findall((content or {}).get("notes") or "")
    return found[-1].strip() if found else ""


def with_scene(notes, scene):
    """The notes with one scene: older scene descriptions are dropped (a stale one once sent the clip search
    after the wrong moment)."""
    rest = SCENE.sub("", notes or "").strip(" |")
    scene = (scene or "").strip()
    return (rest + " | " if rest and scene else rest) + (f"scene: {scene}" if scene else "")


def uses_reference(card):
    """A proven pick follows the competitor Short it copies, until it is re-angled because no clip shows that
    moment: after that, the Short's moment is the wrong target for the writing, the search and the checks."""
    rescue = card.get("rescue") or {}
    return bool((card.get("content") or {}).get("inspired_by")) and \
        not any(x.get("gate") == "clip search" for x in rescue.get("log", [])) and \
        not any(h.get("event") == "clips first rewrite" for h in card.get("history") or [])


NO_PIN = "[]"   # a video shown with no pin, on purpose: a wrong pin is dropped, never worth the video (Memelogyz
                # uses no pin at all); an empty field still means the pin was never placed


def pin_problems(raw):
    if str(raw or "").strip() == NO_PIN:
        return []
    try:
        calls = json.loads(raw) if str(raw or "").strip() else []
    except ValueError:
        return ["callouts is not valid JSON"]
    pins = [c for c in calls if isinstance(c, dict) and c.get("emoji")] if isinstance(calls, list) else []
    if not pins:
        return ["no emoji pin in callouts"]
    errs = []
    for p in pins:
        if not str(p.get("label", "")).strip():
            errs.append("an emoji pin has no label")
        at = p.get("at")
        if not (isinstance(at, list) and len(at) == 2 and all(isinstance(v, (int, float)) for v in at)):
            errs.append("an emoji pin has no position ('at': [x, y])")
    return errs


def slot_problems(content):
    errs = []
    try:
        datetime.strptime(str(content.get("date", "")), "%Y-%m-%d")
    except ValueError:
        errs.append("date must be YYYY-MM-DD")
    n = len(CFG.get("schedule_us", []))
    slot = str(content.get("slot", ""))
    if not (slot.isdigit() and 1 <= int(slot) <= n):
        errs.append(f"slot must be 1 to {n}")
    return errs


def missing_for(card, status):
    """What a card still lacks to be at `status`, counting everything the earlier steps need."""
    k = step_index(status)
    c, checks, errs = card.get("content", {}), card.get("checks", {}), []
    files_matter = k <= step_index("qc_passed")       # clips and renders may be cleaned up after upload

    def need(*fields):
        errs.extend(f"{f} is empty" for f in fields if not str(c.get(f, "")).strip())

    if k >= 0:
        need("movie")
        kinds = [x for x in CFG.get("content_mix", {}) if x != "note"]
        if c.get("slot_type") not in kinds:
            errs.append(f"slot_type must be one of: {', '.join(kinds)}")
        backing = card.get("backing") or {}
        if backing.get("kind") not in BACKING_KINDS:
            errs.append(f"backing kind must be one of: {', '.join(BACKING_KINDS)}")
        elif not (backing.get("ref") or backing.get("note")):
            errs.append("backing needs a ref (a link or lead id) or a note")
    if k >= 1:
        need("year", "fact", "highlight", "title", "comment", "series", "fact_source_url")   # one source is enough
        if c.get("highlight") and c.get("fact") and c["highlight"].lower() not in c["fact"].lower():
            errs.append("the highlight phrase is not in the fact text")
        series = [x for x in CFG.get("series", {}) if not x.startswith("_")]
        if c.get("series") and c["series"] not in series:
            errs.append(f"series {c['series']!r} is not one of: {', '.join(series)}")
    if k >= 2 and (checks.get("facts") or {}).get("verdict") != "pass":
        errs.append("no passing fact check (checks.facts.verdict)")
    if k >= 3:
        need("clip_source")
        if files_matter and (not str(c.get("clip_path", "")).strip() or not resolve_file(c["clip_path"]).exists()):
            errs.append(f"clip file not found: {c.get('clip_path') or '(empty)'}")
        try:
            seconds_ok = float(c.get("duration") or 0) > 0
        except ValueError:
            seconds_ok = False
        if not seconds_ok:
            errs.append("duration must be a number of seconds")
        errs += pin_problems(c.get("callouts"))
    if k >= 4:
        sp = slot_problems(c)
        if card.get("spare") and k < step_index("scheduled"):
            sp = [p for p in sp if not p.startswith("slot")]      # a spare gets its slot when it covers one
        errs += sp
        render = card.get("render") or {}
        if files_matter and (not render.get("file") or not resolve_file(render["file"]).exists()):
            errs.append("no rendered file (render.file)")
        if (checks.get("preflight") or {}).get("passed") is not True:
            errs.append("preflight has not passed (checks.preflight.passed)")
    if k >= 5 and (checks.get("qc") or {}).get("verdict") != "pass":
        errs.append("no passing final look (checks.qc.verdict)")
    upload = card.get("upload") or {}
    if k >= 6 and not (upload.get("video_id") and upload.get("publish_at_utc")):
        errs.append("upload.video_id and upload.publish_at_utc are needed")
    if k >= 7 and not upload.get("published_at_utc"):
        errs.append("upload.published_at_utc is empty")
    if k >= 8 and not card.get("metrics"):
        errs.append("no numbers yet (metrics)")
    return errs


# What each kind of pick may stand on (AUTOMATION_PLAN.md section 6, "Backing").
BACKING_FOR = {"proven": {"hit", "lead"},                       # a competitor hit, or a crowd-proven Reddit lead
               "trend": {"trend", "hit"},                        # a rising search / Wikipedia trend, or a Short breaking out now
               "experiment": {"hit", "lead", "trend", "hypothesis"}}  # anything, with a written hypothesis
PROVEN_X = 3.0


def backing_problems(card):
    """(errors, warnings) for a card's backing: the proof behind the pick."""
    errs, warns = [], []
    backing = card.get("backing") or {}
    kind, slot = backing.get("kind"), (card.get("content") or {}).get("slot_type")
    if kind not in BACKING_KINDS:
        return ["no backing: every pick shows its proof (a hit, a trend, a lead or a written hypothesis)"], warns
    if kind == "manual":
        return errs, ["picked by hand: the card has no backing evidence"]
    if not (backing.get("ref") or backing.get("note")):
        errs.append("backing has neither a link nor a note")
    if slot in BACKING_FOR and kind not in BACKING_FOR[slot]:
        errs.append(f"a {slot} pick stands on {' or '.join(sorted(BACKING_FOR[slot]))}, not on a {kind}")
    if slot == "experiment" and not str(backing.get("hypothesis") or "").strip():
        errs.append("an experiment needs a written hypothesis (backing.hypothesis)")
    if slot == "proven" and kind == "hit":
        try:
            x = float(backing.get("x_median"))
        except (TypeError, ValueError):
            x = None
        if x is not None and x < PROVEN_X:
            errs.append(f"the backing hit is {x:g}x its channel median; a proven pick needs {PROVEN_X:g}x or more")
    return errs, warns


def clear_after(card, status):
    """Drop every result a later step produced, because the content under it changed."""
    k = step_index(status)
    checks = card.setdefault("checks", {})
    if k < step_index("fact_checked"):
        checks.pop("facts", None)
    if k < step_index("rendered"):
        checks.pop("preflight", None)
        card["render"] = {}
    if k < step_index("qc_passed"):
        checks.pop("qc", None)


# ---------------------------------------------------------------- moves

def new(movie, slot_type, backing, by, year="", spare=False, date="", slot="", note="", cid=None):
    check_role(by)
    if by != "t3" and by not in OWNER["idea"]:
        raise CardError(f"{by} cannot start a card; that is the planner's or the Maker's step")
    content = {f: "" for f in CONTENT_FIELDS}
    content.update(movie=movie, year=str(year or ""), slot_type=slot_type, date=date, slot=str(slot or ""),
                   disclosure="yes")
    card = {"id": "", "status": "idea", "spare": bool(spare), "content": content, "backing": dict(backing or {}),
            "checks": {}, "render": {}, "upload": {}, "metrics": {}, "rejected": None, "history": []}
    gaps = missing_for(card, "idea")
    if gaps:
        raise CardError("cannot start this card: " + "; ".join(gaps))
    CARDS.mkdir(parents=True, exist_ok=True)
    card["id"] = cid or next_id(movie)
    try:
        with open(card_path(card["id"]), "x", encoding="utf-8") as f:   # claims the id; never overwrites
            f.write("{}")
    except FileExistsError:
        raise CardError(f"{card['id']} already exists")
    log(card, by, "create", note, to="idea")
    save(card)
    return card


def advance(card, to, by, note=""):
    check_role(by)
    cur = card["status"]
    if cur == REJECTED:
        raise CardError(f"{card['id']} is rejected; only reopen can bring it back")
    if to not in STEPS:
        raise CardError(f"unknown status {to!r}; one of: {', '.join(STEPS)}")
    nxt = STEPS[step_index(cur) + 1] if cur != STEPS[-1] else None
    if to != nxt:
        raise CardError(f"{card['id']} is {cur}; its next step is {nxt or 'none (it is finished)'}, not {to}")
    if by != "t3" and by not in OWNER[to]:
        raise CardError(f"{by} cannot move a card to {to}; that is the {' or '.join(sorted(OWNER[to]))}'s step")
    gaps = missing_for(card, to)
    if gaps:
        raise CardError(f"{card['id']} cannot be {to} yet: " + "; ".join(gaps))
    card["status"] = to
    if (card.get("rescue") or {}).get("open"):
        card["rescue"]["open"] = False
        log(card, by, "fixed", f"passed {to} after {card['rescue']['rounds']} fix round(s)")
    log(card, by, "advance", note, **{"from": cur, "to": to})
    return card


def slot_utc(day, slot):
    """When a slot of a US day goes public (UTC): config schedule_us is US Eastern clock time."""
    hh, mm = map(int, CFG["schedule_us"][int(slot) - 1].split(":"))
    d = datetime.strptime(day, "%Y-%m-%d")
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo("America/New_York")).astimezone(timezone.utc)


def in_play(card, today, now=None):
    """Still being made for a coming slot: its US day is `today` (India) or later, or its own slot is still ahead.
    A US day's last slots go public the next morning in India (23:00 ET is 09:30 IST), so a video sent back late
    is worked on until its slot instead of being dropped at midnight with nine hours to go (2026-11-18)."""
    if card["status"] == REJECTED:
        return False
    content = card.get("content") or {}
    day = content.get("date") or ""
    if not day or day >= today:
        return True
    slot = str(content.get("slot") or "")
    now = now or datetime.now(timezone.utc)
    try:
        if card.get("spare") or not slot.isdigit():   # a spare: until its US day's last slot goes by (it can still
            return max(slot_utc(day, s) for s in range(1, len(CFG["schedule_us"]) + 1)) > now   # cover one)
        return slot_utc(day, slot) > now
    except (ValueError, IndexError, KeyError):
        return False


def rewrite_from_clips(card, by, note):
    """Clips first, for a card whose own moment no found clip shows: back to an idea, so the Maker writes it again
    about the best moment the found clips DO show (instead of a fix round, more searches and a full fact check
    of a card that may never get a clip). Once per card; the clip search's own fix rounds come after that."""
    check_role(by)
    cur = card["status"]
    if cur not in ("drafted", "fact_checked", "clip_ready"):
        raise CardError(f"{card['id']} is {cur}; only a card before its render is written again from its clips")
    clear_after(card, "idea")
    card["status"] = "idea"
    rescue = card.get("rescue") or {}
    if rescue:                                       # a new video in all but name: fresh fix rounds
        rescue.update(open=False, by_gate={}, rounds=0)
        card["rescue"] = rescue
    log(card, by, "clips first rewrite", note.strip()[:300], **{"from": cur, "to": "idea"})
    return card


def urgency(card):
    """Sort key: the video going out soonest is worked first (its slot time). After every video whose slot is
    still ahead come the spares, by their day (a finished video of the next day covers a gap as well as a spare
    does, through the cover), then videos whose slot has gone (the cover makes them spares), then anything else.
    Cards were worked in id order, so a video due tonight could wait behind one due in two days."""
    content = card.get("content") or {}
    day, slot = str(content.get("date") or ""), str(content.get("slot") or "")
    later = 10 ** 9                                 # (pushes a group behind every slot still ahead)
    try:
        if day and slot.isdigit() and not card.get("spare"):
            t = slot_utc(day, slot).timestamp()
            if t <= datetime.now(timezone.utc).timestamp():
                t += 2 * later                      # its slot is gone: last, not first (review N3)
            return (t, card.get("id", ""))
        if day:                                     # a spare: after the slotted videos still ahead (review D2)
            return (later + slot_utc(day, len(CFG.get("schedule_us", [])) or 1).timestamp(), card.get("id", ""))
    except (ValueError, IndexError):
        pass
    return (float("inf"), card.get("id", ""))


def clips_first(card):
    """Made clips first (the owner's call, 2026-11-18): the film's clips are found before the card is written, and
    the Maker writes about a moment one of them shows. A cut that missed the card's moment was the top reason a
    video went round again (18 of 64 on 11-18; 13 cards rewritten to fit the clips after three failed searches).
    Cards started before config `clips_first_from` keep the old order."""
    since = str(CFG.get("clips_first_from") or "")
    born = str(((card.get("history") or [{}])[0] or {}).get("at") or "")
    return bool(since) and born >= since


def is_hot(card):
    """A pick worth extra effort: breaking out now, a trend, or a hit at 10x+ its channel median."""
    b = card.get("backing") or {}
    try:
        big = b.get("kind") == "hit" and float(b.get("x_median") or 0) >= 10
    except (TypeError, ValueError):
        big = False
    return bool(b.get("rising")) or card.get("content", {}).get("slot_type") == "trend" or big


def fix_rounds(card):
    plan = CFG.get("plan", {})
    return int(plan.get("fix_rounds_hot", 3) if is_hot(card) else plan.get("fix_rounds", 2))


CLIP_CHECK_EXTRA = 2     # the clip check is cheap and each round teaches the next pick: more rounds before a
                         # true pick is dropped (13 was dropped after 3 near-misses on 2026-11-16)


def fix_or_reject(card, by, gate, to, problems, hint="", fixable=True):
    """A gate failed. Keep the pick and send it back to the step that can fix it, unless the gate says
    it can't be fixed (the main fact is false) or the fix rounds are used up. Returns 'fix' or 'rejected'."""
    check_role(by)
    if to not in STEPS or step_index(to) > step_index(card["status"]):
        raise CardError(f"a fix goes back to an earlier step, not {to}")
    rescue = card.get("rescue") or {"rounds": 0, "log": []}
    per_gate = rescue.setdefault("by_gate", {})      # each gate has its own rounds: two wording fixes in the
    used = per_gate.get(gate, 0)                     # fact check never use up the final look's pin fixes
    limit = fix_rounds(card) + (CLIP_CHECK_EXTRA if gate == "clip check" else 0)
    reason = "; ".join(problems[:3]) or f"{gate} failed"
    if not fixable or used >= limit:
        why = "can't be fixed" if not fixable else f"still failing after {used} {gate} fix round(s)"
        reject(card, by, f"{gate}: {why}: {reason}")
        if fixable:                    # a true pick dropped only because its rounds ran out: never silently
            alert("yellow", "pipeline", f"{card['id']} {card.get('content', {}).get('movie', '')} was dropped "
                  f"after {used} {gate} fix rounds",
                  f"The facts were fine; it failed on: {reason[:200]}. If it is worth saving, ask T3 to restore it.")
        return "rejected"
    cur = card["status"]
    if to != cur:
        clear_after(card, to)
        card["status"] = to
    per_gate[gate] = used + 1
    rescue["rounds"] = per_gate[gate]
    rescue["total"] = rescue.get("total", 0) + 1
    rescue.update(open=True, gate=gate, max=limit, problems=problems, hint=hint, at=now())
    rescue["log"].append({"at": rescue["at"], "gate": gate, "by": by, "problems": problems[:5], "hint": hint})
    card["rescue"] = rescue
    log(card, by, "sent back for a fix", f"round {rescue['rounds']} of {limit}: {reason}",
        **{"from": cur, "to": to})
    return "fix"


def reject(card, by, reason):
    check_role(by)
    if by not in REJECT_BY:
        raise CardError(f"{by} cannot reject a card")
    reason = (reason or "").strip()
    if not reason:
        raise CardError("a rejection needs a reason")
    cur = card["status"]
    if cur == REJECTED:
        raise CardError(f"{card['id']} is already rejected")
    if step_index(cur) >= step_index("published") and by not in ("you", "t3"):
        raise CardError(f"{card['id']} is already public; only you (or T3) can pull a live video")
    if step_index(cur) >= step_index("scheduled") or (card.get("upload") or {}).get("video_id"):
        card.setdefault("upload", {})["needs_takedown"] = True     # the uploader makes it private on YouTube
    card["rejected"] = {"by": by, "reason": reason, "at": now(), "from": cur}
    if (card.get("rescue") or {}).get("open"):
        card["rescue"]["open"] = False
    card["status"] = REJECTED
    log(card, by, "reject", reason, **{"from": cur, "to": REJECTED})
    return card


def reopen(card, to, by, note):
    check_role(by)
    if by not in ("t3", "you"):
        raise CardError("only T3 or you can reopen a card")
    if not (note or "").strip():
        raise CardError("say why the card is reopened (--note)")
    if to not in STEPS[:4]:
        raise CardError("a card can be reopened at idea, drafted, fact_checked or clip_ready")
    cur = card["status"]
    if step_index(cur) >= step_index("scheduled") or (card.get("upload") or {}).get("video_id"):
        raise CardError(f"{card['id']} has been uploaded; reopening it would lose track of the YouTube video")
    clear_after(card, to)
    gaps = missing_for(card, to)
    if gaps:
        raise CardError(f"{card['id']} cannot be reopened at {to}: " + "; ".join(gaps))
    card["status"] = to
    card["rejected"] = None
    log(card, by, "reopen", note.strip(), **{"from": cur, "to": to})
    return card


def edit(card, changes, by, note=""):
    """Change content fields. Returns the status the card dropped back to, or None."""
    check_role(by)
    if by not in EDIT_BY:
        raise CardError(f"{by} cannot change a card's content")
    cur = card["status"]
    if cur == REJECTED:
        raise CardError(f"{card['id']} is rejected; reopen it first")
    unknown = sorted(f for f in changes if f not in CONTENT_FIELDS and f != "spare")
    if unknown:
        raise CardError(f"unknown field(s): {', '.join(unknown)}")
    if by in ("planner", "conductor"):
        locked = sorted(f for f in changes if f not in PLAN_FIELDS)
        if locked:
            raise CardError(f"{by} can only change {', '.join(sorted(PLAN_FIELDS))}, not {', '.join(locked)}")
    content = card["content"]
    changes = {f: (bool(v) if f == "spare" else str(v)) for f, v in changes.items()}
    changed = [f for f, v in changes.items() if (card.get("spare", False) if f == "spare" else content.get(f, "")) != v]
    if not changed:
        return None
    if step_index(cur) >= step_index("scheduled"):
        raise CardError(f"{card['id']} is already on YouTube ({cur}); it can no longer change here")
    planned = {**content, **{f: changes[f] for f in changed if f in ("date", "slot")}}
    bad_slot = [p for p in slot_problems(planned)
                if (p.startswith("date") and "date" in changed and planned["date"])
                or (p.startswith("slot") and "slot" in changed and planned["slot"])]
    if bad_slot:
        raise CardError("; ".join(bad_slot))
    for f in changed:
        if f == "spare":
            card["spare"] = changes[f]
        else:
            content[f] = changes[f]
    log(card, by, "edit", note, fields=changed)
    drop = None
    if step_index(cur) >= step_index("fact_checked") and FACT_FIELDS.intersection(changed):
        drop = "drafted"
    elif step_index(cur) >= step_index("rendered") and LOOK_FIELDS.intersection(changed):
        drop = "clip_ready"
    if drop:
        clear_after(card, drop)
        card["status"] = drop
        why = ", ".join(sorted((FACT_FIELDS if drop == "drafted" else LOOK_FIELDS).intersection(changed)))
        log(card, by, "sent back", f"{why} changed after the {'fact check' if drop == 'drafted' else 'render'}",
            **{"from": cur, "to": drop})
    return drop


def record(card, section, data, by, note=""):
    check_role(by)
    if section not in SECTION_OWNER:
        raise CardError(f"unknown section {section!r}; one of: {', '.join(SECTION_OWNER)}")
    if by != "t3" and by not in SECTION_OWNER[section]:
        raise CardError(f"{by} cannot record {section}; that is the {' or '.join(sorted(SECTION_OWNER[section]))}'s")
    if card["status"] not in SECTION_AT[section]:
        raise CardError(f"{section} is recorded when a card is {' or '.join(sorted(SECTION_AT[section]))}; "
                        f"{card['id']} is {card['status']}")
    if not isinstance(data, dict):
        raise CardError(f"{section} must be a JSON object")
    data = {**data, "at": data.get("at") or now(), "by": by}
    if section in CHECK_SECTIONS:
        card.setdefault("checks", {})[section] = data
    elif section in ("upload", "metrics"):
        card.setdefault(section, {}).update(data)
    else:
        card[section] = data
    log(card, by, "record", note, section=section)
    return card


# ---------------------------------------------------------------- content.csv and the upload queue

def merge_rows(cards):
    """The content.csv rows: every card that is ready to render or further along, with a day and a slot.
    A spare has a day but no slot yet: it is rendered and checked like any video, so it is ready to cover a
    slot at 14:20, but it has no publish time and is never approved for upload until it gets a slot."""
    rows = []
    for card in cards:
        k = step_index(card["status"])
        content = card.get("content", {})
        problems = slot_problems(content)
        if card.get("spare"):
            problems = [p for p in problems if not p.startswith("slot")]
        if k < step_index("clip_ready") or problems:
            continue
        row = {**content, "id": card["id"],
               "status": "done" if k >= step_index("scheduled") else "pending",
               "source_ok": "yes" if (card.get("checks", {}).get("facts") or {}).get("verdict") == "pass" else "no"}
        rows.append(row)
    return rows


def _fields(existing, rows):
    fields = list(existing or CSV_FIELDS)
    for f in CSV_FIELDS + [k for r in rows for k in r]:
        if f not in fields:
            fields.append(f)
    return fields


LOOKS = ("classic", "full")


def look_of(content):
    """Which look a video renders in: its own `look` field when set, else config full_look (the owner's test,
    2026-11-19: one slot a day full screen from a date on), else the classic card-and-box look."""
    look = str(content.get("look") or "").strip().lower()
    if look in LOOKS:
        return look
    rule = CFG.get("full_look") or {}
    day, slot = str(content.get("date") or ""), str(content.get("slot") or "")
    if slot and slot in {str(s) for s in rule.get("slots", [])} and rule.get("from") and day >= str(rule["from"]):
        return "full"
    return "classic"


def look_rendered(card):
    """The look a card's video was rendered in (recorded by the renderer), else the one it would render in."""
    return str((card.get("render") or {}).get("look") or look_of(card.get("content") or {}))


def publish_time(card):
    import make_batch      # heavy (fonts, OpenCV); only needed here
    content = card["content"]
    return make_batch.publish_at({"id": card["id"], "date": content["date"], "slot": content["slot"]})


def _merge_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def plan_merge(cards=None):
    cards = all_cards() if cards is None else cards
    rows = merge_rows(cards)
    old = CONTENT.read_bytes() if CONTENT.exists() else b""
    _, header = read_csv(CONTENT)
    return rows, old, csv_bytes(rows, _fields(header, rows))


def merge(force=False, dry_run=False):
    """Write content.csv from the cards and set the upload queue's approvals. Returns a list of changes."""
    cards = all_cards()
    rows, old, new_bytes = plan_merge(cards)
    state = _merge_state()
    if old and not force and new_bytes != old:
        if state.get("sha256"):
            if sha256(old) != state["sha256"]:
                raise CardError("content.csv was changed by hand since the last merge. Put the change into the "
                                "card (pipeline.py set ...) and merge again, or merge --force to overwrite it "
                                "(the old file is kept in pipeline/backups).")
        else:
            have = {c["id"] for c in cards}
            orphans = sorted({r["id"] for r in read_csv(CONTENT)[0]} - have)
            if orphans:
                raise CardError(f"content.csv has rows with no card: {', '.join(orphans)}. "
                                "Run pipeline.py import first, or merge --force.")
    changes = []
    if new_bytes != old:
        before = {r["id"] for r in read_csv(CONTENT)[0]}
        after = {r["id"] for r in rows}
        changes.append(f"content.csv: {len(rows)} rows (added: {', '.join(sorted(after - before)) or 'none'}; "
                       f"removed: {', '.join(sorted(before - after)) or 'none'})")
        if not dry_run:
            if old:
                BACKUPS.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                (BACKUPS / f"content.{stamp}.csv").write_bytes(old)
                for stale in sorted(BACKUPS.glob("content.*.csv"))[:-KEEP_BACKUPS]:
                    stale.unlink()
            _write_atomic(CONTENT, new_bytes)
    if not dry_run and (new_bytes != old or not state.get("sha256")):
        _write_atomic(STATE, json.dumps({"sha256": sha256(new_bytes), "at": now(), "rows": len(rows)},
                                        indent=2).encode("utf-8"))
    changes += queue_approvals(cards, dry_run)
    return changes


def queue_title(content):
    """The title YouTube gets: the card's own, plus the mood emoji make_batch adds (one rule, in one place)."""
    if not (content.get("title") or "").strip():
        return ""
    import make_batch      # heavy (fonts, OpenCV); only needed here
    import mood
    return make_batch.title_with_emoji(content["title"], mood.emotion_for(content)[0])


UPLOAD_HORIZON_HOURS = 36   # a finished video is uploaded only when it goes out within this: until then it can still
                            # move up into an earlier gap (first come, first scheduled); once on YouTube it can't


UPLOAD_LEAD_SECONDS = 600  # YouTube takes a publish time only ahead of now: a time closer than this is never approved


def within_horizon(card, now=None):
    try:
        when = datetime.strptime(publish_time(card), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return True                                  # (no time to judge by: the uploader's own checks decide)
    ahead = (when - (now or datetime.now(timezone.utc))).total_seconds()
    return UPLOAD_LEAD_SECONDS < ahead <= UPLOAD_HORIZON_HOURS * 3600   # (a past time was approved forever: review)


def queue_approvals(cards, dry_run=False):
    """The uploader only takes rows marked approved. A row is approved exactly while its card is qc_passed.
    A row not yet uploaded also follows its card's title, so a title rule changed after the render still lands."""
    rows, fields = read_csv(QUEUE)
    if not rows:
        return []
    by_id = {c["id"]: c for c in cards}
    changes = []
    for row in rows:
        card = by_id.get(row["id"])
        if not card or (row.get("status") or "").strip().lower() == "uploaded":
            continue
        title = queue_title(card["content"])
        if title and row.get("title") != title:
            changes.append(f"queue {row['id']}: title -> {title}")
            row["title"] = title
        want = ("approved" if card["status"] == "qc_passed" and not slot_problems(card["content"]) and within_horizon(card)
                else "waiting" if card["status"] == "qc_passed" and not slot_problems(card["content"])
                else "rejected" if card["status"] == REJECTED else "review")
        if row.get("status") != want:
            changes.append(f"queue {row['id']}: {row.get('status') or '(empty)'} -> {want}")
            row["status"] = want
        if not slot_problems(card["content"]):
            when = publish_time(card)
            if row.get("publish_at_utc") != when:
                changes.append(f"queue {row['id']}: publish time {row.get('publish_at_utc') or '(none)'} -> {when}")
                row["publish_at_utc"] = when
    if changes and not dry_run:
        _write_atomic(QUEUE, csv_bytes(rows, fields))
    return changes


def sync():
    """Read back what the uploader did: an uploaded queue row moves its card from qc_passed to scheduled."""
    rows, _ = read_csv(QUEUE)
    notes = []
    for row in rows:
        if (row.get("status") or "").strip().lower() != "uploaded" or not row.get("video_id"):
            continue
        if not card_path(row["id"]).exists():
            notes.append(f"ALERT {row['id']}: on YouTube ({row['video_id']}) but it has no card")
            continue
        card = load(row["id"])
        if card["status"] == "qc_passed":
            record(card, "upload", {"video_id": row["video_id"], "publish_at_utc": row.get("publish_at_utc", "")},
                   "uploader")
            advance(card, "scheduled", "uploader", "uploaded; YouTube publishes it at its slot")
            save(card)
            notes.append(f"{card['id']}: scheduled ({row['video_id']}, {row.get('publish_at_utc')})")
        elif (card.get("upload") or {}).get("video_id") != row["video_id"]:
            if card["status"] == REJECTED:
                card.setdefault("upload", {}).update(video_id=row["video_id"], needs_takedown=True)
                save(card)
                notes.append(f"ALERT {card['id']}: rejected, but on YouTube ({row['video_id']}); needs taking down")
            else:
                notes.append(f"ALERT {card['id']}: on YouTube ({row['video_id']}) but its card is {card['status']}")
    return notes


def check_all():
    """Every rule, over every card, plus content.csv against the cards. An empty list means all is well."""
    problems = []
    cards = all_cards()
    for card in cards:
        cid, status = card.get("id", "?"), card.get("status")
        if status == REJECTED:
            if not (card.get("rejected") or {}).get("reason"):
                problems.append(f"{cid}: rejected without a reason")
        elif status not in STEPS:
            problems.append(f"{cid}: unknown status {status!r}")
        else:
            problems += [f"{cid} ({status}): {gap}" for gap in missing_for(card, status)]
        last = next((h["to"] for h in reversed(card.get("history") or []) if h.get("to")), None)
        if last != status:
            problems.append(f"{cid}: its history ends at {last}, but the card says {status}")
        if (card.get("upload") or {}).get("needs_takedown"):
            problems.append(f"{cid}: rejected after upload; it still has to be taken down on YouTube")
    if CONTENT.exists():
        state = _merge_state()
        current = CONTENT.read_bytes()
        if state.get("sha256") and sha256(current) != state["sha256"]:
            problems.append("content.csv was changed by hand since the last merge")
        elif plan_merge(cards)[2] != current:
            problems.append(MERGE_LAG)
    return problems


MERGE_LAG = "content.csv is behind the cards; run: py pipeline.py merge"


def is_merge_lag(problem):
    """The one check_all line that is not a problem in a running system: every conductor run ends with a merge and
    the uploader merges before every upload. The health check and the control room leave it out."""
    return problem == MERGE_LAG


# ---------------------------------------------------------------- reading

def us_today():
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(CFG.get("schedule_tz", "America/New_York"))).date()


LATE_HOURS = 3         # a video still being made this close to its time is late: the page and the health check say so
GOAL_STATES = ("live", "scheduled", "ready", "making", "late", "missed", "problem", "empty")


def day_goal(day, now=None, cards=None):
    """One US day against its goal, the owner's "6 videos every day": the videos a day the ramp asks for, and where
    each slot's video is. The goal is met when every slot's video is on YouTube (live, or scheduled: YouTube
    publishes it at its time on its own).

    A slot's state: "live" (public, or scheduled and its time has passed), "scheduled", "ready" (passed the final
    look, waiting for the upload), "making" (on its way), "late" (still being made under LATE_HOURS before its time),
    "missed" (its time passed and nothing went out), "problem" (YouTube changed or removed it), "empty" (no video
    planned yet). The control room's goal bar and the health check both read this."""
    import planner
    now = now or datetime.now(timezone.utc)
    cards = all_cards() if cards is None else cards
    target = planner.per_day_for(day)
    slots, spares = [], []
    for card in cards:
        content = card.get("content") or {}
        if card.get("status") == REJECTED or content.get("date") != day:
            continue
        if card.get("spare"):
            spares.append({"id": card["id"], "movie": content.get("movie", ""), "step": card["status"],
                           "ready": card["status"] == "qc_passed"})
            continue
        if not str(content.get("slot") or "").isdigit():
            continue
        upload = card.get("upload") or {}
        try:
            at = (datetime.strptime(upload["publish_at_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                  if upload.get("publish_at_utc") else slot_utc(day, content["slot"]))
        except (ValueError, IndexError):
            continue
        status = card["status"]
        if upload.get("problem"):
            state = "problem"
        elif status in ("published", "measured") or (status == "scheduled" and at <= now):
            state = "live"
        elif status == "scheduled":
            state = "scheduled"
        elif at <= now:
            state = "missed"
        elif status == "qc_passed":
            state = "ready"
        elif at - now < timedelta(hours=LATE_HOURS):
            state = "late"
        else:
            state = "making"
        slots.append({"id": card["id"], "movie": content.get("movie", ""), "slot": int(content["slot"]),
                      "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "state": state, "step": status,
                      "fixing": bool((card.get("rescue") or {}).get("open"))})
    try:
        open_slots = [s for s in planner.slots_for(target) if s not in {x["slot"] for x in slots}]
    except CardError:
        open_slots = []
    for i in range(max(0, target - len(slots))):
        at = slot_utc(day, open_slots[i]) if i < len(open_slots) else None
        slots.append({"id": "", "movie": "", "slot": open_slots[i] if i < len(open_slots) else 0,
                      "at": at.strftime("%Y-%m-%dT%H:%M:%SZ") if at else "", "step": "",
                      "state": "missed" if at and at <= now else "empty", "fixing": False})
    slots.sort(key=lambda s: (s["at"] or "9999", s["slot"]))
    count = Counter(s["state"] for s in slots)
    on_youtube = count["live"] + count["scheduled"]
    return {"day": day, "target": target, "on_youtube": on_youtube, "met": on_youtube >= target,
            "counts": {k: count[k] for k in GOAL_STATES}, "slots": slots, "spares": spares}


def summary():
    cards = all_cards()
    live = [c for c in cards if c["status"] != REJECTED]
    today = us_today()
    days = {}
    for card in live:
        content = card["content"]
        if card.get("spare") or slot_problems(content):
            continue
        days.setdefault(content["date"], []).append(
            {"id": card["id"], "slot": int(content["slot"]), "status": card["status"],
             "public_at": (card.get("upload") or {}).get("publish_at_utc", ""),
             "series": content.get("series", ""), "slot_type": content.get("slot_type", "")})
    for entries in days.values():
        entries.sort(key=lambda e: e["slot"])
    banked = sorted(d for d, e in days.items()
                    if d >= today.isoformat() and any(x["status"] in ("scheduled", "published") for x in e))
    since = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "cards": len(cards),
        "by_status": dict(Counter(c["status"] for c in cards)),
        "days": dict(sorted(days.items())),
        "spares": [c["id"] for c in live if c.get("spare")],
        "days_banked": len(banked),
        "rejected_recently": [{"id": c["id"], "by": c["rejected"]["by"], "reason": c["rejected"]["reason"],
                               "at": c["rejected"]["at"]}
                              for c in cards if c["status"] == REJECTED and c["rejected"]["at"] >= since],
        "problems": check_all(),
    }


def print_summary(s):
    order = STEPS + [REJECTED]
    counts = ", ".join(f"{k} {s['by_status'][k]}" for k in order if k in s["by_status"])
    print(f"Job cards: {s['cards']} ({counts or 'none'})")
    times = CFG.get("schedule_us", [])
    for day, entries in s["days"].items():
        print(f"  {day}: " + "; ".join(f"{e['id']} {e['status']} at "
                                       + (f"{e['public_at'][11:16]} UTC" if e.get("public_at") else
                                          f"{times[e['slot'] - 1]} ET") for e in entries))
    if s["spares"]:
        print(f"  spares: {', '.join(s['spares'])}")
    print(f"Days banked on YouTube: {s['days_banked']}")
    for r in s["rejected_recently"]:
        print(f"  rejected {r['id']} by {r['by']}: {r['reason']}")
    print("Problems: none" if not s["problems"] else "Problems:")
    for p in s["problems"]:
        print(f"  - {p}")


def show(card):
    content = card["content"]
    print(f"{card['id']}  [{card['status']}]{'  spare' if card.get('spare') else ''}")
    print(f"  {content.get('movie')} ({content.get('year')}) | {content.get('slot_type')} | "
          f"series {content.get('series') or '-'} | {content.get('date') or 'no day'} slot {content.get('slot') or '-'}")
    if content.get("title"):
        print(f"  title: {content['title']}")
    print(f"  backing: {json.dumps(card.get('backing'), ensure_ascii=False)}")
    for name, result in (card.get("checks") or {}).items():
        verdict = result.get("verdict", result.get("passed"))
        print(f"  {name}: {verdict} ({result.get('by')}, {result.get('at')})")
    if card.get("rejected"):
        print(f"  rejected by {card['rejected']['by']}: {card['rejected']['reason']}")
    if card["status"] in STEPS and card["status"] != STEPS[-1]:
        nxt = STEPS[step_index(card["status"]) + 1]
        gaps = missing_for(card, nxt)
        print(f"  next: {nxt} ({' or '.join(sorted(OWNER[nxt]))})" + (f", still needs: {'; '.join(gaps)}" if gaps else ""))
    print("  history:")
    for h in card.get("history", []):
        move = f" {h.get('from', '')}->{h['to']}" if h.get("to") else ""
        extra = f" {','.join(h['fields'])}" if h.get("fields") else (f" {h['section']}" if h.get("section") else "")
        print(f"    {h['at']} {h['by']:<9} {h['event']}{move}{extra}{(' - ' + h['note']) if h.get('note') else ''}")


def import_rows(ids=None):
    """One-time: start a card for each content.csv row that has none, as far along as the row supports."""
    rows, _ = read_csv(CONTENT)
    uploaded = {r["id"] for r in read_csv(UPLOAD_LOG)[0]}
    made = []
    for row in rows:
        if ids and row["id"] not in ids:
            continue
        if card_path(row["id"]).exists():
            print(f"  {row['id']}: has a card already")
            continue
        content = {f: row.get(f, "") for f in CONTENT_FIELDS}
        content.update({k: v for k, v in row.items() if k not in DERIVED and k not in content})
        card = {"id": row["id"], "status": "idea", "spare": False, "content": content,
                "backing": {"kind": "manual", "note": "picked by hand before the planner existed"},
                "checks": {}, "render": {}, "upload": {}, "metrics": {}, "rejected": None, "history": []}
        log(card, "t3", "create", "imported from content.csv", to="idea")
        if "internal test" in (row.get("notes") or "").lower():
            reason = "internal test row with placeholder facts; never for upload"
            card["rejected"] = {"by": "t3", "reason": reason, "at": now(), "from": "idea"}
            card["status"] = REJECTED
            log(card, "t3", "reject", reason, **{"from": "idea", "to": REJECTED})
        else:
            for step in ("drafted", "fact_checked", "clip_ready"):
                if step == "fact_checked":
                    if (row.get("source_ok") or "").strip().lower() != "yes":
                        break
                    card["checks"]["facts"] = {
                        "verdict": "pass", "by": "t3", "at": now(), "method": "manual",
                        "note": "both sources checked by hand in T3 before the job cards existed; "
                                "the Checker re-checks it with quote proof in the practice week",
                        "sources": [row.get("fact_source_url", ""), row.get("fact_source_2", "")]}
                if missing_for(card, step):
                    break
                prev = card["status"]
                card["status"] = step
                log(card, "t3", "advance", "imported", **{"from": prev, "to": step})
        if row["id"] in uploaded:
            print(f"  WARNING {row['id']} is in uploads_log.csv; its card stops at {card['status']}, fix it by hand")
        save(card)
        made.append(card)
        print(f"  {card['id']}: {card['status']}")
    return made


# ---------------------------------------------------------------- command line

def _pairs(items):
    out = {}
    for item in items:
        if "=" not in item:
            raise CardError(f"expected field=value, got {item!r}")
        key, value = item.split("=", 1)
        key = key.strip()
        out[key] = value.strip().lower() in ("1", "true", "yes") if key == "spare" else value
    return out


MUTATING = {"new", "set", "record", "advance", "reject", "reopen", "merge", "sync", "import"}


def _run(args):
    """One command's work. Returns an exit code, or None for 0."""
    if args.cmd == "list":
        for c in all_cards():
            content = c["content"]
            if (args.status and c["status"] != args.status) or (args.date and content.get("date") != args.date):
                continue
            print(f"{c['id']:<18} {c['status']:<12} {content.get('date') or '-':<10} "
                  f"{content.get('slot') or '-':>2} {content.get('slot_type', ''):<10} "
                  f"{content.get('series', ''):<16} {(content.get('title') or content.get('movie', ''))[:48]}")
    elif args.cmd == "show":
        show(load(resolve(args.ref)))
    elif args.cmd == "new":
        backing = {"kind": args.backing_kind}
        backing.update({k: v for k, v in (("ref", args.backing_ref), ("note", args.backing_note)) if v})
        card = new(args.movie, args.slot_type, backing, args.by, year=args.year, spare=args.spare,
                   date=args.date, slot=args.slot, note=args.note)
        print(f"{card['id']}: idea")
    elif args.cmd == "set":
        card = load(resolve(args.ref))
        drop = edit(card, _pairs(args.pairs), args.by, args.note)
        save(card)
        print(f"{card['id']}: {card['status']}" + (f" (sent back to {drop})" if drop else ""))
    elif args.cmd == "record":
        card = load(resolve(args.ref))
        raw = Path(args.file).read_text(encoding="utf-8") if args.file else args.data
        try:
            data = json.loads(raw)
        except ValueError as e:
            raise CardError(f"not valid JSON: {e}")
        record(card, args.section, data, args.by, args.note)
        save(card)
        print(f"{card['id']}: {args.section} recorded")
    elif args.cmd == "advance":
        card = load(resolve(args.ref))
        advance(card, args.status, args.by, args.note)
        save(card)
        print(f"{card['id']}: {card['status']}")
    elif args.cmd == "reject":
        card = load(resolve(args.ref))
        reject(card, args.by, args.reason)
        save(card)
        print(f"{card['id']}: rejected")
    elif args.cmd == "reopen":
        card = load(resolve(args.ref))
        reopen(card, args.status, args.by, args.note)
        save(card)
        print(f"{card['id']}: {card['status']}")
    elif args.cmd == "merge":
        changes = merge(force=args.force, dry_run=args.dry_run)
        print(("Would change:" if args.dry_run else "Merged:") if changes else "Nothing to change.")
        for line in changes:
            print(f"  {line}")
    elif args.cmd == "sync":
        notes = sync()
        print("\n".join(notes) if notes else "Nothing new from the uploader.")
        return 1 if any(n.startswith("ALERT") for n in notes) else 0
    elif args.cmd == "check":
        problems = check_all()
        print(f"{len(all_cards())} cards checked: " + ("all good." if not problems else f"{len(problems)} problem(s)"))
        for line in problems:
            print(f"  - {line}")
        return 1 if problems else 0
    elif args.cmd == "summary":
        s = summary()
        if args.json:
            print(json.dumps(s, ensure_ascii=False, indent=2))
        else:
            print_summary(s)
    elif args.cmd == "import":
        made = import_rows({i.strip() for i in args.ids.split(",") if i.strip()} or None)
        print(f"{len(made)} card(s) started.")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--status")
    p.add_argument("--date")
    sub.add_parser("show").add_argument("ref")
    p = sub.add_parser("new")
    for flag in ("--movie", "--slot-type", "--backing-kind", "--by"):
        p.add_argument(flag, required=True)
    for flag in ("--year", "--backing-ref", "--backing-note", "--date", "--slot", "--note"):
        p.add_argument(flag, default="")
    p.add_argument("--spare", action="store_true")
    p = sub.add_parser("set")
    p.add_argument("ref")
    p.add_argument("pairs", nargs="+")
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p = sub.add_parser("record")
    p.add_argument("ref")
    p.add_argument("section")
    p.add_argument("data", nargs="?", default="")
    p.add_argument("--file")
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p = sub.add_parser("advance")
    p.add_argument("ref")
    p.add_argument("status")
    p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p = sub.add_parser("reject")
    p.add_argument("ref")
    p.add_argument("--reason", required=True)
    p.add_argument("--by", required=True)
    p = sub.add_parser("reopen")
    p.add_argument("ref")
    p.add_argument("status")
    p.add_argument("--note", required=True)
    p.add_argument("--by", required=True)
    p = sub.add_parser("merge")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("sync")
    sub.add_parser("check")
    sub.add_parser("summary").add_argument("--json", action="store_true")
    sub.add_parser("import").add_argument("--ids", default="")
    args = ap.parse_args(argv)

    try:
        # Every command that writes takes the lock: a background run and a hand edit never mix.
        if args.cmd in MUTATING:
            with lock():
                return _run(args) or 0
        return _run(args) or 0
    except CardError as e:
        print(f"refused: {e}")
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
