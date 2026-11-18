# -*- coding: utf-8 -*-
"""The numbers puller (metrics_pull.py), offline: fake YouTube Data and Analytics clients.

The module used to be called numbers.py and shadowed the standard library; it is imported here the
ordinary way, and nothing ever touches Google.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402
import publisher as pub  # noqa: E402
import metrics_pull as num  # noqa: E402

VID = "vid00000001"                                  # a well-formed 11-character YouTube id
DAY = "2026-11-10"
PIN = json.dumps([{"start": 0.8, "end": 3.4, "emoji": "🤯", "at": [700, 392], "label": "GUITAR STRING"}],
                 ensure_ascii=False)


# ---------------------------------------------------------------- fixtures and helpers

@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"),
                       ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"),
                       ("UPLOAD_LOG", tmp_path / "uploads_log.csv")):
        monkeypatch.setattr(pl, name, path)
    monkeypatch.setattr(pub, "PAUSED", tmp_path / "ops" / "state" / "paused.json")
    monkeypatch.setattr(pub, "COMMANDS", tmp_path / "ops" / "commands")
    monkeypatch.setattr(pub, "DONE", tmp_path / "ops" / "commands" / "done")
    monkeypatch.setitem(pl.CFG, "numbers", {"min_videos_for_collapse": 17, "collapse_ratio": 0.2,
                                           "analytics_lag_days": 3,
                                           "analytics_tz": "America/Los_Angeles",
                                           "latest_stop_days": 60,
                                           "kill_on_privacy_change": False})
    return tmp_path


@pytest.fixture
def kills(monkeypatch):
    seen = []
    monkeypatch.setattr(pub, "kill",
                        lambda reason: seen.append(reason) or ({"paused": True, "reason": reason}, [], []))
    return seen


def vid(n):
    return f"vid{n:08d}"


def day_row(day, views=1000, avg=50.0):
    """One Analytics day row: day + the nine METRICS columns."""
    return [day, views, views, 30.0, 12.5, avg, 10, 5, 2, 1]


def day_rows(start, days, views=1000, avg=50.0):
    first = date.fromisoformat(start)
    return [day_row((first + timedelta(days=i)).isoformat(), views, avg) for i in range(days)]


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeYouTube:
    """videos().list: only the ids that still exist come back, exactly like the real API."""

    def __init__(self, items):
        self.items = {item["id"]: item for item in items}
        self.calls = []

    def videos(self):
        return self

    def list(self, part=None, id=None):
        self.calls.append(id)
        ids = [v for v in str(id or "").split(",") if v]
        return _Call(lambda: {"items": [self.items[v] for v in ids if v in self.items]})


class FakeAnalytics:
    """reports().query: rows keyed by ("id,id", dimensions); no key means 'not yet'.

    Day rows are filtered by startDate/endDate, like the real report. A dimensions="video" query
    without a prepared key builds its rows from `per_video`.
    """

    def __init__(self, rows=None, per_video=None):
        self.rows = rows or {}
        self.per_video = per_video or {}
        self.queries = []

    def reports(self):
        return self

    def query(self, **params):
        self.queries.append(params)
        ids = [v for v in str(params.get("filters") or "").split("==", 1)[-1].split(",") if v]
        dims = params.get("dimensions")
        metrics = [m.strip() for m in str(params.get("metrics") or "").split(",")]
        names = ([dims] if dims else []) + metrics
        rows = self.rows.get((",".join(ids), dims))
        if rows is None and dims == "video":
            rows = [[vid_id] + list(self.per_video[vid_id]) for vid_id in ids if vid_id in self.per_video]
        rows = list(rows or [])
        if rows and dims and "day" in str(dims).split(","):
            start, end = str(params.get("startDate") or ""), str(params.get("endDate") or "")
            rows = [row for row in rows if start <= str(row[0]) <= end]
        return _Call(lambda: {"columnHeaders": [{"name": n} for n in names], "rows": rows})


def video_item(video_id=VID, privacy="public", upload_status="processed",
               published_at="2026-11-01T21:30:05Z"):
    return {"id": video_id, "snippet": {"publishedAt": published_at, "title": "A video"},
            "status": {"privacyStatus": privacy, "uploadStatus": upload_status},
            "statistics": {"viewCount": "100"}}


def make_card(cid="01_jurassic", status="published", video_id=VID, published="2026-11-01",
              published_at=None, publish_at=None, metrics=None, series="on_set", slot_type="proven"):
    at = published_at if published_at is not None else (f"{published}T21:30:05Z" if published else "")
    when = publish_at if publish_at is not None else (f"{published}T21:30:00Z" if published else "")
    upload = {"video_id": video_id}
    if when:
        upload["publish_at_utc"] = when
    if at:
        upload["published_at_utc"] = at
    card = {
        "id": cid, "status": status, "spare": False,
        "content": {"movie": "Jurassic Park", "year": "1993",
                    "fact": "The ripples came from a guitar string under the car.",
                    "highlight": "guitar string",
                    "title": "Jurassic Park's Rippling Water Was a Guitar String",
                    "comment": "One plastic cup and a patient supervisor.", "series": series,
                    "fact_source_url": "https://a.example/1", "fact_source_2": "https://b.example/2",
                    "slot_type": slot_type, "date": published, "slot": "5",
                    "clip_source": "https://www.youtube.com/watch?v=abc", "clip_path": "clips/x.mp4",
                    "duration": "6", "callouts": PIN, "disclosure": "yes"},
        "backing": {"kind": "hit", "ref": "https://youtu.be/abc"},
        "checks": {"facts": {"verdict": "pass"}, "preflight": {"passed": True},
                   "qc": {"verdict": "pass"}},
        "render": {"file": "out/x.mp4"}, "upload": upload, "metrics": metrics or {},
        "rejected": None, "history": [],
    }
    pl.save(card)
    return card


def loaded(cid="01_jurassic"):
    return pl.load(cid)


# ---------------------------------------------------------------- statuses

def test_a_scheduled_video_that_goes_public_becomes_published(ws, kills):
    make_card(status="scheduled", published_at="")
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=FakeAnalytics())
    card = loaded()
    assert card["status"] == "published"
    assert card["upload"]["published_at_utc"] == "2026-11-01T21:30:05Z"
    assert card["history"][-1]["by"] == "uploader"
    assert out["published"] == ["01_jurassic"] and not kills


def test_the_live_check_marks_a_video_live_once_its_time_has_passed(ws, kills):
    """The morning pull alone left the Pattinson video scheduled all day: it went public at 05:40 India time, ten
    minutes after the 05:30 pull (2026-11-18). The conductor's live check reads only the videos whose time passed."""
    from datetime import datetime, timezone
    make_card(status="scheduled", published_at="", publish_at="2026-11-18T00:10:00Z")
    yt = FakeYouTube([video_item(published_at="2026-11-18T00:10:03Z")])
    early = num.went_live(now=datetime(2026, 11, 18, 0, 5, tzinfo=timezone.utc), youtube=yt)
    assert early["checked"] == [] and yt.calls == []                  # not its time yet: no call at all
    out = num.went_live(now=datetime(2026, 11, 18, 0, 40, tzinfo=timezone.utc), youtube=yt)
    card = loaded()
    assert out["published"] == ["01_jurassic"] and card["status"] == "published" and len(yt.calls) == 1
    assert card["upload"]["published_at_utc"] == "2026-11-18T00:10:03Z" and not kills
    again = num.went_live(now=datetime(2026, 11, 18, 1, 40, tzinfo=timezone.utc), youtube=yt)
    assert again["checked"] == [] and len(yt.calls) == 1               # live already: nothing left to read


def test_the_live_check_waits_while_youtube_still_has_it_private(ws, kills):
    from datetime import datetime, timezone
    make_card(status="scheduled", published_at="", publish_at="2026-11-18T00:10:00Z")
    out = num.went_live(now=datetime(2026, 11, 18, 0, 11, tzinfo=timezone.utc),
                        youtube=FakeYouTube([video_item(privacy="private")]))
    assert out["checked"] == ["01_jurassic"] and not out["published"] and not out["problems"]
    assert loaded()["status"] == "scheduled" and not kills


def test_the_live_check_treats_a_removed_video_like_the_pull_does(ws, kills):
    from datetime import datetime, timezone
    make_card(status="scheduled", published_at="", publish_at="2026-11-18T00:10:00Z")
    out = num.went_live(now=datetime(2026, 11, 18, 0, 40, tzinfo=timezone.utc), youtube=FakeYouTube([]))
    assert "no longer on YouTube" in loaded()["upload"]["problem"]
    assert len(kills) == 1 and out["kills"] == kills and loaded()["upload"].get("kill_done_at")


def test_a_removed_video_alerts_and_kills_once(ws, kills):
    make_card()
    out = num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    card = loaded()
    assert "no longer on YouTube" in card["upload"]["problem"]
    assert out["problems"] and "no longer on YouTube" in out["problems"][0]["problem"]
    assert len(kills) == 1
    assert kills[0].endswith("no longer on YouTube (deleted or blocked)")
    assert card["upload"].get("kill_done_at")
    num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    assert len(kills) == 1                              # the same problem does not kill twice


def test_a_rejected_upload_status_alerts_and_kills(ws, kills):
    make_card(status="scheduled", published_at="")
    item = video_item(privacy="private", upload_status="rejected")
    item["status"]["rejectionReason"] = "copyright"
    num.pull(today=DAY, youtube=FakeYouTube([item]), analytics=FakeAnalytics())
    assert "rejected" in loaded()["upload"]["problem"] and "copyright" in loaded()["upload"]["problem"]
    assert kills and "YouTube says the upload is rejected (copyright)" in kills[0]


def test_a_privacy_change_on_a_live_video_is_a_note_not_a_kill(ws, kills):
    make_card(status="published")
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item(privacy="unlisted")]),
                   analytics=FakeAnalytics())
    assert "unlisted" in loaded()["upload"]["problem"]
    assert out["kills"] == [] and not kills
    assert any("privacy" in p["problem"] for p in out["problems"])


def test_a_privacy_change_kills_only_when_the_config_asks_for_it(ws, kills, monkeypatch):
    monkeypatch.setitem(pl.CFG, "numbers", {**pl.CFG["numbers"], "kill_on_privacy_change": True})
    make_card(status="published")
    num.pull(today=DAY, youtube=FakeYouTube([video_item(privacy="unlisted")]), analytics=FakeAnalytics())
    assert kills and "unlisted" in kills[0]


def with_region(rule, **kw):
    return {**video_item(**kw), "contentDetails": {"duration": "PT9S", "regionRestriction": rule}}


def test_a_claim_that_blocks_the_video_in_the_us_is_its_slots_problem_never_a_kill(ws, kills):
    """Role Models and Superman got copyright claims on 2026-11-18 that only track them: Studio files them under
    "Other notices" and they play everywhere. A claim that blocks the US is different: the slot's viewers can't
    watch it, so the goal bar must not count it. It clears itself when the block lifts."""
    make_card(status="scheduled", published_at="")
    out = num.pull(today=DAY, youtube=FakeYouTube([with_region({"blocked": ["DE", "US"]})]),
                   analytics=FakeAnalytics())
    card = loaded()
    assert "blocks it in the US" in card["upload"]["problem"] and card["status"] == "scheduled"
    assert out["kills"] == [] and not kills and out["problems"][0]["id"] == "01_jurassic"
    slot = pl.day_goal("2026-11-01", cards=[card])["slots"][0]
    assert slot["id"] == "01_jurassic" and slot["state"] == "problem"
    num.pull(today=DAY, youtube=FakeYouTube([with_region({"blocked": ["DE"]})]), analytics=FakeAnalytics())
    card = loaded()                                    # blocked only in Germany: fine, and it is live now
    assert not card["upload"].get("problem") and card["status"] == "published" and not kills


def test_a_video_allowed_only_outside_the_us_is_blocked_there(ws, kills):
    make_card(status="published")
    num.pull(today=DAY, youtube=FakeYouTube([with_region({"allowed": ["GB", "IN"]})]), analytics=FakeAnalytics())
    assert "US" in loaded()["upload"]["problem"] and not kills
    assert not num.blocked_in(with_region({"allowed": ["US"]})) and not num.blocked_in(video_item())
    assert num.blocked_in(with_region({"allowed": []}))           # an empty allow list: blocked everywhere


# ---------------------------------------------------------------- snapshots

def test_snapshots_are_taken_once_and_never_overwritten(ws, kills):
    old_d2 = {"views": 111, "days": 2, "at": "2026-11-03T00:00:00Z"}
    make_card(metrics={"d2": old_d2})
    first = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 10),
                           (VID, "country"): [["US", 50], ["IN", 50]]})
    num.pull(today="2026-11-11", youtube=FakeYouTube([video_item()]), analytics=first)
    card = loaded()
    assert card["metrics"]["d2"] == old_d2                 # the kept snapshot is never touched
    assert card["metrics"]["d7"]["views"] == 7000          # 7 days x 1,000 views
    assert card["metrics"]["latest"]["views"] == 10000     # Nov 1..10, the real last day

    second = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 11, views=5000),
                            (VID, "country"): [["US", 50], ["IN", 50]]})
    num.pull(today="2026-11-11", youtube=FakeYouTube([video_item()]), analytics=second)
    card = loaded()
    assert card["metrics"]["d7"]["views"] == 7000           # still not overwritten on a later run
    assert card["metrics"]["latest"]["views"] == 55000      # latest follows every run


def test_an_old_video_gets_its_d2_d7_and_d28_in_one_run(ws, kills):
    make_card(published="2026-10-01")
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-10-01", 41),
                               (VID, "country"): [["US", 100], ["IN", 900]]})
    num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=analytics)
    card = loaded()
    assert {"d2", "d7", "d28", "latest"} <= set(card["metrics"])
    assert card["metrics"]["d2"] == {
        **card["metrics"]["d2"], "days": 2, "from": "2026-10-01", "to": "2026-10-02"}
    assert card["metrics"]["d7"]["days"] == 7 and card["metrics"]["d7"]["to"] == "2026-10-07"
    assert card["metrics"]["d28"]["days"] == 28 and card["metrics"]["d28"]["to"] == "2026-10-28"
    assert card["status"] == "measured"


def test_empty_analytics_rows_are_not_yet_not_zero(ws, kills):
    make_card()
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=FakeAnalytics())
    card = loaded()
    assert card["metrics"] == {}
    assert card["status"] == "published"
    assert out["not_yet"] == ["01_jurassic"]


def test_a_published_card_turns_measured_after_its_d7(ws, kills):
    make_card()
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 12, views=280, avg=61.5),
                               (VID, "country"): [["US", 300], ["IN", 700]]})
    out = num.pull(today="2026-11-11", youtube=FakeYouTube([video_item()]), analytics=analytics)
    card = loaded()
    assert card["status"] == "measured"
    assert card["history"][-1]["by"] == "numbers"
    assert out["measured"] == ["01_jurassic"]
    assert card["metrics"]["d7"]["avg_view_percentage"] == 61.5
    assert card["metrics"]["d7"]["views"] == 1960


def test_us_share_is_us_views_over_all_views(ws, kills):
    make_card()
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 12),
                               (VID, "country"): [["US", 250], ["IN", 750]]})
    num.pull(today="2026-11-11", youtube=FakeYouTube([video_item()]), analytics=analytics)
    assert loaded()["metrics"]["latest"]["us_share"] == 0.25
    assert loaded()["metrics"]["d7"]["us_share"] == 0.25


def test_videos_are_fetched_fifty_at_a_time(ws, kills):
    for i in range(1, 52):
        make_card(cid=f"{i:02d}_x", video_id=vid(i), status="scheduled", published="")
    youtube = FakeYouTube([video_item(vid(i), privacy="private") for i in range(1, 52)])
    num.pull(today=DAY, youtube=youtube, analytics=FakeAnalytics())
    assert len(youtube.calls) == 2                        # 50 + 1
    assert all(len(call.split(",")) <= 50 for call in youtube.calls)


# ---------------------------------------------------------------- Analytics lag and Pacific days

def test_a_snapshot_waits_for_the_analytics_lag(ws, kills):
    make_card()
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 10)})
    num.pull(today="2026-11-05", youtube=FakeYouTube([video_item()]), analytics=analytics)
    assert "d2" not in loaded()["metrics"]                 # 4 days old: 2 + 3 are needed
    assert loaded()["metrics"]["latest"]["to"] == "2026-11-05"
    num.pull(today="2026-11-06", youtube=FakeYouTube([video_item()]), analytics=analytics)
    d2 = loaded()["metrics"]["d2"]
    assert d2["from"] == "2026-11-01" and d2["to"] == "2026-11-02" and d2["days"] == 2


def test_the_latest_snapshot_is_labelled_with_its_real_last_day(ws, kills):
    make_card()
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 3)})   # Nov 1..3 only
    num.pull(today="2026-11-05", youtube=FakeYouTube([video_item()]), analytics=analytics)
    latest = loaded()["metrics"]["latest"]
    assert latest["to"] == "2026-11-03" and latest["days"] == 3
    assert latest["partial"] is True


def test_a_snapshot_is_not_frozen_while_the_daily_report_is_behind(ws, kills):
    make_card()
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 1)})   # only the first day
    num.pull(today="2026-11-06", youtube=FakeYouTube([video_item()]), analytics=analytics)
    assert "d2" not in loaded()["metrics"]                 # the window must really reach Nov 2
    assert "latest" in loaded()["metrics"]


def test_a_late_utc_publish_starts_on_the_previous_pacific_day(ws, kills):
    make_card(published="", published_at="2026-11-02T02:30:00Z", publish_at="2026-11-02T02:30:00Z")
    assert num.publish_date(loaded()) == date(2026, 11, 1)  # 18:30 PT the evening before
    analytics = FakeAnalytics({(VID, "day"): day_rows("2026-11-01", 12),
                               (VID, "country"): [["US", 1]]})
    num.pull(today="2026-11-11", youtube=FakeYouTube([video_item()]), analytics=analytics)
    d7 = loaded()["metrics"]["d7"]
    assert d7["from"] == "2026-11-01" and d7["to"] == "2026-11-07"


def test_today_defaults_to_the_pacific_day(ws, monkeypatch):
    monkeypatch.setattr(num, "analytics_today", lambda: date(2026, 11, 11))
    make_card()
    out = num.pull(youtube=FakeYouTube([video_item()]), analytics=FakeAnalytics())
    assert out["date"] == "2026-11-11"


# ---------------------------------------------------------------- batching and the 60-day stop

def test_latest_polling_stops_sixty_days_after_publish(ws, kills):
    make_card(status="measured", published="2026-08-12",
              metrics={"d2": {"views": 1, "days": 2}, "d7": {"views": 2, "days": 7},
                       "d28": {"views": 3, "days": 28}})
    analytics = FakeAnalytics()
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=analytics)
    assert analytics.queries == []                        # 90 days on: the frozen snapshots stand
    assert out["not_yet"] == []
    assert loaded()["metrics"]["d7"] == {"views": 2, "days": 7}


def test_many_videos_are_batched_into_one_analytics_query(ws):
    for i in range(1, 202):
        make_card(cid=f"{i:03d}_x", video_id=vid(i), status="measured", published="2026-11-09")
    youtube = FakeYouTube([video_item(vid(i)) for i in range(1, 202)])
    analytics = FakeAnalytics(per_video={vid(i): [100, 100, 30.0, 12.5, 50.0, 10, 5, 2, 1]
                                         for i in range(1, 202)})
    out = num.pull(today="2026-11-10", youtube=youtube, analytics=analytics)
    batch = [q for q in analytics.queries if q.get("dimensions") == "video"]
    assert len(batch) == 2                                # 200 ids + 1
    sizes = [len(q["filters"].split("==", 1)[1].split(",")) for q in batch]
    assert all(size <= 200 for size in sizes) and sum(sizes) == 201
    assert out["not_yet"] == []
    assert loaded("001_x")["metrics"]["latest"]["views"] == 100


# ---------------------------------------------------------------- the reach-collapse switch

def _d2_cards(before, recent, days=2):
    cards = []
    start = date(2026, 9, 1)
    for i, views in enumerate(list(before) + list(recent)):
        day = start + timedelta(days=i)
        cards.append({"id": f"{i + 1:02d}_x", "status": "measured", "content": {"date": day.isoformat()},
                      "upload": {"published_at_utc": f"{day.isoformat()}T21:30:00Z"},
                      "metrics": {"d2": {"views": views, "days": days}}})
    return cards


SETTINGS = {"min_videos_for_collapse": 17, "collapse_ratio": 0.2}


def test_reach_collapse_fires_when_the_last_three_videos_fall_off():
    out = num.reach_collapse(_d2_cards([1000] * 14, [100, 90, 110]), SETTINGS)
    assert out["triggered"] is True
    assert out["message"].startswith("reach collapse:") and "3 vs 14" in out["message"]
    assert out["recent"] == 100 and out["before"] == 1000


def test_reach_holds_when_the_last_three_videos_hold():
    out = num.reach_collapse(_d2_cards([1000] * 14, [900, 1000, 1100]), SETTINGS)
    assert out["triggered"] is False
    assert out["message"].startswith("reach holds:") and "3 vs 14" in out["message"]


def test_ten_to_sixteen_videos_cannot_judge_reach():
    for count in (10, 16):
        out = num.reach_collapse(_d2_cards([1000] * (count - 3), [1, 1, 1]), SETTINGS)
        assert out["triggered"] is False
        assert f"only {count} complete video(s)" in out["message"] and "17 are needed" in out["message"]


def test_zero_or_incomplete_d2_snapshots_never_fire_the_collapse():
    cards = _d2_cards([1000] * 14, [100, 90, 110])
    cards[-1]["metrics"]["d2"]["views"] = 0
    assert num.reach_collapse(cards, SETTINGS)["triggered"] is False

    cards = _d2_cards([1000] * 14, [100, 90, 110])
    cards[-1]["metrics"]["d2"] = {"views": 110}           # no complete 2-day window
    assert num.reach_collapse(cards, SETTINGS)["triggered"] is False

    cards = _d2_cards([1000] * 14, [100, 90, 110])
    cards[-1]["metrics"] = {}                             # no recent data at all
    assert num.reach_collapse(cards, SETTINGS)["triggered"] is False


def test_rejected_cards_are_left_out_of_the_reach_test():
    cards = _d2_cards([1000] * 14, [100, 90, 110])
    for card in cards[-3:]:
        card["status"] = "rejected"
    out = num.reach_collapse(cards, SETTINGS)
    assert out["videos"] == 14 and out["triggered"] is False

    good = _d2_cards([1000] * 14, [100, 90, 110])
    rejected = _d2_cards([1], [])
    rejected[0].update(id="99_x", status="rejected")
    out = num.reach_collapse(good + rejected, SETTINGS)
    assert out["videos"] == 17 and out["triggered"] is True


# ---------------------------------------------------------------- the kill switch

def test_a_failed_kill_is_retried_on_the_next_pull(ws, monkeypatch):
    make_card()
    calls = {"n": 0, "reasons": []}

    def flaky(reason):
        calls["n"] += 1
        calls["reasons"].append(reason)
        if calls["n"] == 1:
            raise pl.CardError("the pipeline is busy; try again in a moment")
        return {"paused": True, "reason": reason}, [], []

    monkeypatch.setattr(pub, "kill", flaky)
    first = num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    assert first["kills"] == []
    assert any("kill FAILED, will retry" in note for note in first["notes"])
    assert "kill_done_at" not in loaded()["upload"]

    second = num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    assert len(second["kills"]) == 1 and "no longer on YouTube" in second["kills"][0]
    assert loaded()["upload"].get("kill_done_at")
    assert calls["n"] == 2

    third = num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    assert third["kills"] == [] and calls["n"] == 2       # a done kill is never pressed again


def test_a_missing_publish_date_is_a_note_not_a_kill(ws, kills):
    make_card(status="published", published="")
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=FakeAnalytics())
    assert out["problems"] and "no publish date" in out["problems"][0]["problem"]
    assert out["kills"] == [] and not kills
    assert not loaded()["upload"].get("kill_done_at")


def test_a_malformed_video_id_is_a_note_not_a_kill(ws, kills):
    make_card(video_id="vid1")
    out = num.pull(today=DAY, youtube=FakeYouTube([]), analytics=FakeAnalytics())
    assert out["problems"] and "not a YouTube id" in out["problems"][0]["problem"]
    assert out["kills"] == [] and not kills


# ---------------------------------------------------------------- dry run, robustness and the command line

def test_dry_run_writes_nothing_and_calls_nothing(ws, kills):
    make_card(status="scheduled", published_at="")
    before = json.loads(pl.card_path("01_jurassic").read_text(encoding="utf-8"))

    class Exploding:
        def __getattr__(self, name):
            raise AssertionError(f"a dry run must not touch the API ({name})")

    out = num.pull(today=DAY, youtube=Exploding(), analytics=Exploding(), dry_run=True)
    after = json.loads(pl.card_path("01_jurassic").read_text(encoding="utf-8"))
    assert after == before and not kills
    assert out["dry_run"] and out["plan"][0]["id"] == "01_jurassic"


def test_a_broken_metrics_or_upload_block_never_stops_the_pull(ws, kills):
    card = make_card()
    card["metrics"] = "not a dict"
    card["upload"]["problem_kill"] = "not a bool"
    pl.save(card)
    out = num.pull(today=DAY, youtube=FakeYouTube([video_item()]), analytics=FakeAnalytics())
    assert out["videos"] == 1 and loaded()["metrics"] == {}


def test_one_bad_video_does_not_stop_the_others(ws, kills):
    make_card(cid="01_a", video_id=vid(1))
    make_card(cid="02_b", video_id=vid(2))

    class Broken(FakeAnalytics):
        def query(self, **params):
            if vid(2) in str(params.get("filters") or ""):
                raise RuntimeError("quota exceeded")
            return super().query(**params)

    analytics = Broken({(vid(1), "day"): day_rows("2026-11-01", 12),
                        (vid(1), "country"): [["US", 100]]})
    out = num.pull(today="2026-11-11",
                   youtube=FakeYouTube([video_item(vid(1)), video_item(vid(2))]),
                   analytics=analytics)
    assert out["videos"] == 2
    assert any("02_b" in note and "could not be checked" in note for note in out["notes"])
    assert "d7" in loaded("01_a")["metrics"]


def test_nothing_to_measure_yet_is_friendly(ws, kills, capsys):
    out = num.pull()
    assert out["videos"] == 0 and "nothing to measure yet" in out["message"]
    assert num.main(["pull"]) == 0
    assert "nothing to measure yet" in capsys.readouterr().out


def test_show_lists_the_measured_videos(ws, capsys):
    make_card(metrics={"d7": {"views": 1200, "avg_view_percentage": 61.5, "subscribers_gained": 12,
                              "us_share": 0.4}})
    assert num.main(["show"]) == 0
    out = capsys.readouterr().out
    assert "subs (watch page)/1k" in out
    assert "1,200" in out and "61.5%" in out and "10.0" in out and "40%" in out


def test_show_prints_a_dash_for_a_metric_it_does_not_have(ws, capsys):
    make_card(cid="01_a", metrics={"d7": {"views": 1200}})
    make_card(cid="02_b", video_id=vid(2), status="measured", metrics={"d7": {"views": None}})
    assert num.main(["show"]) == 0
    out = capsys.readouterr().out
    assert "1,200" in out and "  -" in out


def test_the_dashboard_kpi_uses_only_d7_and_ignores_rejected(ws):
    import dashboard

    make_card(cid="01_a", status="measured", metrics={"d7": {"views": 1000}})
    make_card(cid="02_b", video_id=vid(2), status="measured", metrics={"latest": {"views": 9000}})
    make_card(cid="03_c", video_id=vid(3), status="measured", metrics={"d7": {"views": 5000}})
    card = pl.load("03_c")
    pl.reject(card, "you", "not good enough")
    pl.save(card)
    block = dashboard.numbers_block()
    assert block["measured"] == 1 and block["median_d7"] == 1000


# ---------------------------------------------------------------- sign-in

def test_a_token_without_the_analytics_scope_says_how_to_fix_it(ws, monkeypatch):
    import youtube_upload

    token = ws / "token.json"
    token.write_text(json.dumps({"token": "not-read",
                                 "scopes": ["https://www.googleapis.com/auth/youtube.upload"]}),
                     encoding="utf-8")
    called = []
    monkeypatch.setattr(youtube_upload, "get_credentials", lambda: called.append(True))
    monkeypatch.setattr(youtube_upload, "TOKEN", token)
    with pytest.raises(SystemExit) as refused:
        num.services()
    assert "--auth" in str(refused.value)
    assert called == []                  # the token is read before a refresh could rewrite its scopes


def test_a_token_with_the_analytics_scope_is_used(ws, monkeypatch):
    import youtube_upload
    from googleapiclient import discovery

    scopes = ["https://www.googleapis.com/auth/youtube.upload", num.ANALYTICS_SCOPE]
    token = ws / "token.json"
    token.write_text(json.dumps({"token": "not-read", "scopes": scopes}), encoding="utf-8")
    calls = []
    granted = list(scopes)

    class Creds:
        scopes = granted

    monkeypatch.setattr(youtube_upload, "get_credentials", lambda: calls.append("creds") or Creds())
    monkeypatch.setattr(youtube_upload, "TOKEN", token)
    monkeypatch.setattr(discovery, "build",
                        lambda name, version, credentials=None: f"{name}/{version}")
    assert num.services() == ("youtube/v3", "youtubeAnalytics/v2")
    assert calls == ["creds"]
