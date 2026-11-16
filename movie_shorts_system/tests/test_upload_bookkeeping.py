# -*- coding: utf-8 -*-
"""N2: a video that uploaded must never be uploaded twice, even when the bookkeeping fails.

The queue CSV can be locked by Excel or a sync tool at the worst moment: right after YouTube
took the upload. These tests mock the service and the upload itself, so nothing leaves this PC.
"""
import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import preflight  # noqa: E402
import publisher  # noqa: E402
import youtube_upload as yu  # noqa: E402
from test_pipeline import ws  # noqa: E402,F401

FIELDS = ["id", "file", "title", "publish_at_utc", "status", "source_ok", "video_id"]


@pytest.fixture
def uploads(ws, monkeypatch):
    """A two-row approved queue, a content.csv, and the log path, all inside the throwaway folder."""
    queue = ws / "out" / "upload_queue.csv"
    queue.parent.mkdir(parents=True, exist_ok=True)
    with queue.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for i, cid in enumerate(("01_jurassic", "02_jurassic"), start=1):
            w.writerow({"id": cid, "file": "out/x.mp4", "title": f"t{i}",
                        "publish_at_utc": f"2099-01-0{i}T21:30:00Z", "status": "approved",
                        "source_ok": "yes"})
    monkeypatch.setattr(preflight, "CONTENT", ws / "content.csv")
    monkeypatch.setattr(preflight, "UPLOAD_LOG", ws / "uploads_log.csv")
    monkeypatch.setattr(preflight, "check_batch",
                        lambda rows, history: {r["id"]: {"errors": [], "warnings": []} for r in rows})
    with (ws / "content.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "movie", "year", "fact", "comment", "series", "slot_type",
                                          "fact_source_url", "fact_source_2", "clip_path", "highlight",
                                          "duration", "callouts", "emotion", "disclosure"])
        w.writeheader()
        for cid in ("01_jurassic", "02_jurassic"):
            w.writerow({"id": cid, "movie": "Jurassic Park", "year": "1993", "fact": "a fact",
                        "comment": "a take", "series": "how_they_did_it", "slot_type": "proven",
                        "fact_source_url": "https://a.example", "fact_source_2": "https://b.example",
                        "clip_path": str(ws / "clips" / "x.mp4"), "highlight": "a fact", "duration": "5",
                        "callouts": "[]", "emotion": "shock", "disclosure": "yes"})
    monkeypatch.setattr(yu, "show_channel", lambda service: None)
    monkeypatch.setattr(yu, "check_channel", lambda service: None)
    monkeypatch.setattr(yu, "add_to_series_playlist", lambda service, content_row, video_id: None)
    monkeypatch.setattr(yu, "MARK_DELAY", 0)
    monkeypatch.setitem(yu.CFG["upload"], "live_enabled", True)
    monkeypatch.setattr(yu, "get_service", lambda: object())
    return queue


def log_ids(ws):
    path = ws / "uploads_log.csv"
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [r["id"] for r in csv.DictReader(f)]


def queue_rows(queue):
    with Path(queue).open(newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def test_a_bookkeeping_failure_logs_the_upload_and_stops_the_run(uploads, ws, monkeypatch, capsys):
    """N2: log first, retry the queue, then stop loudly instead of uploading the next row."""
    uploaded = []

    def upload_one(service, row):
        uploaded.append(row["id"])
        return {"id": f"vid_{row['id']}"}

    def locked_queue(queue_path, cid, video_id):
        raise PermissionError(f"{queue_path} is open in Excel")

    monkeypatch.setattr(yu, "upload_one", upload_one)
    monkeypatch.setattr(yu, "mark_uploaded", locked_queue)

    code = yu.main(["--live", "--all", "--queue", str(uploads)])
    out = capsys.readouterr().out
    assert code == 1
    assert uploaded == ["01_jurassic"]                      # the run stopped, no second upload
    assert log_ids(ws) == ["01_jurassic"]                   # the upload is on record before anything failed
    assert "STOPPING THE RUN" in out and "vid_01_jurassic" in out and "01_jurassic" in out
    assert queue_rows(uploads)["01_jurassic"]["status"] == "approved"    # the queue could not be written
    assert not list(Path(uploads).parent.glob("*.tmp"))      # mark_uploaded left no temp file behind


def test_a_second_run_refuses_an_id_already_in_the_upload_log(uploads, ws, monkeypatch, capsys):
    """N2: the uploads_log.csv is the double-upload guard, not the queue row."""
    with (ws / "uploads_log.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=preflight.LOG_FIELDS)
        w.writeheader()
        w.writerow({"id": "01_jurassic", "video_id": "vid_01_jurassic"})
    uploaded = []
    monkeypatch.setattr(yu, "upload_one",
                        lambda service, row: uploaded.append(row["id"]) or {"id": f"vid_{row['id']}"})

    yu.main(["--live", "--all", "--queue", str(uploads)])
    out = capsys.readouterr().out
    assert uploaded == ["02_jurassic"]                      # the logged row was refused up front
    assert "already in uploads_log.csv" in out
    assert log_ids(ws).count("01_jurassic") == 1


def test_mark_uploaded_raises_when_the_row_is_gone_and_cleans_up_its_temp_file(uploads, ws):
    """N2: a missing row is never a silent no-op, and a failed write leaves no temp file."""
    with pytest.raises(LookupError, match="no longer in"):
        yu.mark_uploaded(uploads, "99_gone", "vid_x")
    rows = queue_rows(uploads)
    assert rows["01_jurassic"]["status"] == "approved"
    assert not [p for p in Path(uploads).parent.iterdir() if p.name.endswith(".tmp")]


def test_mark_uploaded_succeeds_on_a_later_try(uploads, ws, monkeypatch):
    """N2: the retries cover a queue file that was locked for a moment."""
    real = yu.mark_uploaded
    calls = []

    def flaky(queue_path, cid, video_id):
        calls.append(cid)
        if len(calls) < 3:
            raise PermissionError("open in Excel")
        return real(queue_path, cid, video_id)

    monkeypatch.setattr(yu, "mark_uploaded", flaky)
    yu.mark_uploaded_with_retries(uploads, "01_jurassic", "vid_1", tries=5)
    assert len(calls) == 3
    row = queue_rows(uploads)["01_jurassic"]
    assert row["status"] == "uploaded" and row["video_id"] == "vid_1"


def test_the_uploader_uses_the_retries_and_the_log_first(uploads, ws, monkeypatch):
    """N2: the real path logs the upload before it touches the queue, and counts ok after upload."""
    order = []
    monkeypatch.setattr(yu, "log_upload", lambda row, content_row, video_id: order.append(("log", row["id"])))
    monkeypatch.setattr(yu, "mark_uploaded_with_retries",
                        lambda queue_path, cid, video_id: order.append(("mark", cid)))
    monkeypatch.setattr(yu, "upload_one", lambda service, row: (order.append(("upload", row["id"]))
                                                                or {"id": f"vid_{row['id']}"}))
    assert yu.main(["--live", "--all", "--queue", str(uploads)]) == 0
    assert order == [("upload", "01_jurassic"), ("log", "01_jurassic"), ("mark", "01_jurassic"),
                     ("upload", "02_jurassic"), ("log", "02_jurassic"), ("mark", "02_jurassic")]
