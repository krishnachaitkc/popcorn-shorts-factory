# -*- coding: utf-8 -*-
"""Rules of the job cards (pipeline.py), run in a throwaway folder: py -m pytest tests -q"""
import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline as pl  # noqa: E402

PIN = json.dumps([{"start": 0.8, "end": 3.4, "emoji": "🤯", "at": [700, 392], "label": "GUITAR STRING"}],
                 ensure_ascii=False)
DRAFT = dict(year="1993", fact="In Jurassic Park (1993), the rippling water glass was made with a guitar string "
                               "under the car.", highlight="guitar string",
             title="Jurassic Park's Rippling Water Was a Guitar String",
             comment="One plastic cup and a very patient effects supervisor.", series="how_they_did_it",
             fact_source_url="https://a.example/1", fact_source_2="https://b.example/2")
CLIP = dict(clip_path="clips/x.mp4", clip_source="https://www.youtube.com/watch?v=abc", duration="5", callouts=PIN)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"), ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"), ("UPLOAD_LOG", tmp_path / "uploads_log.csv")):
        monkeypatch.setattr(pl, name, path)
    monkeypatch.setattr(pl, "publish_time", lambda card: f"{card['content']['date']}T21:30:00Z")
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "x.mp4").write_bytes(b"clip")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "x.mp4").write_bytes(b"render")
    return tmp_path


def make(by="planner", **kw):
    return pl.new("Jurassic Park", "proven", {"kind": "hit", "ref": "https://youtube.com/shorts/abc"}, by, **kw)


def to_clip_ready(card):
    pl.edit(card, DRAFT, "maker")
    pl.advance(card, "drafted", "maker")
    pl.record(card, "facts", {"verdict": "pass", "claims": []}, "checker")
    pl.advance(card, "fact_checked", "checker")
    pl.edit(card, CLIP, "maker")
    pl.advance(card, "clip_ready", "maker")
    return card


def to_rendered(card, date="2026-12-01", slot="5"):
    to_clip_ready(card)
    pl.edit(card, {"date": date, "slot": slot}, "conductor")
    pl.record(card, "render", {"file": "out/x.mp4"}, "renderer")
    pl.record(card, "preflight", {"passed": True, "errors": [], "warnings": []}, "renderer")
    pl.advance(card, "rendered", "renderer")
    return card


def to_qc_passed(card, **kw):
    to_rendered(card, **kw)
    pl.record(card, "qc", {"verdict": "pass"}, "checker")
    pl.advance(card, "qc_passed", "checker")
    return card


def write_queue(ws, rows):
    fields = ["id", "file", "title", "publish_at_utc", "status", "video_id"]
    with (ws / "out" / "upload_queue.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def read_queue(ws):
    with (ws / "out" / "upload_queue.csv").open(newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


# ---------------------------------------------------------------- the trip

def test_full_trip_and_ids(ws):
    card = make()
    assert card["id"] == "01_jurassic" and card["status"] == "idea"
    to_qc_passed(card)
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2026-12-01T22:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    pl.record(card, "upload", {"published_at_utc": "2026-12-01T22:30:05Z"}, "uploader")
    pl.advance(card, "published", "uploader")
    pl.record(card, "metrics", {"views_48h": 1200}, "numbers")
    pl.advance(card, "measured", "numbers")
    pl.save(card)
    assert pl.load("01_jurassic")["status"] == "measured"
    assert [h["to"] for h in card["history"] if h.get("to")] == pl.STEPS
    assert pl.check_all() == []
    assert make()["id"] == "02_jurassic"
    assert pl.resolve("2") == "02_jurassic" and pl.resolve("01") == "01_jurassic"


def test_only_the_next_step(ws):
    card = make()
    with pytest.raises(pl.CardError, match="next step is drafted"):
        pl.advance(card, "fact_checked", "checker")


def test_each_step_has_one_owner(ws):
    card = make()
    pl.edit(card, DRAFT, "maker")
    with pytest.raises(pl.CardError, match="maker's step"):
        pl.advance(card, "drafted", "checker")
    pl.advance(card, "drafted", "maker")
    with pytest.raises(pl.CardError, match="cannot record facts"):
        pl.record(card, "facts", {"verdict": "pass"}, "maker")
    pl.record(card, "facts", {"verdict": "pass"}, "checker")
    with pytest.raises(pl.CardError, match="checker's step"):
        pl.advance(card, "fact_checked", "maker")
    pl.advance(card, "fact_checked", "t3")          # the workshop may do any step by hand...
    assert card["history"][-1]["by"] == "t3"        # ...and it shows


def test_a_step_needs_its_fields(ws):
    card = make()
    with pytest.raises(pl.CardError, match="fact is empty"):
        pl.advance(card, "drafted", "maker")
    pl.edit(card, {**DRAFT, "highlight": "metal claws"}, "maker")
    with pytest.raises(pl.CardError, match="highlight phrase is not in the fact"):
        pl.advance(card, "drafted", "maker")
    pl.edit(card, {"highlight": "guitar string", "series": "made_up"}, "maker")
    with pytest.raises(pl.CardError, match="series 'made_up'"):
        pl.advance(card, "drafted", "maker")


def test_a_failed_check_cannot_pass(ws):
    card = make()
    pl.edit(card, DRAFT, "maker")
    pl.advance(card, "drafted", "maker")
    pl.record(card, "facts", {"verdict": "fail", "reason": "source 2 does not say it"}, "checker")
    with pytest.raises(pl.CardError, match="no passing fact check"):
        pl.advance(card, "fact_checked", "checker")


def test_pin_and_clip_are_required(ws):
    card = make()
    pl.edit(card, DRAFT, "maker")
    pl.advance(card, "drafted", "maker")
    pl.record(card, "facts", {"verdict": "pass"}, "checker")
    pl.advance(card, "fact_checked", "checker")
    pl.edit(card, {**CLIP, "callouts": "", "clip_path": "clips/missing.mp4"}, "maker")
    with pytest.raises(pl.CardError) as err:
        pl.advance(card, "clip_ready", "maker")
    assert "no emoji pin" in str(err.value) and "clip file not found" in str(err.value)
    assert pl.pin_problems(pl.NO_PIN) == []          # no pin on purpose (a wrong one was dropped) is allowed


def test_render_needs_a_day_and_slot(ws):
    card = to_clip_ready(make())
    pl.record(card, "render", {"file": "out/x.mp4"}, "renderer")
    pl.record(card, "preflight", {"passed": True}, "renderer")
    with pytest.raises(pl.CardError, match="date must be"):
        pl.advance(card, "rendered", "renderer")
    with pytest.raises(pl.CardError, match="slot must be 1 to 8"):
        pl.edit(card, {"slot": "9"}, "conductor")


# ---------------------------------------------------------------- changed content goes back through its gate

def test_changing_a_checked_fact_sends_it_back(ws):
    card = to_qc_passed(make())
    drop = pl.edit(card, {"title": "A New Title About the Guitar String"}, "maker")
    assert drop == "drafted" and card["status"] == "drafted"
    assert "facts" not in card["checks"] and "qc" not in card["checks"] and card["render"] == {}


def test_changing_the_look_sends_it_back_to_render(ws):
    card = to_qc_passed(make())
    drop = pl.edit(card, {"callouts": PIN.replace("700", "640")}, "maker")
    assert drop == "clip_ready" and card["status"] == "clip_ready"
    assert card["checks"]["facts"]["verdict"] == "pass"          # the facts did not change
    assert "qc" not in card["checks"] and "preflight" not in card["checks"]


def test_moving_the_day_keeps_the_checks(ws):
    card = to_qc_passed(make())
    assert pl.edit(card, {"date": "2026-12-02"}, "conductor") is None
    assert card["status"] == "qc_passed"


def test_who_may_edit(ws):
    card = make()
    with pytest.raises(pl.CardError, match="checker cannot change"):
        pl.edit(card, {"title": "x"}, "checker")
    with pytest.raises(pl.CardError, match="planner can only change"):
        pl.edit(card, {"fact": "x"}, "planner")
    with pytest.raises(pl.CardError, match="unknown field"):
        pl.edit(card, {"titel": "x"}, "maker")


def test_locked_once_uploaded(ws):
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2026-12-01T22:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    with pytest.raises(pl.CardError, match="already on YouTube"):
        pl.edit(card, {"title": "x"}, "maker")
    with pytest.raises(pl.CardError, match="has been uploaded"):
        pl.reopen(card, "drafted", "t3", "try again")


# ---------------------------------------------------------------- reject, veto, reopen

def test_reject_needs_a_reason_and_reopen_brings_it_back(ws):
    card = to_rendered(make())
    with pytest.raises(pl.CardError, match="needs a reason"):
        pl.reject(card, "checker", "  ")
    pl.reject(card, "checker", "the label covers the T-rex")
    assert card["status"] == "rejected" and card["rejected"]["from"] == "rendered"
    with pytest.raises(pl.CardError, match="only reopen"):
        pl.advance(card, "qc_passed", "checker")
    with pytest.raises(pl.CardError, match="only T3 or you"):
        pl.reopen(card, "clip_ready", "maker", "fixed")
    pl.reopen(card, "clip_ready", "t3", "label moved")
    assert card["status"] == "clip_ready" and card["render"] == {} and card["rejected"] is None


def test_veto_after_upload_flags_a_takedown(ws):
    card = to_qc_passed(make())
    pl.record(card, "upload", {"video_id": "vid1", "publish_at_utc": "2026-12-01T22:30:00Z"}, "uploader")
    pl.advance(card, "scheduled", "uploader")
    pl.reject(card, "you", "vetoed")
    pl.save(card)
    assert card["upload"]["needs_takedown"] is True
    assert any("taken down" in p for p in pl.check_all())


# ---------------------------------------------------------------- merge, queue, sync

def test_merge_writes_only_ready_cards(ws):
    idea = make()
    ready = to_clip_ready(make())
    pl.edit(ready, {"date": "2026-12-01", "slot": "5"}, "conductor")
    spare = to_clip_ready(make(spare=True))
    dropped = to_clip_ready(make())
    pl.reject(dropped, "checker", "weak")
    for c in (idea, ready, spare, dropped):
        pl.save(c)
    changes = pl.merge()
    with (ws / "content.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [r["id"] for r in rows] == [ready["id"]]
    assert rows[0]["status"] == "pending" and rows[0]["source_ok"] == "yes"
    pl.edit(spare, {"date": "2026-12-01"}, "planner")             # a spare with its day: rendered early
    pl.save(spare)                                                # so it is ready to cover a slot at 14:20
    pl.merge()
    with (ws / "content.csv").open(newline="", encoding="utf-8") as f:
        by_id = {r["id"]: r for r in csv.DictReader(f)}
    assert spare["id"] in by_id and by_id[spare["id"]]["slot"] == ""
    import make_batch
    assert make_batch.publish_at(by_id[spare["id"]]) == ""         # no slot, no publish time, never approved
    assert rows[0]["callouts"] == PIN and list(rows[0].keys()) == pl.CSV_FIELDS
    assert changes and pl.check_all() == []
    assert pl.merge() == []                                        # nothing changed, nothing written


def test_merge_refuses_a_hand_edited_file(ws):
    card = to_clip_ready(make())
    pl.edit(card, {"date": "2026-12-01", "slot": "5"}, "conductor")
    pl.save(card)
    pl.merge()
    (ws / "content.csv").write_text((ws / "content.csv").read_text(encoding="utf-8").replace(
        "Jurassic Park's", "JP's"), encoding="utf-8")
    assert "changed by hand" in " ".join(pl.check_all())
    pl.edit(card, {"slot": "6"}, "conductor")
    pl.save(card)
    with pytest.raises(pl.CardError, match="changed by hand"):
        pl.merge()
    pl.merge(force=True)
    assert len(list((ws / "pipeline" / "backups").glob("content.*.csv"))) == 1
    assert "JP's" not in (ws / "content.csv").read_text(encoding="utf-8")


def test_first_merge_needs_every_row_to_have_a_card(ws):
    (ws / "content.csv").write_text("id,movie\n99_orphan,Orphan\n", encoding="utf-8")
    with pytest.raises(pl.CardError, match="no card: 99_orphan"):
        pl.merge()


def test_queue_approval_follows_the_card_and_sync_reads_uploads(ws, monkeypatch):
    monkeypatch.setattr(pl, "within_horizon", lambda card, now=None: True)
    card = to_rendered(make())
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "file": "out/x.mp4", "status": "review", "publish_at_utc": "old"}])
    pl.merge()
    q = read_queue(ws)[card["id"]]
    assert q["status"] == "review" and q["publish_at_utc"] == "2026-12-01T21:30:00Z"
    pl.record(card, "qc", {"verdict": "pass"}, "checker")
    pl.advance(card, "qc_passed", "checker")
    pl.save(card)
    pl.merge()
    assert read_queue(ws)[card["id"]]["status"] == "approved"
    # the uploader marks it uploaded; sync moves the card on
    write_queue(ws, [{"id": card["id"], "file": "out/x.mp4", "status": "uploaded", "video_id": "vid1",
                      "publish_at_utc": "2026-12-01T21:30:00Z"}])
    notes = pl.sync()
    assert notes == [f"{card['id']}: scheduled (vid1, 2026-12-01T21:30:00Z)"]
    assert pl.load(card["id"])["status"] == "scheduled"


def test_a_queued_row_takes_the_cards_title_with_its_mood_emoji(ws, monkeypatch):
    """A row rendered before the emoji rule (2026-11-18) still uploads with it; an uploaded row is never touched."""
    import make_batch
    monkeypatch.setitem(make_batch.CFG, "title_emoji", {"funny": "😂", "default": "😳"})
    card = to_qc_passed(make())
    card["content"].update(title="The Cup Was a REAL Guitar String | Jurassic Park (1993)", emotion="funny")
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "title": "Rendered before the rule", "status": "review"}])
    pl.merge()
    assert read_queue(ws)[card["id"]]["title"] == "The Cup Was a REAL Guitar String 😂 | Jurassic Park (1993)"
    write_queue(ws, [{"id": card["id"], "title": "Already on YouTube", "status": "uploaded", "video_id": "v1"}])
    pl.merge()
    assert read_queue(ws)[card["id"]]["title"] == "Already on YouTube"


def test_a_veto_before_upload_unapproves_the_queue_row(ws):
    card = to_qc_passed(make())
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "status": "approved", "publish_at_utc": "2026-12-01T21:30:00Z"}])
    pl.reject(card, "you", "vetoed")
    pl.save(card)
    pl.merge()
    assert read_queue(ws)[card["id"]]["status"] == "rejected"


def test_sync_alerts_on_an_upload_that_skipped_the_gates(ws):
    card = to_rendered(make())
    pl.save(card)
    write_queue(ws, [{"id": card["id"], "status": "uploaded", "video_id": "vid9"}])
    assert pl.sync()[0].startswith("ALERT")


# ---------------------------------------------------------------- import

def test_import_round_trip(ws):
    fields = pl.CSV_FIELDS
    good = {f: "" for f in fields}
    good.update(id="08_jurassic", date="2026-11-22", slot="5", movie="Jurassic Park", status="pending",
                source_ok="yes", disclosure="yes", slot_type="experiment", **DRAFT, **CLIP)
    test = {f: "" for f in fields}
    test.update(id="01_meetdave", movie="Meet Dave", status="done", source_ok="no", notes="INTERNAL TEST - placeholder")
    with (ws / "content.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows([test, good])
    made = {c["id"]: c for c in pl.import_rows()}
    assert made["01_meetdave"]["status"] == "rejected"
    assert made["08_jurassic"]["status"] == "clip_ready"
    assert made["08_jurassic"]["checks"]["facts"]["method"] == "manual"
    pl.merge()
    with (ws / "content.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows == [good]                                # the real row comes back exactly as it was
    assert pl.check_all() == []


def test_bad_ids_are_refused(ws):
    for ref in ("../evil", "abc", "1_"):
        with pytest.raises(pl.CardError):
            pl.resolve(ref)


# ---------------------------------------------------------------- the lock and stray files (N4, N5)

def test_an_unreadable_lock_file_still_times_out(ws, monkeypatch):
    """N4: a stat() error other than FileNotFoundError must not loop past the deadline."""
    import time as clock
    lock = ws / "pipeline" / ".lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("someone else", encoding="utf-8")
    real_stat = Path.stat

    def denied(self, *a, **kw):
        if self.name == ".lock":
            raise PermissionError("the lock file cannot be inspected")
        return real_stat(self, *a, **kw)

    monkeypatch.setattr(Path, "stat", denied)
    started = clock.monotonic()
    with pytest.raises(pl.CardError, match="the pipeline is busy; try again in a moment"):
        with pl.lock(timeout=0.2):
            pass
    assert clock.monotonic() - started < 5                  # it timed out, it did not spin forever
    assert lock.read_text(encoding="utf-8") == "someone else"   # and it never deleted a lock it could not read


def test_a_stray_file_is_skipped_by_all_cards_and_the_summary(ws):
    """N5: a stray {} or [] file is not a card, so /api/state and the summary never 500."""
    card = to_qc_passed(make())
    pl.save(card)
    for name, body in (("stray_empty.json", "{}"), ("stray_list.json", "[]"),
                       ("stray_broken.json", "{not json"),
                       ("stray_no_status.json", json.dumps({"id": "03_x"})),
                       ("stray_no_id.json", json.dumps({"status": "idea"}))):
        (pl.CARDS / name).write_text(body, encoding="utf-8")
    assert [c["id"] for c in pl.all_cards()] == [card["id"]]
    s = pl.summary()
    assert s["cards"] == 1 and s["by_status"] == {"qc_passed": 1}
    assert all("stray" not in p for p in s["problems"])
    import dashboard
    assert [c["id"] for c in dashboard.state()["cards"]] == [card["id"]]


def test_each_gate_has_its_own_fix_rounds(ws):
    card = to_clip_ready(make())
    for _ in range(2):                                             # two wording fixes in the fact check
        assert pl.fix_or_reject(card, "checker", "fact check", "clip_ready", ["a word"]) == "fix"
    assert pl.fix_or_reject(card, "checker", "final look", "clip_ready", ["pin on a face"]) == "fix"
    assert card["rescue"]["rounds"] == 1 and card["rescue"]["total"] == 3
    assert pl.fix_or_reject(card, "checker", "fact check", "clip_ready", ["a word"]) == "rejected"


def test_a_finished_video_uploads_only_when_it_goes_out_within_36_hours(ws):
    """First come, first scheduled: a finished video for two days out stays off YouTube, so it can still move up
    into an earlier gap (Shining and Jurassic Park sat uploaded for Saturday and Monday while 11-18 had gaps)."""
    from datetime import datetime, timezone
    card = to_qc_passed(make())
    when = datetime.strptime(pl.publish_time(card), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    from datetime import timedelta
    assert pl.within_horizon(card, now=when - timedelta(hours=30))
    assert not pl.within_horizon(card, now=when - timedelta(hours=40))
