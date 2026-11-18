# -*- coding: utf-8 -*-
"""Health monitor: green / amber / red checks, decided by code. A pop-up only when something is red.

    py health.py                  # check now, write ops/state/health.json, pop up anything newly red
    py health.py --quiet          # check and write, never pop up
    py health.py --test-popup     # show what a pop-up looks like

Runs at the end of every conductor run and every hour on its own (the Health scheduled task).
"off" means a check that only matters after launch (uploads, the day's goal) or after install (the
scheduler); it never counts against the system.

Pop-ups: each new red alert in ops/alerts.jsonl (a changed YouTube policy page, a removed video, the
kill switch) and each check that has just turned red. One pop-up per problem, not one per hour; the
control room and the Commentator say the rest.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

STATE_DIR = ROOT / "ops" / "state"
HEALTH = STATE_DIR / "health.json"
POPPED = STATE_DIR / "popped.json"
LEVELS = ("off", "green", "amber", "red")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
POPUP_PS = ("Add-Type -AssemblyName System.Windows.Forms; "
            "[void][System.Windows.Forms.MessageBox]::Show($env:PB_TEXT, $env:PB_TITLE, 'OK', 'Warning', "
            "'Button1', 'DefaultDesktopOnly')")


def _json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def check(name, level, detail):
    return {"name": name, "level": level, "detail": detail}


def _ist_now():
    from conductor import now_ist
    return now_ist()


# ---------------------------------------------------------------- the checks

def check_cards():
    # content.csv trails the cards all through a run: the run ends with a merge, and the uploader merges before
    # every upload, so that one line is never a problem (it kept this check amber all day).
    problems = [p for p in pl.check_all() if not pl.is_merge_lag(p)]
    if any("taken down" in p for p in problems):
        return check("Job cards", "red", "; ".join(problems[:3]))
    if problems:
        return check("Job cards", "amber", f"{len(problems)} rule(s) broken: " + "; ".join(problems[:3]))
    return check("Job cards", "green", f"{len(pl.all_cards())} cards, every rule holds")


def check_tasks(status):
    installed = [n for n, s in status.items() if s["installed"]]
    live = bool(pl.CFG.get("upload", {}).get("live_enabled"))
    if len(installed) == len(status):
        nxt = status.get("Daily", {}).get("next", "")
        return check("Scheduler", "green", f"Daily, Weekly and Health installed; next daily run {nxt}")
    if not installed:
        return check("Scheduler", "red" if live else "off",
                     "not installed yet: the system runs only when started by hand (py conductor.py install)")
    missing = sorted(set(status) - set(installed))
    return check("Scheduler", "amber", f"missing: {', '.join(missing)} (py conductor.py install)")


def check_run(now, tasks_on):
    import conductor
    today = now.date().isoformat()
    state = _json(conductor.run_path("daily", today), None)
    if not state:
        if tasks_on and "06:00" <= now.strftime("%H:%M") <= "16:00":
            return check("Today's run", "amber", "the daily run has not started today; is the PC asleep?")
        return check("Today's run", "off" if not tasks_on else "green", "no run yet today")
    per_card = {s.name for s in conductor.DAILY if s.per_card}     # these never give up as a whole
    given_up = [n for n, st in state["stages"].items()
                if n not in per_card and st.get("status") == "failed" and st.get("tries", 0) >= next(
                    (s.tries for s in conductor.DAILY if s.name == n), 3)]
    failing = [n for n, st in state["stages"].items() if st.get("status") == "failed" and n not in per_card]
    videos = [f"{n} ({st.get('detail', '')[:120]})" for n, st in state["stages"].items()
              if st.get("status") == "failed" and n in per_card]
    if "upload" in given_up:
        return check("Today's run", "red", "the upload stage failed three times: " +
                     state["stages"]["upload"].get("detail", "")[:200])
    if given_up:
        return check("Today's run", "amber", f"gave up for today: {', '.join(given_up)} (logs in ops/logs/{today}/)")
    if failing:
        return check("Today's run", "amber", f"failed, will retry next hour: {', '.join(failing)}")
    if videos:
        return check("Today's run", "amber", "a video failed a step; the others go on, and a spare covers its slot "
                                             "if it stays stuck: " + "; ".join(videos))
    ok = sum(1 for st in state["stages"].values() if st.get("status") == "ok")
    waiting = sum(1 for st in state["stages"].values() if st.get("status") == "waiting")
    return check("Today's run", "green", f"{ok} stage(s) done" + (f", {waiting} waiting for the AI roles" if waiting else ""))


def check_uploads(now=None):
    import publisher
    if not pl.CFG.get("upload", {}).get("live_enabled"):
        return check("Uploads", "off", "not live yet: nothing can reach YouTube (the launch decision)")
    paused = publisher.paused()
    if paused:
        level = "amber" if paused.get("by") == "you" else "red"
        return check("Uploads", level, f"paused by {paused.get('by', '?')}: {paused.get('reason', '')}")
    # The owner's goal (2026-11-18): every day's videos on YouTube. "Days banked, aim 3-7" came from the 2-a-day
    # plan; the system now makes each day one day ahead, so it read amber every day whatever happened.
    now = now or datetime.now(timezone.utc)
    day = now.astimezone(ZoneInfo(pl.CFG.get("schedule_tz", "America/New_York"))).date()      # the US day
    today, tomorrow = (pl.day_goal(d.isoformat(), now=now) for d in (day, day + timedelta(days=1)))
    head = (f"today (US {day:%a %d %b}) {today['on_youtube']} of {today['target']} on YouTube; "
            f"tomorrow {tomorrow['on_youtube']} of {tomorrow['target']}")
    missed = [s for s in today["slots"] if s["state"] in ("missed", "problem")]
    late = [s for g in (today, tomorrow) for s in g["slots"] if s["state"] == "late"]
    if missed:
        return check("Uploads", "red", f"{head}. Missed: " + ", ".join(
            f"{s['movie'] or 'an empty slot'} at {_ist(s['at'])} IST" for s in missed))
    if late or not today["met"]:
        detail = head + (". Late (under 3 h to go): " + ", ".join(
            f"{s['movie']} at {_ist(s['at'])} IST ({s['step']})" for s in late) if late else "")
        return check("Uploads", "amber", detail)
    return check("Uploads", "green", head)


def _ist(at_utc):
    try:
        return datetime.strptime(at_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(
            ZoneInfo("Asia/Kolkata")).strftime("%a %H:%M")
    except ValueError:
        return "?"


def check_youtube_problems():
    bad = [f"{c['id']}: {(c.get('upload') or {}).get('problem')}" for c in pl.all_cards()
           if (c.get("upload") or {}).get("problem")]
    if bad:
        return check("YouTube", "red", "; ".join(bad[:3]))
    return check("YouTube", "green", "no video removed, blocked or changed")


def check_login():
    token = pl.secret_path("token.json")
    live = bool(pl.CFG.get("upload", {}).get("live_enabled"))
    try:
        ok = bool(json.loads(token.read_text(encoding="utf-8")).get("refresh_token"))
    except (OSError, ValueError):
        ok = False
    if ok:
        return check("Google login", "green", "saved, with a refresh token")
    return check("Google login", "red" if live else "amber",
                 "no usable token.json: run py youtube_upload.py --auth")


def check_claude():
    try:
        from vidiq_sweep import claude_exe
        exe = claude_exe()
    except Exception:  # noqa: BLE001
        exe = None
    if exe and Path(exe).exists():
        return check("Claude Code", "green", "installed; the AI roles and vidIQ can reach it")
    return check("Claude Code", "red" if (ROOT / "ai.py").exists() else "amber",
                 "claude.exe not found: the AI roles and the vidIQ sweep cannot run")


def check_disk(free=None):
    free = shutil.disk_usage(ROOT).free if free is None else free
    gb = free / 1e9
    if gb < 3:
        return check("Disk", "red", f"{gb:.1f} GB free: renders will fail")
    if gb < 10:
        return check("Disk", "amber", f"{gb:.1f} GB free (py conductor.py cleanup --apply)")
    return check("Disk", "green", f"{gb:.0f} GB free")


def check_library(today):
    state = _json(ROOT / "knowledge" / "state.json", {})
    weekly, pages = state.get("last_weekly"), state.get("last_pages")
    late = []
    if not weekly or (today - date.fromisoformat(weekly)).days > 9:
        late.append(f"weekly pass last ran {weekly or 'never'}")
    if not pages or (today - date.fromisoformat(pages)).days > 3:
        late.append(f"policy pages last checked {pages or 'never'}")
    if late:
        return check("Knowledge library", "amber", "; ".join(late))
    return check("Knowledge library", "green", f"weekly pass {weekly}, policy pages {pages}")


def check_alerts(now_utc):
    since = (now_utc - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    red = [a for a in read_alerts() if a.get("level") == "red" and a.get("at", "") >= since]
    if red:
        return check("Alerts", "amber", f"{len(red)} red alert(s) in the last 24 hours, newest: {red[-1].get('title')}")
    return check("Alerts", "green", "no red alert in the last 24 hours")


def read_alerts():
    try:
        lines = pl.ALERTS.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def all_checks(now=None, tasks=None, free=None):
    import conductor
    now = now or _ist_now()
    tasks = conductor.tasks_status() if tasks is None else tasks
    tasks_on = all(s["installed"] for s in tasks.values())
    out = []
    for fn in (lambda: check_tasks(tasks), lambda: check_run(now, tasks_on), lambda: check_uploads(now),
               check_youtube_problems, check_cards, check_login, check_claude, lambda: check_disk(free),
               lambda: check_library(now.date()),
               lambda: check_alerts(now.astimezone(timezone.utc))):
        try:
            out.append(fn())
        except Exception as e:  # noqa: BLE001 - a broken check is itself a finding, never a crash
            out.append(check(getattr(fn, "__name__", "check"), "amber", f"the check itself failed: {e}"))
    return out


# ---------------------------------------------------------------- pop-ups

def notify(title, text):
    """A Windows message box on top of everything, from a hidden PowerShell; returns at once."""
    if os.name != "nt":
        return False
    env = {**os.environ, "PB_TITLE": title[:120], "PB_TEXT": text[:1500]}
    # No "-WindowStyle Hidden": Windows applies it to the first window, which would hide the box itself;
    # CREATE_NO_WINDOW already keeps the console away.
    subprocess.Popen(["powershell", "-NoProfile", "-Command", POPUP_PS], env=env,
                     creationflags=NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return True


def popups(checks, popped, alerts):
    """What to pop up now: red alerts not shown before, and checks that have just turned red."""
    seen = int(popped.get("alerts_seen", 0))
    if seen > len(alerts):
        seen = 0                                              # the file was replaced: start over
    new = [a for a in alerts[seen:] if a.get("level") == "red"]
    was_red = set(popped.get("red", []))
    now_red = [c for c in checks if c["level"] == "red"]
    out = [(f"Popcorn Buddies: {a.get('title', 'alert')}", a.get("detail", "")) for a in new]
    out += [(f"Popcorn Buddies: {c['name']} is red", c["detail"]) for c in now_red if c["name"] not in was_red]
    return out, {"alerts_seen": len(alerts), "red": [c["name"] for c in now_red]}


def explain():
    """The Commentator writes what happened and what to do, in the background (no window, no wait)."""
    py = Path(sys.executable)
    py = py.with_name("pythonw.exe") if py.with_name("pythonw.exe").exists() else py
    try:
        subprocess.Popen([str(py), str(ROOT / "ai.py"), "commentator.alert"], cwd=ROOT, creationflags=NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def overall(checks):
    worst = max((c["level"] for c in checks if c["level"] != "off"), key=LEVELS.index, default="green")
    return worst


def run(now=None, quiet=False, notify_fn=notify, tasks=None, free=None):
    now = now or _ist_now()
    checks = all_checks(now, tasks, free)
    popped = _json(POPPED, {})
    shown, popped = popups(checks, popped, read_alerts())
    if not quiet:
        for title, text in shown:
            notify_fn(title, text + "\n\nThe control room has the details: http://127.0.0.1:8765")
        if shown and (ROOT / "ai.py").exists() and notify_fn is notify:
            explain()
    result = {"at": pl.now(), "at_ist": now.strftime("%Y-%m-%d %H:%M"), "overall": overall(checks),
              "checks": checks, "popped": [t for t, _ in shown] if not quiet else []}
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    pl._write_atomic(HEALTH, (json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    if not quiet:
        pl._write_atomic(POPPED, (json.dumps(popped, indent=2) + "\n").encode("utf-8"))
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--test-popup", action="store_true")
    a = ap.parse_args(argv)
    if a.test_popup:
        notify("Popcorn Buddies: test pop-up", "This is what a red alert looks like. Nothing is wrong.")
        return 0
    result = run(quiet=a.quiet)
    print(f"Health: {result['overall'].upper()}  ({result['at_ist']} IST)")
    for c in result["checks"]:
        print(f"  {c['level']:<6} {c['name']:<18} {c['detail']}")
    for t in result["popped"]:
        print(f"  pop-up: {t}")
    return 0


if __name__ == "__main__":
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
