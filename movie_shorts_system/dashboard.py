# -*- coding: utf-8 -*-
"""Control room: the whole pipeline on one local page that updates by itself.

    py dashboard.py                    # start it and open it in your browser (http://127.0.0.1:8765)
    py dashboard.py --no-open          # start without opening a browser tab
    py dashboard.py --install-startup  # also open it every time you log in to Windows
    py dashboard.py --remove-startup

Read-only except for three controls. It shows the job cards, each day's slots, every check and its
quotes, the ideas, the activity of every role, the AI roles and the build progress. Since build step
7 it also has Pause / Resume for uploads and Veto on a card: a command is a POST to /api/command
carrying the token this start made and checked against the page's origin, and `publisher.py` does the
work. Everything else stays a view. Only this PC can open it (it listens on 127.0.0.1).
"""
import argparse
import csv
import importlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402
import publisher as pub  # noqa: E402
import library_miner as lib  # noqa: E402
import conductor  # noqa: E402
import ai  # noqa: E402

PORT = 8765
_LOADED = {}                           # module name -> its file's change time when this page loaded it
_RELOAD = threading.Lock()


def fresh_code():
    """T3 edits the scripts and config.json while this page runs. When any of them changed, every module is
    reloaded, pipeline first: the planner copies the config when it loads, so reloading only the changed file left
    the page saying 2 videos a day while the system made 6 (2026-11-18)."""
    import planner
    with _RELOAD:
        files = {m.__name__: Path(m.__file__) for m in (pl, planner, pub, lib, conductor, ai)}
        files["config.json"] = ROOT / "config.json"
        try:
            now = {name: path.stat().st_mtime for name, path in files.items()}
        except OSError:                        # a file caught half-written: the next request tries again
            return
        if not _LOADED:
            _LOADED.update(now)
            return
        if now == _LOADED:
            return
        for mod in (pl, planner, pub, lib, conductor, ai):
            try:
                importlib.reload(mod)
            except Exception:                  # a broken file keeps its old copy until it is fixed
                return
        _LOADED.update(now)


TOKEN = secrets.token_hex(16)          # new on every start; the page carries the same one
RUN_ID = secrets.token_hex(4)          # not secret: tells an open page that the control room restarted
ET, IST = ZoneInfo(pl.CFG.get("schedule_tz", "America/New_York")), ZoneInfo("Asia/Kolkata")
ROLES = ("Maker", "Checker", "Commentator")      # Opus 5.5, called directly by the conductor (Plan B)
STEP_NAMES = {1: "Job cards", 2: "Planner + rising-now", 3: "Fact proof", 4: "Clip finder", 5: "QC sheet",
              6: "Safe-zone fix", 7: "Upload extras", 8: "Numbers + Friday report", 9: "Channel scout",
              10: "Knowledge library", 11: "Conductor + health monitor", 12: "AI roles + Commentator"}
STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / \
    "Popcorn Buddies dashboard.cmd"
_ai = {"at": 0, "value": None}
CARD_ID = re.compile(r"\d{2,}_[a-z0-9]+")
SLOT_CLASSES = ("proven", "trend", "experiment")
STATUSES = tuple(pl.STEPS) + (pl.REJECTED,)
FRIDAY = ROOT / "research" / "friday"


def _cls(value, allowed):
    """A class attribute is never built straight from data: only a known word gets through."""
    text = str(value or "")
    return text if text in allowed else ""


# ---------------------------------------------------------------- data

def read_csv(path, limit=None):
    if not path.exists():
        return [], None
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return rows[:limit] if limit else rows, round((time.time() - path.stat().st_mtime) / 3600, 1)


def slot_times(content, upload=None):
    """(ET, IST) clock times a video goes public: the time it was scheduled on YouTube once it is uploaded (the
    slot clock changed on 2026-11-17; an uploaded video keeps the time it was given), else its slot's time."""
    try:
        when = (upload or {}).get("publish_at_utc")
        if when:
            et = datetime.strptime(when, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(ET)
            return et.strftime("%I:%M %p").lstrip("0"), et.astimezone(IST).strftime("%a %H:%M")
        d = datetime.strptime(content["date"], "%Y-%m-%d").date()
        hh, mm = map(int, pl.CFG["schedule_us"][int(content["slot"]) - 1].split(":"))
        et = datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET)
        return et.strftime("%I:%M %p").lstrip("0"), et.astimezone(IST).strftime("%a %H:%M")
    except (KeyError, ValueError, IndexError):
        return "", ""


def series_info(key):
    s = pl.CFG.get("series", {}).get(key or "", {})
    if not s or key.startswith("_"):
        return {"key": key or "", "name": "", "color": "#5b616e", "ink": "#ffffff"}
    rgb = lambda c: "#%02x%02x%02x" % tuple(c)  # noqa: E731
    return {"key": key, "name": s.get("name", key), "color": rgb(s.get("color", [91, 97, 110])),
            "ink": rgb(s.get("text", [255, 255, 255]))}


def shown_status(card, now=None):
    """The status the page shows: a scheduled video whose time has passed is live. YouTube publishes it on its own,
    and the conductor's live check confirms it within the round (the Pattinson video said Scheduled all day)."""
    upload = card.get("upload") or {}
    if card.get("status") == "scheduled" and not upload.get("problem"):
        try:
            at = datetime.strptime(str(upload.get("publish_at_utc") or ""), "%Y-%m-%dT%H:%M:%SZ")
            if at.replace(tzinfo=timezone.utc) <= (now or datetime.now(timezone.utc)):
                return "published"
        except ValueError:
            pass
    return card.get("status")


def compact(card, today=None):
    c, b = card.get("content") or {}, card.get("backing") or {}
    today = today or conductor.now_ist().date().isoformat()
    et, ist = slot_times(c, card.get("upload"))
    last = (card.get("history") or [{}])[-1]
    facts = (card.get("checks") or {}).get("facts") or {}
    return {"id": card["id"], "num": card["id"].split("_")[0], "status": _cls(card["status"], STATUSES),
            "shown": _cls(shown_status(card), STATUSES),
            "stale": card["status"] in pl.STEPS[:pl.step_index("scheduled")] and not pl.in_play(card, today),
            "movie": c.get("movie", ""),
            "year": c.get("year", ""), "title": c.get("title", ""),
            "slot_type": _cls(c.get("slot_type"), SLOT_CLASSES),
            "series": series_info(c.get("series")), "date": c.get("date", ""), "slot": c.get("slot", ""),
            "et": et, "ist": ist, "spare": bool(card.get("spare")),
            "backing": {"kind": b.get("kind", ""), "note": b.get("note", ""), "ref": b.get("ref", ""),
                        "score": b.get("score", "")},
            "facts": facts.get("verdict", ""), "facts_method": facts.get("method", ""),
            "rejected": (card.get("rejected") or {}).get("reason", ""),
            "fix": ({k: card["rescue"].get(k) for k in ("rounds", "max", "gate", "hint")}
                    if (card.get("rescue") or {}).get("open") else None),
            "last": {"at": last.get("at", ""), "by": last.get("by", ""), "event": last.get("event", "")}}


def goal_block(cards_now=None):
    """The goal of today, tomorrow and the day after (US days, as YouTube publishes them), each slot with its India
    time. The day after shows the proven and experiment videos started two days ahead; its trend slots are filled
    the next morning."""
    out = []
    day = pl.us_today()
    for label, d in (("Today", day), ("Tomorrow", day + timedelta(days=1)), ("Day after", day + timedelta(days=2))):
        g = pl.day_goal(d.isoformat(), cards=cards_now)
        for s in g["slots"]:
            s["state"] = _cls(s["state"], pl.GOAL_STATES)
            s["step"] = _cls(s["step"], STATUSES)
            try:
                s["ist"] = datetime.strptime(s["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) \
                    .astimezone(IST).strftime("%a %H:%M")
            except ValueError:
                s["ist"] = ""
        g["spares"] = [{**sp, "step": _cls(sp["step"], STATUSES)} for sp in g["spares"]]
        out.append({**g, "label": label, "us": f"{d:%a %d %b}"})
    return out


def per_day_now(now):
    """Videos a day for the day being made (tomorrow, US date): the ramp, never the 2-a-day fallback the page
    showed while the system made 6."""
    try:
        import planner
        return planner.per_day_for((now.date() + timedelta(days=1)).isoformat())
    except Exception:                              # (the page must always draw)
        return pl.CFG.get("plan", {}).get("per_day")


def build_progress():
    plan = ROOT / "AUTOMATION_PLAN.md"
    done = set()
    if plan.exists():
        text = plan.read_text(encoding="utf-8")
        part = text[text.find("## 9. Build order"):text.find("Go-live")]
        for m in re.finditer(r"^(\d+)\. \*\*Done", part, re.M):
            done.add(int(m.group(1)))
    return [{"n": n, "name": name, "done": n in done} for n, name in STEP_NAMES.items()]


def ai_status():
    """Is Claude Code reachable on this PC, and which AI roles are set up (cached for 10 minutes)."""
    if time.time() - _ai["at"] < 600 and _ai["value"] is not None:
        return _ai["value"]
    value = {"claude": "", "note": ""}
    try:
        run = subprocess.run("claude --version", shell=True, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        value["claude"] = (run.stdout or "").strip().splitlines()[0] if run.returncode == 0 and run.stdout else ""
        if not value["claude"]:
            value["note"] = "Claude Code did not answer"
    except Exception as e:
        value["note"] = f"Claude Code not reachable ({type(e).__name__})"
    roles_dir = ROOT / "ops" / "roles"
    value["roles"] = [{"name": r, "ready": (roles_dir / f"{r.lower()}.md").exists()} for r in ROLES]
    _ai.update(at=time.time(), value=value)
    return value


def ai_block():
    """The AI roles for the control room: who runs on what, the Commentator's feed, recent answers, spend."""
    base = ai_status()
    today = conductor.now_ist().date()
    feed = []
    for day in (today, today - timedelta(days=1)):
        feed += [{**r, "day": day.isoformat()} for r in ai.read_feed(day.isoformat())]
    feed.sort(key=lambda r: r.get("at", ""), reverse=True)
    asks = []
    if ai.ASKS.exists():
        for f in sorted(ai.ASKS.glob("*.json"), reverse=True)[:5]:
            rec = ai._json(f, None)
            if isinstance(rec, dict):
                asks.append({k: rec.get(k) for k in ("id", "question", "status", "answer", "pictures", "asked")})
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    calls = []
    if ai.CALLS.exists():
        for line in ai.CALLS.read_text(encoding="utf-8").splitlines()[-500:]:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("at", "") >= since:
                calls.append(rec)
    qual = ai._json(ai.QUALIFIED, {})
    return {**base, "settings": ai.settings(), "defaults": ai.DEFAULTS,
            "trap_test": ai._json(ai.TRAP_RUN, {}),
            "qualified": {r: [{k: q.get(k) for k in ("engine", "model", "effort", "passed", "at", "misses")}
                              for q in qual.get(r, [])] for r in ai.ROLES},
            "engines": _engines(), "efforts": {e: list(ai.efforts_for(e)) for e in ai.ENGINES},
            "models": {"claude": list(ai.CLAUDE_MODELS), "codex": _models("codex", ai.codex_models),
                       "opencode": _models("opencode", ai.opencode_models),
                       "commandcode": _models("commandcode", ai.commandcode_models),
                       "openbot": list(ai.CLAUDE_MODELS) + _models("opencode", ai.opencode_models)},
            "feed": [{k: str(r.get(k, "")) if k != "pictures" else [str(x) for x in r.get("pictures", [])]
                      for k in ("at", "kind", "headline", "text", "pictures", "day")} for r in feed[:12]],
            "asks": asks, "calls_24h": len(calls), "failed_24h": sum(1 for c in calls if not c.get("ok")),
            "spend_24h": round(sum(float(c.get("cost") or 0) for c in calls), 2)}


_eng = {"at": 0, "value": None, "models": {}}


def _engines():
    if _eng["value"] is None or time.time() - _eng["at"] > 600:
        _eng.update(at=time.time(), value=ai.engines_available())
    return _eng["value"]


def _models(engine, fetch):
    """Each harness's model list, asked once per hour (the lists are slow to fetch)."""
    have = _eng["models"].get(engine)
    if have is None or time.time() - have[0] > 3600:
        try:
            have = (time.time(), fetch())
        except Exception:  # noqa: BLE001
            have = (time.time(), [])
        _eng["models"][engine] = have
    return have[1]


def background(*args):
    """Start ai.py in the background, with no window; the control room polls for the result."""
    py = Path(sys.executable)
    py = py.with_name("pythonw.exe") if py.with_name("pythonw.exe").exists() else py
    subprocess.Popen([str(py), str(ROOT / "ai.py"), *args], cwd=ROOT,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def handle_ai(payload, token, origin, port, start=background):
    """The model picker, the qualification test and the Ask box: (http code, body). Same token and origin
    rules as the buttons. A Maker or Checker model must pass the trap test before it is used."""
    got = payload.get("token") if isinstance(payload, dict) else None
    if not token or not secrets.compare_digest(str(got or ""), str(token)):
        return 403, {"ok": False, "error": "wrong token: reload the page"}
    if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
        return 403, {"ok": False, "error": f"refused a request from {origin}"}
    action = str(payload.get("action") or "")
    role, engine = str(payload.get("role") or ""), str(payload.get("engine") or "")
    model, effort = str(payload.get("model") or "").strip(), str(payload.get("effort") or "")
    if action == "ask":
        q = " ".join(str(payload.get("question") or "").split())[:500]
        if len(q) < 3:
            return 400, {"ok": False, "error": "ask a question"}
        qid = datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(2)
        ai.ASKS.mkdir(parents=True, exist_ok=True)
        ai._save(ai.ASKS / f"{qid}.json", {"id": qid, "question": q, "status": "thinking", "asked": pl.now()})
        start("ask", "--id", qid, q)
        return 200, {"ok": True, "id": qid, "message": "The Commentator is looking into it (about a minute)."}
    if role not in ai.ROLES or engine not in ai.ENGINES or effort not in ai.efforts_for(engine) or            not re.fullmatch(r"[A-Za-z0-9._:/#@-]{2,80}", model):
        return 400, {"ok": False, "error": "pick a role, an engine, a model and an effort"}
    if action == "set":
        try:
            ai.set_role(role, engine, model, effort)
        except ai.AIError as e:
            return 409, {"ok": False, "error": str(e), "needs_test": True}
        return 200, {"ok": True, "message": f"The {role} now runs on {model} ({effort})."}
    if action == "qualify":
        start("qualify", role, "--engine", engine, "--model", model, "--effort", effort)
        return 200, {"ok": True, "message": f"The trap test for {model} as the {role} has started; it takes a few "
                                            f"minutes. The result appears here."}
    return 400, {"ok": False, "error": f"unknown action {action!r}"}


def cards():
    """Every card whose id is well formed. A stray or renamed .json file is skipped, never rendered."""
    return [c for c in pl.all_cards() if isinstance(c, dict) and CARD_ID.fullmatch(str(c.get("id") or ""))]


def median(values):
    vals = sorted(values)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def numbers_block():
    """The numbers puller's work: the d7 median over the live cards, and the last Friday report.

    Only a d7 snapshot counts (the score the Friday review uses), never `latest`, and a rejected
    card is left out: its numbers no longer say anything about the channel. A snapshot without a
    view count is skipped rather than counted as zero.
    """
    views = []
    for card in cards():
        if card.get("status") == pl.REJECTED:
            continue
        metrics = card.get("metrics") if isinstance(card.get("metrics"), dict) else {}
        snap = metrics.get("d7")
        if not isinstance(snap, dict):
            continue
        value = snap.get("views")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        views.append(int(value))
    reports = sorted(FRIDAY.glob("*.md")) if FRIDAY.exists() else []
    last = reports[-1] if reports else None
    try:
        path = last.relative_to(ROOT).as_posix() if last else ""
    except ValueError:
        path = last.as_posix() if last else ""
    return {"measured": len(views), "median_d7": median(views),
            "report_date": last.stem if last else "", "report_path": path}


def knowledge_block():
    """The knowledge library: rule counts, the review inbox and the newest changelog entry."""
    try:
        return lib.summary()
    except Exception as exc:  # noqa: BLE001 - a broken library file must not take the control room down
        return {"error": str(exc)}


def recent_alerts(limit=6):
    """The newest alerts from ops/alerts.jsonl, newest first; red ones also pop up (step 11)."""
    try:
        lines = pl.ALERTS.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in reversed(lines[-200:]):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append({k: str(rec.get(k, "")) for k in ("at", "level", "source", "title", "detail")})
        if len(out) == limit:
            break
    return out


def health_block():
    """The last health check (health.py writes it every run and every hour) and today's runs, stage by stage."""
    try:
        health = json.loads((ROOT / "ops" / "state" / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        health = {}
    today = conductor.now_ist().date().isoformat()
    runs = []
    for kind, stages in conductor.KINDS.items():
        try:
            rec = json.loads(conductor.run_path(kind, today).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        runs.append({"kind": kind, "last_run": str(rec.get("last_run", "")), "day": str(rec.get("day", "")),
                     "stages": [{"name": s.name, "at": s.at, "what": s.what,
                                 "status": str((rec["stages"].get(s.name) or {}).get("status", "-")),
                                 "detail": str((rec["stages"].get(s.name) or {}).get("detail", ""))[:160]}
                                for s in stages]})
    return {"overall": str(health.get("overall", "")), "at": str(health.get("at_ist", "")),
            "checks": [{k: str(c.get(k, "")) for k in ("name", "level", "detail")} for c in health.get("checks", [])],
            "runs": runs}


STEP_WORDS = {"maker.write": "wrote videos", "maker.fix": "fixed videos", "maker.clip": "picked clip moments",
              "maker.pin": "placed an emoji pin on the cut", "checker.clip": "checked a cut and its pin",
              "maker.pick_review": "reviewed the picks", "checker.facts": "proved facts by quote",
              "checker.qc": "gave the final look", "commentator.brief": "wrote the morning brief",
              "commentator.midday": "wrote the midday note", "commentator.wrap": "wrote the day wrap",
              "commentator.ask": "answered a question"}

NOW_WORDS = {"maker.write": "writing videos", "maker.fix": "fixing videos", "maker.clip": "picking clip moments",
             "maker.pin": "placing the emoji pin on the cut", "checker.clip": "checking a cut and its pin",
             "maker.pick_review": "reviewing the picks", "checker.facts": "proving facts by quote",
             "checker.qc": "giving the final look"}

def ai_events(hours=24):
    """Every AI step in the activity feed, and the one working right now on top: card events alone left the
    feed silent for the long minutes an AI step works."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    if ai.CALLS.exists():
        for line in ai.CALLS.read_text(encoding="utf-8").splitlines()[-300:]:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get("at", "") < since or str(c.get("task", "")).startswith("qualify."):
                continue
            what = STEP_WORDS.get(c["task"], c["task"])
            out.append({"at": c["at"], "by": c["role"], "id": "", "movie": "",
                        "event": f"{what} in {round(c.get('seconds', 0))} s" if c.get("ok") else f"{what}: failed",
                        "note": (c.get("error") or "")[:110] or f"{c.get('model', '')} ({c.get('effort', '')})"})
    now = ai._json(ai.STATE_DIR / "now.json", {})
    if now.get("task"):
        out.append({"at": "9999", "by": now["role"], "id": "", "movie": "", "live": True,
                    "event": f"working now: {NOW_WORDS.get(now['task'], now['task'])}",
                    "note": f"since {now.get('since', '')} on {now.get('model', '')} ({now.get('effort', '')})"})
    return out


def state():
    live_cards = cards()
    events = []
    for card in live_cards:
        for h in card.get("history") or []:
            events.append({"id": card["id"], "movie": card["content"].get("movie", ""), **h})
    events += ai_events()
    events.sort(key=lambda e: e.get("at", ""), reverse=True)
    pool, pool_age = read_csv(ROOT / "research" / "lead_pool.csv", 12)
    rising, rising_age = read_csv(ROOT / "research" / "rising_leads.csv", 10)
    now = datetime.now(IST)
    summary = pl.summary()
    summary["problems"] = [p for p in summary["problems"] if not pl.is_merge_lag(p)]
    spares = [c for c in live_cards if c.get("spare") and c.get("status") != pl.REJECTED]
    today = conductor.now_ist().date().isoformat()
    return {
        "now_ist": now.strftime("%a %d %b, %H:%M"), "now_et": now.astimezone(ET).strftime("%a %H:%M"),
        "goal": goal_block(live_cards), "spares_done": sum(1 for c in spares if c["status"] == "qc_passed"),
        "spares_all": len(spares),
        "summary": summary, "cards": [compact(c, today) for c in live_cards], "events": events[:60],
        "steps": pl.STEPS, "pool": pool, "pool_age": pool_age, "rising": rising, "rising_age": rising_age,
        "build": build_progress(), "ai": ai_block(), "per_day": per_day_now(now),
        "paused": pub.paused(), "numbers": numbers_block(),
        "knowledge": knowledge_block(), "alerts": recent_alerts(), "health": health_block(), "run_id": RUN_ID,
        "now": ai._json(ai.STATE_DIR / "now.json", {}),
    }


def card_detail(cid):
    card = pl.load(pl.resolve(cid))
    if not CARD_ID.fullmatch(str(card.get("id") or "")):
        raise pl.CardError(f"bad card id {cid!r}")
    out = {"card": card, "compact": compact(card), "facts_report": None, "clips": None}
    if pl.step_index(card["status"]) >= pl.step_index("qc_passed"):
        out["first_comment"] = pub.first_comment(card)      # copied and pinned by hand
    qc_report = pl.PIPE / "qc" / card["id"] / "report.json"
    if qc_report.exists():
        out["qc"] = json.loads(qc_report.read_text(encoding="utf-8"))
    clips = pl.PIPE / "clips" / card["id"] / "candidates.json"
    if clips.exists():
        data = json.loads(clips.read_text(encoding="utf-8"))
        out["clips"] = {"found_at": data.get("found_at"), "has_official": data.get("has_official"),
                        "candidates": data.get("candidates", [])[:5],
                        "close": sorted(p.name for p in clips.parent.glob("*_*-*.jpg"))}
    report = pl.PIPE / "facts" / card["id"] / "report.json"
    if report.exists():
        import fact_report
        try:
            _, rep, result = fact_report.check(card["id"])
            out["facts_report"] = {"sources": rep["sources"], "result": result}
        except pl.CardError as e:
            out["facts_report"] = {"sources": json.loads(report.read_text(encoding="utf-8"))["sources"],
                                   "note": str(e)}
    return out


# ---------------------------------------------------------------- server

def handle_command(payload, token, origin, port):
    """Validate one control-room command: (http code, body).

    The token made at start proves the request came from this run's page; when the browser sends an
    Origin header it must be this machine's page, which keeps another site from posting for you.
    Then `publisher.py` does the work, so the rules live in one place and can be tested without a
    server: 403 for a bad token or a foreign origin, 400 for an unknown command, 200 with the result.

    Pause and resume are the kill switch: one atomic write, never behind the pipeline lock, so the
    stop always engages. A veto goes through a command file, so only the file this call wrote is
    applied and two clicks cannot apply each other's work twice; when another thread already applied
    that file, its saved result in done/ is the answer.
    """
    got = payload.get("token") if isinstance(payload, dict) else None
    if not token or not secrets.compare_digest(str(got or ""), str(token)):
        return 403, {"ok": False, "error": "wrong token: reload the page"}
    if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
        return 403, {"ok": False, "error": f"refused a request from {origin}"}
    cmd = str(payload.get("cmd") or "").strip() if isinstance(payload, dict) else ""
    if cmd not in pub.COMMANDS_ALLOWED:
        return 400, {"ok": False, "error": f"unknown command {cmd!r}; one of: veto, pause, resume"}
    if cmd in ("pause", "resume"):
        # The kill switch is one atomic write, so the button never waits for a busy pipeline.
        reason = str(payload.get("reason") or "").strip() or (
            "paused in the control room" if cmd == "pause" else "resumed in the control room")
        try:
            state, cancelled = pub.set_paused(cmd == "pause", reason)
        except pl.CardError as e:
            return 400, {"ok": False, "error": str(e)}
        message = (f"uploads paused: {state['reason']}" if cmd == "pause" else "uploads are allowed again")
        body = {"ok": True, "cmd": cmd, "result": "ok", "message": message, "cancelled": cancelled}
        if state.get("note"):
            body["note"] = state["note"]
        return 200, body
    try:
        path = pub.write_command(cmd, str(payload.get("id") or ""), str(payload.get("reason") or ""))
        results = pub.apply_commands(only=path.name)
    except pl.CardError as e:
        return 400, {"ok": False, "error": str(e)}
    result = next((r for r in results if r["file"] == path.name), None)
    if result is not None and result.get("busy"):        # a lock timeout is an ordinary answer, not a 500
        return 409, {"ok": False, "error": result["message"], "message": result["message"]}
    if result is None:
        result = pub.command_result(path.name)        # another thread applied it: take its saved result
    if result is None:
        return 500, {"ok": False, "error": "the command file was not applied"}
    return 200, {"ok": result["result"] == "ok", "cmd": cmd, "result": result["result"],
                 "message": result["message"]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, ctype="application/json", code=200):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, value, code=200):
        """JSON built from our own data: any occurrence of this start's token is scrubbed first."""
        text = json.dumps(value, ensure_ascii=False)
        if TOKEN:
            text = text.replace(TOKEN, "[redacted]")
        self.send(text, code=code)

    def do_GET(self):
        try:
            fresh_code()
            if self.path in ("/", "/index.html"):
                self.send(PAGE.replace("__TOKEN__", TOKEN).replace("__RUN_ID__", RUN_ID), "text/html")
            elif self.path == "/api/state":
                self.send_json(state())
            elif self.path.startswith("/qc/"):
                parts = self.path.split("/")
                if len(parts) == 4 and CARD_ID.fullmatch(parts[2]) and parts[3] == "sheet.jpg":
                    f = pl.PIPE / "qc" / parts[2] / "sheet.jpg"
                    if f.exists():
                        self.send(f.read_bytes(), "image/jpeg")
                        return
                self.send('{"error": "not found"}', code=404)
            elif self.path.startswith("/clips/"):
                # frame sheets only: /clips/<card id>/<name>.jpg inside pipeline/clips
                parts = self.path.split("/")
                if len(parts) == 4 and CARD_ID.fullmatch(parts[2]) and \
                        re.fullmatch(r"[A-Za-z0-9_\-]+\.jpg", parts[3]):
                    f = pl.PIPE / "clips" / parts[2] / parts[3]
                    if f.exists():
                        self.send(f.read_bytes(), "image/jpeg")
                        return
                self.send('{"error": "not found"}', code=404)
            elif self.path.startswith("/api/ask/"):
                qid = self.path.rsplit("/", 1)[-1]
                rec = ai._json(ai.ASKS / f"{qid}.json", None) if re.fullmatch(r"\d{14}[0-9a-f]{4}", qid) else None
                self.send_json(rec or {"error": "not found"}, code=200 if rec else 404)
            elif self.path.startswith("/api/card/"):
                self.send_json(card_detail(self.path.rsplit("/", 1)[-1]))
            else:
                self.send('{"error": "not found"}', code=404)
        except pl.CardError as e:
            self.send_json({"error": str(e)}, code=404)
        except Exception as e:
            self.send_json({"error": f"{type(e).__name__}: {e}"}, code=500)

    def do_POST(self):
        try:
            fresh_code()
            if self.path not in ("/api/command", "/api/ai"):
                self.send('{"error": "not found"}', code=404)
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(min(length, 4096)) if length > 0 else b""
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                self.send(json.dumps({"ok": False, "error": "the body is not JSON"}), code=400)
                return
            handler = handle_ai if self.path == "/api/ai" else handle_command
            code, body = handler(payload, TOKEN, self.headers.get("Origin"), self.server.server_address[1])
            self.send_json(body, code=code)
        except Exception as e:
            self.send_json({"error": f"{type(e).__name__}: {e}"}, code=500)


def port_in_use(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def install_startup():
    STARTUP.parent.mkdir(parents=True, exist_ok=True)
    STARTUP.write_text(f'@echo off\r\ncd /d "{ROOT}"\r\nstart "Popcorn Buddies dashboard" /min py dashboard.py\r\n',
                       encoding="utf-8")
    print(f"It now opens every time you log in: {STARTUP}")


def main(argv=None):
    global TOKEN, RUN_ID
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-open", action="store_true")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--install-startup", action="store_true")
    ap.add_argument("--remove-startup", action="store_true")
    args = ap.parse_args(argv)
    if args.install_startup:
        install_startup()
        return 0
    if args.remove_startup:
        STARTUP.unlink(missing_ok=True)
        print("It no longer opens at login.")
        return 0
    TOKEN = secrets.token_hex(16)                  # a new token for this start; old pages reload themselves
    RUN_ID = secrets.token_hex(4)
    url = f"http://127.0.0.1:{args.port}/"
    if port_in_use(args.port):
        print(f"Already running: {url}")
        if not args.no_open:
            webbrowser.open(url)
        return 0
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Popcorn Buddies control room: {url}  (Ctrl+C to stop)")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Popcorn Buddies Control Room</title>
<style>
:root{--bg:#0e1014;--panel:#161920;--panel2:#1d2129;--line:#2a2f3a;--ink:#eceef3;--ink2:#b5bbc7;--mute:#8a91a0;
--pop:#ffd400;--good:#35c27a;--bad:#ff5a67;--warn:#ffb020;--info:#5aa9ff;--radius:12px;
--font:"Segoe UI",system-ui,-apple-system,Roboto,sans-serif;--mono:"Cascadia Mono",Consolas,ui-monospace,monospace}
@media (prefers-color-scheme:light){:root{--bg:#f3f4f7;--panel:#fff;--panel2:#f6f7fa;--line:#dfe2e8;--ink:#15171d;
--ink2:#3f4552;--mute:#6b7280;--pop:#d9a800;--good:#1b8653;--bad:#cf2a3d;--warn:#b07d00;--info:#1f6fd1}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 var(--font)}
header{position:sticky;top:0;z-index:5;background:color-mix(in srgb,var(--bg) 88%,transparent);backdrop-filter:blur(8px);
border-bottom:1px solid var(--line);padding:12px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;font-weight:800;letter-spacing:.02em;font-size:16px}
.brand i{width:12px;height:12px;border-radius:50%;background:var(--pop);box-shadow:0 0 12px var(--pop)}
.clock{color:var(--ink2);font:12.5px var(--mono)}.sp{flex:1}
.pill{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;border:1px solid var(--line);
font-size:12px;font-weight:600;color:var(--ink2);white-space:nowrap}
.pill::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--mute)}
.pill.good::before{background:var(--good)}.pill.bad::before{background:var(--bad)}.pill.warn::before{background:var(--warn)}
main{padding:18px 20px 40px;max-width:1500px;margin:0 auto;display:grid;gap:18px}
main>*,.grid2>*{min-width:0}
section{background:var(--panel);border:1px solid var(--line);border-radius:var(--radius);padding:16px}
h2{margin:0 0 12px;font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--mute);display:flex;gap:10px;align-items:baseline}
h2 small{text-transform:none;letter-spacing:0;font-weight:400}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.kpi{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.kpi b{display:block;font-size:26px;line-height:1.1}.kpi span{color:var(--mute);font-size:12px}
.board{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(170px,1fr);gap:10px;overflow-x:auto;padding-bottom:6px}
.col{background:var(--panel2);border:1px solid var(--line);border-radius:10px;padding:10px;min-height:120px}
.col h3{margin:0 0 8px;font-size:12px;color:var(--ink2);display:flex;justify-content:space-between}
.col.rej{border-color:color-mix(in srgb,var(--bad) 45%,var(--line))}
.card{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--sc,#5b616e);border-radius:8px;
padding:8px 9px;margin-bottom:8px;cursor:pointer;transition:transform .12s,border-color .12s}
.card:hover{transform:translateY(-1px);border-color:var(--pop)}
.card .t{font-weight:650;font-size:13px}.card .m{color:var(--mute);font-size:11.5px;margin-top:3px;display:flex;gap:6px;flex-wrap:wrap}
.tag{font:600 10.5px var(--mono);padding:1px 6px;border-radius:5px;background:var(--line);color:var(--ink2)}
.tag.fix{color:var(--warn);background:color-mix(in srgb,var(--warn) 18%,transparent)}
.fixbox{border:1px solid color-mix(in srgb,var(--warn) 50%,var(--line));background:color-mix(in srgb,var(--warn) 10%,transparent);border-radius:8px;padding:8px 10px;margin:8px 0;font-size:13px}
.tag.proven{color:var(--good)}.tag.trend{color:var(--info)}.tag.experiment{color:var(--warn)}.tag.bad{color:var(--bad)}
.grid2{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:18px}
@media(max-width:1000px){.grid2{grid-template-columns:1fr}}
table{width:100%;border-collapse:collapse;font-size:13px}th{color:var(--mute);font-weight:600;text-align:left;font-size:11.5px}
th,td{padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}tr.click{cursor:pointer}tr.click:hover td{background:var(--panel2)}
.feed{max-height:420px;overflow:auto}.ev{display:grid;grid-template-columns:96px 84px 1fr;gap:8px;padding:6px 0;border-bottom:1px solid var(--line);font-size:12.5px}
.ev .w{color:var(--mute);font:11.5px var(--mono)}.who{font-weight:650}
.who.planner{color:var(--info)}.who.maker{color:#a78bfa}.who.checker{color:var(--good)}.who.t3{color:var(--warn)}.who.you{color:var(--pop)}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.step{border:1px solid var(--line);border-radius:9px;padding:9px 10px;font-size:12.5px;background:var(--panel2)}
.step b{display:block;font:600 11px var(--mono);color:var(--mute)}.step.done{border-color:color-mix(in srgb,var(--good) 55%,var(--line))}
.step.done b{color:var(--good)}.step.next{border-color:var(--pop);box-shadow:0 0 0 1px var(--pop) inset}.step.next b{color:var(--pop)}
.agents{display:flex;gap:8px;flex-wrap:wrap}
.ask{display:flex;gap:8px;margin:0 0 12px}.ask input{flex:1;padding:9px 12px;border-radius:8px;border:1px solid var(--line);background:var(--panel2);color:inherit;font:inherit}
.note{border:1px solid var(--line);background:var(--panel2);border-radius:10px;padding:12px 14px;margin:0 0 10px}
.note h4{margin:0 0 4px;font-size:15px}.note p{margin:4px 0 8px;white-space:pre-wrap}
.pics{display:flex;gap:10px;flex-wrap:wrap}.pic{border:1px solid var(--line);border-radius:8px;padding:8px 10px;min-width:180px;font-size:12px}
.bar{height:8px;border-radius:4px;background:var(--info);display:block;margin:2px 0 4px}
.tbar{height:8px;border-radius:4px;background:var(--line,#333);margin:6px 0 4px;overflow:hidden}.tbar span{display:block;height:100%;background:var(--info);transition:width .6s}
.role{display:grid;grid-template-columns:110px repeat(3,minmax(0,1fr)) auto auto;gap:8px;align-items:center;margin:6px 0}
.role select,.role input{padding:6px 8px;border-radius:6px;border:1px solid var(--line);background:var(--panel2);color:inherit;font:inherit;min-width:0}
@media (max-width:760px){.role{grid-template-columns:1fr 1fr}}.muted{color:var(--mute)}a{color:var(--info)}
.empty{color:var(--mute);font-size:12.5px;padding:6px 2px}
.gday{padding:4px 0 14px}.gday+.gday{border-top:1px solid var(--line);padding-top:14px}
.ghead{display:flex;justify-content:space-between;align-items:flex-end;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.ghead .gname{font-size:15px;font-weight:700}.ghead .gname small{font-weight:400;color:var(--mute);font-size:12.5px;margin-left:6px}
.gfig{display:flex;align-items:baseline;gap:8px}.gfig b{font-size:30px;line-height:1}.gfig span{color:var(--ink2);font-size:13px}
.gbar,.gslots{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:3px}
.seg{height:10px;border-radius:5px;background:var(--line)}
.seg.live{background:var(--good)}.seg.scheduled{background:color-mix(in srgb,var(--good) 45%,var(--panel2))}
.seg.ready{background:var(--info)}.seg.making{background:var(--mute)}.seg.late{background:var(--warn)}
.seg.missed,.seg.problem{background:var(--bad)}.seg.empty{background:transparent;box-shadow:inset 0 0 0 1px var(--line)}
.gs{padding:8px 2px 0;min-width:0;font-size:12.5px;cursor:default}.gs[data-open]{cursor:pointer}
.gs .w{display:block;color:var(--mute);font:11.5px var(--mono)}.gs b{display:block;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.gs .st{display:block;color:var(--ink2);font-size:12px}.gs[data-open]:hover b{color:var(--pop)}
.gnote{color:var(--mute);font-size:12.5px;margin-top:10px}
@media(max-width:760px){.gslots{grid-template-columns:repeat(3,minmax(0,1fr));row-gap:10px}}
#drawer{position:fixed;top:0;right:0;width:min(620px,100%);height:100%;background:var(--panel);border-left:1px solid var(--line);
transform:translateX(100%);transition:transform .2s;z-index:20;overflow:auto;padding:20px}
#drawer.open{transform:none}#shade{position:fixed;inset:0;background:#0008;opacity:0;pointer-events:none;transition:.2s;z-index:15}
#shade.open{opacity:1;pointer-events:auto}#drawer h3{margin:0 0 4px;font-size:18px}.x{float:right;cursor:pointer;font-size:20px;color:var(--mute)}
.kv{display:grid;grid-template-columns:110px 1fr;gap:6px 12px;font-size:13px;margin:12px 0}.kv div:nth-child(odd){color:var(--mute)}
.stmt{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:8px 0;font-size:13px}
.stmt .v{font:600 11px var(--mono)}.stmt .v.supported{color:var(--good)}.stmt .v.unsupported{color:var(--bad)}.stmt .v.opinion{color:var(--mute)}
.q{border-left:3px solid var(--line);padding-left:8px;margin:6px 0 0;color:var(--ink2);font-size:12.5px}.q.ok{border-color:var(--good)}.q.no{border-color:var(--bad)}
.alert{border:1px solid color-mix(in srgb,var(--bad) 50%,var(--line));background:color-mix(in srgb,var(--bad) 10%,transparent);border-radius:8px;padding:8px 10px;margin:8px 0;font-size:13px}
.btn{cursor:pointer;font:600 12px var(--font);color:var(--ink2);background:var(--panel2);border:1px solid var(--line);
border-radius:999px;padding:5px 12px}.btn:hover{border-color:var(--pop);color:var(--ink)}
.btn.good{color:var(--good);border-color:color-mix(in srgb,var(--good) 55%,var(--line))}
.btn.danger{color:var(--bad);border-color:color-mix(in srgb,var(--bad) 55%,var(--line));margin-right:8px}
</style></head><body>
<header><div class="brand"><i></i>POPCORN BUDDIES · CONTROL ROOM</div><span class="clock" id="clock"></span><span class="sp"></span>
<span id="pausepill"></span><button class="btn" id="pausebtn"></button><span id="pills"></span></header>
<main>
<section><h2>Today's goal <small class="muted">every slot's video on YouTube · US days, India times · click a video for everything about it</small></h2><div id="goal"></div></section>
<section><div class="kpis" id="kpis"></div></section>
<section><h2>Health <small class="muted" id="healthat"></small></h2><div id="health"></div></section>
<section><h2>Today's run <small class="muted">the conductor, stage by stage (India time)</small></h2><div id="runs"></div></section>
<section id="alertbox" hidden><h2>Alerts <small class="muted">red ones also pop up on your PC</small></h2><div id="alerts"></div></section>
<section><h2>Knowledge <small class="muted">what the team knows about YouTube (knowledge/)</small></h2><div class="kpis" id="knowledge"></div><pre class="muted" id="knowlog" style="white-space:pre-wrap;font-size:12px;margin:10px 0 0"></pre></section>
<section><h2>Numbers <small class="muted">the numbers puller and the Friday review</small></h2><div class="kpis" id="numbers"></div><div class="muted" id="numberspath" style="font-size:12px;margin-top:8px"></div></section>
<section><h2>Pipeline <small class="muted">every video's job card, left to right · click one for everything about it</small></h2><div class="board" id="board"></div></section>
<div class="grid2">
<section><h2>Days ahead <small class="muted">US Eastern slot · India time</small></h2><div id="days"></div></section>
<section><h2>Activity <small class="muted">live: who did what, newest first, India time</small></h2><div class="feed" id="feed"></div></section>
</div>
<div class="grid2">
<section><h2>Rising now <small class="muted" id="risingAge"></small></h2><div id="rising"></div></section>
<section><h2>Top of the idea pool <small class="muted" id="poolAge"></small></h2><div id="pool"></div></section>
</div>
<div class="grid2">
<section><h2>Commentator <small class="muted">what happened today, in plain words</small></h2>
<form id="askform" class="ask"><input id="askq" maxlength="500" placeholder="Ask anything: any updates? why was 07 sent back? how healthy is the system?" autocomplete="off"><button class="btn" type="submit">Ask</button></form>
<div id="answers"></div><div id="cfeed"></div></section>
<section><h2>AI roles <small class="muted">who does the thinking, on which model · the Maker and the Checker switch only after the trap test</small></h2><div id="agents"></div><div id="trapstatus"></div><div id="aistats" class="muted" style="font-size:12.5px;margin-top:8px"></div></section>
<section><h2>Problems</h2><div id="problems"></div></section>
</div>
<section><h2>Building the system <small class="muted">AUTOMATION_PLAN.md section 9</small></h2><div class="steps" id="build"></div></section>
</main>
<div id="shade"></div><aside id="drawer"></aside>
<script>
const TOKEN="__TOKEN__",RUN_ID="__RUN_ID__";
const LABEL={idea:"Idea",drafted:"Written",fact_checked:"Facts proven",clip_ready:"Clip ready",rendered:"Rendered",
qc_passed:"Final look passed",scheduled:"Scheduled",published:"Live",measured:"Measured",rejected:"Rejected"};
const SLOTS=["proven","trend","experiment"];
const ROLES=["planner","maker","checker","renderer","uploader","numbers","conductor","you","t3"];
const VERDICTS=["supported","unsupported","opinion"];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const nfmt=v=>v==null||v===""?"-":Number(v).toLocaleString();
const pctv=v=>v==null||v===""?"-":Number(v).toFixed(1)+"%";
const pctf=v=>v==null||v===""?"-":(Number(v)*100).toFixed(1)+"%";
const cls=(v,ok)=>ok.includes(String(v??""))?String(v):"";
const href=u=>/^https?:\/\//i.test(String(u??""))?esc(u):null;
const link=(u,text)=>href(u)?`<a href="${href(u)}" target="_blank" rel="noopener">${esc(text??u)}</a>`:esc(text??u);
const ago=iso=>{if(!iso)return"";const m=(Date.now()-Date.parse(iso))/60000;return m<1?"now":m<60?Math.round(m)+" min":m<1440?Math.round(m/60)+" h":Math.round(m/1440)+" d"};
let last="",S=null,current=null;
function cardHtml(c){return `<div class="card" style="--sc:${esc(c.series.color)}" data-open="${esc(c.id)}" role="button" tabindex="0">
<div class="t">${esc(c.num)} · ${esc(c.movie)}</div>
<div class="m"><span class="tag ${cls(c.slot_type,SLOTS)}">${esc(c.slot_type||"?")}</span>${c.series.name?`<span>${esc(c.series.name)}</span>`:""}
${c.spare?'<span class="tag">spare</span>':c.et?`<span>${esc(String(c.date).slice(5))} ${esc(c.et)} ET</span>`:""}</div>
${c.stale?`<div class="m"><span class="tag bad">its day passed</span><span>nobody works on it now</span></div>`:c.fix?`<div class="m"><span class="tag fix">fixing ${esc(c.fix.rounds)}/${esc(c.fix.max)}</span><span>${esc(c.fix.gate)}</span></div>`:""}
${c.rejected?`<div class="m" style="color:var(--bad)">${esc(String(c.rejected).slice(0,90))}</div>`:""}</div>`}
function render(s){setTimeout(()=>renderAI(s),0);
 S=s;
 document.getElementById("clock").textContent=`India ${s.now_ist} · US East ${s.now_et}`;
 const sm=s.summary,by=sm.by_status,cards=s.cards,live=cards.filter(c=>c.status!=="rejected");
 const ai=s.ai,probs=sm.problems.length;
 document.getElementById("pills").innerHTML=
  `<span class="pill ${ai.claude?"good":"bad"}">Claude Code ${ai.claude?"ready":"not reachable"}</span> `+
  `<span class="pill ${probs?"bad":"good"}">${probs?probs+" problem"+(probs>1?"s":""):"no problems"}</span> `+
  (s.now&&s.now.task?`<span class="pill warn">Working now: ${esc(s.now.role)} ${esc(s.now.task.split(".")[1]||"")} on ${esc(s.now.model)} (${esc(s.now.effort)}) since ${esc(s.now.since)}</span> `:"")+
  `<span class="pill" id="upd"></span>`;
 const paused=!!(s.paused&&s.paused.paused);
 document.getElementById("pausepill").innerHTML=paused?`<span class="pill bad">Uploads paused: ${esc(s.paused.reason||"no reason given")}</span> `:"";
 const pb=document.getElementById("pausebtn");pb.textContent=paused?"Resume uploads":"Pause uploads";pb.className="btn"+(paused?" good":"");
 const fixing=live.filter(c=>c.fix).length;
 const inprog=live.filter(c=>["idea","drafted","fact_checked","clip_ready","rendered","qc_passed"].includes(c.status)).length;
 renderGoal(s.goal);
 document.getElementById("kpis").innerHTML=[
  [s.per_day??"-","videos a day (ramp)"],[inprog,"videos in the making"],[fixing,"being fixed"],
  [`${s.spares_done??0} of ${s.spares_all??0}`,"spares finished"],[(by.scheduled||0)+(by.published||0)+(by.measured||0),"on YouTube (scheduled or live)"],[sm.rejected_recently.length,"rejected, last 14 days"]
 ].map(([v,l])=>`<div class="kpi"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
 const nb=s.numbers||{};
 document.getElementById("numbers").innerHTML=[
  [nb.measured??0,"videos measured"],[nb.median_d7==null?"-":nfmt(nb.median_d7),"median d7 views"],
  [nb.report_date||"not yet","last Friday report"]
 ].map(([v,l])=>`<div class="kpi"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
 const hb=s.health||{},LV={green:"good",amber:"warn",red:"bad",off:""};
 document.getElementById("healthat").textContent=hb.at?`checked ${hb.at} IST`:"";
 document.getElementById("health").innerHTML=hb.checks&&hb.checks.length?
  `<div style="margin-bottom:8px"><span class="pill ${LV[hb.overall]||""}">Overall: ${esc(hb.overall||"?")}</span></div>`+
  `<table>${hb.checks.map(c=>`<tr><td><span class="pill ${LV[c.level]||""}">${esc(c.level)}</span></td><td><b>${esc(c.name)}</b></td><td class="muted">${esc(c.detail)}</td></tr>`).join("")}</table>`:
  '<div class="empty">No health check yet: py health.py</div>';
 const ST={ok:"good",failed:"bad",waiting:"warn",running:"warn",skipped:"","not yet":""};
 document.getElementById("runs").innerHTML=(hb.runs||[]).length?hb.runs.map(r=>
  `<h3 style="margin:10px 0 6px">${esc(r.kind)} <small class="muted">videos for ${esc(r.day)}, last run ${esc(r.last_run)}</small></h3><table>`+
  r.stages.map(x=>`<tr><td>${esc(x.at)}</td><td><span class="pill ${ST[x.status]??""}">${esc(x.status)}</span></td><td><b>${esc(x.what)}</b></td><td class="muted">${esc(x.detail)}</td></tr>`).join("")+`</table>`).join(""):
  '<div class="empty">No run today yet. The conductor starts at 05:30 once the scheduled tasks are installed.</div>';
 const kb=s.knowledge||{},kc=kb.counts||{};
 document.getElementById("knowledge").innerHTML=kb.error?`<div class="alert">${esc(kb.error)}</div>`:[
  [kc.binding??0,"rules we follow"],[kc.advice??0,"advice to test"],[kc.watch??0,"claims we watch"],
  [kc.stale??0,"to re-check"],[kb.waiting??0,"videos waiting for review"],[kb.last_pages||"never","policy pages checked"]
 ].map(([v,l])=>`<div class="kpi"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
 document.getElementById("knowlog").textContent=kb.latest||"No changelog yet: py library_miner.py weekly";
 const al=s.alerts||[];document.getElementById("alertbox").hidden=!al.length;
 document.getElementById("alerts").innerHTML=al.map(a=>`<div class="${a.level==="red"?"alert":"muted"}" style="margin:6px 0"><b>${esc(a.title)}</b> <small>${esc(a.at)} · ${esc(a.source)}</small><br>${esc(a.detail)}</div>`).join("");
 document.getElementById("numberspath").textContent=nb.report_path?`Report: ${nb.report_path}`:
  "No Friday report yet: it writes research/friday/<date>.md and strategy.md.";
 document.getElementById("board").innerHTML=[...s.steps,"rejected"].map(st=>{const cs=cards.filter(c=>(c.shown||c.status)===st);
  return `<div class="col ${st==="rejected"?"rej":""}"><h3><span>${esc(LABEL[st]||st)}</span><span>${cs.length}</span></h3>${cs.map(cardHtml).join("")||'<div class="empty">—</div>'}</div>`}).join("");
 const usToday=(s.goal&&s.goal[0]&&s.goal[0].day)||"";      // from today on: past days are on YouTube already
 const days={};live.filter(c=>c.date&&!c.spare&&c.et&&c.date>=usToday).forEach(c=>(days[c.date]=days[c.date]||[]).push(c));
 const dk=Object.keys(days).sort();
 document.getElementById("days").innerHTML=dk.length?`<table><tr><th>Day</th><th>US East</th><th>India</th><th>Video</th><th>Status</th></tr>${
  dk.map(d=>days[d].sort((a,b)=>a.slot-b.slot).map((c,i)=>`<tr class="click" data-open="${esc(c.id)}"><td>${i?"":esc(d)}</td><td>${esc(c.et)}</td><td class="muted">${esc(c.ist)}</td>
  <td>${esc(c.num)} · ${esc(c.movie)}</td><td>${esc(LABEL[c.shown||c.status]||c.status)}</td></tr>`).join("")).join("")}</table>`:'<div class="empty">No day planned yet. The planner fills this every morning.</div>';
 document.getElementById("feed").innerHTML=s.events.map(e=>`<div class="ev"><span class="w">${e.live?"now":esc(ist(e.at))}</span>
  <span class="who ${cls(e.by,ROLES)}">${esc(e.by)}</span><span>${e.id?esc(String(e.id).split("_")[0])+" "+esc(e.movie)+": ":""}${esc(e.event)}${e.to?" → "+esc(LABEL[e.to]||e.to):""}
  ${e.note?`<span class="muted"> · ${esc(String(e.note).slice(0,110))}</span>`:""}</span></div>`).join("")||'<div class="empty">Nothing yet.</div>';
 document.getElementById("risingAge").textContent=s.rising_age==null?"not run yet":`checked ${s.rising_age} h ago`;
 document.getElementById("rising").innerHTML=s.rising.length?`<table><tr><th>×</th><th>Age</th><th>Short</th></tr>${s.rising.map(r=>
  `<tr><td><b>${esc(r.x_median)}×</b></td><td class="muted">${esc(r.age_days)} d</td><td>${link(r.url,String(r.title??"").slice(0,80))} <span class="muted">${esc(r.channel)}</span></td></tr>`).join("")}</table>`:'<div class="empty">Nothing rising right now.</div>';
 document.getElementById("poolAge").textContent=s.pool_age==null?"":`built ${s.pool_age} h ago`;
 document.getElementById("pool").innerHTML=`<table><tr><th>Score</th><th>Kind</th><th>Lead</th></tr>${s.pool.map(l=>
  `<tr><td><b>${esc(l.score)}</b></td><td><span class="tag ${cls(l.slot,SLOTS)}">${esc(l.slot)}</span></td><td>${esc(l.film||"(no film named)")} <span class="muted">· ${l.link?link(l.link,String(l.evidence??"").slice(0,70)):esc(String(l.evidence??"").slice(0,70))}</span></td></tr>`).join("")}</table>`;
 document.getElementById("problems").innerHTML=probs?sm.problems.map(p=>`<div class="alert">${esc(p)}</div>`).join(""):'<div class="empty">All job-card rules hold.</div>';
 const next=s.build.find(b=>!b.done);
 document.getElementById("build").innerHTML=s.build.map(b=>`<div class="step ${b.done?"done":b===next?"next":""}"><b>${b.done?"DONE":b===next?"NEXT":"STEP"} ${b.n}</b>${esc(b.name)}</div>`).join("");
}
const GSTATE={live:["✓","Live"],scheduled:["◷","Scheduled on YouTube"],ready:["⬆","Finished, uploads next"],
 making:["…",""],late:["⚠","Late"],missed:["✕","Missed"],problem:["!","YouTube problem"],empty:["–","Not planned yet"]};
const GKEYS=Object.keys(GSTATE);
const STEPW={idea:"being written",drafted:"facts being checked",fact_checked:"finding the clip",clip_ready:"rendering",
 rendered:"final look",qc_passed:"finished"};
function slotWord(x){const [i,w]=GSTATE[x.state]||["",x.state],step=(STEPW[x.step]||x.step||"")+(x.fixing?" (being fixed)":"");
 return x.state==="making"?`${i} ${step}`:x.state==="late"?`${i} Late: ${step}`:`${i} ${w}`}
function renderGoal(gs){
 document.getElementById("goal").innerHTML=(gs||[]).map(g=>{
  const n=Math.max(g.slots.length,1),c=g.counts||{},missed=(c.missed||0)+(c.problem||0),togo=Math.max(0,g.target-g.on_youtube);
  const pill=g.met?'<span class="pill good">Goal met</span>':missed?`<span class="pill bad">${esc(missed)} missed</span>`:`<span class="pill warn">${esc(togo)} to go</span>`;
  const times=g.slots.filter(x=>x.ist).map(x=>x.ist);
  const span=times.length?` · out ${esc(times[0])} → ${esc(times[times.length-1])} India time`:"";
  const said=x=>`${x.ist||"no time"} ${x.movie||"empty slot"}: ${slotWord(x)}`;
  const spares=(g.spares||[]).map(sp=>`${esc(sp.movie)} (${sp.ready?"finished":esc(STEPW[sp.step]||sp.step)})`).join(", ");
  return `<div class="gday"><div class="ghead"><div class="gname">${esc(g.label)}<small>US ${esc(g.us)}${span}</small></div>
   <div class="gfig"><b>${esc(g.on_youtube)}</b><span>of ${esc(g.target)} on YouTube</span>${pill}</div></div>
   <div class="gbar" style="--n:${n}" role="img" aria-label="${esc(g.label+": "+g.slots.map(said).join("; "))}">${g.slots.map(x=>`<span class="seg ${cls(x.state,GKEYS)}" title="${esc(said(x))}"></span>`).join("")}</div>
   <div class="gslots" style="--n:${n}">${g.slots.map(x=>`<div class="gs"${x.id?` data-open="${esc(x.id)}" role="button" tabindex="0"`:""}><span class="w">${esc(x.ist)}</span><b>${esc(x.movie||"—")}</b><span class="st">${esc(slotWord(x))}</span></div>`).join("")}</div>
   ${spares?`<div class="gnote">Spares for this day: ${spares}</div>`:""}</div>`}).join("")||'<div class="empty">No day planned yet.</div>'}
const PIC={
 lineup:s=>{const d=Object.entries(s.summary.days||{}).slice(0,2);return `<b>Lineup</b>`+(d.length?d.map(([day,es])=>`<div>${esc(day)}: ${es.map(e=>esc(e.id)+" "+esc(LABEL[e.status]||e.status)).join(" · ")}</div>`).join(""):"<div>no videos planned</div>")},
 funnel:s=>{const by=s.summary.by_status||{},max=Math.max(1,...Object.values(by));return `<b>Funnel</b>`+[...s.steps,"rejected"].filter(k=>by[k]).map(k=>`<div>${esc(LABEL[k]||k)} ${by[k]}<span class="bar" style="width:${Math.round(by[k]/max*150)}px"></span></div>`).join("")},
 banked:s=>{const n=s.summary.days_banked;return `<b>Days banked</b><div style="font-size:22px">${esc(n)} <span class="muted" style="font-size:12px">aim 3-7</span></div><span class="bar" style="width:${Math.min(7,n)/7*160}px;background:${n<1?"var(--bad)":n<3?"var(--warn)":"var(--good)"}"></span>`},
 health:s=>{const h=s.health||{};return `<b>Health: ${esc(h.overall||"?")}</b>`+(h.checks||[]).filter(c=>c.level==="red"||c.level==="amber").map(c=>`<div>${esc(c.level)} · ${esc(c.name)}</div>`).join("")},
 rejections:s=>`<b>Sent back or rejected</b>`+(s.cards.filter(c=>c.fix||c.status==="rejected").slice(0,5).map(c=>`<div>${esc(c.id)}: ${esc(c.fix?"fixing":"rejected")}</div>`).join("")||"<div>none</div>"),
 numbers:s=>{const n=s.numbers||{};return `<b>Numbers</b><div>${esc(n.measured??0)} measured · median d7 ${nfmt(n.median_d7)}</div>`},
 knowledge:s=>{const k=(s.knowledge||{}).counts||{};return `<b>Knowledge</b><div>${esc(k.binding??0)} rules · ${esc(k.advice??0)} advice · ${esc(k.watch??0)} watched</div><div>${esc((s.knowledge||{}).waiting??0)} videos to review</div>`},
};
const pics=(list,s)=>(list||[]).filter(k=>PIC[k]).length?`<div class="pics">${list.filter(k=>PIC[k]).map(k=>`<div class="pic">${PIC[k](s)}</div>`).join("")}</div>`:"";
let lastAI="";
function renderAI(s){const ai=s.ai||{};
 document.getElementById("cfeed").innerHTML=(ai.feed||[]).length?ai.feed.map(n=>`<div class="note"><h4>${esc(n.headline)}</h4><div class="muted" style="font-size:12px">${esc(n.kind)} · ${esc(String(n.at).replace("T"," ").slice(0,16))} UTC</div><p>${esc(n.text)}</p>${pics(n.pictures,s)}</div>`).join(""):
  '<div class="empty">No notes yet. The Commentator writes the morning brief at 06:45, the midday note at 13:30 and the day wrap at 15:00.</div>';
 document.getElementById("answers").innerHTML=(ai.asks||[]).slice(0,3).map(a=>`<div class="note"><h4>${esc(a.question)}</h4><p>${a.status==="thinking"?"Thinking…":esc(a.answer)}</p>${a.status==="answered"?pics(a.pictures,s):""}</div>`).join("");
 document.getElementById("aistats").textContent=`${ai.claude?"Claude Code "+ai.claude+" ready.":ai.note||""} Last 24 h: ${ai.calls_24h||0} AI calls, ${ai.failed_24h||0} failed, about $${ai.spend_24h||0} of usage.`;
 trapLine(ai.trap_test);
 const key=JSON.stringify([ai.settings,(Object.values(ai.qualified||{}).flat()).filter(q=>q.at),ai.engines]);
 if(key===lastAI||document.querySelector("#agents [data-dirty]")||document.activeElement&&document.activeElement.closest&&document.activeElement.closest("#agents"))return;
 lastAI=key;
 const opt=(list,v)=>list.map(x=>`<option ${x===v?"selected":""}>${esc(x)}</option>`).join("");
 document.getElementById("agents").innerHTML=["maker","checker","commentator"].map(r=>{const st=ai.settings[r],q=(ai.qualified[r]||[]).slice(-1)[0];
  const models=[...new Set([st.model,...(ai.models[st.engine]||[])])];
  return `<div class="role" data-role="${r}"><b>${r[0].toUpperCase()+r.slice(1)}</b>
  <select data-f="engine">${opt(Object.keys(ai.engines).filter(e=>ai.engines[e]&&(e!=="openbot"||r==="commentator")),st.engine)}</select>
  <select data-f="model">${opt(models,st.model)}<option value="__other">other…</option></select>
  <select data-f="effort">${opt(ai.efforts[st.engine]||[],st.effort)}</select>
  <button class="btn" data-act="set">Use</button>${r==="commentator"?"<span></span>":`<button class="btn" data-act="qualify">Trap test</button>`}</div>
  ${q?`<div class="muted" style="font-size:12px;margin:-2px 0 8px 118px">Last test: ${esc(q.model)} (${esc(q.effort)}) ${q.passed?"passed":"failed: "+esc((q.misses||[]).slice(0,2).join("; "))} · ${esc(String(q.at||"").slice(0,16))}</div>`:""}`}).join("");
}
function trapLine(t){const el=document.getElementById("trapstatus");if(!el)return;
 if(!t||!t.status){el.innerHTML="";return}
 const pct=Math.round(100*(t.done||0)/(t.total||1)),who=`${esc(t.role)} on ${esc(t.model)} (${esc(t.effort)})`;
 const at=s=>esc(String(s||"").replace("T"," ").slice(11,16));
 el.innerHTML=t.status==="running"
  ?`<div class="note"><b>Trap test running: ${who}</b><div class="tbar"><span style="width:${Math.max(pct,4)}%"></span></div>
    <div class="muted" style="font-size:12px">${t.done||0} of ${t.total} checks done (${pct}%) · started ${at(t.started)} UTC · about a minute per check. You can leave this page.</div></div>`
  :`<div class="note"><b>Trap test ${t.status==="passed"?"passed ✅":"failed ❌"}: ${who}</b><div class="muted" style="font-size:12px">finished ${at(t.finished)} UTC. ${t.status==="passed"?"Press Use on that row to switch to it.":"Missed: "+esc((t.misses||[]).join("; "))+". The current model keeps working."}</div></div>`}
async function aiPost(body){const r=await fetch("/api/ai",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({token:TOKEN,...body})});const d=await r.json();if(!d.ok&&/wrong token/.test(d.error||""))location.reload();return d}
function ist(at){const d=new Date(at);if(isNaN(d))return String(at||"").slice(5,16);return d.toLocaleString("en-GB",{timeZone:"Asia/Kolkata",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit",hour12:false})}
async function tick(force){try{const r=await fetch("/api/state");const t=await r.text();if(force||t!==last){last=t;const d=JSON.parse(t);if(d.run_id&&d.run_id!==RUN_ID){location.reload();return}render(d)}const u=document.getElementById("upd");if(u)u.textContent="live "+new Date().toLocaleTimeString()}
 catch(e){document.getElementById("pills").innerHTML='<span class="pill bad">dashboard stopped: run py dashboard.py</span>'}}
async function command(cmd,id,reason){
 try{const r=await fetch("/api/command",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({token:TOKEN,cmd,id:id||"",reason:reason||""})});
  const d=await r.json();
  if(!d.ok&&/wrong token/.test(d.error||"")){location.reload();return}
  if(!d.ok)alert(d.message||d.error||"the command was refused");
  else if(d.note)alert(d.note);
  await tick(true);
  if(current)await openCard(current); else closeD();
 }catch(e){alert("The command could not be sent: "+e)}}
function togglePause(){const paused=!!(S&&S.paused&&S.paused.paused);
 if(!paused&&!confirm("Pause all uploads?"))return;
 command(paused?"resume":"pause",null,"");}
function veto(id){if(!confirm("Veto this video? The card is rejected and its queue row stops being approved."))return;
 command("veto",id,"vetoed in the control room");}
async function openCard(id){current=id;const r=await fetch("/api/card/"+encodeURIComponent(id));const d=await r.json();if(d.error)return;
 const c=d.card,ct=c.content,k=d.compact,b=c.backing||{};let h=`<span class="x" data-close role="button" tabindex="0">×</span>
 <div class="muted" style="font:12px var(--mono)">${esc(c.id)} · ${esc(LABEL[c.status]||c.status)}</div><h3>${esc(ct.movie)} (${esc(ct.year)})</h3>
 <div>${esc(ct.title||"(no title yet)")}</div>`;
 const canVeto=c.status!=="rejected"&&c.status!=="published"&&c.status!=="measured";
 if(canVeto)h+=`<div style="margin:10px 0 12px"><button class="btn danger" data-veto="${esc(c.id)}">Veto this video</button>
 <span class="muted" style="font-size:12px">stops it before it goes out; a scheduled video is flagged for takedown</span></div>`;
 if(c.rejected)h+=`<div class="alert"><b>Rejected by ${esc(c.rejected.by)}:</b> ${esc(c.rejected.reason)}</div>`;
 if(k.fix)h+=`<div class="fixbox"><b>Being fixed, round ${esc(k.fix.rounds)} of ${esc(k.fix.max)}</b> (${esc(k.fix.gate)}): the pick is kept; the Maker corrects it, then it is checked again.${k.fix.hint?`<div style="margin-top:6px">${esc(k.fix.hint)}</div>`:""}</div>`;
 const slotType=cls(ct.slot_type,SLOTS);
 h+=`<div class="kv"><div>Kind</div><div><span class="tag ${slotType}">${esc(ct.slot_type)}</span>${k.series.name?" · "+esc(k.series.name):""}</div>
 <div>Slot</div><div>${c.spare?"spare":k.et?`${esc(ct.date)} · ${esc(k.et)} US East · ${esc(k.ist)} India`:"not set"}</div>
 <div>Backing</div><div>${esc(b.kind||"none")}${b.ref?` · ${link(b.ref,"link")}`:""}<div class="muted">${esc(b.note||"")}</div>${b.hypothesis?`<div class="muted">Hypothesis: ${esc(b.hypothesis)}</div>`:""}</div>
 <div>Fact card</div><div>${esc(ct.fact||"—")}</div><div>Our take</div><div>${esc(ct.comment||"—")}</div>
 <div>Sources</div><div>${[ct.fact_source_url,ct.fact_source_2].filter(Boolean).map(u=>link(u,String(u).slice(0,60))).join("<br>")||"—"}</div></div>`;
 if((c.upload||{}).problem)h+=`<div class="alert"><b>YouTube problem:</b> ${esc(c.upload.problem)}</div>`;
 const met=(c.metrics&&typeof c.metrics==="object")?c.metrics:{};
 const snaps=["d2","d7","d28","latest"].filter(k=>met[k]&&typeof met[k]==="object");
 if(snaps.length)h+=`<h2 style="margin-top:18px">Numbers <small class="muted">YouTube Analytics</small></h2>
  <table><tr><th>Snapshot</th><th>Views</th><th>Avg % viewed</th><th>Subs</th><th>US share</th></tr>${snaps.map(k=>{const m=met[k];
   return `<tr><td><b>${esc(k)}</b>${m.days!=null?` <span class="muted">${esc(m.days)} d</span>`:""}</td><td>${esc(nfmt(m.views))}</td>
   <td>${esc(pctv(m.avg_view_percentage))}</td><td>${esc(nfmt(m.subscribers_gained))}</td><td>${esc(pctf(m.us_share))}</td></tr>`}).join("")}</table>`;
 const fr=d.facts_report;
 if(fr){h+=`<h2 style="margin-top:18px">Fact proof</h2>`;if(fr.note)h+=`<div class="muted">${esc(fr.note)}</div>`;
  if(fr.result){h+=`<div class="pill ${fr.result.verdict==="pass"?"good":"bad"}">${esc(String(fr.result.verdict).toUpperCase())}</div>`;
   fr.result.statements.forEach(st=>{h+=`<div class="stmt"><span class="v ${cls(st.verdict,VERDICTS)}">${esc(st.id)} ${esc(st.part)} · ${esc(st.verdict||"-")}</span><div>${esc(st.text)}</div>
   ${st.quotes.map(q=>`<div class="q ${q.found?"ok":"no"}">source ${esc(q.source)}: “${esc(q.text)}” ${q.found?"":"<b style='color:var(--bad)'>NOT FOUND</b>"}</div>`).join("")}
   ${st.note?`<div class="muted" style="font-size:12px;margin-top:4px">${esc(st.note)}</div>`:""}</div>`});
   fr.result.problems.forEach(p=>h+=`<div class="alert">${esc(p)}</div>`)}}
 const qr=d.qc;
 if(qr){const f=qr.facts||{};h+=`<h2 style="margin-top:18px">Final look: what a viewer sees</h2>
  <div class="muted" style="font-size:12.5px">${esc(f.duration)} s · ${esc(f.width)}×${esc(f.height)} · ${esc(f.fps)} fps · ${esc(f.loudness_lufs)} LUFS</div>
  ${(qr.warnings||[]).map(w=>`<div class="alert">${esc(w)}</div>`).join("")}
  <a href="/qc/${esc(c.id)}/sheet.jpg" target="_blank"><img src="/qc/${esc(c.id)}/sheet.jpg" style="width:100%;border-radius:6px;margin-top:6px"></a>
  <div class="muted" style="font-size:11.5px">Red dashes: where YouTube's own buttons and text sit on a phone.</div>`;
  const q=(c.checks||{}).qc;if(q)h+=`<div class="pill ${q.verdict==="pass"?"good":"bad"}">${esc(String(q.verdict).toUpperCase())}</div>`+(q.problems||[]).map(p=>`<div class="alert">${esc(p)}</div>`).join("")}
 const cl=d.clips;
 if(cl){h+=`<h2 style="margin-top:18px">Clip candidates</h2>`+(cl.has_official?"":`<div class="alert">No official channel among the best candidates.</div>`);
  cl.candidates.forEach((x,i)=>{h+=`<div class="stmt"><span class="v ${x.official?"supported":"opinion"}">${i+1} · ${x.official?"OFFICIAL":"not official"} · score ${esc(x.score)}</span>
   <div>${link(x.url,x.title)} <span class="muted">${esc(x.channel)} · ${esc(Math.round(x.duration))} s</span></div>
   ${(x.moments||[]).map(m=>`<div class="q ok">${esc(m.start)}-${esc(m.end)} s: “${esc((m.lines||[])[0]||"")}”</div>`).join("")}
   ${x.note?`<div class="muted" style="font-size:12px">${esc(x.note)}</div>`:""}
   ${(x.sheets||[]).map(s=>`<a href="/clips/${esc(c.id)}/${esc(s.name)}" target="_blank"><img src="/clips/${esc(c.id)}/${esc(s.name)}" alt="${esc(s.what)}" style="width:100%;margin-top:6px;border-radius:6px"></a><div class="muted" style="font-size:11.5px">${esc(s.what)}</div>`).join("")}</div>`});
  (cl.close||[]).forEach(n=>h+=`<div class="muted" style="font-size:12px;margin-top:6px">Close sheet ${esc(n)}</div><a href="/clips/${esc(c.id)}/${esc(n)}" target="_blank"><img src="/clips/${esc(c.id)}/${esc(n)}" style="width:100%;border-radius:6px"></a>`)}
 if(d.first_comment)h+=`<h2 style="margin-top:18px">First comment to pin</h2><div class="stmt">${esc(d.first_comment).replace(/\n/g,"<br>")}</div>
 <div class="muted" style="font-size:12px">YouTube's API cannot pin a comment: copy this and pin it by hand once the video is live.</div>`;
 h+=`<h2 style="margin-top:18px">History</h2>`+(c.history||[]).slice().reverse().map(e=>`<div class="ev"><span class="w">${esc(String(e.at||"").slice(5,16).replace("T"," "))}</span>
 <span class="who ${cls(e.by,ROLES)}">${esc(e.by)}</span><span>${esc(e.event)}${e.to?" → "+esc(LABEL[e.to]||e.to):""}${e.note?` <span class="muted">· ${esc(e.note)}</span>`:""}</span></div>`).join("");
 const dr=document.getElementById("drawer");dr.innerHTML=h;dr.classList.add("open");document.getElementById("shade").classList.add("open")}
function closeD(){document.getElementById("drawer").classList.remove("open");document.getElementById("shade").classList.remove("open");current=null}
// One delegated listener per container: no handler is ever built from data.
document.getElementById("board").addEventListener("click",e=>{
 const t=e.target.closest("[data-open]");if(t){openCard(t.dataset.open)}});
document.getElementById("days").addEventListener("click",e=>{
 const t=e.target.closest("[data-open]");if(t){openCard(t.dataset.open)}});
document.getElementById("goal").addEventListener("click",e=>{
 const t=e.target.closest("[data-open]");if(t){openCard(t.dataset.open)}});
document.getElementById("pausebtn").addEventListener("click",()=>togglePause());
document.getElementById("askform").addEventListener("submit",async e=>{e.preventDefault();const q=document.getElementById("askq");
 const d=await aiPost({action:"ask",question:q.value});if(!d.ok){alert(d.error);return}q.value="";await tick(true)});
document.getElementById("agents").addEventListener("change",e=>{const s=e.target;if(!s.matches("select"))return;
 const row=s.closest("[data-role]"),m=row.querySelector('[data-f="model"]');row.dataset.dirty="1";
 if(s.dataset.f==="engine"){const list=(S&&S.ai&&S.ai.models[s.value])||[];
  m.innerHTML=list.map(x=>`<option>${esc(x)}</option>`).join("")+'<option value="__other">other…</option>';
  const ef=row.querySelector('[data-f="effort"]'),was=ef.value,efs=(S&&S.ai&&S.ai.efforts[s.value])||[];
  ef.innerHTML=efs.map(x=>`<option ${x===was?"selected":""}>${esc(x)}</option>`).join("");
  if(!efs.includes(was))ef.value=efs.includes("high")?"high":efs[0];
  if(!list.length)m.value="__other"}
 if(m.value==="__other"){const typed=(prompt("Model name, exactly as the harness spells it:")||"").trim();
  if(typed){const o=document.createElement("option");o.textContent=typed;m.insertBefore(o,m.firstChild);m.value=typed}
  else m.selectedIndex=0}});
document.getElementById("agents").addEventListener("click",async e=>{const b=e.target.closest("[data-act]");if(!b)return;
 const row=b.closest("[data-role]"),v=f=>row.querySelector(`[data-f="${f}"]`).value;
 const body={action:b.dataset.act,role:row.dataset.role,engine:v("engine"),model:v("model"),effort:v("effort")};
 let d=await aiPost(body);
 if(!d.ok&&d.needs_test&&confirm(d.error+"\n\nRun the trap test for it now?"))d=await aiPost({...body,action:"qualify"});
 if(d.ok&&body.action==="set")delete row.dataset.dirty;
 alert(d.message||d.error);lastAI="";await tick(true)});
document.getElementById("shade").addEventListener("click",()=>closeD());
document.getElementById("drawer").addEventListener("click",e=>{
 const v=e.target.closest("[data-veto]");
 if(v){veto(v.dataset.veto);return}
 if(e.target.closest("[data-close]"))closeD()});
document.addEventListener("keydown",e=>{if(e.key==="Escape")closeD()});
tick();setInterval(tick,5000);
</script></body></html>"""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
