# -*- coding: utf-8 -*-
"""Channel scout and vidIQ sweep, offline: fake searches, fake listings, fake Claude Code answers."""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import channel_scout as cs  # noqa: E402
import lead_pool as lp  # noqa: E402
import pipeline as pl  # noqa: E402
import vidiq_sweep as vq  # noqa: E402

NICHE = ["Actor improvised this line and they kept it", "He was NOT ready for this scene 😂",
         "Hidden detail you missed in Inception (2010)", "This movie scene was real"]
OTHER = ["Cooking pasta at home", "My morning routine", "Funny cat compilation"]


def hit(cid, handle, views=100000, seconds=40, title="X was NOT ready for this improvised line"):
    return {"id": "v" + cid[-3:], "channel": handle.title(), "channel_id": cid, "handle": handle, "verified": False,
            "seconds": seconds, "views": views, "title": title}


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "SCOUT", tmp_path / "scout")
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"competitors": {"movie_facts": ["Memelogyz"]}}, indent=2), encoding="utf-8")
    monkeypatch.setattr(cs, "CONFIG", cfg)
    monkeypatch.setitem(pl.CFG, "competitors", {"movie_facts": ["Memelogyz"]})
    monkeypatch.setitem(pl.CFG, "scout", {"queries": ["q"], "hit_queries": 0, "min_shorts": 30,
                                          "min_median_views": 20000, "min_movie_share": 0.3,
                                          "max_new_per_week": 1, "examine": 10})
    return tmp_path


def shorts(views, titles, n=60):
    return [(views, titles[i % len(titles)]) for i in range(n)]


def test_the_niche_test_passes_competitors_and_fails_studios(ws):
    good = cs.judge({"channel": "Fact Shorts", "handle": "factshorts"}, shorts(50000, NICHE), cs.cfg())
    studio = cs.judge({"channel": "Paramount Pictures", "handle": "paramount"}, shorts(90000, NICHE), cs.cfg())
    offtopic = cs.judge({"channel": "Cooking", "handle": "cook"}, shorts(90000, OTHER), cs.cfg())
    small = cs.judge({"channel": "Tiny", "handle": "tiny"}, shorts(50000, NICHE, n=12), cs.cfg())
    assert good["qualifies"]
    assert not studio["qualifies"] and "clip source" in studio["why_not"][0]
    assert not offtopic["qualifies"] and not small["qualifies"]


def test_scout_adds_the_best_one_and_queues_the_rest(ws):
    hits = [hit("UC_a", "alpha"), hit("UC_b", "beta"), hit("UC_m", "Memelogyz")]
    listing = {"UC_a": shorts(40000, NICHE), "UC_b": shorts(90000, NICHE)}
    r = cs.scout(today=date(2026, 11, 15), apply=True, search_fn=lambda q, n: hits,
                 shorts_fn=lambda cid, n: listing.get(cid, []))
    assert [c["handle"] for c in r["examined"]] == ["alpha", "beta"]    # the watched channel is left out
    assert r["added"] == ["beta"]                                       # best first, 1 a week
    cfg = json.loads((ws / "config.json").read_text(encoding="utf-8"))
    assert cfg["competitors"]["movie_facts"] == ["Memelogyz", "beta"]
    state = json.loads((ws / "scout" / "state.json").read_text(encoding="utf-8"))
    assert state["channels"]["UC_a"]["decision"] == "qualifies"
    # next week alpha is still waiting, so it is judged again and added even if the search misses it
    r2 = cs.scout(today=date(2026, 11, 22), apply=True, search_fn=lambda q, n: [],
                  shorts_fn=lambda cid, n: listing.get(cid, []))
    assert r2["added"] == ["alpha"]


def test_vidiq_candidates_are_judged_too(ws):
    (ws / "scout").mkdir()
    (ws / "scout" / "vidiq_candidates.json").write_text(json.dumps(
        {"channels": [{"channel_id": "UC_v", "handle": "@vfacts", "title": "V Facts"}]}), encoding="utf-8")
    r = cs.scout(today=date(2026, 11, 15), search_fn=lambda q, n: [], shorts_fn=lambda cid, n: shorts(60000, NICHE))
    assert r["qualified"] == ["vfacts"] and r["added"] == []            # no --apply, nothing written


# ---------------------------------------------------------------- vidIQ pacing

RULES = {"keywords": ["k"], "sweep_cost": 20, "similar_cost_each": 5, "similar_every_days": 30, "model": "m",
         "effort": "low", "per_keyword": 20, "timeout": 10}


def bal(credits, resets="2026-11-30"):
    return {"totalCredits": credits, "renewableResetsAt": resets + "T00:00:00Z"}


def test_pacing_spreads_credits_to_the_renewal():
    today = date(2026, 11, 1)
    free = vq.pacing(bal(150), {"last_similar": "2026-10-25"}, today, RULES, ["a", "b", "c"])
    assert free["sweep"] and not free["similar"] and free["interval_days"] == 5    # 7 sweeps over 30 days
    boost = vq.pacing(bal(2000), {"last_similar": "2026-10-25"}, today, RULES, ["a", "b", "c"])
    assert boost["interval_days"] == 1
    waiting = vq.pacing(bal(150), {"last_similar": "2026-10-25", "last_sweep": "2026-10-30"}, today, RULES, ["a"])
    assert not waiting["sweep"] and "next sweep in" in waiting["reason"]
    broke = vq.pacing(bal(19), {"last_similar": "2026-10-25"}, today, RULES, ["a"])
    assert not broke["sweep"] and "waiting for the renewal" in broke["reason"]
    due = vq.pacing(bal(20), {}, today, RULES, ["a", "b", "c"])        # similar pass due first: 15 reserved
    assert due["similar"] and not due["sweep"]
    assert not vq.pacing(None, {}, today, RULES, [])["sweep"]


def test_a_sweep_writes_leads_that_the_pool_ranks(tmp_path, monkeypatch):
    monkeypatch.setattr(vq, "VIDIQ", tmp_path / "vidiq")
    monkeypatch.setattr(vq, "LEADS", tmp_path / "vidiq_leads.csv")
    monkeypatch.setattr(vq, "CANDIDATES", tmp_path / "cand.json")
    monkeypatch.setitem(pl.CFG, "vidiq", RULES)
    vq.save_state({"balance": bal(150), "last_similar": "2026-11-10"})
    answer = {"balance": bal(130), "videos": [
        {"video_id": "AAAAAAAAAAA", "title": "Jim Carrey improvised this | Liar Liar (1997)", "channel": "x",
         "views": 900000, "breakout_score": 12, "published_at": "2026-11-13T10:00:00Z"},
        {"video_id": "bad", "title": "skipped: not a video id", "views": 1}]}
    calls = []
    out = vq.run(today=date(2026, 11, 15), call=lambda p, s, t, r: (calls.append(t) or (answer, 0.3)))
    assert out["leads"] == 1 and calls == [["vidiq_balance", "vidiq_outliers", "vidiq_trending_videos"]]
    state = vq.load_state()
    assert state["last_sweep"] == "2026-11-15" and state["balance"]["totalCredits"] == 130
    rows = list(__import__("csv").DictReader(open(tmp_path / "vidiq_leads.csv", encoding="utf-8")))
    lead = lp.leads_from_vidiq(rows)[0]
    assert lead["film"] == "Liar Liar" and lead["slot"] == "trend" and lead["source"] == "vidiq_outlier"


def test_dry_run_spends_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(vq, "VIDIQ", tmp_path / "vidiq")
    monkeypatch.setitem(pl.CFG, "vidiq", RULES)
    vq.save_state({"balance": bal(150), "last_similar": "2026-11-10"})
    out = vq.run(today=date(2026, 11, 15), dry_run=True, call=lambda *a: pytest.fail("no call in a dry run"))
    assert out["plan"]["sweep"] and out["requests"]
