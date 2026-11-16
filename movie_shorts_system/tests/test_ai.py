# -*- coding: utf-8 -*-
"""AI roles, offline: a fake engine answers, the real scripts check and apply."""
import json
import sys
import time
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
    return tmp_path


def fake(answer, calls=None):
    def engine(prompt, schema, setting, tools, timeout):
        if calls is not None:
            calls.append({"prompt": prompt, "tools": tools, "setting": setting})
        return (answer(prompt) if callable(answer) else answer), 0.1
    return engine


FIELDS = {"year": "1980", "fact": "In The Shining (1980), Jack Nicholson improvised the line. It was not in the script.",
          "highlight": "improvised", "title": "Nicholson Improvised the Line in The Shining",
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
    fix, facts = "ai.py maker.fix --budget 3300", "ai.py checker.facts --budget 3300"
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
    """The card is full on purpose (it loops while read), but a wall of text is refused; the retry hears why."""
    card = idea_card()
    long_fact = "In The Shining (1980), " + " ".join(["Jack Nicholson improvised the famous line"] * 8) + "."
    calls = []
    out = ai.maker_write(engine_fn=fake({**FIELDS, "fact": long_fact, "scene": "door"}, calls))
    assert out[0]["result"] == "error" and "keep it under 230" in out[0]["why"]
    ai.maker_write(engine_fn=fake({**FIELDS, "scene": "Jack breaks the bathroom door"}, calls))
    assert "Your last answer for this video was refused" in calls[1]["prompt"]
    assert pl.load(card["id"])["status"] == "drafted"
    # a fix that keeps the card's words is not refused for its length
    assert ai.check_written({**FIELDS, "fact": long_fact}, new_fact=False) == []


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


def test_the_clip_check_passes_a_true_cut_and_sends_back_a_wrong_one(ws, monkeypatch):
    import clip_finder
    card = idea_card()
    clip = ws / "clips" / f"{card['id']}.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"x")
    card["status"] = "clip_ready"
    card["content"].update(clip_path=clip.as_posix(), callouts='{"emoji": "x", "label": "DOOR", "x": 0.5, "y": 0.5}')
    pl.save(card)
    monkeypatch.setattr(clip_finder, "media_length", lambda v: 6.0)
    monkeypatch.setattr(clip_finder, "sheet", lambda *a, **k: "cut_check.jpg")
    out = ai.checker_clip(engine_fn=fake({"shows_moment": True, "pin_true": True, "problems": []}))
    assert out[0]["result"] == "clip passed" and ai.clip_ok(pl.load(card["id"]))
    c = pl.load(card["id"])
    c["content"]["callouts"] = '{"emoji": "x", "label": "CIGARETTE", "x": 0.5, "y": 0.5}'   # a new pin: checked again
    pl.save(c)
    assert not ai.clip_ok(pl.load(card["id"]))
    out = ai.checker_clip(engine_fn=fake({"shows_moment": False, "pin_true": False,
                                          "problems": ["no cigarette on screen"], "hint": "the car scene"}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "fix" and c["rescue"]["gate"] == "clip check" and ai.waiting_for_fix(c)
