# -*- coding: utf-8 -*-
"""Conductor: runs the day in the same order every time and picks up where it stopped (AUTOMATION_PLAN.md 3, 5).

    py conductor.py daily [--dry-run]      # 05:30, then hourly until 23:30 (the Daily scheduled task)
    py conductor.py weekly [--dry-run]     # Fridays 16:00 (the Weekly scheduled task)
    py conductor.py status                 # today's runs, stage by stage
    py conductor.py cleanup [--apply]      # what self-cleaning removes (only with --apply)
    py conductor.py tasks                  # are the Windows scheduled tasks installed?
    py conductor.py install | uninstall    # add or remove them (Daily, Weekly, Health)

No AI decides anything here. Each stage has a time it may start (India time), a command and a number of
tries. A stage that worked is never run again that day; one that failed is tried again on the next hourly
run, up to its tries, and never stops the stages after it. Stages that work per video run once for each
job card in their status, and again only when that card has changed. A card waiting for the Maker's fix
is left alone. The AI stages (Maker, Checker, Commentator) wait until step 12 builds ai.py.

Two runs never overlap (ops/state/conductor.lock), nothing opens a window, and the PC is kept awake while
a run works. Every stage writes its output to ops/logs/<date>/<stage>.log. At the end of every run the
health monitor checks the system and pops up a window only if something is red.
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

STATE_DIR = ROOT / "ops" / "state"
RUNS = STATE_DIR / "runs"
LOGS = ROOT / "ops" / "logs"
CARD_DONE = STATE_DIR / "card_stages.json"
LOCK = STATE_DIR / "conductor.lock"
IST = ZoneInfo("Asia/Kolkata")
PY = sys.executable
_CON = Path(PY).with_name("python.exe")
PY_CONSOLE = str(_CON) if _CON.exists() else PY   # stages run as python.exe in a hidden console, never pythonw
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
TASK_FOLDER = "Popcorn Buddies"
# An AI stage's limit: only a guard against a hung run. Every video of a stage is worked in the same run (a clip
# pick is about 5 minutes on Opus 5.5), and ai.py starts no call that could outlast it, so none is cut off.
AI_STAGE_SECONDS = 6 * 3600
RUN_SECONDS = 9 * 3600 + 1800    # a run ends itself before the Daily task's 10-hour limit kills it (2026-11-17: the
                                 # kill left a Maker step running on with nobody to read its answer)
STAGE_MIN_SECONDS = 15 * 60      # a stage is not started with less time than this left: the next run starts it


@dataclass
class Stage:
    name: str
    at: str                     # India time it may start, HH:MM
    what: str
    cmd: tuple = None           # a script; "{id}" is the card, "{day}" the production day, "{ahead}" the day after it
    per_card: str = None        # run once per job card in this status
    ai: str = None              # an AI role's task (step 12)
    fn: str = None              # a step done here: reslot, cleanup
    days: tuple = None          # weekdays it runs (0 = Monday); None = every day
    need: str = None            # "live": only once uploads are live; "uploads": only once something is uploaded
    timeout: int = 900
    tries: int = 3
    repeat: bool = False        # runs again after it worked, whenever it has pending work (the upload)
    every_round: bool = False   # runs at every production round, whatever it did before (the cover)


NIGHT = "00:00"   # production, the live check and the cover run in every hourly run, night too: a US day's last
#                  slots go public at 00:30-09:30 India time, and a run from 00:30 on did nothing but upload (review)
DAILY = [
    Stage("numbers", "05:30", "Yesterday's numbers from YouTube", ("metrics_pull.py", "pull"), need="uploads"),
    Stage("vidiq", "05:30", "vidIQ breakout sweep, when the credits allow", ("vidiq_sweep.py", "run"), timeout=900),
    Stage("trends", "05:30", "What Americans look up on Wikipedia + anniversaries", ("trend_miner.py",)),
    Stage("reddit", "05:30", "Top Reddit movie-detail posts", ("reddit_miner.py",)),
    Stage("rising", "05:30", "Competitor Shorts breaking out now", ("rising_now.py",)),
    Stage("hits", "05:30", "Every competitor Short re-read (Mondays)", ("hit_miner.py",), days=(0,), timeout=1800),
    Stage("pool", "05:30", "Score every idea into the lead pool", ("lead_pool.py",)),
    Stage("plan", "05:30", "Tomorrow's trend picks, and any slot still open", ("planner.py", "plan", "--date", "{day}")),
    Stage("plan_ahead", "05:30", "The day after tomorrow's proven and experiment picks + 2 spares: a day more to make them",
          ("planner.py", "plan", "--date", "{ahead}", "--kinds", "proven,experiment")),
    Stage("pick_review", "05:30", "Maker: morning pick review", ai="maker.pick_review"),
    Stage("clips_first", NIGHT, "Clip finder before writing: the film's clips, what is seen and heard in them",
          ("clip_finder.py", "find", "{id}"), per_card="idea", timeout=2400),   # (new picks: pl.clips_first)
    Stage("write", NIGHT, "Maker: fact card, title, take, series, two sources", ai="maker.write"),
    Stage("brief", "05:30", "Commentator: the morning brief", ai="commentator.brief"),
    Stage("fixes", NIGHT, "Maker: fix what a gate sent back", ai="maker.fix"),
    Stage("fact_report", NIGHT, "Fact report: both sources' text + the statements",
          ("fact_report.py", "build", "{id}"), per_card="drafted", timeout=600),
    Stage("fact_check", NIGHT, "Checker: prove every statement by quote", ai="checker.facts"),
    Stage("clips", NIGHT, "Clip finder: official clips + frame sheets",
          ("clip_finder.py", "find", "{id}"), per_card="fact_checked", timeout=2400),   # (it hears them too)
    Stage("clip_pick", NIGHT, "Maker: the moment, the emoji pin and its label", ai="maker.clip"),
    Stage("clip_check", NIGHT, "Checker: the cut shows the moment and the pin is true", ai="checker.clip"),
    Stage("render", NIGHT, "Render + preflight", ("renderer.py", "{id}"), per_card="clip_ready", timeout=2400),
    Stage("qc_sheet", NIGHT, "Final-look sheet (phone view)", ("qc_sheet.py", "build", "{id}"),
          per_card="rendered", timeout=600),
    Stage("qc_check", NIGHT, "Checker: the final look", ai="checker.qc"),
    Stage("rising_2", "13:00", "Second rising-now check (hot lane)", ("rising_now.py",)),
    Stage("midday", "13:30", "Commentator: the midday note", ai="commentator.midday"),
    Stage("reslot", "14:20", "Finished videos and spares cover slots whose video is not ready", fn="reslot"),
    Stage("live", NIGHT, "Every round: a scheduled video whose time has passed is read back from YouTube as live",
          ("metrics_pull.py", "live"), need="uploads", timeout=300, every_round=True),
    Stage("cover", NIGHT, "Every round: a finished spare takes a slot that is empty or whose video is late",
          fn="cover", every_round=True),
    Stage("upload", "14:30", "Schedule every passed video for tomorrow's US slots",
          ("publisher.py", "publish", "--live"), need="live", timeout=3600, repeat=True),
    Stage("wrap", "15:00", "Commentator: the day wrap", ai="commentator.wrap"),
    Stage("pages", "15:30", "YouTube's policy pages compared with their last snapshot", ("library_miner.py", "pages")),
    Stage("cleanup", "15:45", "Self-cleaning: old downloads, previews, logs", fn="cleanup"),
]
WEEKLY = [
    Stage("scout", "16:00", "Channel scout: new competitors (2 a week at most)", ("channel_scout.py", "--apply"),
          timeout=1800),
    Stage("library", "16:00", "Knowledge library: new videos, policy pages, rules", ("library_miner.py", "weekly"),
          timeout=1800),
    Stage("friday", "16:00", "Friday review: experiments, series, lead-source weights", ("friday.py", "--apply")),
    Stage("weekly_review", "16:15", "Maker: the weekly review and the knowledge inbox", ai="maker.weekly"),
    Stage("digest", "16:30", "Commentator: the Friday digest", ai="commentator.digest"),
]
KINDS = {"daily": DAILY, "weekly": WEEKLY}


# ---------------------------------------------------------------- small helpers

def now_ist():
    return datetime.now(IST)


def _json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save(path, data):
    pl._write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def run_path(kind, day):
    return RUNS / f"{day}_{kind}.json"


def ai_ready():
    return (ROOT / "ai.py").exists()


def keep_awake(on):
    """Stop Windows sleeping while a run works (the screen may still turn off)."""
    if os.name != "nt":
        return
    flags = 0x80000000 | 0x00000001 if on else 0x80000000      # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:  # noqa: BLE001 - never worth failing a run over
        pass


def hidden_console():
    """A console of its own that is never shown. With no console at all (CREATE_NO_WINDOW), every console
    program a stage starts (yt-dlp, ffmpeg) would open a new visible window; with a hidden one they share it."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0                                         # SW_HIDE
    return {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": si}


def kill_tree(proc):
    """Stop a stage and everything it started. Killing only the script left its Command Code call, ffmpeg or
    yt-dlp running on with nobody to read the result (and an AI call still spending credits)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False,
                       creationflags=NO_WINDOW)
    proc.kill()


def run_cmd(args, timeout):
    """A script, silently: no window, UTF-8 output, a time limit. Returns (exit code, output)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.Popen([PY_CONSOLE, *args], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                **hidden_console())
    except OSError as e:
        return -2, f"could not start: {e}"
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out + err
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        out, err = proc.communicate()
        return -1, (out or "") + (err or "") + f"\n(stopped: still running after {timeout} s)"


def write_log(day, stage, args, code, output):
    folder = LOGS / day
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{stage}.log", "a", encoding="utf-8") as f:
        f.write(f"===== {now_ist():%H:%M:%S} IST  {' '.join(args)}  -> exit {code}\n{output.rstrip()}\n\n")


def tail(text, n=300):
    text = (text or "").strip()
    return text[-n:]


# ---------------------------------------------------------------- job cards

def waiting_for_fix(card):
    """Sent back by a gate and not touched since: the Maker's fix comes first. A slot or date move by the planner
    or the conductor is not a fix (2026-11-18: refill promoted 33_dumb 43 s after the final look sent it back, the
    fix was skipped, and the same render was judged again)."""
    if not (card.get("rescue") or {}).get("open"):
        return False
    for h in reversed(card.get("history") or []):
        if h.get("event") == "edit" and h.get("by") in ("planner", "conductor"):
            continue
        return h.get("event") == "sent back for a fix"
    return False


def cards_in(status, today):
    return sorted((card for card in pl.all_cards()
                   if card["status"] == status and pl.in_play(card, today) and not waiting_for_fix(card)),
                  key=pl.urgency)                       # the video going out soonest first


def reslot(day):
    """At upload time: a spare covers each slot whose video is not ready. A stuck hot pick moves to the next
    day's best slot while its trend is alive; any other stuck pick becomes a spare. Returns what moved."""
    import planner
    ready_at = pl.step_index("qc_passed")
    next_day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    priority = planner.slots_for(planner.per_day_for(next_day))       # the next day's own slots (the ramp)
    with pl.lock():
        moved = [f"{cid} takes free slot {slot}" for cid, slot in planner.promote(day)[0]]
        cards = planner.day_cards(day)
        spares = sorted((c for c in cards if c.get("spare") and pl.step_index(c["status"]) >= ready_at
                         and c["status"] != pl.REJECTED),
                        key=lambda c: -float((c.get("backing") or {}).get("score") or 0))
        stuck = [c for c in cards if not c.get("spare") and c["status"] != pl.REJECTED
                 and pl.step_index(c["status"]) < ready_at]
        taken_next = {str(c["content"].get("slot")) for c in planner.day_cards(next_day) if not c.get("spare")}
        for card, spare in zip(stuck, spares):
            slot = card["content"]["slot"]
            if pl.is_hot(card):
                free = next((str(s) for s in priority if str(s) not in taken_next), "")
                pl.edit(card, {"date": next_day, "slot": free, "spare": not free}, "conductor",
                        note=f"not ready for {day}; a hot pick, so it takes {next_day}'s slot {free or '(spare)'}")
                taken_next.add(free)
                moved.append(f"{card['id']} moves to {next_day} slot {free or 'spare'}")
            else:
                pl.edit(card, {"spare": True, "slot": ""}, "conductor", note=f"not ready for {day}; now a spare")
                moved.append(f"{card['id']} becomes a spare")
            pl.save(card)
            pl.edit(spare, {"spare": False, "slot": slot}, "conductor", note=f"covers slot {slot}: its video was not ready")
            pl.save(spare)
            moved.append(f"{spare['id']} takes slot {slot}")
    return moved


PULL_LEAD = 45 * 60      # seconds a slot must still be ahead to be taken over (the upload runs right after)


def slot_time(day, slot):
    """When a slot of a US day goes public (UTC): config schedule_us is US Eastern clock time."""
    return pl.slot_utc(day, slot)


def pull_forward(day, now=None):
    """First come, first scheduled (the owner's rule, 2026-11-18): a finished video planned for any later day takes
    a slot of `day` whose own video is not ready, and the unfinished video takes its later date and slot, so it
    gets more time and nothing is lost (Raiders sat finished on 11-21 while 11-18 had four videos still in the
    making). It runs every round, before the upload, so a video that passes the final look goes to the earliest
    day still short of its six. A hot pick keeps its day (a trend can't wait), and only slots still far enough
    ahead to upload are taken. Returns what moved."""
    import planner
    now = now or datetime.now(ZoneInfo("UTC"))
    ready_at = pl.step_index("qc_passed")
    later = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    moved = []
    with pl.lock():
        stuck = sorted((c for c in planner.day_cards(day)
                        if not c.get("spare") and pl.step_index(c["status"]) < ready_at and not pl.is_hot(c)
                        and str(c["content"].get("slot", "")).isdigit()
                        and (slot_time(day, c["content"]["slot"]) - now).total_seconds() >= PULL_LEAD),
                       key=lambda c: (pl.step_index(c["status"]), slot_time(day, c["content"]["slot"])))
        # (the video furthest from ready gives up its slot first: it is the least likely to make it today)
        donors = sorted((c for c in planner.live_cards()
                         if c["status"] == "qc_passed" and not c.get("spare")
                         and (c["content"].get("date") or "") >= later
                         and str(c["content"].get("slot", "")).isdigit()
                         and not (c.get("upload") or {}).get("video_id")),
                        key=lambda c: (c["content"]["date"], int(c["content"]["slot"])))
        # An empty slot first (its video was dropped): the finished video simply moves up, nothing is displaced.
        per_day = planner.per_day_for(day)
        filled = {int(c["content"]["slot"]) for c in planner.day_cards(day)
                  if not c.get("spare") and str(c["content"].get("slot", "")).isdigit()}
        free = [s for s in planner.slots_for(per_day) if s not in filled
                and (slot_time(day, s) - now).total_seconds() >= PULL_LEAD][:max(0, per_day - len(filled))]
        for slot, donor in zip(free, list(donors)):
            pl.edit(donor, {"date": day, "slot": str(slot)}, "conductor", note=f"finished early: fills {day}'s empty slot {slot}")
            pl.save(donor)
            donors.remove(donor)
            moved.append(f"{donor['id']} moves up to {day}'s empty slot {slot}")
        for card, donor in zip(stuck, donors):
            d_date, d_slot, s_slot = donor["content"]["date"], donor["content"]["slot"], card["content"]["slot"]
            pl.edit(card, {"date": d_date, "slot": d_slot}, "conductor",
                    note=f"not ready for {day}; takes {donor['id']}'s place on {d_date} slot {d_slot}")
            pl.save(card)
            pl.edit(donor, {"date": day, "slot": s_slot}, "conductor",
                    note=f"finished early: covers {day} slot {s_slot} for {card['id']}")
            pl.save(donor)
            moved.append(f"{donor['id']} moves up to {day} slot {s_slot}; {card['id']} takes {d_date} slot {d_slot}")
    return moved


REFILL_HOURS = 8         # a slot left empty (its video dropped) this far ahead still gets a new video


def refill(day, now=None):
    """A slot whose video was dropped is never left empty while there is time to make one: a spare takes it, else
    a new pick is started for it (2026-11-18: 11-19's 23:00 ET slot sat empty after Hellboy II was dropped,
    because the plan runs once a day). Returns what changed."""
    import planner
    now = now or datetime.now(ZoneInfo("UTC"))
    with pl.lock():
        moved = [f"{cid} (spare) takes {day}'s free slot {slot}" for cid, slot in planner.promote(day, now=now)[0]]
    per_day = planner.per_day_for(day)
    filled = {int(c["content"]["slot"]) for c in planner.day_cards(day)
              if not c.get("spare") and str(c["content"].get("slot", "")).isdigit()}
    free = [s for s in planner.slots_for(per_day) if s not in filled][:max(0, per_day - len(filled))]
    ahead = [s for s in free if (slot_time(day, s) - now).total_seconds() >= REFILL_HOURS * 3600]
    if ahead:
        try:                                              # only the slots there is time for (a pick for a slot
            made, _ = planner.plan(day, per_day=per_day, spares=0, only_slots=ahead)   # already past is waste)
            moved += [f"{c['id']} {c['content']['movie']} started for {day}'s free slot {slot}" for c, slot, _ in made]
        except pl.CardError as e:                         # (no lead pool: the morning's plan stage says so)
            moved.append(f"{day}: a free slot could not be planned ({e})")
    return moved


def expire(today, now=None):
    """A video whose slot went by before it was on YouTube becomes a spare of the US day `today`: it is no longer
    worked first for a slot that is gone, never approved for a time in the past (the uploader refused it on every
    run), and once finished it takes a later gap like any finished spare (review, 2026-11-18). Returns what moved."""
    now = now or datetime.now(ZoneInfo("UTC"))
    on_youtube = pl.step_index("scheduled")
    moved = []
    with pl.lock():
        for c in pl.all_cards():
            ct = c.get("content") or {}
            day, slot = str(ct.get("date") or ""), str(ct.get("slot") or "")
            if c["status"] == pl.REJECTED or c.get("spare") or not day or not slot.isdigit() \
                    or pl.step_index(c["status"]) >= on_youtube or (c.get("upload") or {}).get("video_id"):
                continue
            try:                                       # the real publish time (the slot plus its jitter): a video
                when = datetime.strptime(pl.publish_time(c), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=ZoneInfo("UTC"))
            except (ValueError, TypeError, KeyError, IndexError):     # finished before it still uploads (review D3)
                continue
            if (when - now).total_seconds() > pl.UPLOAD_LEAD_SECONDS:
                continue
            pl.edit(c, {"date": max(day, today), "slot": "", "spare": True}, "conductor",
                    note=f"its slot ({day} slot {slot}) went by before it was on YouTube: a spare for a later gap")
            pl.save(c)
            moved.append(f"{c['id']} missed {day} slot {slot}: now a spare")
    return moved


COVER_HOURS = 2          # a video still not finished this close to its slot gives the slot to a finished spare


def cover(today, day, now=None):
    """Six a day, whatever happens to one video. Every production round:
    1. a finished spare from an earlier day carries over to today (finished work is never thrown away; an
       unfinished one is not carried, so spares never pile up in production);
    2. a finished spare takes a slot of today or tomorrow that has no video (its video was dropped);
    3. a finished spare takes a slot whose own video is still not finished COVER_HOURS before it goes public;
       that video becomes a spare and keeps being made, for a later gap.
    Only slots still far enough ahead to upload are taken (PULL_LEAD). Returns what moved."""
    import planner
    now = now or datetime.now(ZoneInfo("UTC"))
    ready_at = pl.step_index("qc_passed")
    moved = []

    def ahead(d, slot):
        return (slot_time(d, slot) - now).total_seconds()

    with pl.lock():
        for c in planner.live_cards():
            if c.get("spare") and c["status"] == "qc_passed" and (c["content"].get("date") or today) < today:
                pl.edit(c, {"date": today}, "conductor", note=f"a finished spare carries over to {today}")
                pl.save(c)
                moved.append(f"{c['id']} (finished spare) carries over to {today}")
        finished = sorted((c for c in planner.live_cards()
                           if c.get("spare") and c["status"] == "qc_passed"
                           and not (c.get("upload") or {}).get("video_id")
                           and (c["content"].get("date") or today) >= today),
                          key=lambda c: -float((c.get("backing") or {}).get("score") or 0))
        for d in (today, day):
            if not finished:
                break
            mine = [c for c in planner.day_cards(d) if not c.get("spare") and str(c["content"].get("slot", "")).isdigit()]
            per_day = planner.per_day_for(d)
            filled = {int(c["content"]["slot"]) for c in mine}
            free = [s for s in planner.slots_for(per_day) if s not in filled
                    and ahead(d, s) >= PULL_LEAD][:max(0, per_day - len(filled))]
            for slot in free:
                if not finished:
                    break
                spare = finished.pop(0)
                pl.edit(spare, {"date": d, "slot": str(slot), "spare": False}, "conductor",
                        note=f"a finished spare covers {d}'s empty slot {slot}")
                pl.save(spare)
                moved.append(f"{spare['id']} covers {d}'s empty slot {slot}")
            late = sorted((c for c in mine if pl.step_index(c["status"]) < ready_at
                           and PULL_LEAD <= ahead(d, c["content"]["slot"]) < COVER_HOURS * 3600),
                          key=lambda c: ahead(d, c["content"]["slot"]))
            for card in late:
                if not finished:
                    break
                spare, slot = finished.pop(0), card["content"]["slot"]
                pl.edit(card, {"spare": True, "slot": ""}, "conductor",
                        note=f"not finished {COVER_HOURS} h before {d} slot {slot}: a finished spare covers it, and "
                             "this one is still made, as a spare")
                pl.save(card)
                pl.edit(spare, {"date": d, "slot": slot, "spare": False}, "conductor",
                        note=f"a finished spare covers {d} slot {slot}: {card['id']} was not finished")
                pl.save(spare)
                moved.append(f"{spare['id']} covers {d} slot {slot}; {card['id']} becomes a spare")
    return moved


# ---------------------------------------------------------------- self-cleaning

CLEAN_RULES = [  # folder, glob, keep days, why
    ("clips/_src", "*", 14, "downloaded source video (the cut clip stays)"),
    ("clips/_preview", "*", 7, "clip preview"),
    ("knowledge/_subs", "*", 1, "leftover captions"),
    ("ops/commands/done", "*", 90, "old control-room command"),
    ("ops/state/runs", "*.json", 90, "old run record"),
]


def cleanup(today=None, apply=False):
    """What can go: old downloads, previews and logs, and the render files of videos YouTube has had for
    28+ days (measured) or rejected a month ago. Job cards, fact reports and QC sheets are the evidence
    for an appeal and are never touched. Returns [(path, bytes, why)]."""
    today = today or now_ist().date()
    gone = []

    def old(path, days):
        return (time.time() - path.stat().st_mtime) / 86400 > days

    def take(path, why):
        size = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
        gone.append((path, size, why))

    for folder, pattern, days, why in CLEAN_RULES:
        base = ROOT / folder
        if base.is_dir():
            for p in base.glob(pattern):
                if old(p, days):
                    take(p, why)
    if LOGS.is_dir():
        for p in LOGS.iterdir():
            try:
                if p.is_dir() and (today - date.fromisoformat(p.name)).days > 30:
                    take(p, "log older than 30 days")
            except ValueError:
                continue
    for card in pl.all_cards():
        stale_measured = card["status"] == "measured" and isinstance((card.get("metrics") or {}).get("d28"), dict)
        rej = card.get("rejected") or {}
        stale_rejected = card["status"] == pl.REJECTED and (rej.get("at") or "9")[:10] < (today - timedelta(days=30)).isoformat()
        if stale_measured or stale_rejected:
            for p in (ROOT / "out").glob(f"{card['id']}.*"):
                take(p, "render of a video measured at 28 days" if stale_measured else "render of a rejected video")
            for p in (ROOT / "out").glob(f"{card['id']}_*"):
                take(p, "render layer")
    if apply:
        for path, _, _ in gone:
            resolved = path.resolve()
            if ROOT not in resolved.parents:
                continue                                       # never outside the project
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
    return gone


# ---------------------------------------------------------------- the run

def _expand(cmd, cid="", day=""):
    ahead = (date.fromisoformat(day) + timedelta(days=1)).isoformat() if day else ""
    return [part.replace("{id}", cid).replace("{day}", day).replace("{ahead}", ahead) for part in cmd]


def _has_uploads():
    return any((c.get("upload") or {}).get("video_id") for c in pl.all_cards())


def run(kind, now=None, runner=run_cmd, dry_run=False, health_check=True):
    """One pass over the stages that are due. Safe to call again at any time."""
    clock = (lambda: now) if now else now_ist          # (a test fixes the time; a real run reads the clock)
    now = now or now_ist()
    today = now.date().isoformat()
    day = (now.date() + timedelta(days=1)).isoformat()   # videos are made one day ahead (proven and experiment two:
    #                                                      plan_ahead starts them on the day after `day`)
    try:
        with pl.lock(timeout=0, path=LOCK):
            keep_awake(True)
            try:
                result = _run(kind, now, today, day, runner, dry_run, clock)
            finally:
                keep_awake(False)
    except pl.CardError as e:
        return {"busy": True, "message": f"another run is working ({e})"}
    if not dry_run and runner is run_cmd:
        try:                                    # every run ends with content.csv and the queue matching the cards
            with pl.lock(timeout=60):
                pl.merge()
        except Exception as e:  # noqa: BLE001 - a busy lock or a hand edit shows up in the health check instead
            result["merge"] = f"not merged: {e}"
    if health_check and not dry_run:
        try:
            import health
            result["health"] = health.run()["overall"]
        except Exception as e:  # noqa: BLE001 - the run's own record must survive a broken health check
            result["health"] = f"health check failed: {e}"
    return result


def _hhmm(t, start):
    """The clock as the run's own day reads it: past midnight it says 24:20, 25:30... A run that works on into the
    night still uploads, because a US day's last slots go public at 00:30-09:30 India time (2026-11-18: 00:20
    read as earlier than the 14:30 upload, so a video passed after midnight would have waited a whole day)."""
    hours = t.hour + 24 * (t.date() - start.date()).days
    return f"{hours:02d}:{t.minute:02d}"


URGENT_HOURS = 20        # an approved video going public sooner than this uploads now, not at the 14:30 batch


def _urgent_uploads(now=None):
    """An approved video goes public within URGENT_HOURS: the upload runs now, whatever the clock says (a US
    day's last slots go public at 03:30-09:30 India time, before that day's 14:30 upload)."""
    now = now or datetime.now(ZoneInfo("UTC"))
    rows, _ = pl.read_csv(pl.QUEUE)
    for r in rows:
        if (r.get("status") or "").strip().lower() != "approved":
            continue
        try:
            when = datetime.fromisoformat(str(r.get("publish_at_utc") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if when.tzinfo and (when - now).total_seconds() < URGENT_HOURS * 3600:
            return True
    return False


def _pending_uploads():
    """Approved queue rows not on YouTube yet."""
    rows, _ = pl.read_csv(pl.QUEUE)
    return any((r.get("status") or "").strip().lower() == "approved" for r in rows)


def _run(kind, now, today, day, runner, dry_run, clock=None):
    clock = clock or (lambda: now)
    path = run_path(kind, today)
    state = _json(path, {}) or {"kind": kind, "date": today, "day": day, "stages": {}}
    done = _json(CARD_DONE, {})
    live = bool(pl.CFG.get("upload", {}).get("live_enabled"))
    hhmm = now.strftime("%H:%M")
    plan = []
    if not dry_run:                       # who is running, so the page and the Commentator can tell runs apart
        state["current"] = {"started": pl.now(), "pid": os.getpid(), "finishes_every_video": True}
    for stage in KINDS[kind]:                                  # what this run will reach, so the page says so
        st = state["stages"].setdefault(stage.name, {"status": "not yet", "tries": 0})
        if st["status"] == "not yet" and hhmm >= stage.at:
            st.update(status="in line", detail="runs after the stages above, in this run")
    started = clock()

    def left():
        """Seconds this run may still work."""
        return RUN_SECONDS - (clock() - started).total_seconds()

    def due():
        """A timed stage after the production loop is due now: the loop steps aside for it (2026-11-17: a run
        that started at 12:00 looped production into the night and the 14:30 upload never ran)."""
        t = _hhmm(clock(), now)
        if kind == "daily" and not dry_run:                # the queue follows the cards before it is read: a covered
            try:                                           # or moved video uploads now, not after the run (review)
                with pl.lock(timeout=60):
                    pl.merge()
            except Exception:  # noqa: BLE001 - a busy lock: the next round merges
                pass
        for stage in KINDS[kind][[x.name for x in KINDS[kind]].index("qc_check") + 1:] if kind == "daily" else ():
            st = state["stages"].get(stage.name, {})
            urgent = stage.name == "upload" and _urgent_uploads(clock())
            if (stage.at <= t or urgent) and (st.get("status") in (None, "not yet", "in line")
                                              or (stage.repeat and st.get("status") == "ok" and _pending_uploads())):
                return True
        return False

    def pending(stage):
        """A morning stage not run yet today whose time has come (it was "not yet" when the run began)."""
        st = state["stages"].get(stage.name, {})
        return st.get("status") in (None, "not yet", "in line") and _hhmm(clock(), now) >= stage.at

    for stage in _stages(kind, today, dry_run, due, tick=lambda: clock().timestamp(), pending=pending):
        st = state["stages"].setdefault(stage.name, {"status": "not yet", "tries": 0})
        hhmm = _hhmm(clock(), now)                             # the time now, not when the run started
        if st["status"] in ("ok", "skipped") and not (stage.per_card or stage.ai or stage.every_round) and \
                not (stage.repeat and st["status"] == "ok" and _pending_uploads()):
            continue                                           # AI stages act only on pending work, so they repeat
        if hhmm < stage.at and not (stage.name == "upload" and _urgent_uploads(clock())):
            st.update(status="not yet", detail=f"starts at {stage.at}")
            continue
        if stage.days is not None and now.weekday() not in stage.days:
            st.update(status="skipped", detail="not today")
            continue
        if stage.need == "live" and not bool(pl.CFG.get("upload", {}).get("live_enabled")):
            st.update(status="skipped", detail="uploads are not live yet (the launch decision)")
            continue
        if stage.need == "uploads" and not _has_uploads():
            st.update(status="skipped", detail="nothing uploaded yet")
            continue
        if stage.ai and not ai_ready():
            st.update(status="waiting", detail=f"{stage.ai.split('.')[0].capitalize()}: the AI roles come with step 12")
            continue
        if st["status"] == "failed" and st["tries"] >= stage.tries and not stage.per_card:
            continue                                           # given up for today; health shows it. A per-card
            # stage never gives up as a whole: each video has its own tries (2026-11-18: one render timeout
            # stopped every render for the rest of the day)
        if dry_run:
            targets = [c["id"] for c in cards_in(stage.per_card, today)] if stage.per_card else []
            plan.append({"stage": stage.name, "what": stage.what, "cards": targets, "per_card": bool(stage.per_card)})
            continue
        need = STAGE_MIN_SECONDS if (stage.ai or not stage.per_card) else max(STAGE_MIN_SECONDS, stage.timeout)
        if left() < need:
            st.update(status="in line", detail="the next hourly run starts it (this run is near its time limit)")
            continue
        st["started"] = pl.now()
        st.update(status="running", detail=f"working since {now_ist():%H:%M}")   # the page shows it live
        _save(path, state)
        if stage.per_card:
            _per_card(stage, st, done, today, day, runner)
        elif stage.fn:
            _in_process(stage, st, today, day)
        else:
            limit = max(stage.timeout, AI_STAGE_SECONDS) if stage.ai else stage.timeout
            limit = int(min(limit, max(STAGE_MIN_SECONDS, left() - 120)))    # never past the run's own end
            cmd = ("ai.py", stage.ai, "--budget", str(limit - 300)) if stage.ai else stage.cmd
            args = _expand(cmd, day=day)
            n = workers(stage)
            if stage.ai in PARALLEL_AI:
                _new_round(stage.ai)
            code, out = _side_by_side(stage, args, limit, n, runner) if n > 1 else runner(args, limit)
            write_log(today, stage.name, args, code, out)
            st["tries"] = 0 if ((stage.ai or stage.every_round) and code == 0) else st["tries"] + 1
            st.update(status="ok" if code == 0 else "failed", exit=code, detail=tail(out))
        st["finished"] = pl.now()
        if not dry_run:
            _save(path, state)
            _save(CARD_DONE, done)
    if not dry_run:
        state["last_run"] = pl.now()
        state.pop("current", None)
        _save(path, state)
    return {"kind": kind, "date": today, "day": day, "live": live, "would_run": plan if dry_run else None,
            "stages": {k: v["status"] for k, v in state["stages"].items()}}


PRODUCTION = ("clips_first", "write", "fixes", "fact_report", "fact_check", "clips", "clip_pick", "clip_check", "render", "qc_sheet",
              "qc_check")
MAX_ROUNDS = 12          # production rounds in one run; a round in which no video moves ends the loop
TAIL_EVERY_SECONDS = 600  # between production steps, the cover and any due timed stage (an urgent upload) are looked
                          # at this often: a finished video waits minutes for its upload, not a whole pass


def _snapshot():
    return {c["id"]: (c["status"], len(c.get("history") or [])) for c in pl.all_cards()}


def _unfinished(today):
    """Videos still on their way to the final look (not yet passed, not dropped)."""
    ready = pl.step_index("qc_passed")
    return [c["id"] for c in pl.all_cards() if c["status"] != "rejected" and pl.step_index(c["status"]) < ready
            and pl.in_play(c, today)]


def _stages(kind, today, dry_run, due=lambda: False, tick=time.monotonic, pending=lambda stage: False):
    """Every stage once in order; on a daily run the production steps then repeat, round after round, until
    every video is finished or a round moves nothing. A day that is started is finished in that run, never
    left for the next hourly run or tomorrow (2026-11-16: a fix waited from 05:30 to the next day). Between
    rounds, and between production steps at most every TAIL_EVERY_SECONDS, the cover runs and the timed stages
    (reslot, upload, wrap...) run as soon as they are due: they never wait for the loop (2026-11-18: Kiss Kiss
    Bang Bang passed its final look and waited about an hour for the pass to end before it was uploaded).
    `pending(stage)`: a morning stage whose time came while the run worked (a night run reaching 05:30 plans
    the day then, not when it ends). A run that crosses midnight in India ends after its round: the next hourly
    run takes the new day (review D4: the morning planning waited up to 9 hours behind a night run)."""
    stages = KINDS[kind]
    if kind != "daily" or dry_run:
        yield from stages
        return
    cut = [s.name for s in stages].index("qc_check") + 1
    head, tail = stages[:cut], stages[cut:]
    prod = [s for s in stages if s.name in PRODUCTION]
    rounds = [s for s in tail if s.every_round]
    morning = [s for s in head if s.name not in PRODUCTION]
    looked = [float("-inf")]                    # at the first production step too: a run that was stopped never
    #                                             reached its tail, and what it finished uploads now

    def aside(every=TAIL_EVERY_SECONDS):
        """Each runs only if its time has come (the run loop checks); a finished spare covers a dropped or late
        video. Throttled: the check merges the queue, and a pending upload would otherwise repeat at every step."""
        if tick() - looked[0] < every:
            return
        looked[0] = tick()
        yield from [s for s in morning if pending(s)]
        yield from (tail if due() else rounds)

    for stage in head:
        if stage.name in PRODUCTION:
            yield from aside()
        yield stage
    for _ in range(MAX_ROUNDS):
        yield from aside(every=0)               # between rounds: always
        if not _unfinished(today) or datetime.fromtimestamp(tick(), IST).date().isoformat() > today:
            break
        moved = False
        for stage in prod:
            yield from aside()
            before = _snapshot()                # (what the cover or an upload changes is not production moving)
            yield stage
            moved = moved or _snapshot() != before
        if not moved:
            break                               # stuck (a video waits for T3): the alerts already say which
    yield from tail


def _clip_checked(card):
    if not ai_ready():
        return True                                            # no AI roles: nothing to wait for
    import ai
    return ai.clip_ok(card)


PARALLEL_AI = ("maker.write", "maker.fix", "checker.facts", "maker.clip", "checker.clip", "checker.qc")
WORKERS = {"ai": 3, "clips": 2, "clips_first": 2, "render": 2}   # side by side (config "workers" overrides): the owner's call,
# 2026-11-18. The same Maker and Checker, models, rules and gates: more videos at once, each held by one worker
# (ai.claimed). Downloads, hearing and renders are heavy on the PC, so two of those.


LOW_MEMORY_GB = 4.0      # under this much free memory, one at a time (2026-11-18: a test run beside the pipeline
                         # and a browser left too little, and a frame could not be drawn)


def free_memory_gb():
    """Free physical memory in GB, or None when it can't be read (then the workers are not cut)."""
    if os.name != "nt":
        return None

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong), ("page_free", ctypes.c_ulonglong),
                    ("virtual_total", ctypes.c_ulonglong), ("virtual_free", ctypes.c_ulonglong),
                    ("extended", ctypes.c_ulonglong)]
    try:
        s = Status()
        s.length = ctypes.sizeof(Status)
        return s.free / 1024 ** 3 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
    except Exception:  # noqa: BLE001 - never worth failing a stage over
        return None


def workers(stage):
    """How many of this stage run side by side: an AI task that works video by video, or a per-video script.
    One at a time while the PC is short of memory."""
    free = free_memory_gb()
    if free is not None and free < LOW_MEMORY_GB:
        return 1
    cfg = {**WORKERS, **(pl.CFG.get("workers") or {})}
    if stage.ai:
        return max(1, int(cfg.get("ai", 1))) if stage.ai in PARALLEL_AI else 1
    if stage.per_card:
        return max(1, int(cfg.get(stage.name, 1)))
    return 1


def _new_round(task):
    """A fresh round of an AI task: no worker of it runs now, so its old claims go, and the round's workers share
    a new token (ai.claimed: each video is tried once a round)."""
    folder = STATE_DIR / "claims"
    if folder.is_dir():
        for p in folder.glob(f"{task}.*"):
            p.unlink(missing_ok=True)
    os.environ["AI_RUN"] = f"{task}-{time.time():.3f}"


def _side_by_side(stage, args, limit, n, runner):
    """n workers of one AI task at once; each takes the videos no other worker holds. Returns (exit, output)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=n) as pool:
        results = [f.result() for f in [pool.submit(runner, list(args), limit) for _ in range(n)]]
    code = next((c for c, _ in results if c != 0), 0)
    return code, "\n".join(f"--- worker {i + 1} (exit {c})\n{(o or '').rstrip()}" for i, (c, o) in enumerate(results))


def rewritten_from_clips(card):
    """The card went back to be written from its found clips, after they were found: no new search."""
    found = _json(pl.PIPE / "clips" / card["id"] / "candidates.json", {})
    at = [h.get("at", "") for h in card.get("history") or [] if h.get("event") == "clips first rewrite"]
    return bool(found.get("candidates")) and bool(at) and str(found.get("found_at") or "") <= max(at)


def fresh_clips(card):
    """The card's clips were found, no pick has missed with them since, and they were found for this card: it was
    written about a moment of them (moment.json), or its moment is the one they were searched for. No new search."""
    folder = pl.PIPE / "clips" / card["id"]
    found = _json(folder / "candidates.json", {})
    if not found.get("candidates"):
        return False
    misses = [h.get("at", "") for h in card.get("history") or [] if h.get("event") == "no clip"]
    if misses and str(found.get("found_at") or "") < max(misses):
        return False
    moment = _json(folder / "moment.json", {})
    scene = pl.scene_of(card["content"])
    return (bool(moment) and str(moment.get("scene") or "") == scene) or str(found.get("scene") or "") == scene


def _per_card(stage, st, done, today, day, runner):
    mine = done.setdefault(stage.name, {})
    tries = st.setdefault("cards", {})
    ran = failed = 0
    jobs = []
    for card in cards_in(stage.per_card, today):
        cid, version = card["id"], len(card.get("history") or [])
        if stage.name == "render" and not _clip_checked(card):
            continue                                           # the Checker has not passed this cut yet
        if stage.name == "clips_first" and not pl.clips_first(card):
            continue                                           # an older pick: written first, as before
        if stage.name == "clips_first" and rewritten_from_clips(card):
            mine[cid] = version                                # it is written from the clips it already has
            continue
        if stage.name == "clips" and pl.clips_first(card) and fresh_clips(card):
            mine[cid] = version                                # found before writing; no miss since
            continue
        if mine.get(cid) == version:
            continue                                           # already done for this version of the card
        t = tries.get(cid, {"version": version, "tries": 0})
        if t["version"] != version:
            t = {"version": version, "tries": 0}               # the card changed: a fresh start
        if t["tries"] >= stage.tries:
            failed += 1
            continue                                           # set aside; a spare covers its slot
        jobs.append((cid, version, t))

    def work(job):
        args = _expand(stage.cmd, cid=job[0], day=day)
        return (job, args) + tuple(runner(args, stage.timeout))

    n = min(workers(stage), len(jobs))
    if n > 1:                                                  # side by side; the books are kept here, in order
        from concurrent.futures import ThreadPoolExecutor, as_completed
        pool = ThreadPoolExecutor(max_workers=n)
        results = (f.result() for f in as_completed([pool.submit(work, job) for job in jobs]))
    else:
        pool, results = None, map(work, jobs)
    for (cid, version, t), args, code, out in results:
        write_log(today, stage.name, args, code, out)
        t["tries"] += 1
        t["last"] = tail(out, 200)
        tries[cid] = t
        ran += 1
        if code == 0:
            try:
                mine[cid] = len(pl.load(cid).get("history") or [])
            except pl.CardError:
                mine[cid] = version
            tries.pop(cid, None)
        else:
            failed += 1
    if pool:
        pool.shutdown(wait=True)
    st["tries"] = 0                    # the videos keep their own tries; the stage itself is never given up
    st.update(status="failed" if failed else "ok",
              detail=(f"{failed} video(s) failing: " + ", ".join(tries)) if failed else f"{ran} video(s) done this run")


def _in_process(stage, st, today, day):
    st["tries"] += 1
    try:
        us = pl.us_today()                                     # the US day, as YouTube publishes: at 05:30 India
        us0, us1 = us.isoformat(), (us + timedelta(days=1)).isoformat()   # time the US day before still has slots
        if stage.fn == "reslot":
            moved = pull_forward(us0) + reslot(us1) + pull_forward(us1)    # nearest day first
            detail = "; ".join(moved) or "every slot has its video"
        elif stage.fn == "cover":                              # first come, first scheduled; then the spares
            moved = (expire(us0) + pull_forward(us0) + pull_forward(us1) + cover(us0, us1) + refill(us0)
                     + refill(us1))
            detail = "; ".join(moved) or "no slot needs a spare"
        else:
            gone = cleanup(apply=True)
            detail = f"{len(gone)} item(s), {sum(s for _, s, _ in gone) / 1e6:.0f} MB freed"
        st.update(status="ok", detail=detail)
        if stage.every_round:
            st["tries"] = 0                                    # its tries count failures in a row, not runs
    except Exception as e:  # noqa: BLE001 - recorded and retried, never fatal to the day
        st.update(status="failed", detail=f"{type(e).__name__}: {e}")
    write_log(today, stage.name, [stage.fn], 0 if st["status"] == "ok" else 1, st["detail"])


# ---------------------------------------------------------------- Windows scheduled tasks

def pythonw():
    w = Path(PY).with_name("pythonw.exe")
    return w if w.exists() else Path(PY)


def task_xml(name, today=None):
    """Task Scheduler XML. Times are this PC's clock, which is India time."""
    start = (today or now_ist().date()).isoformat()
    if name == "Daily":
        trig = (f"<CalendarTrigger><StartBoundary>{start}T05:30:00</StartBoundary><Enabled>true</Enabled>"
                "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
                "<Repetition><Interval>PT1H</Interval><Duration>P1D</Duration>"
                "<StopAtDurationEnd>false</StopAtDurationEnd></Repetition></CalendarTrigger>")
        args, about, limit = "daily", "Popcorn Buddies: the day's run, 05:30 then every hour round the clock (a US day's last slots go out 00:30-09:30 India time)", "PT10H"
    elif name == "Weekly":
        trig = (f"<CalendarTrigger><StartBoundary>{start}T16:00:00</StartBoundary><Enabled>true</Enabled>"
                "<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><Friday/></DaysOfWeek>"
                "</ScheduleByWeek></CalendarTrigger>")
        args, about, limit = "weekly", "Popcorn Buddies: the Friday run", "PT4H"
    else:
        trig = (f"<CalendarTrigger><StartBoundary>{start}T00:10:00</StartBoundary><Enabled>true</Enabled>"
                "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
                "<Repetition><Interval>PT1H</Interval><Duration>P1D</Duration>"
                "<StopAtDurationEnd>false</StopAtDurationEnd></Repetition></CalendarTrigger>")
        args, about, limit = "health", "Popcorn Buddies: hourly health check (pop-up only when red)", "PT15M"
    script = ROOT / ("health.py" if name == "Health" else "conductor.py")
    arguments = f'"{script}"' + ("" if name == "Health" else f" {args}")
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip("\\")
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>{esc(about)}</Description></RegistrationInfo>
  <Triggers>{trig}</Triggers>
  <Principals><Principal id="Author"><UserId>{esc(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{esc(pythonw())}</Command><Arguments>{esc(arguments)}</Arguments><WorkingDirectory>{esc(ROOT)}</WorkingDirectory></Exec></Actions>
</Task>
"""


TASKS = ("Daily", "Weekly", "Health")


def _schtasks(*args):
    r = subprocess.run(["schtasks", *args], capture_output=True, text=True, errors="replace",
                       creationflags=NO_WINDOW, check=False)
    return r.returncode, (r.stdout + r.stderr).strip()


def tasks_status():
    out = {}
    for name in TASKS:
        code, text = _schtasks("/Query", "/TN", f"\\{TASK_FOLDER}\\{name}", "/FO", "LIST")
        status = next((ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith("Status:")), "")
        nxt = next((ln.split(":", 1)[1].strip() for ln in text.splitlines() if ln.startswith("Next Run Time:")), "")
        out[name] = {"installed": code == 0, "status": status, "next": nxt}
    return out


def install(names=TASKS, prefix=""):
    results = []
    for name in names:
        xml = STATE_DIR / f"task_{name}.xml"
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        xml.write_text(task_xml(name), encoding="utf-16")
        code, text = _schtasks("/Create", "/TN", f"\\{TASK_FOLDER}\\{prefix}{name}", "/XML", str(xml), "/F")
        xml.unlink(missing_ok=True)
        results.append((name, code == 0, text))
    return results


def uninstall(names=TASKS, prefix=""):
    return [(n, *(lambda r: (r[0] == 0, r[1]))(_schtasks("/Delete", "/TN", f"\\{TASK_FOLDER}\\{prefix}{n}", "/F")))
            for n in names]


# ---------------------------------------------------------------- CLI

def print_status(today=None):
    today = today or now_ist().date().isoformat()
    for kind in KINDS:
        state = _json(run_path(kind, today), None)
        if not state:
            print(f"{kind}: no run today")
            continue
        print(f"{kind} {today} (videos for {state.get('day')}), last run {state.get('last_run', '-')}")
        for stage in KINDS[kind]:
            st = state["stages"].get(stage.name, {})
            print(f"  {stage.at}  {stage.name:<14} {st.get('status', '-'):<8} {st.get('detail', '')[:90]}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("daily", "weekly"):
        sp = sub.add_parser(name)
        sp.add_argument("--dry-run", action="store_true")
        sp.add_argument("--at", default="", help="with --dry-run: pretend it is this India time, e.g. 2026-11-20T15:50")
    sub.add_parser("status")
    sub.add_parser("cleanup").add_argument("--apply", action="store_true")
    for name in ("tasks", "install", "uninstall"):
        sub.add_parser(name)
    a = ap.parse_args(argv)
    if a.cmd in KINDS:
        at = datetime.fromisoformat(a.at).replace(tzinfo=IST) if a.at and a.dry_run else None
        out = run(a.cmd, now=at, dry_run=a.dry_run)
        if out.get("busy"):
            print(out["message"])
            return 0
        if a.dry_run:
            print(f"Would run now ({out['date']}, videos for {out['day']}):")
            for item in out["would_run"]:
                cards = f"  cards: {', '.join(item['cards']) or 'none'}" if item["per_card"] else ""
                print(f"  {item['stage']:<14} {item['what']}{cards}")
        print_status()
        return 0
    if a.cmd == "status":
        print_status()
        return 0
    if a.cmd == "cleanup":
        gone = cleanup(apply=a.apply)
        for path, size, why in gone:
            print(f"  {size / 1e6:8.1f} MB  {path.relative_to(ROOT)}  ({why})")
        print(("Removed" if a.apply else "Would remove") + f" {len(gone)} item(s), "
              f"{sum(s for _, s, _ in gone) / 1e6:.0f} MB" + ("" if a.apply else "; add --apply to do it"))
        return 0
    if a.cmd == "tasks":
        for name, s in tasks_status().items():
            print(f"  {name:<7} " + (f"installed, {s['status']}, next {s['next']}" if s["installed"] else "not installed"))
        return 0
    results = install() if a.cmd == "install" else uninstall()
    for name, ok, text in results:
        print(f"  {name}: {'done' if ok else 'FAILED: ' + text}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    if sys.stdout:                                             # pythonw (the scheduled tasks) has no console
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
