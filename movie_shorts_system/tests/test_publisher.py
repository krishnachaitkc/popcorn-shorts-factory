# -*- coding: utf-8 -*-
"""Upload extras (publisher.py) and the control room's three buttons, offline.

Every test runs in the throwaway folder of the `ws` fixture from test_pipeline.py; the publisher's
paths are moved into it, so nothing here touches ops/ or YouTube.
"""
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline as pl  # noqa: E402
import preflight  # noqa: E402
import publisher  # noqa: E402
import youtube_upload as yu  # noqa: E402
from test_pipeline import make, read_queue, to_qc_passed, write_queue, ws  # noqa: E402,F401


@pytest.fixture
def pub(ws, monkeypatch):
    monkeypatch.setattr(publisher, "PAUSED", ws / "ops" / "state" / "paused.json")
    monkeypatch.setattr(publisher, "COMMANDS", ws / "ops" / "commands")
    monkeypatch.setattr(publisher, "DONE", ws / "ops" / "commands" / "done")
    monkeypatch.setattr(yu, "PAUSED", ws / "ops" / "state" / "paused.json")
    return publisher


@pytest.fixture(autouse=True)
def offline_ai(monkeypatch):
    """The control room asks `claude --version` once per start; tests never shell out for it."""
    import dashboard
    monkeypatch.setattr(dashboard, "ai_status",
                        lambda: {"claude": "", "note": "not asked in tests",
                                 "roles": [{"name": r, "ready": False} for r in dashboard.ROLES]})


@pytest.fixture
def no_token_shell(monkeypatch):
    """A dashboard.Handler that answers state/card JSON through send_json, without a socket."""
    import dashboard

    def answer(get_path):
        sent = {}

        class Fake(dashboard.Handler):
            def __init__(self):
                self.path = get_path
                self.headers = {}
            def send(self, body, ctype="application/json", code=200):
                sent.update(body=body, code=code)
        Fake().do_GET()
        return sent["body"]
    return answer


def queue_file(ws, rows):
    """An upload queue with the columns the uploader reads, including source_ok."""
    path = ws / "out" / "upload_queue.csv"
    fields = ["id", "file", "title", "publish_at_utc", "status", "source_ok", "video_id"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    return path


def read_file_queue(path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


# ---------------------------------------------------------------- veto

def test_a_veto_command_rejects_the_card_and_its_queue_row(ws, pub):
    card = to_qc_passed(make())
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "file": "out/x.mp4", "status": "approved",
                      "publish_at_utc": "2026-12-01T21:30:00Z"}])
    path = pub.write_command("veto", card["id"], "the title overclaims")
    results = pub.apply_commands()
    assert [r["result"] for r in results] == ["ok"]
    saved = pl.load(card["id"])
    assert saved["status"] == "rejected" and saved["rejected"]["by"] == "you"
    assert saved["rejected"]["reason"] == "the title overclaims"
    assert read_queue(ws)[card["id"]]["status"] == "rejected"
    assert not path.exists() and (pub.DONE / path.name).exists()
    assert json.loads((pub.DONE / path.name).read_text(encoding="utf-8"))["result"] == "ok"


def test_vetoing_a_scheduled_video_asks_for_a_takedown(ws, pub):
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2099-01-01T21:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "status": "uploaded", "video_id": "vid1",
                      "publish_at_utc": "2099-01-01T21:30:00Z"}])
    pub.write_command("veto", "1", "stop it")                    # by number, like the control room's click
    assert pub.apply_commands()[0]["result"] == "ok"
    saved = pl.load(card["id"])
    assert saved["status"] == "rejected" and saved["upload"]["needs_takedown"] is True
    assert [c["id"] for c in pub.takedown_cards()] == [card["id"]]


def test_a_vetoed_card_cannot_be_vetoed_again(ws, pub):
    card = to_qc_passed(make())
    card = pl.reject(card, "you", "already out")
    pl.save(card)
    pub.write_command("veto", card["id"], "again")
    result = pub.apply_commands()[0]
    assert result["result"] == "error" and "already rejected" in result["message"]


# ---------------------------------------------------------------- pause and the upload run

def test_pause_stops_publish_and_resume_starts_it_again(ws, pub, monkeypatch):
    assert pub.upload_allowed() == (True, "")
    pub.write_command("pause", reason="views collapsed")
    assert pub.apply_commands()[0]["result"] == "ok"
    allowed, why = pub.upload_allowed()
    assert allowed is False and "views collapsed" in why
    ran = []
    monkeypatch.setattr(pub, "run_uploader", lambda live=False: ran.append(live) or {"ok": True, "output": ""})
    out = pub.publish()
    assert out["ran"] is False and ran == []
    assert "paused" in out["message"]
    pub.write_command("resume")
    assert pub.apply_commands()[0]["result"] == "ok"
    assert pub.upload_allowed() == (True, "")
    out = pub.publish()
    assert out["ran"] is True and ran == [False]                  # a dry run, as promised
    pub.PAUSED.write_text("{broken", encoding="utf-8")            # a broken switch keeps uploads paused
    assert pub.upload_allowed()[0] is False


def test_a_live_publish_is_refused_until_the_config_allows_it(ws, pub, monkeypatch):
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", False)
    ran = []
    monkeypatch.setattr(pub, "run_uploader", lambda live=False: ran.append(live) or {"ok": True, "output": ""})
    out = pub.publish(live=True)
    assert out["ran"] is False and ran == [] and "live_enabled" in out["message"]


# ---------------------------------------------------------------- broken command files

def test_a_bad_command_file_goes_to_done_with_an_error(ws, pub):
    pub.COMMANDS.mkdir(parents=True, exist_ok=True)
    bad = pub.COMMANDS / "20260101T000000000000_upload.json"
    bad.write_text("{not json", encoding="utf-8")
    results = pub.apply_commands()
    assert results[0]["result"] == "error" and "unreadable" in results[0]["message"]
    assert (pub.DONE / bad.name).exists() and not bad.exists()
    odd = pub.COMMANDS / "20260101T000000000001_publish.json"
    odd.write_text(json.dumps({"cmd": "publish"}), encoding="utf-8")
    result = pub.apply_commands()[0]
    assert result["result"] == "error" and "unknown command" in result["message"]
    assert (pub.DONE / odd.name).exists()


# ---------------------------------------------------------------- the lock

def test_the_lock_blocks_a_second_writer_and_clears_itself(ws):
    with pl.lock():
        with pytest.raises(pl.CardError, match="busy"):
            with pl.lock(timeout=0.05):
                pass
    assert not (ws / "pipeline" / ".lock").exists()


def test_a_lock_left_by_a_dead_run_is_taken_over(ws):
    lock = ws / "pipeline" / ".lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("1234", encoding="utf-8")
    old = time.time() - pl.LOCK_STALE - 1
    os.utime(lock, (old, old))
    with pl.lock(timeout=0):
        pass
    assert not lock.exists()


# ---------------------------------------------------------------- the control room's rules

def test_the_control_room_checks_the_token_the_origin_and_the_command(ws, pub):
    import dashboard
    card = to_qc_passed(make())
    pl.save(card)
    token = "test-token"
    code, body = dashboard.handle_command({"token": "nope", "cmd": "pause"}, token, None, 8765)
    assert code == 403 and body["ok"] is False
    code, _ = dashboard.handle_command({"token": token, "cmd": "pause"}, token, "http://evil.example", 8765)
    assert code == 403
    code, body = dashboard.handle_command({"token": token, "cmd": "pause", "reason": "test pause"}, token,
                                          "http://127.0.0.1:8765", 8765)
    assert code == 200 and body["ok"] is True
    assert pub.upload_allowed()[0] is False
    code, body = dashboard.handle_command({"token": token, "cmd": "resume"}, token, "http://localhost:8765", 8765)
    assert code == 200 and body["ok"] is True and pub.upload_allowed() == (True, "")
    code, body = dashboard.handle_command({"token": token, "cmd": "publish"}, token, None, 8765)
    assert code == 400 and "unknown command" in body["error"]
    code, body = dashboard.handle_command({"token": token, "cmd": "veto", "id": card["id"]}, token, None, 8765)
    assert code == 200 and body["result"] == "ok"
    assert pl.load(card["id"])["status"] == "rejected"
    assert len(dashboard.TOKEN) == 32                           # new hex token for this start


def test_the_pinned_comment_is_text_to_copy(ws, pub):
    text = pub.first_comment(to_qc_passed(make()))
    assert "One plastic cup and a very patient effects supervisor." in text and "👇" in text


# ---------------------------------------------------------------- kill switch and takedown

def test_the_kill_switch_pauses_and_names_what_still_goes_out(ws, pub, monkeypatch):
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2099-01-01T21:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    pl.save(card)
    state, soon, cancelled = pub.kill("views collapsed")
    assert state["paused"] is True and state["reason"] == "kill switch: views collapsed"
    assert cancelled == []
    assert pub.upload_allowed()[0] is False
    assert [s["id"] for s in soon] == [card["id"]] and soon[0]["video_id"] == "vid1"
    card = pl.load(card["id"])
    pl.reject(card, "you", "killed")                            # a scheduled card is flagged for takedown
    pl.save(card)
    assert card["upload"]["needs_takedown"] is True
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", False)
    out = pub.takedown()
    assert out["ok"] and not out["ran"] and [p["id"] for p in out["planned"]] == [card["id"]]
    assert pub.takedown(live=True)["ok"] is False               # refused while live_enabled is false


def test_the_kill_switch_cancels_a_pending_resume(ws, pub):
    pub.write_command("resume", reason="back on")
    assert [p.name for p in pub.pending_commands()]                  # it is waiting to be applied
    state, _, cancelled = pub.kill("views collapsed")
    assert state["paused"] is True and len(cancelled) == 1
    assert pub.pending_commands() == []                              # nothing can turn uploads back on
    saved = json.loads((pub.DONE / cancelled[0]).read_text(encoding="utf-8"))
    assert saved["message"] == "cancelled by kill switch" and saved["cmd"] == "resume"
    assert pub.upload_allowed()[0] is False


# ---------------------------------------------------------------- the live gate

def test_publish_live_passes_the_live_flag_and_a_plain_run_stays_a_dry_run(ws, pub, monkeypatch):
    """Findings 12-13: live=True + live_enabled -> the uploader is called with --live."""
    calls = []
    monkeypatch.setattr(pub, "run_uploader",
                        lambda live=False: calls.append(live) or {"ok": True, "output": "", "error": ""})
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    out = pub.publish(live=True)
    assert out["ran"] is True and out["ok"] is True and calls == [True]
    out = pub.publish(live=False)                                    # live_enabled is on, but no --live
    assert calls == [True, False] and out["ran"] is True             # so still a dry run


def test_the_uploader_itself_refuses_a_real_run_until_all_three_locks_are_open(ws, pub, monkeypatch):
    """Findings 12-13: the gate is in youtube_upload.main, before get_service is ever reached."""
    reached = []

    def no_service():
        reached.append(True)
        raise AssertionError("get_service must never run when the gate refuses")
    monkeypatch.setattr(yu, "get_service", no_service)
    queue_file(ws, [{"id": "01_jurassic", "file": "out/x.mp4", "status": "approved", "source_ok": "yes",
                     "publish_at_utc": "2099-01-01T21:30:00Z", "title": "t"}])
    monkeypatch.setitem(yu.CFG["upload"], "live_enabled", False)

    with pytest.raises(SystemExit) as no_flag:              # no --live, live_enabled false
        yu.main(["--queue", str(ws / "out" / "upload_queue.csv"), "--all"])
    assert "--live" in str(no_flag.value)

    with pytest.raises(SystemExit) as not_live:             # --live, but live_enabled is still false
        yu.main(["--live", "--queue", str(ws / "out" / "upload_queue.csv"), "--all"])
    assert "live_enabled" in str(not_live.value)

    monkeypatch.setitem(yu.CFG["upload"], "live_enabled", True)
    yu.PAUSED.parent.mkdir(parents=True, exist_ok=True)
    yu.PAUSED.write_text(json.dumps({"paused": True, "reason": "views collapsed"}), encoding="utf-8")
    with pytest.raises(SystemExit) as paused:               # all allowed but the kill switch is on
        yu.main(["--live", "--queue", str(ws / "out" / "upload_queue.csv"), "--all"])
    assert "paused" in str(paused.value) and "views collapsed" in str(paused.value)
    assert reached == []                                    # get_service was never called


def test_the_uploader_skips_a_row_vetoed_between_two_uploads(ws, pub, monkeypatch):
    """Finding 2: each row is re-read from disk, so a veto mid-run stops that row, not the run."""
    queue = queue_file(ws, [
        {"id": "01_jurassic", "file": "out/x.mp4", "status": "approved", "source_ok": "yes",
         "publish_at_utc": "2099-01-01T21:30:00Z", "title": "one"},
        {"id": "02_jurassic", "file": "out/x.mp4", "status": "approved", "source_ok": "yes",
         "publish_at_utc": "2099-01-02T21:30:00Z", "title": "two"},
    ])
    content = {r["id"]: dict(r, movie="Jurassic Park", year="1993", fact="f", comment="c", series="how_they_did_it",
                             fact_source_url="https://a.example", fact_source_2="https://b.example",
                             clip_path=str(ws / "clips" / "x.mp4"), highlight="f", duration="5",
                             callouts="[]", emotion="", slot_type="proven")
               for r in read_file_queue(queue).values()}
    monkeypatch.setattr(preflight, "CONTENT", ws / "content.csv")
    monkeypatch.setattr(preflight, "UPLOAD_LOG", ws / "uploads_log.csv")
    with (ws / "content.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(next(iter(content.values())).keys()))
        w.writeheader()
        w.writerows(content.values())
    monkeypatch.setattr(preflight, "check_batch", lambda rows, history: {r["id"]: {"errors": [], "warnings": []}
                                                                       for r in rows})
    monkeypatch.setattr(yu, "log_upload", lambda row, row_content, video_id: None)
    monkeypatch.setattr(yu, "add_to_series_playlist", lambda service, row_content, video_id: None)
    monkeypatch.setattr(yu, "show_channel", lambda service: None)
    monkeypatch.setattr(yu, "check_channel", lambda service: None)
    monkeypatch.setitem(yu.CFG["upload"], "live_enabled", True)

    class FakeService:
        pass
    monkeypatch.setattr(yu, "get_service", lambda: FakeService())

    uploaded = []

    def upload_one(service, row):
        uploaded.append(row["id"])
        if row["id"] == "01_jurassic":                       # the veto lands while the first upload runs
            rows = read_file_queue(queue)
            rows["02_jurassic"]["status"] = "rejected"
            with queue.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=["id", "file", "title", "publish_at_utc", "status",
                                                  "source_ok", "video_id"])
                w.writeheader()
                w.writerows(rows.values())
        return {"id": f"vid_{row['id']}"}
    monkeypatch.setattr(yu, "upload_one", upload_one)

    assert yu.main(["--live", "--all", "--queue", str(queue)]) == 0
    assert uploaded == ["01_jurassic"]                       # the vetoed row was never uploaded
    after = read_file_queue(queue)
    assert after["01_jurassic"]["status"] == "uploaded" and after["01_jurassic"]["video_id"] == "vid_01_jurassic"
    assert after["02_jurassic"]["status"] == "rejected"      # its own status, untouched by the uploader
    assert after["02_jurassic"]["video_id"] == ""


# ---------------------------------------------------------------- the lock, in detail

def test_the_lock_is_released_when_the_body_raises(ws):
    with pytest.raises(ValueError, match="boom"):
        with pl.lock():
            assert (ws / "pipeline" / ".lock").exists()
            raise ValueError("boom")
    assert not (ws / "pipeline" / ".lock").exists()          # the body's exception is not masked
    with pl.lock(timeout=0):                                 # and the next writer gets in at once
        pass


def test_a_live_holder_older_than_ten_minutes_is_not_taken_over(ws, monkeypatch):
    """Finding 3: the heartbeat keeps a live holder's lock fresh, however long it runs."""
    monkeypatch.setattr(pl, "LOCK_HEARTBEAT", 0.05)
    with pl.lock():
        lock = ws / "pipeline" / ".lock"
        old = time.time() - pl.LOCK_STALE - 60
        os.utime(lock, (old, old))                           # pretend it looks ancient
        time.sleep(0.25)                                     # let a heartbeat or two run
        assert time.time() - lock.stat().st_mtime < 5         # the holder touched it again
        with pytest.raises(pl.CardError, match="busy"):
            with pl.lock(timeout=0.2):
                pass


def test_the_lock_is_not_deleted_if_its_token_changed(ws):
    """Finding 3: a takeover's lock file is never removed by the run it replaced."""
    lock = ws / "pipeline" / ".lock"
    with pl.lock():
        lock.write_text("someone else 0123456789abcdef", encoding="utf-8")   # a takeover, or a misplaced file
    assert lock.exists() and lock.read_text(encoding="utf-8").startswith("someone else")


def test_a_lock_timeout_is_a_plain_message(ws, pub):
    with pl.lock():
        with pytest.raises(pl.CardError, match="the pipeline is busy; try again in a moment"):
            with pl.lock(timeout=0.05):
                pass
        pub.write_command("pause", reason="waits for the lock")
        result = pub.apply_commands(timeout=0.05)[0]         # publisher: an ordinary error, no traceback
        assert result["result"] == "error" and result["message"] == "the pipeline is busy; try again in a moment"


# ---------------------------------------------------------------- which vetoes are refused

def test_a_veto_is_refused_for_a_published_or_measured_card(ws, pub):
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2026-12-01T22:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    pl.record(card, "upload", {"published_at_utc": "2026-12-01T22:30:05Z"}, "uploader")
    pl.advance(card, "published", "uploader")
    pl.save(card)
    pub.write_command("veto", card["id"], "too late")
    result = pub.apply_commands()[0]
    assert result["result"] == "error" and "already on YouTube" in result["message"]
    assert pl.load(card["id"])["status"] == "published"
    measured = pl.load(card["id"])
    pl.record(measured, "metrics", {"views_48h": 10}, "numbers")
    pl.advance(measured, "measured", "numbers")
    pl.save(measured)
    pub.write_command("veto", card["id"], "and again")
    assert "already on YouTube" in pub.apply_commands()[0]["message"]
    assert pl.load(card["id"])["status"] == "measured"


def test_a_veto_on_an_uploaded_but_unsynced_card_asks_for_a_takedown(ws, pub):
    """Finding 7: upload.video_id alone is enough, whatever the card's status."""
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2099-01-01T21:30:00Z"}, "uploader")
    pl.save(card)                                            # still qc_passed: uploaded, not synced
    assert card["status"] == "qc_passed"
    pub.write_command("veto", card["id"], "the clip is wrong")
    assert pub.apply_commands()[0]["result"] == "ok"
    saved = pl.load(card["id"])
    assert saved["status"] == "rejected" and saved["upload"]["needs_takedown"] is True
    assert [c["id"] for c in pub.takedown_cards()] == [card["id"]]


# ---------------------------------------------------------------- one apply run, several files

def test_a_bad_file_does_not_stop_a_good_one_in_the_same_run(ws, pub):
    card = to_qc_passed(make())
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "file": "out/x.mp4", "status": "approved",
                      "publish_at_utc": "2026-12-01T21:30:00Z"}])
    pub.COMMANDS.mkdir(parents=True, exist_ok=True)
    (pub.COMMANDS / "20260101T000000000000_veto.json").write_text("{not json", encoding="utf-8")
    good = pub.write_command("veto", card["id"], "the title overclaims")
    results = {r["file"]: r for r in pub.apply_commands()}
    assert results["20260101T000000000000_veto.json"]["result"] == "error"
    assert results[good.name]["result"] == "ok"                # the good file still ran
    assert pl.load(card["id"])["status"] == "rejected"


def test_a_pause_then_a_resume_in_one_run_ends_up_resumed(ws, pub):
    pub.COMMANDS.mkdir(parents=True, exist_ok=True)
    for name, payload in (("20260101T000000000001_pause.json", {"cmd": "pause", "reason": "first"}),
                          ("20260101T000000000002_resume.json", {"cmd": "resume", "reason": "second"})):
        (pub.COMMANDS / name).write_text(json.dumps(payload), encoding="utf-8")
    results = pub.apply_commands()
    assert [r["result"] for r in results] == ["ok", "ok"]     # oldest first: pause, then resume
    assert [r["cmd"] for r in results] == ["pause", "resume"]
    assert pub.upload_allowed() == (True, "")


# ---------------------------------------------------------------- the control room's page

def test_the_page_carries_the_token_but_state_and_card_detail_never_do(ws, pub, no_token_shell, monkeypatch):
    """Finding 12: the JSON endpoints never hand out the session token."""
    import dashboard
    card = to_qc_passed(make())
    pl.save(card)
    monkeypatch.setattr(dashboard, "TOKEN", "0123456789abcdef0123456789abcdef")
    assert dashboard.TOKEN in dashboard.PAGE.replace("__TOKEN__", dashboard.TOKEN)
    state = no_token_shell("/api/state")
    detail = no_token_shell("/api/card/" + card["id"])
    assert dashboard.TOKEN not in state and dashboard.TOKEN not in detail
    assert card["id"] in state and card["id"] in detail       # the data itself is still there


def test_a_quote_in_slot_type_never_reaches_a_class_attribute(ws, pub):
    """Finding 12: the classes the page builds are whitelisted on the server, not escaped."""
    import dashboard
    card = make()
    card["content"]["slot_type"] = 'x" onmouseover="alert(1)'
    bad = dashboard.compact(card)
    assert bad["slot_type"] == ""                            # not one of proven / trend / experiment
    card["content"]["slot_type"] = "proven"
    assert dashboard.compact(card)["slot_type"] == "proven"
    card["status"] = 'rejected" onclick="x'
    assert dashboard.compact(card)["status"] == ""
    assert "esc(slot_type)" not in dashboard.PAGE or "cls(c.slot_type" in dashboard.PAGE
    assert "onclick=\"openCard(" not in dashboard.PAGE and "onclick=\"veto(" not in dashboard.PAGE


def test_a_card_with_a_malformed_id_is_left_out_of_the_view(ws, pub):
    import dashboard
    good = to_qc_passed(make())
    pl.save(good)
    (pl.CARDS / "not_a_card.json").write_text(json.dumps({"id": "../escape", "status": "idea",
                                                          "content": {"movie": "x"}}), encoding="utf-8")
    ids = [c["id"] for c in dashboard.state()["cards"]]
    assert ids == [good["id"]]
    with pytest.raises(pl.CardError):
        dashboard.card_detail("../escape")


def test_a_busy_pipeline_answers_a_veto_with_409(ws, pub, monkeypatch):
    """A pause is lock-free now, so the command that still waits for the lock is the veto."""
    import dashboard
    card = to_qc_passed(make())
    pl.save(card)
    token = "test-token"
    monkeypatch.setattr(pl, "LOCK_WAIT", 0.05)               # so the test does not wait a real minute
    with pl.lock():
        code, body = dashboard.handle_command({"token": token, "cmd": "veto", "id": card["id"]}, token,
                                              None, 8765)
    assert code == 409 and "busy" in body["message"]         # a lock timeout is never a 500
    assert pl.load(card["id"])["status"] == "qc_passed"      # the veto was not half-applied


def test_the_pause_button_pauses_even_while_the_pipeline_is_busy(ws, pub, monkeypatch):
    """N3: the control room's Pause is one atomic write, so the lock can never refuse it."""
    import dashboard
    monkeypatch.setattr(pub, "KILL_LOCK_WAIT", 0.05)
    token = "test-token"
    with pl.lock():
        code, body = dashboard.handle_command({"token": token, "cmd": "pause", "reason": "stop now"},
                                              token, None, 8765)
    assert code == 200 and body["ok"] is True
    allowed, why = pub.upload_allowed()
    assert allowed is False and "stop now" in why
    assert pub.paused()["paused"] is True


def test_a_busy_pipeline_stops_publish_before_the_uploader(ws, pub, monkeypatch):
    calls = []
    monkeypatch.setattr(pub, "run_uploader", lambda live=False: calls.append(live) or {"ok": True, "output": ""})
    monkeypatch.setattr(pl, "LOCK_WAIT", 0.05)
    pub.write_command("pause", reason="queued")
    with pl.lock():
        out = pub.publish()                                  # the command cannot be applied right now
    assert out["ran"] is False and calls == [] and "busy" in out["message"]
    assert pub.upload_allowed() == (True, "")                # the pause was not half-applied
    assert len(pub.pending_commands()) == 1                  # and the file waits for the next run


# ---------------------------------------------------------------- N1: a command applied by another run

def _finish(path, result="ok", message="did the work"):
    """Land a command file in done/ the way a competing run would, then remove it from pending."""
    entry = {"cmd": "pause", "id": "", "reason": "from the other run", "by": "you",
             "result": result, "message": message, "done_at": pl.now()}
    (path.parent / "done").mkdir(parents=True, exist_ok=True)
    (path.parent / "done" / path.name).write_text(json.dumps(entry), encoding="utf-8")
    path.unlink()


def test_a_command_another_run_applied_is_reported_from_done(ws, pub):
    """N1: a file gone from pending/ answers with its saved done/ result, never an error."""
    pub.COMMANDS.mkdir(parents=True, exist_ok=True)
    path = pub.COMMANDS / "20260101T000000000000_pause.json"
    path.write_text(json.dumps({"cmd": "pause"}), encoding="utf-8")
    _finish(path, "ok", "paused by the other run")
    before = (pub.DONE / path.name).read_text(encoding="utf-8")
    results = pub._apply_files([path])                       # the listing was taken a moment too early
    assert results[0]["result"] == "ok" and results[0]["message"] == "paused by the other run"
    assert (pub.DONE / path.name).read_text(encoding="utf-8") == before   # its record is not overwritten
    assert "unreadable" not in results[0]["message"]


def test_the_pending_list_is_taken_inside_the_lock(ws, pub, monkeypatch):
    """N1: listing before the lock lets a concurrent run's applied file look like an error."""
    import contextlib
    pub.COMMANDS.mkdir(parents=True, exist_ok=True)
    path = pub.COMMANDS / "20260101T000000000000_pause.json"
    path.write_text(json.dumps({"cmd": "pause"}), encoding="utf-8")
    real_lock = pl.lock

    @contextlib.contextmanager
    def racing_lock(timeout=None):
        with real_lock(timeout=timeout):
            _finish(path, "ok", "paused by the other run")   # the other run got here first
            yield

    monkeypatch.setattr(pl, "lock", racing_lock)
    results = pub.apply_commands()
    assert results == []                                     # nothing was pending once we held the lock
    saved = json.loads((pub.DONE / path.name).read_text(encoding="utf-8"))
    assert saved["result"] == "ok" and saved["message"] == "paused by the other run"


# ---------------------------------------------------------------- N3: the kill switch is lock-free

def test_the_kill_switch_pauses_even_while_the_lock_is_held(ws, pub, monkeypatch):
    """N3: the pause write never waits, so a busy pipeline can never leave uploads allowed."""
    monkeypatch.setattr(pub, "KILL_LOCK_WAIT", 0.05)
    pub.write_command("resume", reason="back on")            # it cannot be cancelled while the lock is held
    with pl.lock():
        state, soon, cancelled = pub.kill("views collapsed")
        assert pub.PAUSED.exists() and state["paused"] is True
        assert pub.paused()["paused"] is True
    assert cancelled == [] and soon == []
    assert state["note"] == "paused; pending commands not cancelled (pipeline busy)"
    assert pub.upload_allowed()[0] is False
    assert len(pub.pending_commands()) == 1                  # the file is still there for the next apply


# ---------------------------------------------------------------- a failed read-back and a locked takedown

def test_a_live_publish_reports_every_kind_of_sync_failure(ws, pub, monkeypatch):
    """publish: any exception from the read-back is reported, not only CardError."""
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)
    monkeypatch.setattr(pub, "run_uploader", lambda live=False: {"ok": True, "output": ""})

    def broken():
        raise OSError("the cards folder is locked")
    monkeypatch.setattr(pl, "sync", broken)
    out = pub.publish(live=True)
    assert out["ran"] is True and out["ok"] is False
    assert any("locked" in line for line in out["sync"])
    assert "py pipeline.py sync" in out["message"]


def test_a_takedown_saves_its_card_under_the_lock(ws, pub, monkeypatch):
    """A takedown's card write takes the pipeline lock, so it never races a command run."""
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2099-01-01T21:30:00Z"}, "uploader")
    card = pl.reject(card, "you", "wrong clip")
    pl.save(card)
    monkeypatch.setitem(pl.CFG["upload"], "live_enabled", True)

    class Videos:
        def update(self, **kw):
            return self

        def execute(self):
            return {}

    class Service:
        def videos(self):
            return Videos()

    import youtube_upload
    monkeypatch.setattr(youtube_upload, "get_service", lambda: Service())
    held = []

    def save(c):
        held.append((ws / "pipeline" / ".lock").exists())     # the lock is held while the card is written
        real_save(c)
    real_save = pl.save
    monkeypatch.setattr(pl, "save", save)
    out = pub.takedown(live=True)
    assert out["ok"] is True and [d["id"] for d in out["done"]] == [card["id"]]
    assert held == [True]
    assert pl.load(card["id"])["upload"]["needs_takedown"] is False
