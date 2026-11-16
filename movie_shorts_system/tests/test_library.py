# -*- coding: utf-8 -*-
"""Knowledge library, offline: fake listings, fake transcripts, fake policy pages."""
import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import library_miner as lm  # noqa: E402
import pipeline as pl  # noqa: E402

SOURCES = {
    "stale_days": 120, "max_new_per_source": 2, "min_seconds": 90, "list_limit": 15,
    "channels": [{"name": "Creator Insider", "url": "https://yt/ci", "tier": "youtube"}],
    "playlists": [{"name": "Playlist", "url": "https://yt/pl", "tier": "creators", "already_read": "done",
                   "all_new": True, "max_new": 10}],
    "pages": [{"name": "Monetization", "slug": "money", "url": "https://help/money"}],
}
RULE = {"area": "packaging", "applies": "shorts", "tier": "creator", "sources": "notes C2.1",
        "first_seen": "2026-11-12", "last_confirmed": "2026-11-12", "note": "", "status": ""}
PAGE = ["Monetization policies", "Reused content is not allowed.", "Inauthentic content is not allowed.",
        "Learn more about the YouTube Partner Program.", "Updated July 2025."]


def vid(n, seconds=600):
    return {"id": f"vid{n:08d}", "seconds": seconds, "channel": "Ch", "title": f"Video {n}"}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    know = tmp_path / "knowledge"
    know.mkdir()
    for name, value in (("KNOW", know), ("SOURCES", know / "sources.json"), ("RULES", know / "rules.csv"),
                        ("PLAYBOOK", know / "playbook.md"), ("CHANGELOG", know / "changelog.md"),
                        ("STATE", know / "state.json"), ("INBOX", know / "inbox"), ("PAGES", know / "pages"),
                        ("ROOT", tmp_path)):
        monkeypatch.setattr(lm, name, value)
    monkeypatch.setattr(pl, "ALERTS", tmp_path / "alerts.jsonl")
    (know / "sources.json").write_text(json.dumps(SOURCES), encoding="utf-8")
    (tmp_path / "done").mkdir()
    (tmp_path / "done" / "vid00000101.txt").write_text("old", encoding="utf-8")   # already transcribed
    rules = [dict(RULE, id="R001", rule="Bold statements beat questions on the card.")]
    rules.append(dict(RULE, id="R002", tier="youtube", area="policy", applies="both",
                      rule="Reused content needs significant original commentary."))
    lm.save_rules(rules)
    return tmp_path


def alerts(tmp_path):
    f = tmp_path / "alerts.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def test_status_comes_from_the_evidence_and_goes_stale():
    today = date(2026, 11, 15)
    assert lm.status_of(dict(RULE, tier="youtube"), today, 120) == "binding"
    assert lm.status_of(dict(RULE, tier="own"), today, 120) == "binding"
    assert lm.status_of(dict(RULE, tier="data"), today, 120) == "advice"
    assert lm.status_of(dict(RULE, tier="creators"), today, 120) == "advice"
    assert lm.status_of(dict(RULE, tier="creator"), today, 120) == "watch"
    assert lm.status_of(dict(RULE, tier="youtube", last_confirmed="2026-07-01"), today, 120) == "stale"
    assert lm.status_of(dict(RULE, status="retired"), today, 120) == "retired"


def test_add_confirm_and_retire(lib):
    rules = lm.load_rules()
    with pytest.raises(lm.LibraryError):
        lm.add_rule(rules, "packaging", "shorts", "creator", "x", "bold statements beat questions on the card.")
    new = lm.add_rule(rules, "growth", "shorts", "creator", "inbox abc", "Pin a question as the first comment.",
                      today=date(2026, 11, 20))
    assert new["id"] == "R003"
    lm.confirm_rule(rules, "R001", "vidIQ study 2026-11", tier="data", today=date(2027, 1, 5))
    r1 = lm.find_rule(rules, "R001")
    assert r1["tier"] == "data" and r1["last_confirmed"] == "2027-01-05" and "vidIQ" in r1["sources"]
    lm.confirm_rule(rules, "R001", "one more creator", tier="creator")        # never weakens the tier
    assert r1["tier"] == "data"
    lm.retire_rule(rules, "R002", "YouTube replaced it", today=date(2027, 1, 5))
    lm.refresh(rules, date(2027, 1, 5), 120)
    assert [r["status"] for r in rules] == ["advice", "retired", "watch"]
    with pytest.raises(lm.LibraryError):
        lm.confirm_rule(rules, "R002", "x")


def test_the_playbook_puts_binding_rules_first_and_skips_long_form(lib):
    rules = lm.load_rules()
    rules.append(dict(RULE, id="R009", applies="long", tier="youtube", rule="End screens drive session time."))
    lm.refresh(rules, date(2026, 11, 15), 120)
    book = lm.build_playbook(rules, date(2026, 11, 15))
    assert book.index("Rules we follow") < book.index("Watching")
    assert "Reused content" in book and "End screens" not in book


def test_vtt_rolling_captions_keep_each_word_once():
    raw = ("WEBVTT\n\n00:00:00.100 --> 00:00:02.390\n \nIf<00:00:00.200><c> you</c><00:00:00.300><c> make</c>\n\n"
           "00:00:02.390 --> 00:00:02.400\nIf you make\n \n\n00:00:02.400 --> 00:00:03.390\nIf you make\n"
           "videos<00:00:02.500><c> with</c><00:00:02.600><c> Claude.</c>\n")
    assert lm.vtt_text(raw) == "If you make videos with Claude."
    plain = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello there\n\n00:00:02.000 --> 00:00:03.000\nGeneral Kenobi\n"
    assert lm.vtt_text(plain) == "Hello there General Kenobi"


def test_weekly_first_run_remembers_channels_then_reads_new_uploads(lib):
    listings = {"https://yt/ci": [vid(1), vid(2)], "https://yt/pl": [vid(101), vid(102)]}
    fetched = []

    def transcript_fn(v):
        fetched.append(v)
        return {"title": "T " + v, "channel": "C", "uploaded": "20261114"}, "some words"

    out = lm.run("weekly", date(2026, 11, 15), list_fn=lambda u, n: listings[u], transcript_fn=transcript_fn,
                 page_fn=lambda u: PAGE)
    assert fetched == ["vid00000102"]               # channel: baseline only; playlist: only the untranscribed one
    assert out["waiting"] == ["vid00000102"]
    assert (lib / "knowledge" / "inbox" / "vid00000102.txt").read_text(encoding="utf-8").startswith("VIDEO: T vid")
    log = (lib / "knowledge" / "changelog.md").read_text(encoding="utf-8")
    assert "Started watching: Creator Insider" in log and "Library started with 2 rules" in log
    # next week: two new long videos and a Short; only 2 per source are read, the Short is skipped
    listings["https://yt/ci"] = [vid(5), vid(4, seconds=40), vid(3), vid(6), vid(1), vid(2)]
    fetched.clear()
    lm.run("weekly", date(2026, 11, 22), list_fn=lambda u, n: listings[u], transcript_fn=transcript_fn,
           page_fn=lambda u: PAGE)
    assert fetched == ["vid00000005", "vid00000003"]
    state = lm.load_state()
    assert "vid00000006" not in state["seen"]["https://yt/ci"]      # left for next week
    assert "vid00000004" in state["seen"]["https://yt/ci"]
    log = (lib / "knowledge" / "changelog.md").read_text(encoding="utf-8")
    assert log.index("## 2026-11-22") < log.index("## 2026-11-15")    # newest first
    assert lm.main(["read", "vid00000102"]) == 0
    assert "vid00000102" not in lm.waiting(lm.load_state())


def test_a_changed_policy_page_raises_a_red_alert(lib):
    lm.run("pages", date(2026, 11, 15), page_fn=lambda u: PAGE)
    assert alerts(lib) == []                                        # first snapshot: nothing to compare
    lm.run("pages", date(2026, 11, 16), page_fn=lambda u: PAGE)
    assert alerts(lib) == []
    changed = PAGE[:2] + ["AI-made content without commentary is not allowed."] + PAGE[3:]
    out = lm.run("pages", date(2026, 11, 17), page_fn=lambda u: changed)
    assert out["pages"]["changed"][0]["added"] == ["AI-made content without commentary is not allowed."]
    red = alerts(lib)
    assert len(red) == 1 and red[0]["level"] == "red" and "Monetization" in red[0]["title"]
    assert (lib / "knowledge" / "pages" / "money" / "2026-11-17.txt").exists()
    assert "Policy page changed: Monetization" in (lib / "knowledge" / "changelog.md").read_text(encoding="utf-8")


def test_an_unreachable_page_warns_after_three_tries(lib):
    def broken(url):
        raise OSError("timed out")

    for day in (15, 16, 17):
        lm.run("pages", date(2026, 11, day), page_fn=broken)
    warn = alerts(lib)
    assert len(warn) == 1 and warn[0]["level"] == "yellow"


def test_stale_rules_show_in_the_changelog(lib):
    lm.run("rules", date(2026, 11, 15))
    out = lm.run("rules", date(2027, 4, 1))
    assert any("R002 binding -> stale" in line for line in out["rule_changes"])
    assert "To re-check" in (lib / "knowledge" / "playbook.md").read_text(encoding="utf-8")
