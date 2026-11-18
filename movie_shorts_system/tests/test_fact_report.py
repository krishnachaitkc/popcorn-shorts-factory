# -*- coding: utf-8 -*-
"""Fact report + quote proof (fact_report.py), offline: pages come from strings, not the web."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fact_report as fr  # noqa: E402
import pipeline as pl  # noqa: E402

PAGE_A = """<html><head><title>Raiders</title><script>var x = "ignore me";</script></head><body>
<nav>Menu Home News</nav><article><h1>How Indy shot the swordsman</h1>
<p>Harrison Ford had dysentery during the Tunisia shoot. He was beat and had no energy.</p>
<p>The script called for an elaborate whip fight running about 3 script pages.</p>
<p>Spielberg said okay, and the confrontation was filmed in a matter of minutes.</p>
<p>Some more words so that the article is long enough to count as a real page of readable text for the test.</p>
<p>And another paragraph about the production, the heat in Tunisia and the crew, to pass the length check.</p>
</article><footer>Copyright</footer></body></html>"""
PAGE_B = """<html><body><article><p>Ford suffered from dysentery, so he asked Spielberg if Indy could just shoot the
swordsman instead of the “three-page” whip fight.</p><p>The gag was never in the script.</p>
<p>Padding paragraph one about the film and its famous scene in the Cairo market, long enough to count.</p>
<p>Padding paragraph two with more readable text so the page is not treated as empty by the checker.</p></article></body></html>"""
CONTENT = dict(movie="Raiders of the Lost Ark", year="1981",
               fact="In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had "
                    "dysentery. The scripted fight ran 3 pages.",
               highlight="dysentery", title="Indy Shot the Swordsman Because Ford Was Sick",
               comment="Sometimes the cheap answer is the best one.", series="unscripted",
               fact_source_url="https://a.example.com/raiders", fact_source_2="https://news.other.org/indy",
               description="")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    for name, path in (("ROOT", tmp_path), ("PIPE", tmp_path / "pipeline"), ("CARDS", tmp_path / "pipeline" / "videos"),
                       ("STATE", tmp_path / "pipeline" / "merge_state.json"), ("CONTENT", tmp_path / "content.csv"),
                       ("QUEUE", tmp_path / "out" / "upload_queue.csv"), ("UPLOAD_LOG", tmp_path / "uploads_log.csv")):
        monkeypatch.setattr(pl, name, path)
    monkeypatch.setattr(fr, "FACTS", tmp_path / "pipeline" / "facts")
    pages = {CONTENT["fact_source_url"]: PAGE_A, CONTENT["fact_source_2"]: PAGE_B}
    monkeypatch.setattr(fr, "fetch", lambda url: pages[url])
    card = pl.new("Raiders of the Lost Ark", "proven", {"kind": "hit", "ref": "u", "x_median": 9}, "planner")
    pl.edit(card, CONTENT, "maker")
    pl.advance(card, "drafted", "maker")
    pl.save(card)
    return card["id"]


def q(n, text):
    return {"source": n, "text": text}


GOOD = {"verdict": "pass", "statements": [
    {"id": "S1", "verdict": "supported", "quotes": [q(1, "Harrison Ford had dysentery during the Tunisia shoot."),
                                                    q(2, "so he asked Spielberg if Indy could just shoot the swordsman")]},
    {"id": "S2", "verdict": "supported", "quotes": [q(1, "an elaborate whip fight running about 3 script pages")]},
    {"id": "S3", "verdict": "supported", "quotes": [q(2, "Ford suffered from dysentery, so he asked Spielberg")]},
    {"id": "S4", "verdict": "opinion"}]}


def test_what_the_clip_shows_needs_no_source_but_the_card_still_needs_one_quote(ws):
    """2026-11-18: 31_end, written about the moment its own clip shows, was sent back because no article says
    when the f-word lands. The clip check proves what is on screen; the sources prove the rest."""
    report = fr.build(ws)
    numbers = json.loads(json.dumps(GOOD))
    numbers["statements"][1] = {"id": "S2", "verdict": "shown"}                    # "ran 3 pages": not on screen
    out = fr.verify(report, numbers, fr.FACTS / ws)
    assert out["verdict"] == "fail" and any("never just shown" in p for p in out["problems"])
    point = json.loads(json.dumps(GOOD))
    point["statements"][0] = {"id": "S1", "verdict": "shown"}                      # the dysentery: the card's point
    out = fr.verify(report, point, fr.FACTS / ws)
    assert out["verdict"] == "fail" and any("holds the card's point" in p for p in out["problems"])

    card = pl.load(ws)
    pl.edit(card, {"fact": "In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had "
                           "dysentery. Indy just sighs and pulls his gun."}, "maker")
    pl.save(card)
    report = fr.build(ws)
    shown = json.loads(json.dumps(GOOD))
    shown["statements"][1] = {"id": "S2", "verdict": "shown", "note": "what the clip shows"}
    assert fr.verify(report, shown, fr.FACTS / ws)["verdict"] == "pass"
    made = json.loads(json.dumps(shown))
    card = pl.load(ws)
    pl.edit(card, {"fact": "In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had "
                           "dysentery. Ford improvised the shot on the day."}, "maker")
    pl.save(card)
    out = fr.verify(fr.build(ws), made, fr.FACTS / ws)
    assert out["verdict"] == "fail" and any("making of the film" in p for p in out["problems"])


def answer(cid, data):
    path = fr.FACTS / cid / "answer.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_build_reads_the_article_and_splits_statements(ws):
    report = fr.build(ws)
    text = (fr.FACTS / ws / "source1.txt").read_text(encoding="utf-8")
    assert "dysentery" in text and "ignore me" not in text and "Menu Home" not in text and "Copyright" not in text
    assert [(s["id"], s["part"], s["must_prove"]) for s in report["statements"]] == [
        ("S1", "card", True), ("S2", "card", True), ("S3", "title", False), ("S4", "take", False)]
    assert report["problems"] == [] and "S1" in (fr.FACTS / ws / "task.md").read_text(encoding="utf-8")


def test_an_honest_full_answer_passes_and_advances_the_card(ws):
    fr.build(ws)
    answer(ws, GOOD)
    card, result = fr.apply(ws)
    assert result["verdict"] == "pass", result["problems"]
    assert card["status"] == "fact_checked" and card["checks"]["facts"]["method"] == "quote proof"


def test_a_replaced_source_needs_a_fresh_report(ws):
    fr.build(ws)
    card = pl.load(ws)
    pl.edit(card, {"fact_source_2": "https://c.example.net/another-source"}, "maker")
    pl.save(card)
    with pytest.raises(pl.CardError, match="sources changed"):
        fr.check(ws)


def test_a_made_up_quote_fails_even_when_the_checker_says_pass(ws):
    fr.build(ws)
    bad = json.loads(json.dumps(GOOD))
    bad["statements"][1]["quotes"] = [q(1, "the whole fight was filmed in one single take")]
    answer(ws, bad)
    card, result = fr.apply(ws)
    assert result["verdict"] == "fail" and any("quote not found" in p for p in result["problems"])
    assert result["outcome"] == "fix" and card["status"] == "drafted"          # kept, never published


# ---------------------------------------------------------------- a failed pick is fixed, not thrown away

FAIL = {"verdict": "fail", "reason": "S2 overclaims", "fixable": True,
        "fix_hint": "the sources say about 3 script pages, so keep 3 pages", "statements": [
            {"id": "S1", "verdict": "supported", "quotes": GOOD["statements"][0]["quotes"]},
            {"id": "S2", "verdict": "unsupported", "note": "overclaim"},
            {"id": "S3", "verdict": "supported", "quotes": GOOD["statements"][2]["quotes"]},
            {"id": "S4", "verdict": "opinion"}]}


def test_a_fixable_failure_goes_back_with_the_hint_then_passes(ws):
    fr.build(ws)
    answer(ws, FAIL)
    card, result = fr.apply(ws)
    assert result["outcome"] == "fix" and card["status"] == "drafted"
    assert card["rescue"]["open"] and card["rescue"]["rounds"] == 1 and "3 script pages" in card["rescue"]["hint"]
    # the Maker fixes it, the report is rebuilt for the new text, and the Checker passes it
    answer(ws, GOOD)
    card, result = fr.apply(ws)
    assert result["outcome"] == "passed" and card["status"] == "fact_checked"
    assert card["rescue"]["open"] is False and any(h["event"] == "fixed" for h in card["history"])


def test_fix_rounds_run_out_and_hot_picks_get_one_more(ws):
    fr.build(ws)
    answer(ws, FAIL)
    for expected in ("fix", "fix", "rejected"):                 # a proven hit at 9x: 2 rounds
        card, result = fr.apply(ws)
        assert result["outcome"] == expected
        if expected == "fix":
            assert card["status"] == "drafted"
    assert "after 2 " in card["rejected"]["reason"] and "fix round(s)" in card["rejected"]["reason"]
    hot = {"content": {"slot_type": "trend"}, "backing": {"kind": "hit", "rising": True}}
    assert pl.fix_rounds(hot) == 3 and pl.is_hot(hot)


def test_a_false_main_fact_is_rejected_at_once(ws):
    fr.build(ws)
    answer(ws, {**FAIL, "fixable": False, "reason": "the sources say Ford did film the whip fight"})
    card, result = fr.apply(ws)
    assert result["outcome"] == "rejected" and "can't be fixed" in card["rejected"]["reason"]


def test_the_rules_of_an_answer(ws):
    report = fr.build(ws)
    folder = fr.FACTS / ws

    def problems(change):
        a = json.loads(json.dumps(GOOD))
        change(a)
        return " | ".join(fr.verify(report, a, folder)["problems"])

    assert "S4 was not answered" in problems(lambda a: a["statements"].pop())
    assert "must be proven, not called opinion" in problems(lambda a: a["statements"][0].update(verdict="opinion"))
    assert problems(lambda a: a["statements"][2].update(verdict="opinion", quotes=[])) == ""   # the title's hook
    assert "S2 is unsupported" in problems(lambda a: a["statements"][1].update(verdict="unsupported"))
    assert "S3 is unsupported" in problems(lambda a: a["statements"][2].update(verdict="unsupported"))   # still true
    assert problems(lambda a: a["statements"][0]["quotes"].pop()) == ""        # one source proving it is enough
    assert "not proven by a quote from any source" in problems(
        lambda a: [st.update(quotes=[]) for st in a["statements"][:2]])
    assert "verdict is 'fail'" in problems(lambda a: a.update(verdict="fail", reason="doubt"))
    assert "quote not found" in problems(lambda a: a["statements"][1]["quotes"][0].update(source=2))
    assert "quote not found" in problems(lambda a: a["statements"][1]["quotes"][0].update(text="3 script pages"))


def test_quotes_survive_curly_quotes_dashes_and_skipped_words():
    src = fr.norm("Ford asked “why don’t we just shoot him?” — and Spielberg said okay, on the day.")
    assert fr.find_quote('Ford asked "why don\'t we just shoot him?" - and Spielberg said okay', src)
    assert fr.find_quote("Ford asked “why don’t we just ... and Spielberg said okay", src)
    assert not fr.find_quote("Spielberg said okay ... Ford asked why", src)          # pieces out of order
    assert not fr.find_quote("said okay", src)                                        # too short to prove anything


def test_a_changed_card_needs_a_new_report(ws):
    fr.build(ws)
    answer(ws, GOOD)
    card = pl.load(ws)
    pl.edit(card, {"title": "Indy Shot the Swordsman Because Ford Had Dysentery"}, "maker")
    pl.save(card)
    with pytest.raises(pl.CardError, match="text changed"):
        fr.check(ws)


def test_a_same_site_second_source_is_dropped_not_sent_back(ws, monkeypatch):
    card = pl.load(ws)
    pl.edit(card, {"fact_source_2": "https://www.example.com/other"}, "maker")
    pl.save(card)
    monkeypatch.setattr(fr, "fetch", lambda url: PAGE_A)
    report = fr.build(ws)
    assert report["problems"] == [] and [s["n"] for s in report["sources"]] == [1]


# ---------------------------------------------------------------- light, but true (the owner's call, 2026-11-18)

def test_one_solid_source_is_enough(ws):
    """The fact check's back-and-forth was costing good videos: one source that states the fact proves it."""
    card = pl.load(ws)
    pl.edit(card, {"fact_source_2": ""}, "maker")
    pl.save(card)
    report = fr.build(ws)
    assert report["problems"] == [] and [s["n"] for s in report["sources"]] == [1]
    one = {"verdict": "pass", "statements": [
        {"id": "S1", "verdict": "supported", "quotes": [q(1, "Harrison Ford had dysentery during the Tunisia shoot.")]},
        GOOD["statements"][1], {"id": "S3", "verdict": "opinion", "note": "the hook restates the card"},
        {"id": "S4", "verdict": "opinion"}]}
    answer(ws, one)
    card, result = fr.apply(ws)
    assert result["verdict"] == "pass", result["problems"]
    assert card["status"] == "fact_checked"


def test_an_unreadable_second_source_never_sends_the_video_back(ws, monkeypatch):
    def fetch(url):
        if url == CONTENT["fact_source_2"]:
            raise OSError("402 Payment Required")
        return PAGE_A
    monkeypatch.setattr(fr, "fetch", fetch)
    report = fr.build(ws)
    assert report["problems"] == [] and any("source 2 could not be read" in w for w in report["warnings"])
    monkeypatch.setattr(fr, "fetch", lambda url: (_ for _ in ()).throw(OSError("down")))
    assert fr.build(ws, refresh=True)["problems"]                            # nothing readable: that is a problem


def test_a_sloppy_extra_quote_never_fails_a_proven_statement(ws):
    report = fr.build(ws)
    a = json.loads(json.dumps(GOOD))
    a["statements"][0]["quotes"].append(q(2, "a sentence the checker misremembered from the page"))
    out = fr.verify(report, a, fr.FACTS / ws)
    assert out["verdict"] == "pass" and any("quote not found" in w for w in out["warnings"])


def test_sentence_split_keeps_t_rex_and_exclamations_whole():
    assert fr.sentences("No CGI for the T. rex moment. It worked!") == ["No CGI for the T. rex moment.", "It worked!"]
    assert len(fr.sentences("He ad-libbed Here's Johnny! while breaking the door. Kubrick kept it.")) == 2


def test_a_blocked_site_is_read_from_its_archive_snapshot(monkeypatch):
    """Twilight's USA Today page answered 402 to our reader seven times; an archived copy proves the same words."""
    import requests
    import fact_report

    def blocked(url):
        raise requests.HTTPError("402 Client Error: Payment Required")
    article = "<html><title>Pattinson</title><body><p>" + "Robert Pattison was cast as Bond. " * 20 + "</p></body></html>"
    monkeypatch.setattr(fact_report, "fetch", blocked)
    monkeypatch.setattr(fact_report, "archived", lambda url: (article, "20261116120000"))
    title, text, via = fact_report.read_source("https://ftw.usatoday.com/story/x")
    assert "Robert Pattison was cast as Bond" in text and via == "web.archive.org snapshot 20261116120000"
    monkeypatch.setattr(fact_report, "archived", lambda url: None)
    with pytest.raises(requests.HTTPError):                   # no snapshot: the original error stands
        fact_report.read_source("https://ftw.usatoday.com/story/x")


def test_an_unreadable_source_is_refused_while_the_maker_writes(monkeypatch):
    import ai
    import requests
    import fact_report
    monkeypatch.undo()                                        # (the suite fakes the reader; this test is about it)

    def read(url):
        if "usatoday" in url:
            raise requests.HTTPError("402 Client Error: Payment Required")
        return "t", "x" * 400, ""
    monkeypatch.setattr(fact_report, "read_source", read)
    out = ai.unreadable_sources({"fact_source_url": "https://ok.example.com/a", "fact_source_2": "https://ftw.usatoday.com/b"})
    assert len(out) == 1 and out[0].startswith("source 2 cannot be read") and "402" in out[0]


def test_an_emoji_is_a_mood_never_a_claim_to_prove():
    """The uploader adds a mood emoji to titles; the Checker must never be asked to prove one."""
    card = {"content": {"fact": "The cup was REAL 🤯. A guitar string made it ripple.",
                        "title": "The Rippling Water Was a REAL Guitar String 😳 | Jurassic Park (1993)",
                        "comment": "", "description": ""}}
    texts = [s["text"] for s in fr.statements_of(card)]
    assert texts == ["The cup was REAL.", "A guitar string made it ripple.",
                     "The Rippling Water Was a REAL Guitar String | Jurassic Park (1993)"]



def test_a_number_must_be_in_its_quotes_and_a_title_never_adds_one(ws):
    report = fr.build(ws)
    a = json.loads(json.dumps(GOOD))
    a["statements"][1]["quotes"] = [q(1, "an elaborate whip fight running about")]
    out = fr.verify(report, a, fr.FACTS / ws)
    assert out["verdict"] == "fail"
    card = pl.load(ws)
    pl.edit(card, {"title": "Ford Was Sick for 40 Days, So Indy Shot the Swordsman"}, "maker")
    pl.save(card)
    report = fr.build(ws)
    out = fr.verify(report, json.loads(json.dumps(GOOD)), fr.FACTS / ws)
    assert any("title's number(s) 40" in p for p in out["problems"])


def test_a_shown_sentence_cannot_name_someone_no_source_mentions(ws):
    """Review: "the bus driver is Stan Lee" could pass as shown; a clip shows a face, not who it is."""
    card = pl.load(ws)
    pl.edit(card, {"fact": "In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had "
                           "dysentery. The man in the crowd is Steven Spielberg."}, "maker")
    pl.save(card)
    report = fr.build(ws)
    answer = json.loads(json.dumps(GOOD))
    answer["statements"][1] = {"id": "S2", "verdict": "shown"}
    out = fr.verify(report, answer, fr.FACTS / ws)
    assert out["verdict"] == "fail" and any("Steven" in p and "no source" in p for p in out["problems"])
    card = pl.load(ws)                                   # a name the source does mention is a character or place
    pl.edit(card, {"fact": "In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had "
                           "dysentery. Harrison Ford just sighs and pulls the gun."}, "maker")
    pl.save(card)
    report = fr.build(ws)
    out = fr.verify(report, answer, fr.FACTS / ws)
    assert not any("no source" in p for p in out["problems"])
