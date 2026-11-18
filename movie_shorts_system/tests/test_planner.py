# -*- coding: utf-8 -*-
"""The planner (planner.py), the backing rule and the rising-now leads, in a throwaway folder."""
import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lead_pool as lp  # noqa: E402
import pipeline as pl  # noqa: E402
import planner  # noqa: E402

POOL_FIELDS = ["score", "slot", "series", "film", "year", "sources_agreeing", "source", "evidence", "idea", "link",
               "covered_recently", "demand", "x_median"]


def lead(n, slot, film, source="competitor_hit", x="10", series="", score=None):
    return {"score": score or 200 - n, "slot": slot, "series": series, "film": film, "year": "2000",
            "sources_agreeing": "1", "source": source, "evidence": f"evidence {n}", "idea": f"idea {n}",
            "link": f"https://www.youtube.com/shorts/v{n}", "covered_recently": "", "demand": "50",
            "x_median": x if source.startswith("competitor") else ""}


POOL = (
    [lead(i, "proven", f"Proven Film {i}") for i in range(1, 7)]
    + [lead(10 + i, "trend", f"Trend Film {i}", source="wikipedia_us", score=60 - i) for i in range(1, 4)]
    + [lead(20 + i, "experiment", f"Fresh Film {i}", source="reddit:MovieDetails") for i in range(1, 5)]
    + [lead(30, "proven", "", source="competitor_hit"),                          # no film named
       lead(31, "proven", "Weak Hit Film", x="2.4", score=500)]                    # under 3x: not proven
)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"), ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"),
                       ("BACKUPS", tmp_path / "pipeline" / "backups"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"), ("UPLOAD_LOG", tmp_path / "uploads_log.csv")):
        monkeypatch.setattr(pl, name, path)
    monkeypatch.setattr(planner, "POOL", tmp_path / "lead_pool.csv")
    monkeypatch.setattr(planner, "is_film", lambda film, year="": not film.startswith("Show "))
    write_pool(tmp_path, POOL)
    return tmp_path


def write_pool(ws, rows):
    with (ws / "lead_pool.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=POOL_FIELDS)
        w.writeheader()
        w.writerows(rows)


def test_plan_starts_a_full_day_with_spares(ws):
    made, notes = planner.plan("2026-12-01", per_day=8, spares=2)
    cards = [c for c, _, _ in made]
    assert len(cards) == 10 and all(c["status"] == "idea" for c in cards)
    picks = [c for c in cards if not c["spare"]]
    assert sorted(int(c["content"]["slot"]) for c in picks) == list(range(1, 9))
    assert all(c["content"]["slot"] == "" for c in cards if c["spare"])
    mix = {k: sum(1 for c in picks if c["content"]["slot_type"] == k) for k in ("proven", "trend", "experiment")}
    assert mix == {"proven": 4, "trend": 2, "experiment": 2}
    films = [lp.norm(c["content"]["movie"]) for c in cards]
    assert len(films) == len(set(films))                                     # one film per day
    assert any("no film named" in n for n in notes)
    for c in cards:                                                          # every pick shows its proof
        assert pl.backing_problems(c) == ([], [])
    best = max(picks, key=lambda c: c["backing"]["score"])
    assert best["content"]["slot"] == str(pl.CFG["plan"]["slot_priority"][0])    # the best pick, the best slot
    hit = next(c for c in picks if c["backing"]["kind"] == "hit" and c["content"]["slot_type"] == "proven")
    assert hit["content"]["inspired_by"] == hit["backing"]["ref"]


def test_three_strong_trends_take_an_experiment_slot(ws):
    write_pool(ws, POOL + [lead(40 + i, "trend", f"Hot Film {i}", source="wikipedia_us", score=95) for i in range(3)])
    made, _ = planner.plan("2026-12-01", per_day=8, spares=0)
    mix = {k: sum(1 for c, _, _ in made if c["content"]["slot_type"] == k) for k in ("proven", "trend", "experiment")}
    assert mix == {"proven": 4, "trend": 3, "experiment": 1}


def test_tv_shows_never_get_a_slot_and_film_names_are_clean(ws):
    write_pool(ws, [lead(1, "proven", "Show Boys", score=999), lead(2, "trend", "Superman (2025 film)",
                                                                       source="wikipedia_us")] + POOL)
    made, notes = planner.plan("2026-12-01", per_day=8, spares=2)
    movies = [c["content"]["movie"] for c, _, _ in made]
    assert "Show Boys" not in movies and "Superman" in movies
    assert any("TV shows: Show Boys" in n for n in notes)


def test_clean_film():
    assert planner.clean_film("Superman (2025 film)") == "Superman"
    assert planner.clean_film("Heat (film)") == "Heat"
    assert planner.clean_film("Jurassic Park") == "Jurassic Park"


def test_a_weak_hit_is_never_proven(ws):
    made, _ = planner.plan("2026-12-01", per_day=8, spares=2)
    weak = [c for c, _, _ in made if c["content"]["movie"] == "Weak Hit Film"]
    assert weak and weak[0]["content"]["slot_type"] == "experiment" and weak[0]["backing"]["hypothesis"]


def test_plan_is_safe_to_run_again_and_avoids_repeats(ws):
    planner.plan("2026-12-01", per_day=2, spares=1)
    again, notes = planner.plan("2026-12-01", per_day=2, spares=1)
    assert again == [] and "already planned" in notes[0]
    next_day, _ = planner.plan("2026-12-02", per_day=2, spares=1)
    first = {c["content"]["movie"] for c in pl.all_cards() if c["content"]["date"] == "2026-12-01"}
    assert not first & {c["content"]["movie"] for c, _, _ in next_day}    # no film twice within 14 days
    assert len({c["backing"]["ref"] for c in pl.all_cards()}) == len(pl.all_cards())


def test_dry_run_writes_nothing(ws):
    rows, _ = planner.plan("2026-12-01", per_day=4, spares=2, dry_run=True)
    assert len(rows) == 6 and pl.all_cards() == []


def test_a_rejected_video_frees_its_slot_for_the_best_spare(ws):
    made, _ = planner.plan("2026-12-01", per_day=2, spares=2)
    pick = next(c for c, _, spare in made if not spare)
    pl.reject(pick, "checker", "a claim could not be proven")
    pl.save(pick)
    moved, still_free = planner.promote("2026-12-01", per_day=2)
    assert len(moved) == 1 and not still_free and moved[0][1] == int(pick["content"]["slot"])
    promoted = pl.load(moved[0][0])
    assert promoted["spare"] is False and promoted["content"]["slot"] == pick["content"]["slot"]


def test_refilling_after_a_rejection_does_not_reuse_the_dropped_short(ws):
    made, _ = planner.plan("2026-12-01", per_day=2, spares=0)
    pick = made[0][0]
    pl.reject(pick, "maker", "weak pick")
    pl.save(pick)
    refill, _ = planner.plan("2026-12-01", per_day=2, spares=0)
    assert len(refill) == 1 and refill[0][0]["backing"]["ref"] != pick["backing"]["ref"]


# ---------------------------------------------------------------- the backing rule

def card_with(slot_type, **backing):
    return {"content": {"slot_type": slot_type}, "backing": backing}


def test_backing_rules():
    assert pl.backing_problems(card_with("proven", kind="hit", ref="u", x_median=12))[0] == []
    assert "3x or more" in pl.backing_problems(card_with("proven", kind="hit", ref="u", x_median=2.5))[0][0]
    assert "not on a trend" in pl.backing_problems(card_with("proven", kind="trend", ref="u"))[0][0]
    assert "hypothesis" in pl.backing_problems(card_with("experiment", kind="lead", ref="u"))[0][0]
    assert pl.backing_problems(card_with("experiment", kind="lead", ref="u", hypothesis="h"))[0] == []
    assert pl.backing_problems(card_with("trend", kind="hit", ref="u", rising=True))[0] == []
    assert "no backing" in pl.backing_problems(card_with("trend"))[0][0]
    errs, warns = pl.backing_problems(card_with("proven", kind="manual", note="by hand"))
    assert errs == [] and "by hand" in warns[0]


# ---------------------------------------------------------------- rising-now leads in the pool

def test_rising_leads_are_trends_with_a_youth_bonus():
    rows = [{"channel": "Memelogyz", "url": "https://www.youtube.com/shorts/a", "title": "Spy (2015) was improvised",
             "film": "Spy (2015)", "views": "900000", "x_median": "6", "age_days": "1.5", "gain_per_day": "250000",
             "kinds": "unscripted / improvised"},
            {"channel": "Memelogyz", "url": "https://www.youtube.com/shorts/b", "title": "Old one", "film": "Up (2009)",
             "views": "900000", "x_median": "6", "age_days": "6", "gain_per_day": "", "kinds": "other"}]
    young, old = lp.leads_from_rising(rows)
    assert young["slot"] == "trend" and young["film"] == "Spy" and young["year"] == "2015"
    assert young["series"] == "unscripted" and young["demand"] - old["demand"] == pytest.approx(10)
    assert "still +250,000/day" in young["evidence"]


def test_the_launch_ramp_sets_videos_a_day_by_date(monkeypatch):
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-11-18", "per_day": 4}, {"from": "2026-11-25", "per_day": 6},
                                               {"from": "2026-12-02", "per_day": 8}])
    monkeypatch.setitem(planner.PLAN, "per_day", 2)
    assert [planner.per_day_for(d) for d in ("2026-11-17", "2026-11-18", "2026-11-25", "2027-01-01")] == [2, 4, 6, 8]


def test_a_free_slot_on_a_six_a_day_day_is_refilled(ws, monkeypatch):
    """promote() once used the 2-a-day fallback: on a 6-a-day day only slots 8 and 6 could take a spare."""
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-11-18", "per_day": 6}])
    made, _ = planner.plan("2026-12-01", spares=2)
    picks = [c for c, _, spare in made if not spare]
    assert len(picks) == 6
    pick = next(c for c in picks if c["content"]["slot"] == "1")      # the 02:00 ET slot, not one of 8 and 6
    pl.reject(pick, "checker", "a claim could not be proven")
    pl.save(pick)
    moved, still_free = planner.promote("2026-12-01")
    assert len(moved) == 1 and moved[0][1] == 1 and not still_free


def test_a_day_planned_on_the_old_clock_is_never_overfilled(ws, monkeypatch):
    """11-18 was planned in slots 3-8 before the 6-a-day clock (1, 2, 3, 6, 7, 8): its six are its six."""
    monkeypatch.setitem(planner.PLAN, "ramp", [{"from": "2026-11-18", "per_day": 6}])
    for i, slot in enumerate((3, 4, 5, 6, 7, 8)):
        pl.save(pl.new(f"Film {i}", "proven", {"kind": "lead", "ref": f"https://x/{i}"}, "planner", year="2000",
                       date="2026-12-01", slot=str(slot)))
    pl.save(pl.new("Spare Film", "proven", {"kind": "lead", "ref": "https://x/s"}, "planner", year="2000",
                   date="2026-12-01", spare=True))
    moved, still_free = planner.promote("2026-12-01")
    assert moved == [] and still_free == []
    made, _ = planner.plan("2026-12-01", spares=1)
    assert made == []                                                 # nor does the plan add a seventh


# ---------------------------------------------------------------- a day in two halves

def mix_of(rows):
    return sorted(c["content"]["slot_type"] for c, _, spare in rows if not spare)


def test_proven_and_experiment_picks_start_two_days_ahead_and_trends_the_day_before(ws):
    """The owner's call, 2026-11-18: the proven and experiment videos and the spares are planned two days ahead,
    so each gets a whole extra day of tries; the day's trend slots stay open until the morning before it, so a
    trend is picked while it is fresh."""
    early, _ = planner.plan("2026-12-01", per_day=6, spares=2, kinds=("proven", "experiment"))
    assert mix_of(early) == ["experiment", "proven", "proven", "proven"]
    assert sum(1 for _, _, spare in early if spare) == 2 and all(c["content"]["slot_type"] != "trend"
                                                                 for c, _, _ in early)
    late, _ = planner.plan("2026-12-01", per_day=6, spares=2)
    assert mix_of(late) == ["trend", "trend"] and not [c for c, _, spare in late if spare]
    slots = [int(c["content"]["slot"]) for c in pl.all_cards() if not c["spare"]]
    assert sorted(slots) == sorted(planner.slots_for(6))              # six videos, one in every slot
    assert planner.plan("2026-12-01", per_day=6, spares=2)[0] == []   # planned: nothing more to add


def test_with_no_trend_the_morning_before_experiments_take_the_open_slots(ws):
    write_pool(ws, [row for row in POOL if row["slot"] != "trend"])
    planner.plan("2026-12-01", per_day=6, spares=0, kinds=("proven", "experiment"))
    late, _ = planner.plan("2026-12-01", per_day=6, spares=0)
    assert mix_of(late) == ["experiment", "experiment"]


def test_the_command_line_takes_only_the_three_kinds(ws, capsys):
    assert planner.main(["plan", "--date", "2026-12-01", "--kinds", "hits"]) == 1
    assert "--kinds takes" in capsys.readouterr().out
    assert planner.main(["plan", "--date", "2026-12-01", "--per-day", "6", "--kinds", "proven,experiment",
                         "--dry-run"]) == 0
    assert pl.all_cards() == []
