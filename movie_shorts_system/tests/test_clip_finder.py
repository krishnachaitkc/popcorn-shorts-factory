# -*- coding: utf-8 -*-
"""Clip finder (clip_finder.py): ranking, subtitles and moments, offline."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import clip_finder as cf  # noqa: E402

CONTENT = {"movie": "Raiders of the Lost Ark", "year": "1981", "highlight": "swordsman",
           "fact": "In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had dysentery "
                   "and could not film the scripted whip fight.",
           "title": "Indy Shot the Swordsman Because Ford Was Sick"}


def cand(vid, channel, title, verified=True, duration=160, views=1_000_000, cid=""):
    return {"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "channel": channel, "channel_id": cid,
            "verified": verified, "duration": duration, "views": views, "title": title}


def test_official_scene_beats_popular_reuploads_and_reactions():
    found = [
        cand("a", "el toro", "Indiana Jones - Raiders Of The Lost Ark (1981) - Sword Fight", False, 17, 2_187_890),
        cand("b", "Mixed Reactions", "Reactors Reaction To The Shortest Boss Fight | Raiders Of The Lost Ark (1981)",
             True, 974, 44_480),
        cand("c", "Movieclips", "Raiders of the Lost Ark (1/10) Movie CLIP - The Boulder Chase (1981) HD"),
        cand("d", "Movieclips", "Raiders of the Lost Ark (3/10) Movie CLIP - Sword vs. Gun (1981) HD",
             cid="UC3gNmTGu-TTbFPpfSs5kNkg"),
        cand("e", "Some Fan", "Raiders of the Lost Ark FULL MOVIE", False, 6900, 9_000_000),
    ]
    ranked = cf.rank(found, CONTENT)
    assert [c["id"] for c in ranked[:2]] == ["d", "c"]           # the right official scene first
    assert ranked[0]["official"] and not next(c for c in ranked if c["id"] == "a")["official"]
    assert next(c for c in ranked if c["id"] == "b")["score"] < 0  # reactions sink
    assert ranked[-1]["id"] in ("b", "e")


def test_a_copycat_with_an_official_name_needs_the_badge():
    assert cf.official("Movieclips", "", True)
    assert not cf.official("Movieclips", "", False)
    assert cf.official("Anything", "UC3gNmTGu-TTbFPpfSs5kNkg", False)     # a trusted id needs no badge


def test_words_meet_at_their_stem():
    assert cf.stem("swordsman") == cf.stem("swords") == cf.stem("sword") == "sword"
    keys = cf.keywords(CONTENT)
    assert "sword" in keys and keys["sword"] >= 2 and "raiders" not in keys and "1981" not in keys


VTT = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:03.000
Where is the <c>ark</c>?

00:00:40.500 --> 00:00:42.000
- Give me the whip!

00:00:42.000 --> 00:00:44.000
Throw me the idol.

00:00:42.000 --> 00:00:44.000
Throw me the idol.

00:01:20.000 --> 00:01:22.500
He pulls out the sword and the crowd backs off.
"""


def test_subtitles_are_parsed_and_the_fact_words_found():
    cues = cf.parse_vtt(VTT)
    assert cues[0] == {"start": 1.0, "end": 3.0, "text": "Where is the ark?"}
    assert len(cues) == 4                                            # repeated rolling lines collapse
    found = cf.moments(cues, cf.keywords(CONTENT))
    assert found and found[0]["start"] == 79.0 and "sword" in found[0]["words"]
    assert any("whip" in m["words"] for m in found)


def test_queries_carry_the_film_and_the_fact():
    qs = cf.queries(CONTENT)
    assert qs[0].startswith("Raiders of the Lost Ark 1981 swordsman")
    assert all("Raiders of the Lost Ark" in q for q in qs)


JP = {"movie": "Jurassic Park", "year": "1993", "highlight": "guitar string",
      "fact": "In Jurassic Park (1993), the rippling water glass was not a computer effect. Michael Lantieri ran a "
              "guitar string through the car floor and plucked it.",
      "title": "Jurassic Park's Rippling Water Was Made With a Guitar String"}


def test_the_scene_on_screen_beats_the_making_of_and_the_sequel():
    found = [
        cand("seq", "Movieclips", "The Lost World: Jurassic Park (8/10) Movie CLIP - Backyard Dino (1997) HD"),
        cand("rex", "Jurassic World", "The T. rex Escapes the Paddock in 4K HDR | Jurassic Park", duration=487),
        cand("diy", "dredimura", "I Recreated Jurassic Park's Water Ripple... With Guitar", False, 738),
        cand("how", "Fandor", "How The Famous Water Cup Scene In Jurassic Park Was Shot", True, 92),
    ]
    ranked = cf.rank(found, JP, scene="water glass T-Rex")
    assert ranked[0]["id"] == "rex"                                   # what viewers saw
    assert next(c for c in ranked if c["id"] == "seq")["score"] < ranked[0]["score"] - 40   # another year
    top = ranked[0]["score"]
    assert all(next(c for c in ranked if c["id"] == k)["score"] < top - 60 for k in ("diy", "how"))  # making-of sinks
    assert cf.queries(JP, "water glass T-Rex")[0] == "Jurassic Park 1993 movie clip water glass T-Rex"


def test_a_logo_in_every_shot_is_found_and_bars_are_not(tmp_path):
    """A KineMaster badge stays put while the film moves: found in its corner. A clean moving picture is not."""
    import subprocess
    import logo_check
    clean, badged = tmp_path / "clean.mp4", tmp_path / "badged.mp4"
    src = "color=c=gray:s=640x360:r=10:d=12"     # a picture that changes every frame (moving grain)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, "-vf", "noise=alls=90:allf=t",
                    "-pix_fmt", "yuv420p", str(clean)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src, "-vf",
                    "noise=alls=90:allf=t,drawbox=x=540:y=20:w=80:h=40:color=black:t=fill,"
                    "drawbox=x=548:y=28:w=64:h=24:color=white:t=4", "-pix_fmt", "yuv420p", str(badged)], check=True)
    assert logo_check.find_logo(clean) is None
    got = logo_check.find_logo(badged)
    assert got and got["corner"] == "top-right"
    assert logo_check.find_logo(badged, skip_bottom=True)["corner"] == "top-right"


def test_a_cut_that_opens_on_black_loses_the_black(tmp_path):
    """Dr. No opened on 0.9 s of gun-barrel black (two white dots) and stalled at 16 views on 2026-11-17. A dim
    scene (Goldfinger's laser, 1,246 views) is a picture, not black, and is never trimmed."""
    import subprocess
    opening, dim = tmp_path / "opening.mp4", tmp_path / "dim.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=30:d=1",
                    "-f", "lavfi", "-i", "color=c=gray:s=640x360:r=30:d=7", "-filter_complex",
                    "[0:v]drawbox=x=300:y=160:w=16:h=16:color=white:t=fill[a];[a][1:v]concat=n=2:v=1[v]",
                    "-map", "[v]", "-pix_fmt", "yuv420p", str(opening)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x262626:s=640x360:r=30:d=6",
                    "-pix_fmt", "yuv420p", str(dim)], check=True)
    assert 0.9 <= cf.black_start(opening) <= 1.1
    assert cf.black_start(dim) == 0.0
    plan = {"start": 10.0, "duration": 8.0, "notes": []}
    assert 6.8 <= cf.trim_black(opening, 8.0, plan) <= 7.1
    assert 10.9 <= plan["start"] <= 11.1 and "black screen" in plan["notes"][0]
    assert cf.black_start(opening) == 0.0                            # the cut now opens on the picture
    assert cf.trim_black(dim, 6.0, {"start": 0.0, "duration": 6.0, "notes": []}) == 6.0



def test_a_search_that_finds_nothing_is_tried_again(monkeypatch, capsys):
    import clip_finder as cf
    monkeypatch.setattr(cf.pl, "resolve", lambda ref: "01_x")
    monkeypatch.setattr(cf, "find", lambda cid, scene="": {"candidates": [], "has_official": False})
    assert cf.main(["find", "01_x"]) == 1 and "tried again" in capsys.readouterr().out


def test_a_cut_that_ends_or_starts_inside_a_word_is_moved_to_the_gap(tmp_path, monkeypatch):
    """Review N5: 12_spy's cut was refused twice for the same "I" still being said at its end, then searched again
    for a card that was right. The cut moves in to the gap before that word (and past a word it opens inside)."""
    import json
    import subprocess
    monkeypatch.setattr(cf, "CLIPS", tmp_path)
    (tmp_path / "01_spy").mkdir()
    words = [["Not", 101.8, 102.1], ["the", 102.1, 102.3], ["car", 102.3, 102.8], ["air", 99.8, 100.3],
             ["I", 109.7, 110.6]]                                     # "air" runs over the start, "I" over the end
    (tmp_path / "01_spy" / "v1.heard.json").write_text(json.dumps({"words": words, "lines": []}), encoding="utf-8")
    clip = tmp_path / "cut.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=10:r=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=10", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    plan = {"start": 100.0, "duration": 10.0, "notes": []}
    got = cf.mend_words("01_spy", "v1", clip, 10.0, plan)
    assert plan["start"] == 100.35 and got == plan["duration"] == 9.3            # 100.35 .. 109.65
    assert "past a word" in plan["notes"][0] and "before a word" in plan["notes"][0]
    import audio_check
    heard = {"words": words}
    assert not audio_check.running_over(heard, plan["start"] + got)
    assert not audio_check.running_over(heard, plan["start"], 0.1, 0.0)
    far = {"start": 100.0, "duration": 10.0, "notes": []}
    (tmp_path / "01_spy" / "v2.heard.json").write_text(json.dumps({"words": [["long", 107.0, 111.0]]}),
                                                       encoding="utf-8")
    assert cf.mend_words("01_spy", "v2", clip, 10.0, far) == 10.0 and far["start"] == 100.0   # too far: as it is


def test_the_word_repair_never_drops_words_of_the_line_the_card_quotes(tmp_path, monkeypatch):
    """Review D5: shrinking only, an end inside the quote's last word would drop that word, and the code checks
    would then pass a quote that does not match the card."""
    import json
    import subprocess
    import pipeline as pl
    monkeypatch.setattr(cf, "CLIPS", tmp_path)
    (tmp_path / "02_spy").mkdir()
    words = [["Not", 107.0, 107.3], ["the", 107.3, 107.5], ["car", 107.5, 107.9], ["was", 108.0, 108.3],
             ["on", 108.3, 108.5], ["fire", 109.6, 110.4]]          # "fire" runs over the end at 110.0
    (tmp_path / "02_spy" / "v1.heard.json").write_text(json.dumps({"words": words, "lines": []}), encoding="utf-8")
    monkeypatch.setattr(pl, "load", lambda cid: {"content": {"fact": "Ford brags: \"Not the car, was on fire\"."}})
    clip = tmp_path / "cut.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=160x90:d=10:r=10",
                    "-f", "lavfi", "-i", "sine=f=440:d=10", "-shortest", "-pix_fmt", "yuv420p", str(clip)], check=True)
    plan = {"start": 100.0, "duration": 10.0, "notes": []}
    assert cf.mend_words("02_spy", "v1", clip, 10.0, plan) == 10.0 and plan["start"] == 100.0   # left to the check
