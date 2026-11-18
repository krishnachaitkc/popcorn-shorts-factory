# -*- coding: utf-8 -*-
"""Conductor, renderer and health monitor, offline: fake scripts, fake clock, a throwaway folder."""
import json
import os
import sys
import time
import xml.dom.minidom
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conductor as cd  # noqa: E402
import health  # noqa: E402
import pipeline as pl  # noqa: E402
import planner  # noqa: E402

IST = cd.IST


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"), ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"), ("UPLOAD_LOG", tmp_path / "uploads_log.csv"),
                       ("ALERTS", tmp_path / "ops" / "alerts.jsonl")):
        monkeypatch.setattr(pl, name, path)
    state = tmp_path / "ops" / "state"
    for name, path in (("ROOT", tmp_path), ("STATE_DIR", state), ("RUNS", state / "runs"),
                       ("LOGS", tmp_path / "ops" / "logs"), ("CARD_DONE", state / "card_stages.json"),
                       ("LOCK", state / "conductor.lock")):
        monkeypatch.setattr(cd, name, path)
    monkeypatch.setattr(health, "STATE_DIR", state)
    monkeypatch.setattr(health, "HEALTH", state / "health.json")
    monkeypatch.setattr(health, "POPPED", state / "popped.json")
    monkeypatch.setitem(pl.CFG, "upload", {**pl.CFG.get("upload", {}), "live_enabled": False})
    monkeypatch.setitem(pl.CFG, "workers", {"ai": 1, "clips": 1, "render": 1})   # one at a time, unless a test
    monkeypatch.setitem(pl.CFG, "clips_first_from", "")              # the old order, unless a test is about it
    import planner                                                   # six a day, whatever the live ramp says
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-01-01", "per_day": 6}])
    return tmp_path                                                         # is about workers side by side


def at(hhmm, day="2026-11-17"):
    return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=IST)


class Fake:
    """Stands in for the scripts: records each call, fails the ones it is told to."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def __call__(self, args, timeout):
        self.calls.append(" ".join(args))
        return (1, "boom") if any(f in " ".join(args) for f in self.fail) else (0, "fine")


def make_card(movie, status="idea", date="2026-11-18", slot="1", spare=False, hot=False, fix_wait=False):
    backing = {"kind": "trend" if hot else "lead", "evidence": "test", "ref": "https://example.com/x", "score": 5}
    card = pl.new(movie, "trend" if hot else "proven", backing, "planner", year="2000", spare=spare, date=date,
                  slot="" if spare else slot)
    card["status"] = status
    card["history"].append({"at": pl.now(), "by": "t3", "event": "advance", "to": status})
    if fix_wait:
        card["rescue"] = {"open": True, "rounds": 1, "log": []}
        card["history"].append({"at": pl.now(), "by": "checker", "event": "sent back for a fix", "to": status})
    pl.save(card)
    return card


def test_a_day_resumes_without_doing_anything_twice(ws):
    fake = Fake(fail=("reddit_miner",))
    out = cd.run("daily", now=at("06:05"), runner=fake, health_check=False)
    st = out["stages"]
    assert st["numbers"] == "skipped"                    # nothing uploaded yet
    assert st["hits"] == "skipped"                       # 2026-11-17 is a Tuesday
    assert st["trends"] == "ok" and st["plan"] == "ok" and st["reddit"] == "failed"
    assert st["pick_review"] == "waiting" and st["upload"] == "not yet"   # the morning runs back to back from 05:30
    assert "planner.py plan --date 2026-11-18" in fake.calls          # tomorrow: its trends and any open slot
    assert "planner.py plan --date 2026-11-19 --kinds proven,experiment" in fake.calls   # a day more for these
    first = len(fake.calls)
    out = cd.run("daily", now=at("07:05"), runner=fake, health_check=False)
    assert out["stages"]["pick_review"] == "waiting"     # the AI roles come with step 12
    again = fake.calls[first:]
    assert again == ["reddit_miner.py"]                  # only the failed stage is tried again
    cd.run("daily", now=at("08:05"), runner=fake, health_check=False)
    cd.run("daily", now=at("09:05"), runner=fake, health_check=False)
    assert fake.calls.count("reddit_miner.py") == 3      # three tries, then it gives up for the day
    out = cd.run("daily", now=at("15:55"), runner=fake, health_check=False)
    assert out["stages"]["upload"] == "skipped"          # not live: the launch decision
    assert (ws / "ops" / "logs" / "2026-11-17" / "reddit.log").exists()


def test_per_card_stages_run_once_per_version(ws):
    a = make_card("Alien", status="drafted")
    make_card("Brazil", status="drafted", slot="2", fix_wait=True)    # waiting for the Maker: left alone
    fake = Fake()
    cd.run("daily", now=at("08:35"), runner=fake, health_check=False)
    assert [c for c in fake.calls if c.startswith("fact_report")] == [f"fact_report.py build {a['id']}"]
    cd.run("daily", now=at("09:35"), runner=fake, health_check=False)
    assert len([c for c in fake.calls if c.startswith("fact_report")]) == 1
    card = pl.load(a["id"])
    pl.edit(card, {"fact": "A new fact about the film."}, "maker")
    pl.save(card)
    cd.run("daily", now=at("10:35"), runner=fake, health_check=False)
    assert len([c for c in fake.calls if c.startswith("fact_report")]) == 2   # it changed: built again


def test_a_failing_card_is_set_aside_after_its_tries(ws):
    a = make_card("Alien", status="drafted")
    fake = Fake(fail=("fact_report",))
    for h in ("08:35", "09:35", "10:35", "11:35"):
        out = cd.run("daily", now=at(h), runner=fake, health_check=False)
    assert len([c for c in fake.calls if c.startswith("fact_report")]) == 3
    state = json.loads(cd.run_path("daily", "2026-11-17").read_text(encoding="utf-8"))
    assert out["stages"]["fact_report"] == "failed" and a["id"] in state["stages"]["fact_report"]["detail"]


def test_two_runs_never_overlap(ws):
    with pl.lock(timeout=0, path=cd.LOCK):
        out = cd.run("daily", now=at("06:05"), runner=Fake(), health_check=False)
    assert out["busy"]


def test_a_ready_spare_covers_a_stuck_slot_and_a_hot_pick_moves_on(ws, monkeypatch):
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-01-01", "per_day": 2}])   # a 2-a-day day
    s1, s2 = (str(s) for s in planner.slots_for(2))         # the day's two slots (US evening first)
    slow = make_card("Alien", status="clip_ready", slot=s1)
    hot = make_card("Brazil", status="drafted", slot=s2, hot=True)
    ready = make_card("Casablanca", status="qc_passed", spare=True)
    ready["backing"]["score"] = 9
    pl.save(ready)
    ready2 = make_card("Dune", status="qc_passed", spare=True)
    moved = cd.reslot("2026-11-18")
    slow, hot, ready, ready2 = (pl.load(c["id"]) for c in (slow, hot, ready, ready2))
    assert slow["spare"] and not slow["content"]["slot"]
    assert hot["content"]["date"] == "2026-11-19" and hot["content"]["slot"] == s1
    assert {ready["content"]["slot"], ready2["content"]["slot"]} == {s1, s2} and not ready["spare"]
    assert any("moves to 2026-11-19" in m for m in moved)


def test_cleanup_removes_only_old_downloads(ws):
    src = ws / "clips" / "_src"
    src.mkdir(parents=True)
    old, new = src / "old.mp4", src / "new.mp4"
    old.write_bytes(b"x" * 10)
    new.write_bytes(b"y")
    past = time.time() - 20 * 86400
    os.utime(old, (past, past))
    facts = ws / "pipeline" / "facts" / "01_alien"
    facts.mkdir(parents=True)
    (facts / "source1.txt").write_text("evidence", encoding="utf-8")
    os.utime(facts / "source1.txt", (past, past))
    gone = cd.cleanup()
    assert [p.name for p, _, _ in gone] == ["old.mp4"] and old.exists()      # a dry run removes nothing
    cd.cleanup(apply=True)
    assert not old.exists() and new.exists() and (facts / "source1.txt").exists()


def test_task_xml_is_valid_and_silent():
    for name in cd.TASKS:
        doc = xml.dom.minidom.parseString(cd.task_xml(name).replace('encoding="UTF-16"', 'encoding="UTF-8"'))
        cmd = doc.getElementsByTagName("Command")[0].firstChild.data
        assert cmd.lower().endswith("pythonw.exe") or cmd.lower().endswith("python.exe")
        assert doc.getElementsByTagName("WakeToRun")[0].firstChild.data == "true"
    assert "<Friday/>" in cd.task_xml("Weekly") and "<Duration>P1D</Duration>" in cd.task_xml("Daily")   # every hour, round the clock


# ---------------------------------------------------------------- health

def test_pop_ups_come_once_per_problem(ws):
    checks = [health.check("Disk", "red", "1 GB free"), health.check("Job cards", "green", "fine")]
    alerts = [{"level": "yellow", "title": "y"}, {"level": "red", "title": "Policy page changed", "detail": "d"}]
    shown, popped = health.popups(checks, {}, alerts)
    assert [t for t, _ in shown] == ["Popcorn Buddies: Policy page changed", "Popcorn Buddies: Disk is red"]
    shown, popped = health.popups(checks, popped, alerts)
    assert shown == []                                    # still red, already told
    shown, popped = health.popups([health.check("Disk", "green", "ok")], popped, alerts)
    shown, _ = health.popups(checks, popped, alerts)
    assert [t for t, _ in shown] == ["Popcorn Buddies: Disk is red"]   # red again later: told again


def test_overall_ignores_off_and_takes_the_worst():
    assert health.overall([health.check("a", "off", ""), health.check("b", "green", "")]) == "green"
    assert health.overall([health.check("a", "amber", ""), health.check("b", "red", "")]) == "red"


def test_health_run_writes_the_file_and_pops_up(ws, monkeypatch):
    pl.alert("red", "library", "YouTube changed a policy page", "details")
    tasks = {n: {"installed": False, "status": "", "next": ""} for n in cd.TASKS}
    shown = []
    out = health.run(now=at("10:00"), notify_fn=lambda t, x: shown.append(t), tasks=tasks, free=2e9)
    names = {c["name"]: c["level"] for c in out["checks"]}
    assert names["Scheduler"] == "off" and names["Uploads"] == "off" and names["Disk"] == "red"
    assert out["overall"] == "red" and len(shown) == 2
    assert json.loads((ws / "ops" / "state" / "health.json").read_text(encoding="utf-8"))["overall"] == "red"
    health.run(now=at("11:00"), notify_fn=lambda t, x: shown.append(t), tasks=tasks, free=2e9)
    assert len(shown) == 2


def test_a_given_up_upload_is_red(ws, monkeypatch):
    cd.run_path("daily", "2026-11-17").parent.mkdir(parents=True)
    cd.run_path("daily", "2026-11-17").write_text(json.dumps(
        {"stages": {"upload": {"status": "failed", "tries": 3, "detail": "quota"}}}), encoding="utf-8")
    assert health.check_run(at("15:00"), True)["level"] == "red"


# ---------------------------------------------------------------- renderer

def test_the_renderer_records_and_sends_back(ws, monkeypatch):
    import renderer
    monkeypatch.setattr(renderer, "ROOT", ws)
    monkeypatch.setattr(pl, "merge", lambda *a, **k: [])
    card = make_card("Alien", status="clip_ready")
    card["content"].update(title="A title")
    card["checks"]["facts"] = {"passed": True}
    pl.save(card)
    (ws / "out").mkdir(exist_ok=True)

    def make(cid):
        (ws / "out" / f"{cid}.mp4").write_bytes(b"0" * 1000)
        return 0, "ok"

    monkeypatch.setattr(pl, "missing_for", lambda c, s: [])
    out = renderer.render(card["id"], make=make, check=lambda cid: {"passed": True, "errors": [], "warnings": []})
    assert out["result"] == "rendered" and pl.load(card["id"])["status"] == "rendered"
    other = make_card("Brazil", status="clip_ready", slot="2")
    bad = {"passed": False, "errors": ["title is too similar to an earlier title"], "warnings": []}
    out = renderer.render(other["id"], make=make, check=lambda cid: bad)
    c = pl.load(other["id"])
    assert out["result"] == "fix" and c["status"] == "drafted" and c["rescue"]["gate"] == "preflight"


def test_a_started_day_is_finished_in_the_same_run(ws, monkeypatch):
    """Sent back at the final look, fixed and rendered again, then passed: all in one run, not the next hour."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: True)      # the clip check has its own test
    card = make_card("Jaws", status="clip_ready")
    looks = []

    def runner(args, timeout):
        line = " ".join(args)
        c = pl.load(card["id"])
        if line.startswith("renderer.py") and c["status"] == "clip_ready":
            c["status"] = "rendered"
            pl.log(c, "renderer", "advance", to="rendered")
        elif "checker.qc" in line and c["status"] == "rendered":
            looks.append(1)
            c["status"] = "clip_ready" if len(looks) == 1 else "qc_passed"
            pl.log(c, "checker", "advance", to=c["status"])
        pl.save(c)
        return 0, "fine"
    cd.run("daily", now=at("06:05"), runner=runner, health_check=False)
    assert pl.load(card["id"])["status"] == "qc_passed" and len(looks) == 2


def test_a_cut_the_checker_has_not_passed_is_not_rendered(ws, monkeypatch):
    """Wrong clips once went clip_ready -> rendered unchecked: render now waits for the clip check."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: False)
    make_card("Jaws", status="clip_ready")
    fake = Fake()
    cd.run("daily", now=at("06:05"), runner=fake, health_check=False)
    assert not any(c.startswith("renderer.py") for c in fake.calls)
    assert any("ai.py checker.clip" in c for c in fake.calls)


def test_the_afternoon_upload_never_waits_for_the_production_loop(ws, monkeypatch):
    """2026-11-17: a run that started at 12:00 looped production into the night and the 14:30 upload never ran.
    Now the clock is read at every stage and the loop steps aside for a due timed stage."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: True)
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    card = make_card("Jaws", status="clip_ready")
    times = iter(["12:00"] * 17 + ["14:35"] * 400)          # the clock passes 14:30 during the first round
    clock_now = {"t": at("12:00")}
    order = []

    def runner(args, timeout):
        line = " ".join(args)
        order.append(line.split()[0] + (" " + args[1] if len(args) > 1 else ""))
        c = pl.load(card["id"])
        if "checker.qc" in line:                               # the video moves each round but never finishes
            pl.log(c, "checker", "sent back again")
            pl.save(c)
        clock_now["t"] = at(next(times))
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    st = json.loads(cd.run_path("daily", "2026-11-17").read_text(encoding="utf-8"))["stages"]
    up = order.index("publisher.py publish")
    assert up < len(order) - 1 and st["upload"]["status"] == "ok"
    assert order.index("ai.py checker.qc") < up                 # after the first round, not after the whole loop


def test_a_finished_video_uploads_between_production_steps_not_after_the_pass(ws, monkeypatch):
    """2026-11-18: Kiss Kiss Bang Bang had passed its final look when a run started (the run before it was
    stopped), and waited about an hour for that run's first production pass to end before its upload ran.
    The cover and a due upload are now looked at between production steps: at the first one, then at most every
    TAIL_EVERY_SECONDS (each look merges the queue, and an upload still pending would repeat at every step)."""
    from datetime import timedelta
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: True)
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    monkeypatch.setattr(pl, "merge", lambda *a, **k: [])
    monkeypatch.setattr(cd, "_urgent_uploads", lambda now=None: True)   # goes public within hours: due at 06:05
    monkeypatch.setattr(cd, "_pending_uploads", lambda: True)           # and the upload never clears it
    make_card("Kiss", status="qc_passed")
    make_card("Brazil", status="drafted", slot="2")
    clock_now = {"t": at("06:05")}
    order, stamps = [], []

    def runner(args, timeout):
        line = " ".join(args[:2])
        order.append(line)
        stamps.append(clock_now["t"])
        clock_now["t"] += timedelta(minutes=4)                   # every step takes four minutes
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    first_pass = order[:order.index("ai.py checker.qc")]
    ups = [stamps[i] for i, line in enumerate(first_pass) if line == "publisher.py publish"]
    assert first_pass.index("publisher.py publish") < first_pass.index("ai.py maker.write")   # before the first step
    assert len(ups) >= 2                                                       # and again during the pass
    assert all(b - a >= timedelta(seconds=cd.TAIL_EVERY_SECONDS) for a, b in zip(ups, ups[1:]))   # not every step


def test_a_stuck_round_still_ends_the_loop_when_only_the_cover_changed_something(ws, monkeypatch):
    """What the cover does between steps is not production moving: a round in which no step moved a video ends
    the loop, or a stuck day would go round twelve times."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "TAIL_EVERY_SECONDS", 0)               # the cover runs before every step
    other = make_card("Brazil", status="qc_passed", slot="2")

    def busy_cover(day):
        c = pl.load(other["id"])
        pl.log(c, "conductor", "looked at")                        # a change on a card, every time
        pl.save(c)
        return []
    monkeypatch.setattr(cd, "pull_forward", busy_cover)
    make_card("Alien", status="drafted")
    fake = Fake()
    cd.run("daily", now=at("06:05"), runner=fake, health_check=False)
    assert sum(c.startswith("ai.py maker.write") for c in fake.calls) == 2         # the first pass + one round


def test_a_run_ends_itself_before_the_task_limit_kills_it(ws, monkeypatch):
    """2026-11-17: Windows killed a run at its 10-hour limit and a Maker step ran on with nobody to read it.
    Near its own limit a run starts nothing new; the next hourly run picks the work up."""
    from datetime import timedelta
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    clock_now = {"t": at("06:00")}
    ran = []

    def runner(args, timeout):
        ran.append(args[0])
        clock_now["t"] += timedelta(hours=2)                  # every stage takes two hours
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    st = json.loads(cd.run_path("daily", "2026-11-17").read_text(encoding="utf-8"))["stages"]
    assert len(ran) == 5                                      # 06:00 + 5 x 2 h: past 9.5 h, nothing more starts
    assert any(v.get("detail", "").startswith("the next hourly run starts it") for v in st.values())


def test_a_finished_later_video_fills_todays_unready_slot(ws):
    """Six a day means six, first come first scheduled (the owner's rule): Raiders sat finished on 11-21 while 11-18
    had videos still in the making. A finished video of tomorrow moves up too."""
    now = datetime.fromisoformat("2026-11-18T08:50:00+00:00")                            # 14:20 IST
    stuck = make_card("Kiss Kiss Bang Bang", status="fact_checked", date="2026-11-18", slot="6")   # 17:00 ET
    hot = make_card("Heartland", status="fact_checked", date="2026-11-18", slot="5", hot=True)
    gone = make_card("Goonies", status="drafted", date="2026-11-18", slot="1")          # 02:00 ET: already past
    soon = make_card("Iron Man 3", status="qc_passed", date="2026-11-19", slot="6")      # tomorrow's, finished
    early = make_card("Raiders", status="qc_passed", date="2026-11-21", slot="8")
    behind = make_card("Just Friends", status="drafted", date="2026-11-18", slot="7")      # furthest from ready
    later = make_card("Spy", status="qc_passed", date="2026-11-22", slot="8")
    make_card("X-Men", status="qc_passed", date="2026-11-18", slot="8")                  # the day is full:
    make_card("The Goonies", status="scheduled", date="2026-11-18", slot="3")            # six in six slots
    moved = cd.pull_forward("2026-11-18", now=now)
    behind, later = pl.load(behind["id"]), pl.load(later["id"])
    assert behind["content"]["date"] == "2026-11-19"                     # the drafted one gives way first
    assert later["content"]["date"] == "2026-11-22"                      # today is full now
    stuck, hot, gone, soon, early = (pl.load(c["id"]) for c in (stuck, hot, gone, soon, early))
    assert (soon["content"]["date"], soon["content"]["slot"]) == ("2026-11-18", "7")   # the earliest finished first
    assert (early["content"]["date"], early["content"]["slot"]) == ("2026-11-18", "6")
    assert (stuck["content"]["date"], stuck["content"]["slot"]) == ("2026-11-21", "8")
    assert hot["content"]["date"] == "2026-11-18" and gone["content"]["slot"] == "1"   # a trend keeps its day
    assert early["status"] == "qc_passed"
    assert moved == [f"{soon['id']} moves up to 2026-11-18 slot 7; {behind['id']} takes 2026-11-19 slot 6",
                     f"{early['id']} moves up to 2026-11-18 slot 6; {stuck['id']} takes 2026-11-21 slot 8"]
    assert cd.pull_forward("2026-11-18", now=now) == []                                  # nothing left to move


def test_a_finished_later_video_fills_an_empty_slot_of_today(ws):
    """Just Friends was dropped on 2026-11-18 and its 20:00 ET slot stood empty while Raiders sat finished on 11-21."""
    now = datetime.fromisoformat("2026-11-18T08:50:00+00:00")                            # 14:20 IST
    for movie, slot in (("A", "3"), ("B", "4"), ("C", "5"), ("D", "6"), ("E", "8")):
        make_card(movie, status="qc_passed", date="2026-11-18", slot=slot)
    early = make_card("Raiders", status="qc_passed", date="2026-11-21", slot="8")
    moved = cd.pull_forward("2026-11-18", now=now)
    early = pl.load(early["id"])
    assert (early["content"]["date"], early["content"]["slot"]) == ("2026-11-18", "7")    # US evening first
    assert moved == [f"{early['id']} moves up to 2026-11-18's empty slot 7"]


def test_a_video_is_worked_on_until_its_slot_not_until_midnight_in_india(ws):
    """2026-11-18: X-Men, sent back for a better opening, is the US day's 23:00 ET video (09:30 the next morning in
    India). At midnight India time its date had passed, so every step would have dropped it with nine hours to go."""
    late = make_card("X-Men", status="fact_checked", date="2026-11-18", slot="8")
    spare = make_card("Spy", status="fact_checked", date="2026-11-18", spare=True)
    before = datetime.fromisoformat("2026-11-19T03:00:00+00:00")                 # 08:30 IST: the slot is ahead
    after = datetime.fromisoformat("2026-11-19T04:30:00+00:00")                  # 10:00 IST: it has gone
    assert pl.in_play(late, "2026-11-19", now=before) and not pl.in_play(late, "2026-11-19", now=after)
    assert pl.in_play(spare, "2026-11-19", now=before)          # a spare until its US day's last slot: it may cover it
    assert not pl.in_play(spare, "2026-11-19", now=after)
    assert pl.in_play(late, "2026-11-18", now=after)                             # on its own day it always is
    assert cd.slot_time("2026-11-18", "8") == datetime.fromisoformat("2026-11-19T04:00:00+00:00")


def test_a_run_that_works_past_midnight_still_uploads(ws, monkeypatch):
    """2026-11-18: a run's clock read 00:20 as earlier than the 14:30 upload, so a video that passed its final look
    after midnight would have missed its 03:30-09:30 India slot. The run's own day now reads 24:20."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: True)
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    card = make_card("Raiders", status="clip_ready", date="2026-11-18", slot="7")
    clock_now = {"t": at("23:40", "2026-11-18")}
    order = []

    def runner(args, timeout):
        line = " ".join(args)
        order.append(line)
        c = pl.load(card["id"])
        if line.startswith("renderer.py") and c["status"] == "clip_ready":
            c["status"] = "rendered"
            pl.log(c, "renderer", "advance", to="rendered")
        elif "checker.qc" in line and c["status"] == "rendered":
            c["status"] = "qc_passed"
            pl.log(c, "checker", "advance", to="qc_passed")
        pl.save(c)
        clock_now["t"] = at("00:20", "2026-11-19")                # the first stage takes the run past midnight
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    assert pl.load(card["id"])["status"] == "qc_passed"
    assert any(line.startswith("publisher.py publish") for line in order)
    assert cd._hhmm(at("01:05", "2026-11-19"), at("23:40", "2026-11-18")) == "25:05"


def test_a_finished_spare_covers_a_dropped_or_late_video_and_carries_over(ws):
    """Six a day, whatever happens to one video (2026-11-18): every round a finished spare takes a slot whose video
    was dropped, or one whose video is still not finished two hours before it goes public; an unused finished
    spare carries over to the next day instead of being thrown away."""
    now = datetime.fromisoformat("2026-11-18T23:20:00+00:00")                 # 04:50 IST on 11-19: the night run
    late = make_card("Raiders", status="clip_ready", date="2026-11-18", slot="7")       # 20:00 ET: 1 h 40 min ahead
    fine = make_card("X-Men", status="fact_checked", date="2026-11-18", slot="8")       # 23:00 ET: 4 h 40 min ahead
    for movie, slot in (("A", "1"), ("B", "2"), ("C", "3"), ("D", "6"), ("E", "7")):
        make_card(movie, status="qc_passed", date="2026-11-19", slot=slot)               # 11-19's slot 8 is empty
    kept = make_card("Spy", status="qc_passed", date="2026-11-17", spare=True)           # finished, left over
    wip = make_card("Dumb and Dumber", status="fact_checked", date="2026-11-17", spare=True)
    fresh = make_card("Hellboy", status="qc_passed", date="2026-11-18", spare=True)
    moved = cd.cover("2026-11-18", "2026-11-19", now=now)
    late, fine, kept, wip, fresh = (pl.load(c["id"]) for c in (late, fine, kept, wip, fresh))
    assert late["spare"] and late["content"]["slot"] == "" and late["status"] == "clip_ready"   # still being made
    assert fine["content"]["slot"] == "8" and not fine["spare"]                          # not late yet: untouched
    placed = {(c["content"]["date"], c["content"]["slot"]) for c in (kept, fresh) if not c["spare"]}
    assert placed == {("2026-11-18", "7"), ("2026-11-19", "8")}
    assert wip["content"]["date"] == "2026-11-17" and wip["spare"]                       # unfinished: not carried
    assert any("carries over" in m for m in moved)
    assert cd.cover("2026-11-18", "2026-11-19", now=now) == []                            # nothing left to move


def test_a_video_going_public_soon_uploads_before_the_afternoon(ws, monkeypatch):
    """A US day's last slots go public at 03:30-09:30 India time, before the 14:30 upload: a video finished for one
    of them uploads at once. One for tomorrow afternoon still waits for the 14:30 batch."""
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    pl.QUEUE.parent.mkdir(parents=True, exist_ok=True)
    start = at("05:40")                                                       # 00:10 UTC
    pl.QUEUE.write_text("id,status,publish_at_utc\nlater,approved,2026-11-18T07:00:00Z\n", encoding="utf-8")
    assert not cd._urgent_uploads(start)                                      # 31 h ahead: the batch is soon enough
    fake = Fake()
    cd.run("daily", now=start, runner=fake, health_check=False)
    assert not any(c.startswith("publisher.py publish") for c in fake.calls)
    pl.QUEUE.write_text("id,status,publish_at_utc\nsoon,approved,2026-11-17T04:00:00Z\n", encoding="utf-8")
    assert cd._urgent_uploads(start)                                          # 09:30 IST: four hours ahead
    fake = Fake()
    cd.run("daily", now=at("05:50"), runner=fake, health_check=False)
    assert any(c.startswith("publisher.py publish") for c in fake.calls)


def test_one_video_failing_a_step_never_stops_that_step_for_the_others(ws):
    """2026-11-18: one render timed out, and the render stage gave up for the rest of the day with it, so no other
    video could be rendered. A per-card stage sets aside only the video that keeps failing."""
    bad = make_card("Alien", status="drafted")
    fake = Fake(fail=(bad["id"],))
    for h in ("08:35", "09:35", "10:35", "11:35"):
        cd.run("daily", now=at(h), runner=fake, health_check=False)
    good = make_card("Brazil", status="drafted", slot="2")
    cd.run("daily", now=at("12:35"), runner=fake, health_check=False)
    assert f"fact_report.py build {good['id']}" in fake.calls
    assert fake.calls.count(f"fact_report.py build {bad['id']}") == 3          # its own three tries, then aside
    check = health.check_run(at("12:40"), True)
    assert check["level"] == "amber" and "gave up" not in check["detail"] and bad["id"] in check["detail"]


def test_the_live_check_runs_every_round_once_something_is_uploaded(ws):
    fake = Fake()
    cd.run("daily", now=at("08:35"), runner=fake, health_check=False)
    assert "metrics_pull.py live" not in fake.calls                            # nothing uploaded yet
    card = make_card("Alien", status="scheduled")
    card["upload"] = {"video_id": "vid00000001", "publish_at_utc": "2026-11-18T07:00:00Z"}
    pl.save(card)
    make_card("Brazil", status="drafted", slot="2")
    cd.run("daily", now=at("09:35"), runner=fake, health_check=False)
    assert fake.calls.count("metrics_pull.py live") >= 2                       # each round, and the tail once more


def _six_a_day(monkeypatch):
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-01-01", "per_day": 6}])
    return [str(s) for s in sorted(planner.slots_for(6))]                    # 1, 2, 3, 6, 7, 8: 02:00 ... 23:00 ET


def test_the_days_goal_says_where_every_slots_video_is(ws, monkeypatch):
    """The owner's "6 videos every day" (2026-11-18): the control room's goal bar and the health check read one
    state per slot, in the order the videos go public."""
    s1, s2, s3, s6, s7, _ = _six_a_day(monkeypatch)
    now = datetime.fromisoformat("2026-11-18T20:00:00+00:00")                 # 15:00 ET, 01:30 IST
    on = dict(date="2026-11-18")
    make_card("Alien", status="published", slot=s1, **on)                     # 02:00 ET: public
    make_card("Brazil", status="scheduled", slot=s2, **on)                    # 05:00 ET: scheduled, time passed
    make_card("Casablanca", status="clip_ready", slot=s3, **on)               # 08:00 ET: passed, not on YouTube
    make_card("Dune", status="rendered", slot=s6, **on)                       # 17:00 ET: 2 h away, still made
    make_card("Eraserhead", status="qc_passed", slot=s7, **on)                # 20:00 ET: finished, uploads next
    spare = make_card("Gattaca", status="qc_passed", spare=True, **on)        # 23:00 ET has no video at all
    g = pl.day_goal("2026-11-18", now=now)
    assert g["target"] == 6 and g["on_youtube"] == 2 and not g["met"]
    assert [s["state"] for s in g["slots"]] == ["live", "live", "missed", "late", "ready", "empty"]
    assert g["slots"][-1]["at"] == "2026-11-19T04:00:00Z" and g["slots"][-1]["id"] == ""
    assert g["spares"] == [{"id": spare["id"], "movie": "Gattaca", "step": "qc_passed", "ready": True}]
    make_card("Fargo", status="scheduled", slot=s1, date="2026-11-19")
    tomorrow = pl.day_goal("2026-11-19", now=now)
    assert [s["state"] for s in tomorrow["slots"]] == ["scheduled"] + ["empty"] * 5


def test_the_uploads_check_reads_the_days_goal(ws, monkeypatch):
    """Health said "2 days banked, the aim is 3-7" every day of the one-day-ahead system: it now says how many of
    today's videos are on YouTube, warns about a late one and turns red when a slot went out empty."""
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    s1, s2, s3, s6, s7, s8 = _six_a_day(monkeypatch)
    for movie, slot in (("Alien", s1), ("Brazil", s2), ("Casablanca", s3), ("Dune", s6), ("Eraserhead", s7)):
        make_card(movie, status="scheduled", date="2026-11-17", slot=slot)
    last = make_card("Fargo", status="clip_ready", date="2026-11-17", slot=s8)             # 23:00 ET
    noon = at("22:30")                                                                     # 12:00 ET on 11-17
    check = health.check_uploads(noon)
    assert check["level"] == "amber" and "5 of 6 on YouTube" in check["detail"]
    check = health.check_uploads(at("07:30", "2026-11-18"))                                # 21:00 ET: 2 h to go
    assert check["level"] == "amber" and "Late" in check["detail"] and "Fargo" in check["detail"]
    assert health.check_uploads(at("09:45", "2026-11-18"))["level"] == "red"              # 23:15 ET: it went empty
    card = pl.load(last["id"])
    card["status"] = "scheduled"
    pl.save(card)
    check = health.check_uploads(noon)
    assert check["level"] == "green" and "6 of 6 on YouTube" in check["detail"]


def test_the_control_room_shows_a_video_live_once_its_time_has_passed(ws):
    """The Pattinson video went public at 05:40 India time and the page said Scheduled all day (2026-11-18)."""
    import dashboard
    card = make_card("Bond", status="scheduled", date="2026-11-17", slot="8")
    card["upload"] = {"video_id": "uuIMVSSVXhg", "publish_at_utc": "2026-11-18T00:10:00Z"}
    before, after = (datetime.fromisoformat(f"2026-11-18T00:{m}:00+00:00") for m in ("00", "20"))
    assert dashboard.shown_status(card, before) == "scheduled"
    assert dashboard.shown_status(card, after) == "published"
    card["upload"]["problem"] = "no longer on YouTube (deleted or blocked)"
    assert dashboard.shown_status(card, after) == "scheduled"                  # a problem is never shown as live


def test_the_ai_steps_run_three_workers_and_the_renders_two(ws, monkeypatch):
    """The owner's call, 2026-11-18: the same Maker and Checker on three videos at once (renders two at once, they
    are heavy on the PC). A one-off task such as the pick review still runs once."""
    import threading
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "_clip_checked", lambda card: True)
    monkeypatch.setitem(pl.CFG, "workers", dict(cd.WORKERS))
    monkeypatch.setattr(cd, "free_memory_gb", lambda: 16.0)
    for i in range(3):
        make_card(f"Film {i}", status="clip_ready", slot=str(i + 1))
    busy, peak, lock = [0], [0], threading.Lock()

    class Slow(Fake):
        def __call__(self, args, timeout):
            with lock:
                busy[0] += 1
                peak[0] = max(peak[0], busy[0]) if "renderer.py" in " ".join(args) else peak[0]
            time.sleep(0.2 if "renderer.py" in " ".join(args) else 0)
            try:
                return super().__call__(args, timeout)
            finally:
                with lock:
                    busy[0] -= 1

    fake = Slow()
    cd.run("daily", now=at("06:05"), runner=fake, health_check=False)
    writes = [c for c in fake.calls if c.startswith("ai.py maker.write")]
    assert writes and len(writes) % 3 == 0                            # three workers each round
    assert len([c for c in fake.calls if "maker.pick_review" in c]) == 1
    renders = [c for c in fake.calls if c.startswith("renderer.py")]
    assert len(renders) == 3 and peak[0] == 2                         # all three, two at a time
    done = json.loads((ws / "ops" / "state" / "card_stages.json").read_text(encoding="utf-8"))["render"]
    assert len(done) == 3


def test_short_of_memory_the_workers_go_one_at_a_time(monkeypatch):
    monkeypatch.setitem(pl.CFG, "workers", dict(cd.WORKERS))
    clip_pick = next(s for s in cd.DAILY if s.name == "clip_pick")
    review = next(s for s in cd.DAILY if s.name == "pick_review")
    render = next(s for s in cd.DAILY if s.name == "render")
    monkeypatch.setattr(cd, "free_memory_gb", lambda: 12.0)
    assert (cd.workers(clip_pick), cd.workers(review), cd.workers(render)) == (3, 1, 2)
    monkeypatch.setattr(cd, "free_memory_gb", lambda: 2.5)
    assert (cd.workers(clip_pick), cd.workers(render)) == (1, 1)


def test_new_picks_get_their_clips_before_writing_and_no_second_search(ws, monkeypatch):
    """Clips first (2026-11-18): a new pick's clips are found while it is still an idea; after writing and the
    fact check, the clip step does not search again unless a pick missed with them."""
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    new = make_card("New Film", status="idea", slot="1")
    fake = Fake()
    cd.run("daily", now=at("06:05"), runner=fake, health_check=False)
    assert f"clip_finder.py find {new['id']}" in fake.calls
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2999-01-01T00:00:00Z")
    old = make_card("Old Film", status="idea", slot="2")
    fake = Fake()
    cd.run("daily", now=at("07:05"), runner=fake, health_check=False)
    assert f"clip_finder.py find {old['id']}" not in fake.calls                # an older pick: written first
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = pl.load(new["id"])
    card["status"] = "fact_checked"
    pl.save(card)
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"found_at": pl.now(), "candidates": [{"id": "v1"}]}),
                                            encoding="utf-8")
    assert cd.fresh_clips(card)
    card["history"].append({"at": "2999-01-01T00:00:00Z", "by": "maker", "event": "no clip"})
    assert not cd.fresh_clips(card)                                            # a miss: search again, wider



# ---------------------------------------------------------------- the review's fixes (2026-11-18)

def test_the_cover_works_on_the_us_day_not_the_india_date(ws, monkeypatch):
    """At 05:30 India time the US day before still has its 20:00 and 23:00 ET slots ahead."""
    from datetime import date
    monkeypatch.setattr(pl, "us_today", lambda: date(2026, 12, 1))
    for slot in ("1", "2", "3", "6", "7"):
        make_card(f"Film {slot}", status="qc_passed", date="2026-12-01", slot=slot)
    spare = make_card("Spare", status="qc_passed", date="2026-12-01", spare=True)
    st = {"status": "not yet", "tries": 0}
    cover = next(s for s in cd.DAILY if s.name == "cover")
    cd._in_process(cover, st, "2026-12-02", "2026-12-03")           # the India date is already the next day
    assert st["status"] == "ok", st
    assert pl.load(spare["id"])["content"]["slot"] == "8"            # the US day's empty 23:00 ET slot is covered


def test_a_dropped_videos_slot_is_refilled_by_a_spare_or_a_new_pick(ws, monkeypatch):
    import planner
    for slot in ("1", "2", "3", "6", "7"):
        make_card(f"Film {slot}", status="fact_checked", date="2026-12-01", slot=slot)
    spare = make_card("Spare", status="fact_checked", date="2026-12-01", spare=True)
    moved = cd.refill("2026-12-01")
    assert pl.load(spare["id"])["content"]["slot"] == "8" and "takes 2026-12-01's free slot 8" in moved[0]
    made = []
    monkeypatch.setattr(planner, "plan", lambda day, per_day=None, spares=None, only_slots=None:
                        (made.append((day, only_slots)) or ([], [])))
    gone = pl.load(spare["id"])
    pl.reject(gone, "checker", "dropped")
    pl.save(gone)
    cd.refill("2026-12-01")
    assert made == [("2026-12-01", [8])]                              # no spare left: a new pick is started


def test_a_refill_plans_only_the_slots_there_is_still_time_for(ws, monkeypatch):
    """Review: with slot 8 free 17 h ahead and slot 1 free but already past, refill started two picks, and the one
    for the dead slot went first."""
    import planner
    for slot in ("2", "3", "6", "7"):
        make_card(f"Film {slot}", status="fact_checked", date="2026-12-01", slot=slot)
    made = []
    monkeypatch.setattr(planner, "plan", lambda day, per_day=None, spares=None, only_slots=None:
                        (made.append(only_slots) or ([], [])))
    cd.refill("2026-12-01", now=datetime.fromisoformat("2026-12-01T11:00:00+00:00"))   # 06:00 ET: slot 1 is gone
    assert made == [[8]]


def test_a_slot_move_never_hides_a_fix_the_maker_owes(ws):
    """Review N1: refill promoted 33_dumb 43 s after the final look sent it back; the fix was skipped and the same
    render was judged again."""
    card = make_card("Dumb and Dumber", status="clip_ready", fix_wait=True, spare=True)
    pl.edit(card, {"spare": False, "slot": "8"}, "planner", note="promoted: its slot was free")
    pl.save(card)
    assert cd.waiting_for_fix(pl.load(card["id"]))
    c = pl.load(card["id"])
    pl.log(c, "maker", "fixed", "a new opening")
    pl.save(c)
    assert not cd.waiting_for_fix(pl.load(card["id"]))


def test_a_video_that_missed_its_slot_becomes_a_spare_and_goes_last(ws):
    """Review N3: an unfinished video whose slot went by stayed first in line all day, and once finished it was
    approved for a time in the past, which the uploader refused on every run."""
    now = datetime.fromisoformat("2026-12-01T12:00:00+00:00")                   # 07:00 ET
    gone = make_card("Missed", status="clip_ready", date="2026-12-01", slot="1")   # 02:00 ET
    ahead = make_card("Ahead", status="clip_ready", date="2026-12-01", slot="7")   # 20:00 ET
    aired = make_card("Aired", status="scheduled", date="2026-12-01", slot="2")    # on YouTube: left alone
    moved = cd.expire("2026-12-01", now=now)
    c = pl.load(gone["id"])
    assert c.get("spare") and c["content"]["slot"] == "" and c["content"]["date"] == "2026-12-01"
    assert moved == [f"{gone['id']} missed 2026-12-01 slot 1: now a spare"]
    assert not pl.load(ahead["id"]).get("spare") and pl.load(aired["id"])["content"]["slot"] == "2"


def test_a_past_slot_is_worked_last_and_never_approved_for_upload(ws):
    from datetime import timedelta, timezone
    now = datetime.now(timezone.utc)
    past = make_card("Past", status="clip_ready", date=(now - timedelta(days=1)).date().isoformat(), slot="1")
    soon = make_card("Soon", status="clip_ready", date=(now + timedelta(days=1)).date().isoformat(), slot="8")
    assert sorted([past, soon], key=pl.urgency)[0]["id"] == soon["id"]
    card = pl.load(past["id"])
    assert not pl.within_horizon(card, now=now)                                  # its time is gone
    assert not pl.within_horizon(card, now=pl.slot_utc(card["content"]["date"], "1") - timedelta(minutes=5))
    assert pl.within_horizon(card, now=pl.slot_utc(card["content"]["date"], "1") - timedelta(hours=2))


def test_production_runs_in_the_night_runs_too(ws, monkeypatch):
    """Review N2: every production step started at 05:30, so the runs from 00:30 to 04:30 India time, when a US
    day's last slots go public, only uploaded."""
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    make_card("Alien", status="drafted")
    fake = Fake()
    cd.run("daily", now=at("00:35"), runner=fake, health_check=False)
    assert any(c.startswith("ai.py maker.write") for c in fake.calls)
    assert f"fact_report.py build {pl.all_cards()[0]['id']}" in fake.calls
    assert not any(c.startswith("trend_miner.py") for c in fake.calls)          # the morning's finders still wait


def test_a_card_written_again_from_its_clips_is_not_searched_again(ws):
    card = make_card("Jaws", status="idea")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"found_at": "2026-11-18T10:00:00Z",
                                                        "candidates": [{"id": "v1"}]}), encoding="utf-8")
    assert not cd.rewritten_from_clips(card)
    card["history"].append({"at": "2026-11-18T11:00:00Z", "by": "maker", "event": "clips first rewrite"})
    assert cd.rewritten_from_clips(card)


def test_a_render_refused_for_its_cut_goes_back_to_the_clip_step(ws, monkeypatch):
    import renderer
    monkeypatch.setattr(renderer, "ROOT", ws)
    monkeypatch.setattr(pl, "merge", lambda *a, **k: [])
    card = make_card("Alien", status="clip_ready")
    out = renderer.render(card["id"], make=lambda cid: (1, "ValueError: 01: the clip box is empty at 0.0 s"),
                          check=lambda cid: {"passed": True, "errors": [], "warnings": []})
    c = pl.load(card["id"])
    assert out["result"] == "fix" and c["status"] == "fact_checked" and c["rescue"]["gate"] == "render"


def test_a_spare_is_never_promoted_into_a_slot_that_has_gone_by(ws):
    """Review D1: expire empties a missed slot, then promote put the spare back into it with no time check, and the
    next cover expired it again: a flip every round, each one resetting the video's tries."""
    import planner
    for slot in ("2", "3", "6", "7", "8"):
        make_card(f"Film {slot}", status="fact_checked", date="2026-12-01", slot=slot)
    spare = make_card("Spare", status="fact_checked", date="2026-12-01", spare=True)
    late = datetime.fromisoformat("2026-12-01T12:00:00+00:00")                  # 07:00 ET: slot 1 (02:00) is gone
    assert planner.promote("2026-12-01", now=late) == ([], [])
    assert pl.load(spare["id"]).get("spare")
    early = datetime.fromisoformat("2026-12-01T05:00:00+00:00")                 # 00:00 ET: slot 1 is 2 h ahead
    assert planner.promote("2026-12-01", now=early)[0] == [(spare["id"], 1)]


def test_spares_are_worked_after_every_video_whose_slot_is_ahead(ws):
    """Review D2: a spare ranked by its day's last slot came before the next US day's real videos."""
    from datetime import timedelta, timezone
    today = datetime.now(timezone.utc).date()
    spare = make_card("Spare", status="fact_checked", date=today.isoformat(), spare=True)
    tomorrow = make_card("Tomorrow", status="fact_checked", date=(today + timedelta(days=2)).isoformat(), slot="1")
    gone = make_card("Gone", status="fact_checked", date=(today - timedelta(days=1)).isoformat(), slot="1")
    order = [c["id"] for c in sorted([gone, spare, tomorrow], key=pl.urgency)]
    assert order == [tomorrow["id"], spare["id"], gone["id"]]


def test_a_video_is_made_a_spare_only_when_its_real_publish_time_is_too_close(ws, monkeypatch):
    """Review D3: the slot's clock time is not the publish time (each video has its own -25..+25 min): a video
    publishing at 19:22 that passed its final look at 19:05 was turned into a spare instead of uploaded."""
    from datetime import timedelta
    now = datetime.fromisoformat("2026-12-01T07:05:00+00:00")                   # 5 min after slot 1 (07:00 UTC)
    card = make_card("Jittered", status="qc_passed", date="2026-12-01", slot="1")
    monkeypatch.setattr(pl, "publish_time", lambda c: (now + timedelta(minutes=17)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert cd.expire("2026-12-01", now=now) == [] and not pl.load(card["id"]).get("spare")
    monkeypatch.setattr(pl, "publish_time", lambda c: (now + timedelta(minutes=8)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert cd.expire("2026-12-01", now=now) and pl.load(card["id"]).get("spare")


def test_a_night_run_plans_the_morning_when_its_time_comes(ws, monkeypatch):
    """Review D4: a run started at 02:30 worked on past 05:30 and never ran the morning's finders and plans: they
    waited until the run ended, up to nine hours."""
    from datetime import timedelta
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    monkeypatch.setattr(cd, "TAIL_EVERY_SECONDS", 0)
    card = make_card("Alien", status="drafted")
    clock_now = {"t": at("02:30")}
    order = []

    def runner(args, timeout):
        order.append(args[0])
        if args[0] == "fact_report.py":                            # the video moves every round, never finishes
            c = pl.load(card["id"])
            pl.log(c, "checker", "looked at")
            pl.save(c)
        clock_now["t"] += timedelta(minutes=20)
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    first_plan = order.index("planner.py")
    assert first_plan > order.index("fact_report.py")             # not in the 02:30 pass: it was not yet time
    assert "trend_miner.py" in order[:first_plan]                 # the morning's finders ran with it, mid-run


def test_a_run_that_crosses_midnight_in_india_ends_after_its_round(ws, monkeypatch):
    from datetime import timedelta
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    card = make_card("Alien", status="drafted")
    clock_now = {"t": at("23:10")}
    rounds = []

    def runner(args, timeout):
        if args[:2] == ["ai.py", "maker.write"]:                  # the video moves every round, never finishes
            rounds.append(clock_now["t"])
            c = pl.load(card["id"])
            pl.log(c, "maker", "looked at")
            pl.save(c)
        clock_now["t"] += timedelta(minutes=2)
        return 0, "fine"
    monkeypatch.setattr(cd, "now_ist", lambda: clock_now["t"])
    cd.run("daily", runner=runner, health_check=False)
    assert [t.strftime("%d %H:%M") for t in rounds] == ["17 23:36", "17 23:52"]   # the first pass and one round:
    # the next round would have begun after midnight, so the run ended and the next hourly run takes the 18th
