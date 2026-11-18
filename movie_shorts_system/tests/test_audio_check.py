# -*- coding: utf-8 -*-
"""Hearing: the cut's sound must be the film's own and hold what the card is about. The cases are the real ones
the owner caught on 2026-11-17 (heard by the speech model from the rendered videos)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai  # noqa: E402
import audio_check  # noqa: E402
import pipeline as pl  # noqa: E402
from test_ai import CLIP_PASS, clip_card, fake, no_media, ws  # noqa: E402,F401


def heard(lines, seconds, voice=None):
    words = []
    for s, e, text in lines:
        ws_ = text.split()
        step = (e - s) / len(ws_)
        words += [[w, round(s + i * step, 2), round(s + (i + 1) * step, 2)] for i, w in enumerate(ws_)]
    return {"seconds": seconds, "lines": [{"start": s, "end": e, "text": t} for s, e, t in lines], "words": words,
            "voice": None, "voice_seconds": voice if voice is not None else sum(e - s for s, e, _ in lines)}


ROLE = {"movie": "Role Models", "fact": "In Role Models (2008), the 'Wings classic' Martin sings at the Sturdy "
        "Wings meeting is fake. A.D. Miles, the actor playing Martin, co-wrote the tune himself, and the credits "
        "list the band as Not Wings.", "highlight": "Not Wings", "duration": "7.44",
        "notes": "scene: Martin sings his self-proclaimed Wings classic to the Sturdy Wings orientation room"}
HEARTLAND = {"movie": "Heartland", "fact": "That really is Jessica Chastain singing Misty's country songs in "
             "Heartland, the new Netflix movie.", "duration": "4.67",
             "notes": "scene: Jessica Chastain sings on stage as Misty Jones in Heartland"}
DRNO = {"movie": "Dr. No", "fact": "In Dr. No (1962), the man walking through the gun barrel in Bond's first "
        "entrance was never Sean Connery. It was stuntman Bob Simmons, filmed in silhouette to keep the secret.",
        "duration": "6.92", "notes": "scene: the gun barrel opening of Dr. No"}
GOONIES = {"movie": "The Goonies", "fact": "In The Goonies (1985), when Chunk flags down a car driven by Jake "
           "Fratelli, his scared response is a Hebrew prayer. Jeff Cohen made it up on the spot.", "duration": "9",
           "notes": "scene: Chunk waves down a car and recites a Hebrew prayer"}


def report(content, h, cand=None):
    return audio_check.cut_report({"id": "x", "content": content}, heard=h, cand_heard=cand)


def test_a_reviewer_talking_over_the_picture_is_refused():
    h = heard([(0.0, 4.5, "gun barrel logo. Yes, it's not Sean Connery, it is Bob Simmons. Connery himself would "
                          "only"), (4.5, 6.8, "ever film the gun barrel logo, starting with")], 6.92)
    rep = report(DRNO, h)
    assert rep["hard"] and "talking ABOUT the film" in rep["hard"][0]


def test_an_interview_upload_is_refused_even_when_the_cut_itself_sounds_harmless():
    h = heard([(0.0, 2.5, "or kind of contemporary what's on the radio right now."),
               (3.0, 4.2, "And Jessica, I mean, that's.")], 4.67)
    assert not report(HEARTLAND, h)["hard"]                          # alone: a warning for the Checker
    assert "Jessica" in report(HEARTLAND, h)["text"]
    interview = heard([(0, 5, "The director told me the cast came to the set"),
                       (5, 9, "Netflix gave us the movie and Jessica Chastain sang"),
                       (9, 12, "the actor on set every day")], 300)
    cand = {**interview, "commentary": audio_check.commentary(interview, HEARTLAND)}
    assert cand["commentary"]
    rep = report(HEARTLAND, h, cand)
    assert rep["hard"] and "talks about the film" in rep["hard"][0]


def test_a_song_cut_off_on_its_first_word_is_refused():
    h = heard([(0.0, 1.9, "I can always spot a newbie."), (2.6, 4.0, "It's my fifth year with wings."),
               (4.5, 6.3, "I guess Paul McCartney's got nothing on me, huh?"), (6.8, 7.4, "Love, tape.")], 7.44)
    rep = report(ROLE, h)
    assert rep["kind"] == "singing" and any("cut off at the end" in p for p in rep["hard"])


def test_a_prayer_heard_whole_passes():
    h = heard([(2.0, 4.0, "Br-ah-ah-tah-tah-tah-tah"), (4.0, 7.6, "Bim-ba-da-yop, kiv-yenny-da-mar-ee-yop"),
               (7.6, 8.8, "Ah-ah-ah-ah-ah-ah")], 9.0)
    assert report(GOONIES, h)["hard"] == []


def test_a_card_about_singing_with_no_voice_is_refused():
    assert any("no voice is heard" in p for p in report(ROLE, heard([], 7.4, voice=0.0))["hard"])


def test_what_the_card_needs_heard():
    assert audio_check.sound_need(ROLE)[0] == "singing"
    assert audio_check.sound_need(GOONIES)[0] == "singing"           # a prayer is heard, in any language
    assert audio_check.sound_need(DRNO)[0] == ""
    assert {"Jessica", "Chastain"} == audio_check.names_on_card(HEARTLAND)   # not Misty Jones, the character


def test_the_sung_words_are_found_in_the_upload():
    h = heard([(133.9, 136.2, "I can always spot a newbie."), (137.2, 138.2, "It's my fifth year with wings."),
               (138.8, 140.6, "I guess Paul McCartney's got nothing on me, huh?"),
               (140.9, 143.1, "Love, take me down to the streets."), (144.8, 145.7, "It's not a wings song.")], 210)
    a, b = audio_check.find_words(h, "Love, take me down to the streets")
    assert 140.8 <= a <= 141.0 and 142.9 <= b <= 143.2
    assert len(audio_check.cues(h)) >= 4


# ---------------------------------------------------------------- in the clip step

def test_the_clip_check_refuses_a_narrated_cut_without_asking_the_ai(ws, no_media, monkeypatch):
    card = clip_card(ws)
    monkeypatch.setattr(audio_check, "hear", lambda *a, **k: heard(
        [(0, 4, "Yes, it's not the actor, the director filmed the stuntman for the movie")], 7))

    def never(*a, **k):
        raise AssertionError("no AI call for a cut that is wrong by its sound")
    out = ai.checker_clip(engine_fn=never)
    c = pl.load(card["id"])
    assert out[0]["redo"] == "clip" and c["status"] == "fact_checked" and c["rescue"]["gate"] == "clip check"


def test_the_checker_hears_the_cut(ws, no_media, monkeypatch):
    clip_card(ws)
    monkeypatch.setattr(audio_check, "hear", lambda *a, **k: heard([(1.0, 3.0, "Here's Johnny!")], 7))
    calls = []
    out = ai.checker_clip(engine_fn=fake(CLIP_PASS, calls))
    assert out[0]["result"] == "clip passed"
    assert '"Here\'s Johnny!"' in calls[0]["prompt"] and "sound_ok" in calls[0]["prompt"]


def test_a_pick_is_stretched_to_hold_the_sung_words(ws, no_media, monkeypatch):
    card = clip_card(ws, status="fact_checked")
    c = pl.load(card["id"])
    c["content"].update(fact="Martin sings a fake Wings song.", notes="scene: Martin sings")
    pl.save(c)
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "x", "heard": "1"}]}),
                                            encoding="utf-8")
    (folder / "v1.heard.json").write_text(json.dumps(heard(
        [(137.2, 138.2, "It's my fifth year with wings."), (140.9, 143.1, "Love, take me down to the streets.")],
        210)), encoding="utf-8")

    def answer(prompt):
        if "## Task: pick the clip" in prompt:
            assert "Love, take me down" in prompt and "SINGING" in prompt
            return {"found": True, "video_id": "v1", "start": 134.0, "duration": 7.4, "frame": "wide",
                    "heard": "Love, take me down to the streets", "why": "the song"}
        return {"pin": {"emoji": "🎵", "label": "THE SONG", "x": 0.4, "y": 0.5, "start": 1.0, "end": 4.0}}
    ai.maker_clip(engine_fn=fake(answer))
    vid, start, length, _ = no_media[0]
    assert start == 134.0 and start + length >= 143.6                # stretched past the sung line


def test_a_cut_that_sounds_wrong_never_reaches_the_checker(ws, no_media, monkeypatch):
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "x"}]}),
                                            encoding="utf-8")
    monkeypatch.setattr(audio_check, "hear", lambda *a, **k: heard(
        [(0, 4, "the director filmed this scene with the actor on set")], 7))
    out = ai.maker_clip(engine_fn=fake({"found": True, "video_id": "v1", "start": 1, "duration": 7, "why": "x"}))
    c = pl.load(card["id"])
    assert out[0]["result"] == "pick again" and c["status"] == "fact_checked"
    assert "talking ABOUT the film" in ai.clip_lessons(c)


# ---------------------------------------------------------------- the presenter's reaction

def test_the_presenter_stays_calm_unless_it_is_a_real_blooper_and_never_repeats(monkeypatch):
    """Memelogyz's presenter smirks on his biggest Shorts; ours laughed on 12 of 20. A laugh is for a blooper."""
    import make_batch
    monkeypatch.setitem(make_batch.CFG, "emote_families", {"laugh": ["laughing", "nervous_laugh"]})
    monkeypatch.setitem(make_batch.CFG, "emote_spacing", 3)
    available = ["laughing", "laughing_2", "nervous_laugh", "smiling", "thumbs_up", "aha", "neutral"]
    funny = {"id": "09_role", "emotion": "funny"}
    assert make_batch.resolve_emote(funny, available, []) == "smiling"
    assert make_batch.resolve_emote(funny, available, ["smiling"]) == "thumbs_up"
    blooper = {"id": "x", "fact": "He broke character and cracked up mid-take."}
    assert make_batch.resolve_emote(blooper, available, []).startswith("laughing")
    assert make_batch.resolve_emote(blooper, available, ["nervous_laugh"]) == "smiling"


def test_a_retired_take_is_never_used(monkeypatch):
    import make_batch
    monkeypatch.setitem(make_batch.CFG, "retired_emotes", ["laughing_3"])
    if not make_batch.CUTOUT_DIR.exists():
        pytest.skip("no presenter cutouts on this machine")
    assert "laughing_3" not in make_batch.available_emotes()


def test_a_word_chopped_by_the_cut_is_measured_on_the_upload():
    """Kiss Kiss Bang Bang: the cut ended at 406.04 s, inside "there" (406.02-406.26)."""
    kiss = {"movie": "Kiss Kiss Bang Bang", "fact": "Perry taunts the thug, then says he hid the gun.", "duration": "9.65"}
    upload = heard([(404.82, 406.26, "How my Forbes never checked there.")], 600)
    upload["words"][-1] = ["there.", 406.02, 406.26]
    cut = heard([(8.4, 9.6, "Oh, my foot was never tricking me.")], 9.65)
    rep = audio_check.cut_report(
        {"id": "x", "content": kiss}, heard=cut, cand_heard=upload, plan={"start": 396.39, "duration": 9.65})
    assert any('"there."' in p for p in rep["hard"])
    rep = audio_check.cut_report({"id": "x", "content": kiss}, heard=cut, cand_heard=upload,
                                 plan={"start": 396.39, "duration": 10.1})
    assert rep["hard"] == []


def test_a_quoted_line_is_not_a_name():
    shining = {"movie": "The Shining", "fact": "In The Shining (1980), Jack Nicholson ad-libbed the line Here's "
               "Johnny! while breaking down the bathroom door. Kubrick kept it."}
    assert audio_check.names_on_card(shining) == {"Jack", "Nicholson"}


# ---------------------------------------------------------------- the proven Short's own moment

WINGS = [(133.9, 136.2, "I can always spot a newbie."), (137.2, 138.2, "It's my fifth year with wings."),
         (138.8, 140.6, "I guess Paul McCartney's got nothing on me, huh?"),
         (140.9, 143.1, "Love, take me down to the streets."), (144.8, 145.7, "It's not a wings song.")]


def test_the_proven_shorts_own_lines_find_its_moment_in_a_full_scene_upload():
    """Real case (Role Models): the Short's sound located the scene at 134.9-143.1 s of the official upload."""
    short = heard([(0.2, 2.5, "I can always spot a newbie."), (3.3, 4.5, "It's my fifth year with wings."),
                   (5.0, 6.8, "I guess Paul McCartney's got nothing on me, huh?"),
                   (7.2, 9.4, "Love takes me down to the streets.")], 10)
    m = audio_check.locate(short, heard(WINGS, 210))
    assert m and 133.5 <= m["start"] <= 135.0 and 142.5 <= m["end"] <= 143.2 and m["share"] >= 0.8
    assert audio_check.locate(short, heard([(10, 14, "Some kids are allergic to their own sweat.")], 60)) is None
    generic = heard([(0, 1, "You want some of this?")], 2)       # everyday words alone never place a moment
    assert audio_check.locate(generic, heard([(18, 19, "you want some of this")], 60)) is None
    assert audio_check.quote_line(short).startswith("I guess Paul McCartney")


def test_a_proven_pick_is_held_to_its_moment(ws, monkeypatch):
    card = clip_card(ws, status="fact_checked")
    monkeypatch.setattr(pl, "uses_reference", lambda c: True)
    data = {"candidates": [{"id": "v1", "ref_match": {"start": 134.9, "end": 143.1}}]}
    start, length, why = ai.fit_reference(card, data, {"video_id": "v1"}, 147.0, 7.5)
    assert why and "134.9-143.1" in why                              # the stretch after the moment: refused
    start, length, why = ai.fit_reference(card, data, {"video_id": "v1"}, 136.0, 6.0)
    assert not why and start <= 134.3 and start + length >= 143.9   # moved out to hold all of it
    assert ai.fit_reference(card, data, {"video_id": "v2"}, 10.0, 9.0) == (10.0, 9.0, "")


def test_the_search_asks_for_the_proven_shorts_own_words():
    import clip_finder
    qs = clip_finder.queries({"movie": "Role Models", "year": "2008"}, ref_quote="I guess Paul McCartney's got")
    assert qs[0] == 'Role Models "I guess Paul McCartney\'s got"'


def test_a_clip_shows_the_whole_picture_unless_the_maker_crops_on_purpose(ws, no_media):
    card = clip_card(ws, status="fact_checked")
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [{"id": "v1", "title": "x"}]}),
                                            encoding="utf-8")
    pin = {"pin": {"emoji": "x", "label": "DOOR", "x": 0.4, "y": 0.5, "start": 1.0, "end": 4.0}}
    ai.maker_clip(engine_fn=fake(lambda p: {"found": True, "video_id": "v1", "start": 3, "duration": 9, "why": "x"}
                                 if "## Task: pick the clip" in p else pin))
    assert no_media[-1][3] == "wide"                                 # no frame given: the whole picture



def test_the_sound_rule_reads_the_card_not_the_search_hint():
    """Iron Man 3's search hint said "a glowing line", so every cut was refused for not hearing a spoken line."""
    seen = {"movie": "Iron Man 3", "fact": "Tony's suit pieces fly to him one by one in Iron Man 3 (2013).",
            "notes": "scene: a glowing line of armour pieces flies across the garage"}
    assert audio_check.sound_need(seen) == ("", "")


def test_a_chopped_word_is_refused_whatever_the_card_is_about():
    seen = {"movie": "Jaws", "fact": "The shark in Jaws (1975) was called Bruce on set.", "duration": "6"}
    h = heard([(0.0, 2.0, "we're gonna need a bigger boat")], 6.0)
    cand = heard([(10.0, 12.0, "we're gonna need a bigger boat"), (15.8, 16.6, "Chief Brody")], 30.0)
    rep = audio_check.cut_report({"id": "x", "content": seen}, heard=h, cand_heard=cand,
                                 plan={"start": 10.0, "duration": 6.0})   # ends inside "Chief" (15.8-16.2 s)
    assert any("cut off at the end" in p for p in rep["hard"])


def test_a_quoted_line_or_a_speech_verb_makes_the_card_about_something_said():
    """Review N5: 12_spy "answers, 'Jesus...'" counted as a seen moment, so its cut waited only 1.5 s for the line."""
    assert audio_check.sound_need({"fact": "In Spy (2015), Ford answers, 'Jesus, not the car' and walks off."})[0] \
        == "line"
    assert audio_check.sound_need({"fact": "Buddy looks up: \"Santa, I know him\" fills the store."}) == \
        ("line", "Santa, I know him")
    assert audio_check.sound_need({"fact": "The shark in Jaws (1975) was called 'Bruce' on set."}) == ("", "")
    assert audio_check.sound_need({"fact": "She sees the \"Welcome Home\" banner fall."}) == ("", "")


def test_a_cut_that_holds_only_part_of_the_quoted_line_is_refused():
    """Review: a trim to a shot change between "on" and "fire" chopped no word, so no code check noticed."""
    seen = {"movie": "Spy", "fact": "Ford brags: \"Not the car, I was on fire\".", "duration": "9"}
    cand = heard([(100.0, 101.0, "hello there"), (107.0, 110.4, "Not the car, I was on fire")], 120.0)
    h = heard([(0.0, 1.0, "hello there")], 9.0)
    rep = audio_check.cut_report({"id": "x", "content": seen}, heard=h, cand_heard=cand,
                                 plan={"start": 100.0, "duration": 9.0})
    assert any("only part of it is heard" in p for p in rep["hard"])
    whole = audio_check.cut_report({"id": "x", "content": seen}, heard=h, cand_heard=cand,
                                   plan={"start": 101.5, "duration": 9.2})
    assert not any("only part" in p for p in whole["hard"])
