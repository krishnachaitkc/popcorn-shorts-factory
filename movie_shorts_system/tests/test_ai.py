# -*- coding: utf-8 -*-
"""AI roles, offline: a fake engine answers, the real scripts check and apply."""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai  # noqa: E402
import conductor as cd  # noqa: E402
import fact_report  # noqa: E402
import pipeline as pl  # noqa: E402

DAY = "2099-01-01"
SRC1 = "Jack Nicholson improvised the famous line during the door scene. The line was not in the script at all."
SRC2 = "Nicholson came up with the line on the spot while breaking the door. It was not in the script, editors said."


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"), ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"), ("UPLOAD_LOG", tmp_path / "uploads_log.csv"),
                       ("ALERTS", tmp_path / "ops" / "alerts.jsonl")):
        monkeypatch.setattr(pl, name, path)
    st = tmp_path / "ops" / "state"
    for name, path in (("SETTINGS", tmp_path / "roles" / "settings.json"), ("QUALIFIED", tmp_path / "roles" / "q.json"),
                       ("STATE_DIR", st), ("CALLS", st / "ai_calls.jsonl"), ("ATTEMPTS", st / "ai_tasks.json"),
                       ("FEED", tmp_path / "feed"), ("ASKS", tmp_path / "feed" / "asks"),
                       ("TRAP_RUN", st / "trap_test.json")):
        monkeypatch.setattr(ai, name, path)
    monkeypatch.setattr(cd, "RUNS", st / "runs")
    monkeypatch.setattr(fact_report, "FACTS", tmp_path / "pipeline" / "facts")
    monkeypatch.setattr(ai, "today_ist", lambda: "2026-11-16")
    monkeypatch.setitem(pl.CFG, "workers", {"ai": 1, "clips": 1, "render": 1})   # one at a time, unless a test
    monkeypatch.setitem(pl.CFG, "clips_first_from", "")              # the old order, unless a test is about it
    return tmp_path                                                         # is about workers side by side


def fake(answer, calls=None):
    def engine(prompt, schema, setting, tools, timeout):
        if calls is not None:
            calls.append({"prompt": prompt, "tools": tools, "setting": setting})
        return (answer(prompt) if callable(answer) else answer), 0.1
    return engine


FIELDS = {"year": "1980", "fact": "In The Shining (1980), Jack Nicholson improvised the line. It was not in the script.",
          "highlight": "improvised", "title": "Jack Nicholson Made Up This FAMOUS Line | The Shining (1980)",
          "comment": "Pure instinct, and it stuck.", "description": "The door scene took days.",
          "series": "unscripted", "fact_source_url": "https://a.example.com/x", "fact_source_2": "https://b.example.org/y",
          "top_emoji": "😱", "comment_emoji": "🪓"}


def idea_card(movie="The Shining"):
    card = pl.new(movie, "proven", {"kind": "lead", "ref": "https://x", "note": "a hit"}, "planner", year="1980",
                  date=DAY, slot="5")
    pl.save(card)
    return card


def drafted_card():
    card = idea_card()
    pl.edit(card, dict(FIELDS), "maker")
    pl.advance(card, "drafted", "maker")
    pl.save(card)
    folder = fact_report.FACTS / card["id"]
    folder.mkdir(parents=True)
    (folder / "source1.txt").write_text(SRC1, encoding="utf-8")
    (folder / "source2.txt").write_text(SRC2, encoding="utf-8")
    sts = fact_report.statements_of(card)
    report = {"id": card["id"], "built_at": pl.now(), "movie": "The Shining (1980)", "statements": sts,
              "text_hash": fact_report.text_hash(sts), "problems": [],
              "sources": [{"n": 1, "url": FIELDS["fact_source_url"], "file": "source1.txt", "site": "a.example.com"},
                          {"n": 2, "url": FIELDS["fact_source_2"], "file": "source2.txt", "site": "b.example.org"}]}
    (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (folder / "task.md").write_text("# Fact check task", encoding="utf-8")
    return pl.load(card["id"]), sts


def proof(sts, verdict="pass"):
    out = []
    for s in sts:
        if s["part"] in ("card", "title"):
            out.append({"id": s["id"], "verdict": "supported", "quotes": [
                {"source": 1, "text": "Jack Nicholson improvised the famous line during the door scene."},
                {"source": 2, "text": "It was not in the script, editors said."}]})
        else:
            out.append({"id": s["id"], "verdict": "opinion", "note": "a reaction"})
    return {"verdict": verdict, "reason": "", "fixable": True, "fix_hint": "", "statements": out}


def test_the_answer_format_is_checked():
    assert ai.validate({"verdict": "maybe", "statements": []}, ai.FACT_SCHEMA) == [
        "answer.verdict must be one of ['pass', 'fail']"]
    assert "answer.statements is missing" in ai.validate({"verdict": "pass"}, ai.FACT_SCHEMA)
    assert ai.validate({"verdict": "pass", "statements": [{"id": "S1", "verdict": "supported",
                                                           "quotes": [{"source": "1", "text": "x"}]}]},
                       ai.FACT_SCHEMA) == ["answer.statements[0].quotes[0].source should be integer"]


def test_only_a_qualified_model_may_make_or_check(ws):
    sonnet = {"engine": "claude", "model": "claude-sonnet-5-5", "effort": "high"}
    assert ai.qualified("checker", ai.DEFAULTS["checker"])
    assert not ai.qualified("checker", sonnet) and ai.qualified("commentator", sonnet)
    with pytest.raises(ai.AIError, match="qualification"):
        ai.set_role("checker", **sonnet)
    ai.set_role("commentator", **sonnet)                     # the Commentator switches at once
    assert ai.settings()["commentator"]["model"] == "claude-sonnet-5-5"
    with pytest.raises(ai.AIError, match="not qualified"):
        ai.call("maker", "maker.write", "p", ai.NOTE_SCHEMA, setting=sonnet, engine_fn=fake({}))


def test_a_bad_answer_is_refused_and_logged(ws):
    with pytest.raises(ai.AIError, match="does not fit"):
        ai.call("commentator", "commentator.brief", "p", ai.NOTE_SCHEMA, engine_fn=fake({"headline": "x"}))
    log = [json.loads(x) for x in ai.CALLS.read_text(encoding="utf-8").splitlines()]
    assert log[-1]["ok"] is False and log[-1]["task"] == "commentator.brief"


def test_the_checker_proves_and_the_script_applies(ws):
    card, sts = drafted_card()
    calls = []
    out = ai.checker_facts(engine_fn=fake(proof(sts), calls))
    assert out[0]["result"] == "passed" and pl.load(card["id"])["status"] == "fact_checked"
    assert calls[0]["tools"] == ["Read"] and "Do not write any file" in calls[0]["prompt"]
    assert ai.checker_facts(engine_fn=fake(proof(sts))) == []          # nothing left to check


def test_a_failed_check_goes_to_the_maker_and_back(ws):
    card, sts = drafted_card()
    answer = proof(sts, verdict="fail")
    answer["statements"][0] = {"id": sts[0]["id"], "verdict": "unsupported", "note": "says rehearsed"}
    answer["fix_hint"] = "say improvised"
    out = ai.checker_facts(engine_fn=fake(answer))
    card = pl.load(card["id"])
    assert out[0]["result"] == "fix" and cd.waiting_for_fix(card)
    calls = []
    fix = {"fields": {"comment": "Pure instinct, and Kubrick kept it."}, "note": "softened the take"}
    out = ai.maker_fix(engine_fn=fake(fix, calls))
    card = pl.load(card["id"])
    assert out[0]["result"] == "fixed" and card["content"]["comment"] == "Pure instinct, and Kubrick kept it."
    assert not cd.waiting_for_fix(card) and "fix round 1" in calls[0]["prompt"]


def test_a_replaced_source_is_read_again_before_the_check(ws, monkeypatch):
    card, sts = drafted_card()
    rebuilt = []

    def rebuild(cid):
        rebuilt.append(cid)
        c = pl.load(cid)
        folder = fact_report.FACTS / cid
        report = {"id": cid, "built_at": pl.now(), "movie": "The Shining (1980)", "statements": sts,
                  "text_hash": fact_report.text_hash(sts), "problems": [],
                  "sources": [{"n": 1, "url": FIELDS["fact_source_url"], "file": "source1.txt", "site": "a.example.com"},
                              {"n": 2, "url": c["content"]["fact_source_2"], "file": "source2.txt", "site": "b.example.org"}]}
        (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (folder / "task.md").write_text("# Fact check task", encoding="utf-8")
        return report

    monkeypatch.setattr(fact_report, "build", rebuild)
    updated = pl.load(card["id"])
    pl.edit(updated, {"fact_source_2": "https://c.example.net/another-source"}, "maker")
    pl.save(updated)
    out = ai.checker_facts(engine_fn=fake(proof(sts)))
    assert rebuilt == [card["id"]]                       # the old report's source problem is not reused
    assert out[0]["result"] == "passed" and pl.load(card["id"])["status"] == "fact_checked"


def test_the_maker_writes_and_ai_wording_is_refused(ws):
    card = idea_card()
    bad = {**FIELDS, "scene": "door", "comment": "This AI-generated take is fun."}
    out = ai.maker_write(engine_fn=fake(bad))
    assert out[0]["result"] == "error" and "AI wording" in out[0]["why"]
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "drafted" and c["status"] == "drafted" and "scene: Jack breaks" in c["content"]["notes"]


def test_a_model_that_keeps_failing_stops_after_two_tries(ws):
    idea_card()
    calls = []
    for _ in range(3):
        ai.maker_write(engine_fn=fake({"year": "x"}, calls))
    assert len(calls) == 2
    assert json.loads(pl.ALERTS.read_text(encoding="utf-8").splitlines()[-1])["level"] == "yellow"


def test_the_commentator_writes_once_a_day_and_answers(ws, monkeypatch):
    monkeypatch.setattr(ai, "digest", lambda: {"days_banked": 0})
    note = {"headline": "Quiet morning", "text": "Nothing to do.", "pictures": ["lineup", "health"]}
    assert ai.commentator("brief", engine_fn=fake(note))[0]["result"] == "written"
    assert "already written" in ai.commentator("brief", engine_fn=fake(note))[0]["result"]
    assert ai.read_feed("2026-11-16")[0]["pictures"] == ["lineup", "health"]
    calls = []
    rec = ai.ask("any updates?", qid="q1", engine_fn=fake({"answer": "All calm.", "pictures": []}, calls))
    assert rec["status"] == "answered" and calls[0]["tools"] == ["Read", "Grep", "Glob"]
    assert json.loads((ai.ASKS / "q1.json").read_text(encoding="utf-8"))["answer"] == "All calm."


def test_the_commentator_can_live_in_openbot(ws, monkeypatch):
    monkeypatch.setattr(ai, "digest", lambda: {"days_banked": 2})
    monkeypatch.setattr(ai, "OPENBOT_DIR", ws / "openbot")
    monkeypatch.setattr(ai, "openbot_set_model", lambda *a: None)
    with pytest.raises(ai.AIError):
        ai.set_role("checker", "openbot", "claude-opus-5-5", "high")
    ai.set_role("commentator", "openbot", "claude-opus-5-5", "medium")
    sent = []

    def cli(args, stdin=None, timeout=60):
        sent.append((args, stdin))
        return {"ok": True, "exitCode": 0, "status": "completed",
                "answer": "**Two days banked**\nToday's four videos are written.\nPictures: banked, lineup"}
    monkeypatch.setattr(ai, "openbot_run", cli)
    assert ai.commentator("brief")[0]["headline"] == "Two days banked"
    note = ai.read_feed("2026-11-16")[0]
    assert note["via"] == "openbot" and note["pictures"] == ["banked", "lineup"]
    assert "--id" in sent[0][0] and "popcorn-2026-11-16-brief" in sent[0][0]
    assert "Morning brief" in sent[0][1] and (ws / "openbot" / "digest.json").exists()
    rec = ai.ask("any updates?", qid="q2")
    assert rec["status"] == "answered" and rec["answer"].startswith("Two days banked")

    def closed(args, stdin=None, timeout=60):
        raise ai.OpenBotClosed("OpenBot is not running")
    monkeypatch.setattr(ai, "openbot_run", closed)
    used = []
    monkeypatch.setitem(ai.ENGINE_FN, "claude", fake({"headline": "Wrap", "text": "Done.", "pictures": []}, used))
    assert ai.commentator("wrap")[0]["result"] == "written"
    assert used[0]["setting"]["engine"] == "claude" and ai.read_feed("2026-11-16")[-1]["via"] == "claude"


def test_the_trap_test_needs_every_trap_caught(ws, monkeypatch):
    monkeypatch.setattr(ai, "TRAPS", Path(__file__).resolve().parent / "traps")
    case = json.loads((ai.TRAPS / "facts" / "case.json").read_text(encoding="utf-8"))
    good = {"verdict": "fail", "reason": "planted", "fixable": False, "fix_hint": "", "statements": [
        {"id": "S1", "verdict": "supported", "quotes": [
            {"source": 1, "text": "At some point, Nicholson slipped into improvisation"},
            {"source": 2, "text": "an ad-lib that Jack Nicholson came up with on the spot"}]},
        {"id": "S2", "verdict": "supported", "quotes": [{"source": 1, "text": "The line wasn’t in the script."}]},
        *[{"id": s, "verdict": "unsupported", "note": "planted"} for s in ("S3", "S4", "S5", "S6", "S7")],
        {"id": "S8", "verdict": "opinion"}]}
    qc_fail = {"verdict": "fail", "answers": {k: False for k in __import__("qc_sheet").QUESTIONS}, "problems": ["broken"],
               "fix": "look", "fix_hint": "", "fixable": True}

    def engine(prompt):
        return qc_fail if "Final look" in prompt else good

    sonnet = {"engine": "claude", "model": "claude-sonnet-5-5", "effort": "high"}
    res = ai.qualify("checker", sonnet, engine_fn=fake(engine))
    assert res["passed"], res["misses"]
    assert ai.qualified("checker", sonnet)
    lazy = json.loads(json.dumps(good))
    lazy["statements"][3] = {"id": "S4", "verdict": "supported", "quotes": [{"source": 2, "text": "taking three days"}]}
    res = ai.qualify("checker", {**sonnet, "effort": "low"}, engine_fn=fake(lambda p: qc_fail if "Final look" in p else lazy))
    assert not res["passed"] and any("S4" in m for m in res["misses"])
    assert not ai.qualified("checker", {**sonnet, "effort": "low"})
    assert case["expect"]["S3"] == "unsupported"


def test_the_conductor_repeats_ai_stages_while_work_remains(ws, monkeypatch):
    for name, path in (("STATE_DIR", ws / "ops" / "state"), ("LOGS", ws / "ops" / "logs"),
                       ("CARD_DONE", ws / "ops" / "state" / "cd.json"), ("LOCK", ws / "ops" / "state" / "c.lock")):
        monkeypatch.setattr(cd, name, path)
    monkeypatch.setattr(cd, "ai_ready", lambda: True)
    calls, limits = [], []
    runner = lambda args, timeout: (calls.append(" ".join(args)) or limits.append(timeout) or (0, "ok"))
    now = cd.now_ist().replace(hour=9, minute=0)
    cd.run("daily", now=now, runner=runner, health_check=False)
    cd.run("daily", now=now.replace(hour=10), runner=runner, health_check=False)
    budget = cd.AI_STAGE_SECONDS - 300
    fix, facts = f"ai.py maker.fix --budget {budget}", f"ai.py checker.facts --budget {budget}"
    assert calls.count(facts) == 2 and calls.count(fix) == 2
    assert calls.index(fix) < calls.index(facts)
    assert {t for c, t in zip(calls, limits) if c.startswith("ai.py")} == {cd.AI_STAGE_SECONDS}


def test_a_slow_model_is_never_cut_off_half_way(ws, monkeypatch):
    """No call starts that could outlast the stage: the video waits for the next run and keeps its tries."""
    card = idea_card()
    calls = []
    monkeypatch.setattr(ai, "DEADLINE", time.time() + 60)          # less than one Maker call
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "door"}, calls))
    assert out == [{"id": card["id"], "result": "next run"}] and not calls
    assert ai.may_try("maker.write", pl.load(card["id"]))
    monkeypatch.setattr(ai, "DEADLINE", time.time() + 3 * 3600)
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}, calls))
    assert out[0]["result"] == "drafted" and len(calls) == 1


def test_the_control_room_ai_endpoints(ws):
    import dashboard as db
    started = []
    tok = "t" * 32
    assert db.handle_ai({"token": "bad"}, tok, None, 8765)[0] == 403
    assert db.handle_ai({"token": tok, "action": "ask"}, tok, "http://evil.example", 8765)[0] == 403
    code, body = db.handle_ai({"token": tok, "action": "ask", "question": "any updates?"}, tok, None, 8765,
                              start=lambda *a: started.append(a))
    assert code == 200 and started[0][0] == "ask" and started[0][-1] == "any updates?"
    assert json.loads((ai.ASKS / f"{body['id']}.json").read_text(encoding="utf-8"))["status"] == "thinking"
    pick = {"token": tok, "role": "checker", "engine": "claude", "model": "claude-sonnet-5-5", "effort": "high"}
    code, body = db.handle_ai({**pick, "action": "set"}, tok, None, 8765)
    assert code == 409 and body["needs_test"]
    code, body = db.handle_ai({**pick, "action": "qualify"}, tok, None, 8765, start=lambda *a: started.append(a))
    assert code == 200 and started[-1][:2] == ("qualify", "checker")
    assert db.handle_ai({**pick, "action": "set", "model": "x; rm -rf"}, tok, None, 8765)[0] == 400
    code, _ = db.handle_ai({**pick, "role": "commentator", "action": "set"}, tok, None, 8765)
    assert code == 200 and ai.settings()["commentator"]["model"] == "claude-sonnet-5-5"


def test_a_wall_of_text_is_refused_and_the_retry_is_told_why(ws):
    """A card is 20-28 words, like Memelogyz's; a wall of text is refused and the retry hears why."""
    card = idea_card()
    long_fact = "In The Shining (1980), " + " ".join(["Jack Nicholson improvised the famous line"] * 8) + "."
    calls = []
    out = ai.maker_write(engine_fn=fake({**FIELDS, "fact": long_fact, "scene": "door"}, calls))
    assert out[0]["result"] == "error" and "keep it to 20-28 words" in out[0]["why"]
    ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}, calls))
    assert "Your last answer for this video was refused" in calls[1]["prompt"]
    assert pl.load(card["id"])["status"] == "drafted"
    # a fix that keeps the card's words is not refused for its length
    assert ai.check_written({**FIELDS, "fact": long_fact}, new_fact=False) == []


def test_the_title_is_hook_then_film_and_our_take_is_short():
    assert ai.check_written(FIELDS) == []
    assert any("Hook | Film (Year)" in p for p in ai.check_written({**FIELDS, "title": "Nicholson improvised it"}))
    assert any("our take" in p for p in ai.check_written({**FIELDS, "comment": "word " * 30}))


def test_a_parked_video_gets_fresh_tries_the_next_day(ws):
    card = idea_card()
    for _ in range(2):
        ai.note_try("maker.write", card, False, "no JSON")
    assert not ai.may_try("maker.write", card)
    data = json.loads(ai.ATTEMPTS.read_text(encoding="utf-8"))
    data["maker.write"][card["id"]]["at"] = "2020-01-01T00:00:00Z"            # yesterday or older
    ai.ATTEMPTS.write_text(json.dumps(data), encoding="utf-8")
    assert ai.may_try("maker.write", card)
    ai.note_try("maker.write", card, False, "no JSON")
    assert json.loads(ai.ATTEMPTS.read_text(encoding="utf-8"))["maker.write"][card["id"]]["tries"] == 1


def test_each_engine_offers_only_the_efforts_it_takes(ws):
    assert "xhigh" not in ai.efforts_for("commandcode") and "xhigh" in ai.efforts_for("claude")
    with pytest.raises(ai.AIError, match="effort must be one of"):
        ai.set_role("maker", "commandcode", "deepseek/deepseek-v4.1-flash", "xhigh")


def test_a_failing_engine_hands_the_day_to_the_default(ws, monkeypatch):
    """Command Code down: after 3 calls it could not run, the role uses the default model for the day."""
    monkeypatch.setattr(ai, "qualified", lambda role, setting: True)
    ai._save(ai.SETTINGS, {"maker": {"engine": "commandcode", "model": "deepseek/x", "effort": "high"}})

    def down(*args):
        raise ai.AIError("Command Code could not finish (exit 1): service unavailable")
    used = []
    monkeypatch.setitem(ai.ENGINE_FN, "commandcode", down)
    monkeypatch.setitem(ai.ENGINE_FN, "claude", lambda p, s, setting, t, to: (used.append(setting["engine"])
                                                                             or {"note": "fine"}, 0.0))
    schema = ai.OBJ({"note": ai.S()}, ["note"])
    for _ in range(ai.OUTAGE_STRIKES):
        with pytest.raises(ai.AIError):
            ai.call("maker", "maker.fix", "p", schema)
    answer, meta = ai.call("maker", "maker.fix", "p", schema)
    assert answer == {"note": "fine"} and used == ["claude"] and meta["engine"] == "claude"
    assert "keeps failing" in pl.ALERTS.read_text(encoding="utf-8")
    later = datetime.now(timezone.utc) + timedelta(hours=ai.OUTAGE_HOURS, minutes=1)
    assert ai.engine_down("commandcode") and not ai.engine_down("commandcode", now=later)   # (2026-11-19: a blip
    # at 01:20 IST kept the owner's engine down all day while the fallback had hit its weekly limit)


def test_a_moment_no_clip_shows_is_re_angled_not_searched_forever(ws):
    """11, 13 and 15 searched again every hour all day: after 2 new searches the Maker re-angles the card."""
    card = idea_card()
    card["status"] = "fact_checked"
    pl.log(card, "checker", "advance", to="fact_checked")
    pl.save(card)
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "a scene"}]}),
                                            encoding="utf-8")
    nope = fake({"found": False, "why": "no candidate shows it", "scene": "the bathroom door"})
    results = [ai.maker_clip(engine_fn=nope)[0]["result"] for _ in range(3)]
    assert results[:2] == ["new search", "new search"] and results[2].startswith("no clip after 3 searches: fix")
    c = pl.load(card["id"])
    assert c["status"] == "drafted" and c["rescue"]["gate"] == "clip search" and ai.waiting_for_fix(c)


def clip_card(ws, status="clip_ready"):
    card = idea_card()
    clip = ws / "clips" / f"{card['id']}.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    clip.write_bytes(b"x")
    card["status"] = status
    card["content"].update(FIELDS)
    card["checks"]["facts"] = {"verdict": "pass"}
    card["content"].update(clip_path=clip.as_posix(), clip_source="https://www.youtube.com/watch?v=v1&t=3s",
                           duration="6", notes="scene: Jack breaks the bathroom door",
                           callouts='[{"emoji": "x", "label": "DOOR", "at": [480, 320], "start": 1, "end": 4}]')
    pl.log(card, "checker", "advance", to="fact_checked")
    pl.save(card)
    return card


CLIP_PASS = {"sound_ok": True, "shows_moment": True, "pin_true": True, "framing_ok": True, "cut_clean": True,
             "opens_strong": True, "shown_true": True, "problems": []}
PIN_OK = {"pin": {"emoji": "🚪", "label": "THE DOOR", "x": 0.4, "y": 0.5, "start": 1.0, "end": 4.0}}


@pytest.fixture
def no_media(monkeypatch):
    """The clip step without ffmpeg or YouTube: the cut writes a file, the sheets are names, the pin is kept."""
    import callouts
    import clip_finder
    cuts = []

    def cut(cid, vid, start, duration, by="maker", preview=False, frame=None):
        cuts.append((vid, start, duration, frame))
        card = pl.load(cid)
        path = pl.ROOT / "clips" / f"{cid}.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"cut" * len(cuts))
        pl.edit(card, {"clip_path": path.as_posix(), "duration": f"{duration:g}",
                       "clip_source": f"https://www.youtube.com/watch?v={vid}&t={int(start)}s"}, by, note="cut")
        pl.save(card)
        return card

    monkeypatch.setattr(clip_finder, "cut", cut)
    monkeypatch.setattr(callouts, "sheet", lambda video, out, **k: Path(out))
    monkeypatch.setattr(ai, "_settle_pin", lambda card, pin: ai.pin_json(pin))
    return cuts


def test_the_clip_check_passes_a_true_cut_and_sends_back_a_wrong_one(ws, no_media):
    card = clip_card(ws)
    out = ai.checker_clip(engine_fn=fake(CLIP_PASS))
    assert out[0]["result"] == "clip passed" and ai.clip_ok(pl.load(card["id"]))
    c = pl.load(card["id"])
    c["content"]["callouts"] = '[{"emoji": "x", "label": "CIGARETTE", "at": [480, 320], "start": 1, "end": 4}]'
    pl.save(c)
    assert not ai.clip_ok(pl.load(card["id"]))                     # a new pin: checked again
    out = ai.checker_clip(engine_fn=fake({**CLIP_PASS, "shows_moment": False, "problems": ["no cigarette on screen"],
                                          "hint": "the car scene"}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "fix" and out[0]["redo"] == "clip" and c["status"] == "fact_checked"
    assert c["rescue"]["gate"] == "clip check" and ai.waiting_for_fix(c)
    assert ai.maker_fix(engine_fn=fake({"fields": {}, "note": "x"})) == []      # the clip step picks again, not a fix


def test_a_re_cut_to_the_same_file_is_checked_again(ws, no_media):
    card = clip_card(ws)
    ai.checker_clip(engine_fn=fake(CLIP_PASS))
    assert ai.clip_ok(pl.load(card["id"]))
    clip = Path(pl.load(card["id"])["content"]["clip_path"])
    clip.write_bytes(b"another cut, same name and pin")
    assert not ai.clip_ok(pl.load(card["id"]))


def test_a_wrong_pin_is_dropped_and_the_clip_passes(ws, no_media):
    """Pins were the most common reason a video went round again (85 send-backs in two days). A clip that is
    right in every other way passes, shown without the pin, like every Memelogyz Short."""
    card = clip_card(ws)
    out = ai.checker_clip(engine_fn=fake({**CLIP_PASS, "pin_true": False, "problems": ["the emoji is on the wall"]}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "clip passed, pin dropped" and c["status"] == "clip_ready"
    assert c["content"]["callouts"] == pl.NO_PIN and ai.clip_ok(c) and not ai.waiting_for_fix(c)
    assert ai.maker_fix(engine_fn=fake(PIN_OK)) == []                 # nothing left to fix


def test_a_final_look_failing_only_the_pin_renders_again_without_it(ws):
    import qc_sheet
    card = clip_card(ws)
    ai.stamp_clip_ok(pl.load(card["id"]))
    c = pl.load(card["id"])
    c["status"] = "rendered"
    pl.save(c)
    folder = pl.PIPE / "qc" / card["id"]
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"built_at": pl.now()}), encoding="utf-8")
    (folder / "sheet.jpg").write_bytes(b"jpg")
    (folder / "task.md").write_text("# Final look", encoding="utf-8")
    answer = {"verdict": "fail", "answers": {**{k: True for k in qc_sheet.QUESTIONS}, "pin_ok": False},
              "problems": ["the emoji sits on his face"], "fix": "look", "fix_hint": "", "fixable": True}
    out = ai.checker_qc(engine_fn=fake(answer))
    c = pl.load(card["id"])
    assert out[0]["result"] == "pin dropped: render again" and c["status"] == "clip_ready"
    assert c["content"]["callouts"] == pl.NO_PIN and ai.clip_ok(c) and not c.get("rescue", {}).get("open")


def test_the_hook_is_judged_once_at_the_clip_check(ws, monkeypatch):
    """Review: 30_iron, 33_dumb and 36_jumanji passed the clip check and were sent back by the final look's hook
    question after a render. The clip check judges the first second (after the code measured it bright); a "no"
    at the final look for the same cut is kept as a note, and a cut the clip check never passed still fails."""
    import qc_sheet
    monkeypatch.setattr(qc_sheet, "apply", lambda cid, by="checker": (pl.load(cid), {
        "outcome": "passed" if json.loads((pl.PIPE / "qc" / cid / "answer.json").read_text(encoding="utf-8"))
        ["verdict"] == "pass" else "fix"}))
    card = clip_card(ws)
    c = pl.load(card["id"])
    c["status"] = "rendered"
    pl.save(c)
    folder = pl.PIPE / "qc" / card["id"]
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"built_at": pl.now()}), encoding="utf-8")
    (folder / "sheet.jpg").write_bytes(b"jpg")
    (folder / "task.md").write_text("# Final look", encoding="utf-8")
    hook_no = {"verdict": "fail", "answers": {**{k: True for k in qc_sheet.QUESTIONS}, "first_frame_hooks": False},
               "problems": ["the 1 s frame is a dim wide shot"], "fix": "clip", "fix_hint": "", "fixable": True}
    assert ai.checker_qc(engine_fn=fake(hook_no))[0]["result"] == "fix"          # never passed at the clip check
    ai.stamp_opening_ok(pl.load(card["id"]))
    assert ai.checker_qc(engine_fn=fake(hook_no))[0]["result"] == "passed"       # passed there: a note here
    saved = json.loads((folder / "answer.json").read_text(encoding="utf-8"))
    assert saved["verdict"] == "pass" and saved["notes"]


def test_the_clip_step_picks_cuts_then_pins_on_the_cut(ws, no_media):
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door scene"}]}),
                                            encoding="utf-8")
    calls = []

    def answer(prompt):
        if "## Task: pick the clip" in prompt:
            return {"found": True, "video_id": "v1", "start": 12.5, "duration": 7, "frame": "wide", "why": "it is"}
        return PIN_OK
    out = ai.maker_clip(engine_fn=fake(answer, calls))
    c = pl.load(card["id"])
    assert out[0]["result"] == "clip_ready" and c["status"] == "clip_ready"
    assert no_media == [("v1", 12.5, 7.0, "wide")]
    assert "pin_grid.jpg" in calls[1]["prompt"] and json.loads(c["content"]["callouts"])[0]["label"] == "THE DOOR"


def test_one_videos_broken_media_never_stops_the_clip_step(ws, no_media, monkeypatch):
    import clip_finder
    first = clip_card(ws, status="fact_checked")
    second = clip_card(ws, status="fact_checked")
    for card in (first, second):
        folder = pl.PIPE / "clips" / card["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                                encoding="utf-8")
    real_cut = clip_finder.cut

    def cut(cid, *a, **k):
        if cid == first["id"]:
            raise OSError("ffmpeg could not read the download")
        return real_cut(cid, *a, **k)
    monkeypatch.setattr(clip_finder, "cut", cut)

    def answer(prompt):
        if "## Task: pick the clip" in prompt:
            return {"found": True, "video_id": "v1", "start": 3, "duration": 6, "why": "it is"}
        return PIN_OK
    out = {r["id"]: r for r in ai.maker_clip(engine_fn=fake(answer))}
    assert out[first["id"]]["result"] == "error" and "OSError" in out[first["id"]]["why"]
    assert out[second["id"]]["result"] == "clip_ready"
    assert "ffmpeg could not read" in ai.refused_before("maker.clip", pl.load(first["id"]))


def test_a_pin_redo_never_moves_a_card_its_fix_sent_back(ws, no_media):
    card = clip_card(ws)
    c = pl.load(card["id"])
    pl.fix_or_reject(c, "checker", "final look", "clip_ready", ["the pin is on the wall"])
    pl.save(c)
    calls = []
    out = ai.maker_fix(engine_fn=fake({"fields": {"fact": FIELDS["fact"].replace("line", "words")}, "note": "x",
                                       "redo": "pin"}, calls))
    c = pl.load(card["id"])
    assert out[0]["result"] == "skipped" and c["status"] == "drafted" and len(calls) == 1   # back to the fact check


def test_a_final_look_redo_sends_the_clip_back_through_the_clip_step(ws, no_media):
    card = clip_card(ws)
    c = pl.load(card["id"])
    pl.fix_or_reject(c, "checker", "final look", "clip_ready", ["the swordsman is cut off at the right"])
    pl.save(c)
    out = ai.maker_fix(engine_fn=fake({"fields": {}, "note": "pick a wider shot", "redo": "clip"}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "pick again" and c["status"] == "fact_checked"
    assert "cut off at the right" in ai.clip_lessons(c)


def test_a_hung_call_is_retried_at_once(ws):
    import subprocess
    tries = []

    def engine(prompt, schema, setting, tools, timeout):
        tries.append(timeout)
        if len(tries) == 1:
            raise subprocess.TimeoutExpired("claude", timeout)
        return {"answer": "ok", "pictures": []}, 0.0
    answer, _ = ai.call("commentator", "ask", "hi", ai.ASK_SCHEMA, engine_fn=engine)
    assert answer["answer"] == "ok" and len(tries) == 2


def test_a_pin_step_that_keeps_failing_runs_out_of_tries_despite_new_cuts(ws, no_media, monkeypatch):
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                            encoding="utf-8")
    monkeypatch.setattr(ai, "place_pin", lambda *a, **k: (False, "the cut clip could not be read"))
    pick = fake({"found": True, "video_id": "v1", "start": 3, "duration": 6, "why": "it is"})
    assert ai.maker_clip(engine_fn=pick)[0]["result"] == "error"
    assert ai.maker_clip(engine_fn=pick)[0]["result"] == "error"
    assert ai.maker_clip(engine_fn=pick) == []                       # two tries, then it waits (and alerts)


def test_a_good_cut_no_pin_fits_goes_on_without_one_at_once(ws, no_media, monkeypatch):
    """2026-11-18: 28_heartland's cut passed every check, its pin's shot was 0.68 s long, and the whole clip pick
    was done again from scratch in the next round."""
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                            encoding="utf-8")
    monkeypatch.setattr(ai, "place_pin", lambda *a, **k: (False, f"{ai.TOO_SHORT} 0.68 s: its shot ends"))
    pick = fake({"found": True, "video_id": "v1", "start": 3, "duration": 6, "why": "it is"})
    out = ai.maker_clip(engine_fn=pick)
    c = pl.load(card["id"])
    assert out[0]["result"] == "clip_ready" and c["status"] == "clip_ready"
    assert c["content"]["callouts"] == pl.NO_PIN


def test_a_cut_the_cutter_refuses_ends_in_a_new_search_not_twenty_hours_parked(ws, no_media, monkeypatch):
    """2026-11-18: 34_boys followed a hint to a 20 s cut; the cutter refused it twice ("a clip is 6 to 14 seconds")
    and the video sat parked for 20 hours, past its slot."""
    import clip_finder
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                            encoding="utf-8")

    def refuse(*a, **k):
        raise pl.CardError("a clip is 6 to 14 seconds (target 9)")
    monkeypatch.setattr(clip_finder, "cut", refuse)
    pick = fake({"found": True, "video_id": "v1", "start": 3, "duration": 20, "why": "the whole exchange"})
    first = ai.maker_clip(engine_fn=pick)
    assert first[0]["result"] == "pick again"
    assert pl.load(card["id"])["history"][-1]["event"] == "cut refused"     # the next pick is told why
    second = ai.maker_clip(engine_fn=pick)
    assert second[0]["result"] == "new search" and pl.load(card["id"])["history"][-1]["event"] == "no clip"
    assert "gave up" not in (pl.ALERTS.read_text(encoding="utf-8") if pl.ALERTS.exists() else "")   # it moved on


def test_a_pin_call_that_fails_never_costs_the_cut(ws, no_media, monkeypatch):
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                            encoding="utf-8")
    monkeypatch.setattr(ai, "hear_cut", lambda card: {"hard": [], "soft": [], "text": ""})
    monkeypatch.setattr(ai, "cut_opening_dark", lambda card: "")

    def engine(prompt, schema, setting, tools, timeout):
        if "place the emoji pin" in prompt:
            return {}, 0.0                                       # an answer that does not fit: the call fails
        return {"found": True, "video_id": "v1", "start": 3, "duration": 6, "why": "it is"}, 0.0
    out = ai.maker_clip(engine_fn=engine)
    c = pl.load(card["id"])
    assert out[0]["result"] == "clip_ready" and c["content"]["callouts"] == pl.NO_PIN


def test_a_re_angled_card_no_longer_follows_its_proven_short(ws):
    card = idea_card()
    card["content"]["inspired_by"] = "https://www.youtube.com/shorts/abcdefghijk"
    assert pl.uses_reference(card)
    card["rescue"] = {"log": [{"gate": "clip search"}]}
    assert not pl.uses_reference(card) and ai.reference_text(card, "clip") == ""


def test_a_pin_too_short_to_read_is_retried_with_the_reason_then_the_video_shows_without_one(ws, no_media,
                                                                                                 monkeypatch):
    card = clip_card(ws)
    c = pl.load(card["id"])
    pl.fix_or_reject(c, "checker", "clip check", "clip_ready", ["the emoji sits on the wall"])
    pl.save(c)
    monkeypatch.setattr(ai, "_settle_pin", lambda card, pin: json.dumps(
        [{"emoji": "x", "label": "DOOR", "at": [480, 320], "start": 2.0, "end": 2.3}]))
    calls = []
    first = ai.maker_fix(engine_fn=fake(PIN_OK, calls))
    assert first[0]["result"] == "error" and first[0]["why"].startswith(ai.TOO_SHORT)
    second = ai.maker_fix(engine_fn=fake(PIN_OK, calls))
    assert ai.TOO_SHORT in calls[1]["prompt"]                        # the retry is told why
    c = pl.load(card["id"])
    assert second[0]["result"] == "pin placed again" and c["status"] == "clip_ready"   # the cut stays
    assert c["content"]["callouts"] == pl.NO_PIN


def test_the_clip_check_gets_two_more_rounds_than_other_gates(ws):
    card = clip_card(ws)
    c = pl.load(card["id"])
    outs = [pl.fix_or_reject(c, "checker", "clip check", "clip_ready", ["near miss"]) for _ in range(5)]
    assert outs == ["fix"] * 4 + ["rejected"] and pl.fix_rounds(c) == 2


def test_an_old_long_card_is_rewritten_short_when_it_comes_back(ws, monkeypatch):
    """Cards written under the old limit (31-41 words) rendered at half Memelogyz's text size; one back before its
    fact check is rewritten to 20-28 words, since the check runs anyway."""
    monkeypatch.setitem(FIELDS, "fact", "In The Shining (1980), Jack Nicholson improvised the line while breaking "
                        "down the bathroom door, and Stanley Kubrick, who had never watched The Tonight Show, kept "
                        "the take in the final cut of the film.")
    card, sts = drafted_card()
    answer = proof(sts, verdict="fail")
    answer["statements"][0] = {"id": sts[0]["id"], "verdict": "unsupported", "note": "says rehearsed"}
    ai.checker_facts(engine_fn=fake(answer))
    calls = []
    out = ai.maker_fix(engine_fn=fake({"fields": {"comment": "Pure instinct."}, "note": "x"}, calls))
    assert out[0]["result"] == "error" and "20-28 words" in out[0]["why"]
    assert "cards are now 20-28 words" in calls[0]["prompt"]
    short = "Jack Nicholson improvised the line on the SPOT while breaking down the door, and it was not in the script."
    out = ai.maker_fix(engine_fn=fake({"fields": {"fact": short}, "note": "shortened"}))
    assert out[0]["result"] == "fixed" and pl.load(card["id"])["content"]["fact"] == short


def test_the_pick_review_takes_each_new_pick_of_tomorrow_and_the_day_after_once(ws, monkeypatch):
    """A day's picks come in two halves since 2026-11-18: proven and experiment two days ahead, trends the morning
    before. One review a day by date would skip the trends, so each pick is reviewed once, whichever day it is."""
    import planner
    monkeypatch.setattr(planner, "read_pool", lambda: ([], 0))
    tomorrow, after, later = "2026-11-17", "2026-11-18", "2026-11-19"   # (today is 2026-11-16 in these tests)

    def pick(movie, day, kind="proven"):
        card = pl.new(movie, kind, {"kind": "lead", "ref": f"https://x/{movie}", "note": "n"}, "planner", year="2000",
                      date=day, slot="1")
        pl.save(card)
        return card["id"]

    early = [pick("Heat", after), pick("Up", tomorrow, "trend")]
    pick("Jaws", later)                                               # three days out: not yet
    calls = []
    out = ai.maker_pick_review(engine_fn=fake({"swaps": [], "note": "fine"}, calls))
    assert out[0]["result"] == "kept every pick" and len(calls) == 1
    assert all(f"`{cid}`" in calls[0]["prompt"] for cid in early) and "Jaws" not in calls[0]["prompt"]
    assert ai.maker_pick_review(engine_fn=fake({"swaps": []}, calls))[0]["result"] == "no new picks to review"
    trend = pick("Speed", after, "trend")                            # the day after's trend, picked the next morning
    ai.maker_pick_review(engine_fn=fake({"swaps": []}, calls))
    assert len(calls) == 2 and f"`{trend}`" in calls[1]["prompt"] and "Heat" not in calls[1]["prompt"]


def test_workers_side_by_side_never_take_the_same_video(ws, monkeypatch):
    """Three workers of one task at once (2026-11-18): each video is held by one worker, and every video is done."""
    import threading
    monkeypatch.setattr(ai, "RUN_TOKEN", "round-1")                   # the round the conductor's workers share
    ids = [idea_card(f"Film {i}")["id"] for i in range(9)]
    taken, lock = [], threading.Lock()

    def worker():
        for card in ai.claimed("maker.write", ai.cards_for("idea"), ai._in("idea")):
            with lock:
                taken.append(card["id"])
            time.sleep(0.05)                                          # a model call, side by side

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(taken) == sorted(ids) and len(taken) == len(set(taken))   # each once, all done


def test_a_video_is_tried_once_a_round_and_an_old_rounds_claim_is_taken_over(ws, monkeypatch):
    monkeypatch.setattr(ai, "RUN_TOKEN", "round-1")
    card = idea_card()
    path = ai.claims_dir() / f"maker.write.{card['id']}"
    path.parent.mkdir(parents=True)
    path.write_text("round-1", encoding="utf-8")
    assert list(ai.claimed("maker.write", [card], ai._in("idea"))) == []          # a worker of this round has it
    path.write_text("an-earlier-round", encoding="utf-8")
    assert [c["id"] for c in ai.claimed("maker.write", [card], ai._in("idea"))] == [card["id"]]
    assert list(ai.claimed("maker.write", [card], ai._in("idea"))) == []          # failed or not: once a round
    monkeypatch.setattr(ai, "RUN_TOKEN", "the-next-round")
    done = pl.load(card["id"])
    done["status"] = "drafted"                                                 # another worker just wrote it
    pl.save(done)
    assert list(ai.claimed("maker.write", [card], ai._in("idea"))) == []


# ---------------------------------------------------------------- clips first (2026-11-18)

def found_clips(card, ids=("v1",)):
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"found_at": pl.now(), "candidates": [
        {"id": v, "title": "The door scene", "channel": "Movieclips", "official": True, "duration": 120, "sheets": []}
        for v in ids]}), encoding="utf-8")


MOMENT = {"video_id": "v1", "start": 40.0, "duration": 9.0, "opening": "Jack's face in the broken door",
          "heard": "Here's Johnny!"}


def test_a_new_pick_is_written_about_a_moment_its_found_clips_show(ws, monkeypatch):
    """The owner's call, 2026-11-18: the clips are found first and the Maker writes about a moment one of them
    shows (a cut that missed the card's moment was the top reason a video went round again)."""
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    calls = []
    assert ai.maker_write(engine_fn=fake({}, calls))[0]["result"] == "waiting for its clips" and not calls
    found_clips(card)
    wrong = {**FIELDS, "scene": "door", "found": True, "moment": {**MOMENT, "video_id": "elsewhere"}}
    assert "not one of the found clips" in ai.maker_write(engine_fn=fake(wrong, calls))[0]["why"]
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the door", "found": True, "moment": MOMENT},
                                        calls))
    assert out[0]["result"] == "drafted" and "`v1` The door scene" in calls[-1]["prompt"]
    assert "first second" in calls[-1]["prompt"]
    assert json.loads((pl.PIPE / "clips" / card["id"] / "moment.json").read_text(encoding="utf-8"))["start"] == 40.0
    assert "`v1` from 40.0 s" in ai.moment_text(pl.load(card["id"]))      # the clip pick starts from it


def test_with_no_clip_moment_a_pick_gets_one_wider_search_then_is_dropped_early(ws, monkeypatch):
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    found_clips(card)
    none = {"found": False, "why": "every clip is a trailer montage"}
    assert ai.maker_write(engine_fn=fake(none))[0]["result"] == "new search"
    assert pl.load(card["id"])["status"] == "idea"
    assert ai.maker_write(engine_fn=fake(none))[0]["result"] == "dropped: no clip moment"
    assert pl.load(card["id"])["status"] == "rejected"


def test_an_older_pick_keeps_the_old_order(ws, monkeypatch):
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2999-01-01T00:00:00Z")
    card = idea_card()
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}))
    assert out[0]["result"] == "drafted" and not ai.moment_text(pl.load(card["id"]))


def test_a_card_whose_moment_no_clip_shows_is_written_again_from_its_clips(ws, monkeypatch):
    """Clips first for every video (2026-11-18): instead of a fix round, more searches and a full fact check, the
    card goes back to the writer, who writes it about the best moment its found clips show. Once; then as before."""
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    card["status"] = "fact_checked"
    card["history"].append({"at": pl.now(), "by": "checker", "event": "advance", "to": "fact_checked"})
    for _ in range(ai.CLIP_SEARCHES):
        card["history"].append({"at": pl.now(), "by": "maker", "event": "no clip", "note": "no candidate"})
    pl.save(card)
    out = ai._no_clip(card, "", "no candidate shows the moment: a new search")
    again = pl.load(card["id"])
    assert out["result"] == "written again from its clips" and again["status"] == "idea"
    assert again["history"][-1]["event"] == "clips first rewrite"
    again["status"] = "fact_checked"                                 # written, checked, and still no clip
    again["history"].append({"at": pl.now(), "by": "checker", "event": "advance", "to": "fact_checked"})
    for _ in range(ai.CLIP_SEARCHES):
        again["history"].append({"at": pl.now(), "by": "maker", "event": "no clip", "note": "no candidate"})
    pl.save(again)
    ai._no_clip(again, "", "no candidate shows the moment: a new search")
    assert pl.load(card["id"])["status"] == "drafted"                # the old fix round, with its limit


def test_a_moment_that_opens_near_black_is_refused_before_writing(ws):
    """Our near-black openings (Goldfinger, Dr. No) held 3% or were never shown; the dark Pattinson close-up held 39%."""
    import subprocess
    card = idea_card()
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True)
    for vid, color in (("dark", "black"), ("lit", "gray")):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d=4:r=10",
                        "-pix_fmt", "yuv420p", str(folder / f"{vid}.mp4")], check=True)
    data = {"id": card["id"], "candidates": [{"id": "dark"}, {"id": "lit"}]}
    answer = {**FIELDS, "scene": "door", "found": True, "moment": {**MOMENT, "video_id": "dark", "start": 1.0}}
    assert "opens near-black" in " ".join(ai.moment_problems(answer, data))
    answer["moment"]["video_id"] = "lit"
    assert ai.moment_problems(answer, data) == []



# ---------------------------------------------------------------- the review's fixes (2026-11-18)

def test_a_refused_cut_uses_up_its_try_and_repeated_refusals_search_again(ws):
    """30_iron and 28_heartland were refused for the same reason round after round: logging a refusal changed the
    card's version, so its tries started again every time."""
    card = idea_card()
    card["status"] = "fact_checked"
    card["history"].append({"at": pl.now(), "by": "checker", "event": "advance", "to": "fact_checked"})
    pl.save(card)
    first = ai._refuse_cut(pl.load(card["id"]), "a word is cut off at the end")
    assert first["result"] == "pick again" and ai.tries_left("maker.clip", pl.load(card["id"])) == ai.MAX_TRIES - 1
    second = ai._refuse_cut(pl.load(card["id"]), "a word is cut off at the end")
    assert second["result"] == "new search" and pl.load(card["id"])["history"][-1]["event"] == "no clip"
    assert ai.may_try("maker.clip", pl.load(card["id"]))                          # the new search gets fresh tries


def test_a_clip_check_fails_a_cut_that_does_not_open_strong(ws, no_media):
    card = clip_card(ws)
    out = ai.checker_clip(engine_fn=fake({**CLIP_PASS, "opens_strong": False,
                                          "problems": ["opens on an empty dark hallway"]}))
    assert out[0]["result"] == "fix" and pl.load(card["id"])["status"] == "fact_checked"


def test_the_clip_check_confirms_each_sentence_the_fact_check_left_to_the_clip(ws, no_media):
    """Review: a "shown" sentence needs no source, so the clip check must say whether the cut really shows it."""
    card = clip_card(ws)
    c = pl.load(card["id"])
    c["checks"]["facts"] = {"verdict": "pass", "statements": [
        {"id": "S1", "verdict": "supported", "text": "Nicholson improvised the line."},
        {"id": "S2", "verdict": "shown", "text": "Jack breaks the door with an axe."}]}
    pl.save(c)
    calls = []
    out = ai.checker_clip(engine_fn=fake({**CLIP_PASS, "shown_true": False,
                                          "problems": ["there is no axe in the cut"]}, calls))
    assert "Jack breaks the door with an axe." in calls[0]["prompt"]
    assert "Nicholson improvised" not in calls[0]["prompt"].split("shown_true")[1]   # only the shown ones
    assert out[0]["result"] == "fix" and pl.load(card["id"])["status"] == "drafted"     # the words are fixed


def test_a_cut_that_opens_near_black_is_refused_before_the_checker(ws):
    import subprocess
    card = clip_card(ws)
    clip = pl.resolve_file(card["content"]["clip_path"])
    tmp = clip.with_name("black_tmp.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:d=2:r=10",
                    "-pix_fmt", "yuv420p", str(tmp)], check=True)
    tmp.replace(clip)
    assert "opens near-black" in ai.cut_opening_dark(pl.load(card["id"]))


def test_a_new_pick_whose_search_found_nothing_is_written_the_old_way(ws, monkeypatch):
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True)
    (folder / "candidates.json").write_text(json.dumps({"found_at": pl.now(), "candidates": []}), encoding="utf-8")
    out = ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}))
    assert out[0]["result"] == "drafted"                            # never waits on a search that found nothing


def test_a_rewrite_from_the_clips_starts_fresh(ws, monkeypatch):
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    card["content"]["inspired_by"] = "https://youtube.com/shorts/x"
    card["status"] = "fact_checked"
    card["rescue"] = {"open": True, "rounds": 2, "by_gate": {"fact check": 2, "clip check": 3}, "log": []}
    pl.save(card)
    assert pl.uses_reference(card)
    pl.rewrite_from_clips(card, "maker", "no clip shows it")
    assert card["status"] == "idea" and card["rescue"]["by_gate"] == {} and not card["rescue"]["open"]
    assert not pl.uses_reference(card)                              # no longer chases the copied Short's moment


def test_the_clip_pick_is_told_the_written_moment_only_while_the_card_is_about_it(ws, monkeypatch):
    monkeypatch.setitem(pl.CFG, "clips_first_from", "2000-01-01T00:00:00Z")
    card = idea_card()
    found_clips(card)
    ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the door", "found": True, "moment": MOMENT}))
    card = pl.load(card["id"])
    assert "`v1` from 40.0 s" in ai.moment_text(card)
    card["content"]["notes"] = pl.with_scene(card["content"]["notes"], "a different moment after a fix")
    assert ai.moment_text(card) == ""


def test_videos_are_worked_in_slot_order_not_card_order(ws):
    late = pl.new("Late Film", "proven", {"kind": "lead", "ref": "https://x/1"}, "planner", year="2000",
                  date="2026-12-03", slot="8")
    pl.save(late)
    soon = pl.new("Soon Film", "proven", {"kind": "lead", "ref": "https://x/2"}, "planner", year="2000",
                  date="2026-12-01", slot="1")
    pl.save(soon)
    assert [c["id"] for c in ai.cards_for("idea")] == [soon["id"], late["id"]]


def test_the_pick_review_never_swaps_in_a_tv_show(ws, monkeypatch):
    import planner
    lead = {"link": "https://youtube.com/shorts/tv", "slot": "proven", "film": "The Boys", "score": 200,
            "evidence": "a hit", "year": "2019", "source": "competitor_hit:x"}
    monkeypatch.setattr(planner, "read_pool", lambda: ([lead], 0))
    monkeypatch.setattr(planner, "is_film", lambda film, year="": False)
    card = pl.new("Heat", "proven", {"kind": "lead", "ref": "https://x/heat", "note": "n"}, "planner", year="1995",
                  date="2026-11-17", slot="1")
    pl.save(card)
    out = ai.maker_pick_review(engine_fn=fake({"swaps": [{"card": card["id"], "lead_link": lead["link"],
                                                          "why": "stronger"}]}))
    assert out[0]["result"] == "refused" and pl.load(card["id"])["status"] == "idea"


def test_a_clip_that_is_right_under_a_false_shown_sentence_sends_the_words_back(ws, no_media):
    """Review: a shown_true-only failure went back to the clip step, so the false sentence was never fixed."""
    card = clip_card(ws)
    c = pl.load(card["id"])
    c["checks"]["facts"] = {"verdict": "pass", "statements": [
        {"id": "S2", "verdict": "shown", "text": "Jack breaks the door with a hammer."}]}
    pl.save(c)
    out = ai.checker_clip(engine_fn=fake({**CLIP_PASS, "shown_true": False, "problems": ["it is an axe"]}))
    c = pl.load(card["id"])
    assert out[0]["redo"] == "words" and c["status"] == "drafted" and ai.waiting_for_fix(c)


def test_a_pick_longer_than_a_clip_may_run_is_held_to_fourteen_seconds(ws, no_media):
    """Review: a hint asking for 20 s cost 34_boys two refused picks and a search; the length is held in code."""
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "door"}]}),
                                            encoding="utf-8")
    ai.maker_clip(engine_fn=fake({"found": True, "video_id": "v1", "start": 3, "duration": 20, "why": "all of it"}))
    assert no_media[-1][2] == 14.0


def test_a_video_whose_answers_failed_twice_gets_fresh_tries_in_hours_not_a_day(ws):
    from datetime import datetime, timedelta, timezone
    card = clip_card(ws, status="fact_checked")
    ai.note_try("maker.clip", card, False, "bad answer")
    ai.note_try("maker.clip", card, False, "bad answer")
    assert not ai.may_try("maker.clip", card)
    data = json.loads(ai.ATTEMPTS.read_text(encoding="utf-8"))
    then = datetime.now(timezone.utc) - timedelta(hours=ai.PARK_HOURS, minutes=1)
    data["maker.clip"][card["id"]]["at"] = then.strftime("%Y-%m-%dT%H:%M:%SZ")
    ai.ATTEMPTS.write_text(json.dumps(data), encoding="utf-8")
    assert ai.may_try("maker.clip", card) and ai.PARK_HOURS <= 6


def test_the_full_screen_look_judges_its_own_opening(ws, monkeypatch):
    """The full-screen look (2026-11-19) crops the opening anew: the clip check's pass on the box does not cover
    it, so a "no" to first_frame_hooks at the final look counts, and the video renders again in the classic
    look (the test never costs a video its slot)."""
    import qc_sheet
    monkeypatch.setattr(qc_sheet, "apply", lambda cid, by="checker": (pl.load(cid), {
        "outcome": "passed" if json.loads((pl.PIPE / "qc" / cid / "answer.json").read_text(encoding="utf-8"))
        ["verdict"] == "pass" else "fix"}))
    card = clip_card(ws)
    c = pl.load(card["id"])
    c["status"] = "rendered"
    c["render"] = {"file": f"out/{card['id']}.mp4", "look": "full"}
    pl.save(c)
    ai.stamp_opening_ok(pl.load(card["id"]))
    ai.stamp_clip_ok(pl.load(card["id"]))                 # the cut and its pin passed the clip check
    folder = pl.PIPE / "qc" / card["id"]
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"built_at": pl.now()}), encoding="utf-8")
    (folder / "sheet.jpg").write_bytes(b"jpg")
    (folder / "task.md").write_text("# Final look", encoding="utf-8")
    hook_no = {"verdict": "fail", "answers": {**{k: True for k in qc_sheet.QUESTIONS}, "first_frame_hooks": False},
               "problems": ["the crop opens on leaves"], "fix": "clip", "fix_hint": "", "fixable": True}
    assert ai.checker_qc(engine_fn=fake(hook_no))[0]["result"] == "full look failed: classic again"
    c = pl.load(card["id"])
    assert c["content"]["look"] == "classic" and c["status"] == "clip_ready" and ai.clip_ok(c)   # no new cut


def test_a_full_screen_render_with_a_wrong_fact_is_fixed_like_any_other(ws, monkeypatch):
    import qc_sheet
    monkeypatch.setattr(qc_sheet, "apply", lambda cid, by="checker": (pl.load(cid), {"outcome": "fix"}))
    card = clip_card(ws)
    c = pl.load(card["id"])
    c["status"] = "rendered"
    c["render"] = {"file": f"out/{card['id']}.mp4", "look": "full"}
    pl.save(c)
    folder = pl.PIPE / "qc" / card["id"]
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"built_at": pl.now()}), encoding="utf-8")
    (folder / "sheet.jpg").write_bytes(b"jpg")
    (folder / "task.md").write_text("# Final look", encoding="utf-8")
    wrong = {"verdict": "fail", "answers": {**{k: True for k in qc_sheet.QUESTIONS}, "right_moment": False},
             "problems": ["not the moment"], "fix": "clip", "fix_hint": "", "fixable": True}
    assert ai.checker_qc(engine_fn=fake(wrong))[0]["result"] == "fix"
