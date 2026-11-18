# -*- coding: utf-8 -*-
"""The Friday review (friday.py), offline: job cards in a throwaway folder, no YouTube calls."""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402
import friday as fr  # noqa: E402

FRIDAY = date(2026, 11, 15)
WEIGHTS = {"competitor_hit": 1.0, "reddit": 1.0, "wikipedia_us": 1.0,
           "anniversary": 1.0, "competitor_rising": 1.0}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"),
                       ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"),
                       ("UPLOAD_LOG", tmp_path / "uploads_log.csv")):
        monkeypatch.setattr(pl, name, path)
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"channel": {"name": "POPCORN BUDDIES"},
                                  "lead_sources": dict(WEIGHTS),
                                  "content_mix": {"proven": 4, "experiment": 2, "trend": 2}}, indent=2),
                      encoding="utf-8")
    monkeypatch.setattr(fr, "FRIDAY", tmp_path / "research" / "friday")
    monkeypatch.setattr(fr, "STRATEGY", tmp_path / "strategy.md")
    monkeypatch.setattr(fr, "CONFIG", config)
    monkeypatch.setattr(fr, "CFG", json.loads(config.read_text(encoding="utf-8")))
    return tmp_path


def make(cid, views, series="on_set", slot_type="experiment", source="reddit:MovieDetails",
         us=0.5, published="2026-11-01", title=None):
    card = {
        "id": cid, "status": "measured", "spare": False,
        "content": {"movie": "Jurassic Park", "title": title or f"Video {cid}", "series": series,
                    "slot_type": slot_type, "date": published, "slot": "5"},
        "backing": {"kind": "hit", "source": source, "ref": "https://youtu.be/x"},
        "checks": {}, "render": {},
        "upload": {"video_id": f"vid{i(cid):08d}", "publish_at_utc": f"{published}T21:30:00Z",
                   "published_at_utc": f"{published}T21:30:05Z"},
        "metrics": {"d7": {"views": views, "us_share": us, "avg_view_percentage": 55.0}},
        "rejected": None, "history": [],
    }
    pl.save(card)
    return card


def i(cid):
    digits = "".join(c for c in cid[:2] if c.isdigit())
    return int(digits or 0)


def set_weight(ws, key, value):
    fr.CFG["lead_sources"][key] = value
    config = json.loads((ws / "config.json").read_text(encoding="utf-8"))
    config["lead_sources"][key] = value
    (ws / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")


def report(ws):
    return json.loads((ws / "research" / "friday" / f"{FRIDAY.isoformat()}.json").read_text(encoding="utf-8"))


def state(ws):
    return json.loads((ws / "research" / "friday" / "state.json").read_text(encoding="utf-8"))


def baseline():
    """Five proven videos at 100 views: the channel median everything is compared with."""
    for n in range(5):
        make(f"{n + 1:02d}_a", 100, series="on_set", slot_type="proven", source="competitor_hit")


# ---------------------------------------------------------------- not enough data

def test_fewer_than_five_videos_changes_nothing(ws):
    for n in range(4):
        make(f"{n + 1:02d}_x", 1000)
    before = (ws / "config.json").read_text(encoding="utf-8")
    out = fr.review(FRIDAY)
    assert out["enough_data"] is False and "not enough data yet" in out["message"]
    assert (ws / "config.json").read_text(encoding="utf-8") == before
    md = (ws / "research" / "friday" / "2026-11-15.md").read_text(encoding="utf-8")
    assert "not enough data yet" in md
    assert not (ws / "strategy.md").exists()


def test_without_apply_nothing_in_config_changes(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    before = (ws / "config.json").read_text(encoding="utf-8")
    out = fr.review(FRIDAY)
    assert out["proposed"]["lead_sources"]["reddit"] == pytest.approx(1.1)
    assert (ws / "config.json").read_text(encoding="utf-8") == before


# ---------------------------------------------------------------- experiments

def test_an_experiment_that_beats_the_median_twice_is_promoted(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    out = fr.review(FRIDAY)
    groups = {e["key"]: e for e in out["experiments"]}
    assert groups["unscripted/reddit"]["verdict"] == "promote to proven"
    assert out["proposed"]["promote"] == ["unscripted/reddit"]
    assert "promote to proven: unscripted/reddit" in " ".join(out["proposals"])


def test_an_experiment_that_misses_three_times_is_dropped(ws):
    for n in range(5):
        make(f"{n + 1:02d}_a", 5000, series="how_they_did_it", slot_type="proven",
             source="competitor_hit")
    for n in range(3):
        make(f"{n + 6:02d}_b", 100, series="on_set", source="wikipedia_us")
    out = fr.review(FRIDAY)
    groups = {e["key"]: e for e in out["experiments"]}
    assert groups["on_set/wikipedia_us"]["verdict"] == "drop"
    assert out["proposed"]["drop"] == ["on_set/wikipedia_us"]


# ---------------------------------------------------------------- weights

def test_a_weight_moves_at_most_ten_percent_a_week(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    out = fr.review(FRIDAY)
    assert out["proposed"]["lead_sources"]["reddit"] == pytest.approx(1.1)   # ratio 50, still +10%


def test_a_weight_never_goes_past_one_and_a_half(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    set_weight(ws, "reddit", 1.49)
    assert fr.review(FRIDAY)["proposed"]["lead_sources"]["reddit"] == 1.5


def test_a_weight_never_goes_below_a_half(ws):
    for n in range(5):
        make(f"{n + 1:02d}_a", 1000, series="how_they_did_it", slot_type="proven",
             source="competitor_hit")
    for n in range(2):
        make(f"{n + 6:02d}_b", 100, series="on_set", source="reddit:Movies")
    set_weight(ws, "reddit", 0.55)
    assert fr.review(FRIDAY)["proposed"]["lead_sources"]["reddit"] == 0.5


def test_apply_changes_only_the_lead_sources(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    before = json.loads((ws / "config.json").read_text(encoding="utf-8"))
    out = fr.review(FRIDAY, apply=True)
    after = json.loads((ws / "config.json").read_text(encoding="utf-8"))
    assert out["applied"] is True and out["changes"]
    assert {k: v for k, v in before.items() if k != "lead_sources"} == \
           {k: v for k, v in after.items() if k != "lead_sources"}
    assert after["lead_sources"]["reddit"] == pytest.approx(1.1)
    assert after["lead_sources"]["competitor_hit"] == before["lead_sources"]["competitor_hit"]
    md = (ws / "research" / "friday" / "2026-11-15.md").read_text(encoding="utf-8")
    assert "config.json written" in md


def test_apply_runs_at_most_once_every_seven_days(ws):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    first = fr.review(FRIDAY, apply=True)
    assert first["applied"] is True and first["changes"]
    written = (ws / "config.json").read_bytes()

    second = fr.review(FRIDAY, apply=True)
    assert second["applied"] is False and second["changes"] == []
    assert (ws / "config.json").read_bytes() == written
    assert any("at most once per 7 days" in line for line in second["proposals"])
    assert state(ws)["lead_sources_updated_at"] == "2026-11-15"

    third = fr.review(date(2026, 11, 22), apply=True)
    assert third["applied"] is True                     # a week later it may run again


def test_apply_keeps_crlf_a_bom_an_emoji_and_the_note(ws, monkeypatch):
    note = 'keep \\"reddit\\": 1.0 as it is: this note is not a key 🍿'
    text = ("\ufeff{\r\n"
            '  "channel": {"name": "POPCORN 🍿 BUDDIES"},\r\n'
            '  "lead_sources": {\r\n'
            f'    "_note": "{note}",\r\n'
            '    "competitor_hit": 1.0,\r\n'
            '    "reddit": 1.0,\r\n'
            '    "wikipedia_us": 1.0,\r\n'
            '    "anniversary": 1.0,\r\n'
            '    "competitor_rising": 1.0\r\n'
            '  },\r\n'
            '  "numbers": {"collapse_ratio": 0.2}\r\n'
            '}\r\n')
    (ws / "config.json").write_bytes(text.encode("utf-8"))
    monkeypatch.setattr(fr, "CFG", json.loads(text.lstrip("\ufeff")))
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")

    out = fr.review(FRIDAY, apply=True)
    assert out["applied"] is True
    raw = (ws / "config.json").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\r\n") == raw.count(b"\n")       # every newline is still CRLF
    body = raw[3:].decode("utf-8")
    assert f'"_note": "{note}"' in body                 # the note is untouched, emoji and all
    assert '\n    "reddit": 1.1' in body                # only the anchored key line changed
    assert '\\"reddit\\": 1.0' in body                  # the same text inside the note did not
    assert body.count('"reddit":') == 1                 # one real key line, never the note
    assert '"competitor_hit": 1.0' in body              # the order and the other keys survive
    assert body.endswith("}\r\n")
    data = json.loads(body)
    assert data["channel"]["name"] == "POPCORN 🍿 BUDDIES"
    assert data["lead_sources"]["reddit"] == pytest.approx(1.1)


def test_a_locked_config_still_leaves_the_weeks_report(ws, monkeypatch):
    baseline()
    for n in range(2):
        make(f"{n + 6:02d}_b", 5000, series="unscripted", source="reddit:Movies")
    real = pl._write_atomic

    def locked(path, data):
        if Path(path) == fr.CONFIG:
            raise pl.CardError("config.json is open in another program (Excel?); close it and run again")
        return real(path, data)

    monkeypatch.setattr(pl, "_write_atomic", locked)
    out = fr.review(FRIDAY, apply=True)
    assert (ws / "research" / "friday" / "2026-11-15.md").exists()
    assert out["applied"] is False and out["changes"] == []
    assert "open in another program" in out["apply_error"]
    assert any("config.json was not written" in line for line in out["proposals"])


# ---------------------------------------------------------------- the 28-day and 7-day windows

def test_old_videos_are_left_out_and_a_decision_is_not_proposed_twice(ws):
    for n in range(5):
        make(f"{n + 1:02d}_old", 10, series="on_set", slot_type="experiment",
             source="wikipedia_us", published="2026-09-01")
    for n in range(3):
        make(f"{n + 6:02d}_new", 5000, series="unscripted", slot_type="experiment",
             source="reddit:Movies", published="2026-11-10")
    for n in range(3):
        make(f"{n + 9:02d}_mid", 500, series="how_they_did_it", slot_type="proven",
             source="competitor_hit", published="2026-11-12")

    out = fr.review(FRIDAY)
    groups = {e["key"]: e for e in out["experiments"]}
    assert "on_set/wikipedia_us" not in groups           # September losers are outside the window
    assert groups["unscripted/reddit"]["verdict"] == "promote to proven"
    assert out["channel"]["videos"] == 6                 # only the last 28 days
    assert state(ws)["promoted"]["unscripted/reddit"] == "2026-11-15"

    again = fr.review(FRIDAY)
    assert again["proposed"]["promote"] == []
    assert {e["key"]: e for e in again["experiments"]}["unscripted/reddit"]["verdict"] == \
        "already promoted"
    assert "promote to proven: unscripted/reddit" not in " ".join(again["proposals"])


def test_the_on_set_share_looks_at_the_last_seven_days_only(ws):
    make("01_old", 1000, series="on_set", slot_type="proven", source="competitor_hit",
         published="2026-11-01")
    for n in range(5):
        make(f"{n + 2:02d}_new", 1000, series="unscripted", slot_type="proven",
             source="competitor_hit", published="2026-11-12")
    out = fr.review(FRIDAY)
    assert out["on_set"]["of"] == 5 and out["on_set"]["videos"] == 0
    assert out["on_set"]["split"] is False
    assert out["window"]["short_videos"] == 5


# ---------------------------------------------------------------- series and On Set

def test_a_series_below_sixty_percent_is_flagged_for_retirement(ws):
    for n in range(5):
        make(f"{n + 1:02d}_a", 300, series="on_set", slot_type="proven", source="competitor_hit")
    for n in range(5):
        make(f"{n + 6:02d}_b", 1000, series="how_they_did_it", slot_type="proven",
             source="competitor_hit")
    out = fr.review(FRIDAY)
    rows = {s["series"]: s for s in out["series"]}
    assert rows["on_set"]["retire"] is True
    assert rows["how_they_did_it"]["retire"] is False
    assert out["proposed"]["retire"] == ["on_set"]


def test_on_set_over_one_in_five_asks_for_a_new_series(ws):
    for n in range(2):
        make(f"{n + 1:02d}_a", 1000, series="on_set", slot_type="proven", source="competitor_hit",
             published="2026-11-12")
    for n in range(4):
        make(f"{n + 3:02d}_b", 1000, series="unscripted", slot_type="proven", source="competitor_hit",
             published="2026-11-12")
    out = fr.review(FRIDAY)
    assert out["on_set"]["split"] is True and out["proposed"]["split_on_set"] is True
    assert "split a new series out of On Set" in " ".join(out["proposals"])


def test_on_set_at_one_in_six_is_left_alone(ws):
    make("01_a", 1000, series="on_set", slot_type="proven", source="competitor_hit",
         published="2026-11-12")
    for n in range(5):
        make(f"{n + 2:02d}_b", 1000, series="unscripted", slot_type="proven", source="competitor_hit",
             published="2026-11-12")
    out = fr.review(FRIDAY)
    assert out["on_set"]["split"] is False and out["proposed"]["split_on_set"] is False


# ---------------------------------------------------------------- robustness

def test_a_strange_card_is_skipped_with_a_note(ws, monkeypatch):
    for n in range(5):
        make(f"{n + 1:02d}_a", 1000, series="on_set", slot_type="proven", source="competitor_hit")
    real = fr.publish_date

    def boom(card):
        if card.get("id") == "01_a":
            raise RuntimeError("a card that cannot be read")
        return real(card)

    monkeypatch.setattr(fr, "publish_date", boom)
    notes = []
    videos = fr.load_videos(notes=notes)
    assert len(videos) == 4
    assert any("01_a: skipped in the review" in note for note in notes)


# ---------------------------------------------------------------- the outputs

def test_the_report_names_the_best_and_worst_and_writes_strategy(ws):
    for n, views in enumerate([100, 200, 300, 3000, 4000, 5000]):
        make(f"{n + 1:02d}_a", views, series="on_set" if n % 2 else "unscripted",
             slot_type="proven", source="competitor_hit")
    out = fr.review(FRIDAY)
    assert [v["views"] for v in out["best"]] == [5000, 4000, 3000]
    assert [v["views"] for v in out["worst"]] == [100, 200, 300]
    md = (ws / "research" / "friday" / "2026-11-15.md").read_text(encoding="utf-8")
    assert "## Best 3" in md and "## Worst 3" in md and "## Rules applied" in md
    assert "the last 28 days" in md
    machine = report(ws)
    assert machine["date"] == "2026-11-15" and machine["videos"] == 6
    strategy = (ws / "strategy.md").read_text(encoding="utf-8")
    assert "# Strategy (Friday 2026-11-15)" in strategy and "## Lead sources" in strategy


def test_the_command_line_works_with_no_videos(ws, capsys):
    assert fr.main(["--date", "2026-11-15"]) == 0
    out = capsys.readouterr().out
    assert "not enough data yet" in out
    assert (ws / "research" / "friday" / "2026-11-15.md").exists()


def test_my_review_fixes(monkeypatch, tmp_path):
    """T3 review 2026-11-15: a locked config doesn't block a retry; no view count is skipped; PT dates."""
    import friday as fr
    import metrics_pull as mp
    card = {"id": "09_x", "status": "measured", "content": {"date": "", "series": "on_set", "slot_type": "proven"},
            "upload": {"published_at_utc": "2026-11-10T02:30:00Z"},
            "metrics": {"d7": {"views": None}}, "backing": {"source": "reddit:x"}}
    assert fr.load_videos([card]) == []                                    # no views: skipped, not 0
    card["metrics"]["d7"]["views"] = 500
    assert fr.publish_date(card) == mp.publish_date(card)                  # one day for both modules
    assert fr.publish_date(card).isoformat() == "2026-11-09"               # 02:30Z is the previous PT day


def test_videos_are_scored_on_engaged_views_when_all_have_them(ws):
    """Raw plays count every swipe: on 2026-11-18 Casino Royale (2,015 plays, 3% stayed) outscored Pattinson
    (1,358 plays, 39% stayed). With engaged views on every snapshot, the review ranks by them."""
    for cid, plays, engaged in (("01_casino", 2015, 56), ("02_bond", 1358, 532), ("03_skyfall", 2396, 258),
                                ("04_goldfinger", 1293, 35), ("05_tenet", 46, 7)):
        make(cid, plays)
        card = pl.load(cid)
        card["metrics"]["d7"]["engaged_views"] = engaged
        pl.save(card)
    out = fr.review(FRIDAY)
    assert [v["id"] for v in out["best"]] == ["02_bond", "03_skyfall", "01_casino"]
    assert out["channel"]["basis"] == "engaged views" and out["channel"]["median_d7_views"] == 56
    assert "d7 engaged views" in (ws / "research" / "friday" / f"{FRIDAY}.md").read_text(encoding="utf-8")
    card = pl.load("05_tenet")
    del card["metrics"]["d7"]["engaged_views"]                       # one without: all scored on plays
    pl.save(card)
    assert fr.review(FRIDAY)["channel"]["basis"] == "views"
