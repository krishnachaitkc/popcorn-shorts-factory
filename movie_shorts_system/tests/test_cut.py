# -*- coding: utf-8 -*-
"""scout.py and the cut done right: clean ends, a window that keeps the people in, the pin on the cut itself."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import callouts  # noqa: E402
import clip_finder as cf  # noqa: E402
import clip_transform  # noqa: E402
import scout  # noqa: E402


def test_the_cut_starts_and_ends_on_shot_changes():
    start, dur, notes = scout.snap(30.0, 6.0, [29.8, 35.7])
    assert (start, dur) == (29.8, 5.86) and any("start moved" in n for n in notes)


def test_a_split_second_of_the_next_shot_is_left_out():
    start, dur, _ = scout.snap(10.0, 6.0, [15.6])                    # the next shot shows for 0.4 s at the end
    assert start + dur < 15.6


def test_a_line_is_never_cut_in_half():
    line = [{"start": 34.8, "end": 36.9, "text": "Here's Johnny!"}]
    start, dur, notes = scout.snap(30.0, 6.0, [], line)
    assert start + dur >= 36.9 and "let the line finish" in notes[-1]
    long_line = [{"start": 35.0, "end": 41.0, "text": "a long speech"}]
    start, dur, _ = scout.snap(30.0, 6.0, [], long_line)              # too long to finish: end before it
    assert start + dur <= 35.0 and dur >= 4


def test_a_shot_change_never_cuts_a_line_and_the_cut_stays_4_to_14_s():
    start, dur, _ = scout.snap(0.0, 9.5, [9.9], [{"start": 9.0, "end": 10.6, "text": "x"}])
    assert 10.6 <= dur <= 14                                         # the line finishes; the shot change waits
    assert scout.snap(0.0, 3.0, [])[1] == 4.0 and scout.snap(0.0, 16.0, [])[1] == 14.0


def test_a_sung_line_may_hold_the_end_longer_than_a_spoken_one():
    """Role Models: the cut ended on the song's first word. A card about singing waits up to 4 s for it."""
    song = [{"start": 6.8, "end": 9.4, "text": "Love, take me down to the streets"}]
    assert scout.snap(0.0, 7.4, [], song)[1] < 7.4                   # a spoken line: 1.5 s is too far, so before it
    start, dur, notes = scout.snap(0.0, 7.4, [], song, wait=4.0)
    assert dur >= 9.4 and "let the line finish" in notes[-1]


def test_the_window_follows_the_people_across_a_wide_picture():
    scope = (0, 0, 1920, 804)                                         # 2.39:1: a 3:2 window is 63% of it
    left = scout.framing(scope, [(0.05, 0.15, 0.1), (0.25, 0.35, 0.1)])
    right = scout.framing(scope, [(0.80, 0.92, 0.12)])
    assert left["fit"] == "fill" and left["x"] == 0.0
    assert right["fit"] == "fill" and right["x"] == 1.0
    spread = scout.framing(scope, [(0.02, 0.12, 0.1), (0.85, 0.97, 0.12)])
    assert spread["fit"] == "wide"                                     # nobody is cut off: the whole picture
    crowd = scout.framing(scope, [(0.40, 0.55, 0.15), (0.02, 0.05, 0.03)])
    assert crowd["fit"] == "fill" and 0.3 < crowd["x"] < 0.6          # a tiny face at the edge does not steer it
    assert scout.framing((0, 0, 960, 640), [(0.0, 0.1, 0.1)])["x"] == 0.5


def test_the_window_is_placed_where_asked():
    assert clip_transform.crop_to_aspect((0, 0, 1920, 804), 1.5, 0.0)[0] == 0
    x, _, w, _ = clip_transform.crop_to_aspect((0, 0, 1920, 804), 1.5, 1.0)
    assert x + w == 1920
    assert clip_transform.crop_to_aspect((0, 0, 1920, 804), 1.5)[0] == (1920 - 1206) // 2


def test_a_pin_is_gone_by_the_next_shot_change_however_short_that_leaves_it():
    calls = [{"emoji": "x", "start": 0.5, "end": 5.0}, {"emoji": "y", "start": 6.8, "end": 7.8}]
    callouts.end_at_shot(calls, [3.0, 6.77, 7.5])
    assert calls[0]["end"] == 2.95 and (calls[1]["start"], calls[1]["end"]) == (6.8, 7.45)
    assert calls[1]["label_delay"] == 0.05 and "label_delay" not in calls[0]   # a short pin shows its label at once


def test_the_proven_shorts_title_leads_the_search():
    title = "That time A.D. Miles improvised the rewind handshake when filming Role Models (2008) #shorts"
    words = cf.ref_words(title, "Role Models")
    assert "rewind handshake" in words and "Role" not in words and "2008" not in words and "#" not in words
    q = cf.queries({"movie": "Role Models", "year": "2008", "highlight": "x", "fact": "y"}, "", False, title)
    assert q[0].startswith("Role Models") and "rewind handshake" in q[0]


@pytest.fixture(scope="module")
def two_shots(tmp_path_factory):
    """A 4 s clip: 2 s of red with a white box on the left, then 2 s of blue (one shot change at 2 s)."""
    out = tmp_path_factory.mktemp("media") / "two_shots.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=960x640:d=2:r=30",
                    "-f", "lavfi", "-i", "color=c=blue:s=960x640:d=2:r=30", "-filter_complex",
                    "[0:v]drawbox=x=100:y=200:w=200:h=200:color=white:t=fill[a];[a][1:v]concat=n=2:v=1[v]",
                    "-map", "[v]", "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def test_shot_changes_are_measured(two_shots):
    found = scout.shots(two_shots, 0, 4)
    assert len(found) == 1 and abs(found[0] - 2.0) < 0.1


def test_the_cut_sheet_shows_every_half_second_with_the_pin(two_shots, tmp_path):
    pin = [{"emoji": "🚪", "label": "BOX", "at": [200, 300], "start": 0.0, "end": 1.9}]
    out = callouts.sheet(two_shots, tmp_path / "check.jpg", calls=pin, cols=4, width=240)
    from PIL import Image
    img = Image.open(out)
    assert img.size == (4 * 240 + 3 * 6, 3 * (160 + 28) + 2 * 6)      # 8 half-second frames + 3 inside the pin
    grid = callouts.sheet(two_shots, tmp_path / "grid.jpg", grid=True)
    assert grid and Path(grid).exists()


def test_the_newest_scene_note_wins_and_old_ones_are_dropped():
    import pipeline as pl
    notes = "First batch | scene: the cigarette in the car | scene: Val Kilmer shoots the thug"
    assert pl.scene_of({"notes": notes}) == "Val Kilmer shoots the thug"
    assert pl.with_scene(notes, "the pants gun") == "First batch | scene: the pants gun"
    assert pl.with_scene("", "x") == "scene: x" and pl.with_scene("| scene: a", "") == ""


def test_neither_end_of_the_cut_lands_inside_a_line():
    start, dur, _ = scout.snap(30.0, 6.0, [36.7], [{"start": 34.8, "end": 36.9, "text": "x"}])
    assert start + dur >= 36.9                                       # the shot change inside the line is skipped
    start, _, notes = scout.snap(30.0, 6.0, [31.0], [{"start": 29.0, "end": 31.5, "text": "y"}])
    assert start == 29.0 and "out of the middle of a line" in notes[-1]


def test_a_pin_with_a_shot_change_right_after_its_start_moves_into_the_new_shot():
    calls = [{"emoji": "x", "start": 2.8, "end": 6.0}]
    callouts.end_at_shot(calls, [3.0])
    assert calls[0]["start"] == 3.05 and calls[0]["end"] == 6.0


def test_a_whole_picture_clip_keeps_its_bands_small_and_its_pins_out_of_them():
    assert clip_transform.band_height(2.39) == clip_transform.band_height(1.85) == 61
    assert clip_transform.band_height(1.5) == 0
    import numpy as np
    from PIL import Image
    frames = lambda times: [Image.fromarray(np.full((640, 960, 3), 90, np.uint8)) for _ in times]
    calls = [{"emoji": "x", "start": 0, "end": 2, "at": [480, 620], "label": "GUN", "label_at": "top-left"}]
    callouts.place(calls, frames, blocked=[(0, 0, 960, 61), (0, 579, 960, 640)])
    assert calls[0]["at"][1] + 44 <= 579


def test_a_scene_note_needs_its_own_field():
    import pipeline as pl
    assert pl.scene_of({"notes": "behind the scene: a"}) == ""
    assert pl.with_scene("obscene: x", "y") == "obscene: x | scene: y"


def test_the_start_never_reaches_back_into_the_previous_shot_or_far_past_the_pick():
    start, _, _ = scout.snap(30.0, 6.0, [29.6], [{"start": 29.0, "end": 31.5, "text": "x"}])
    assert start >= 29.6                                              # not 0.6 s of the previous shot
    start, _, _ = scout.snap(30.0, 6.0, [], [{"start": 27.0, "end": 40.0, "text": "a long speech"}])
    assert start == 30.0                                              # not 10 s past the picked moment


def test_a_start_moved_past_a_line_lands_on_the_shot_change_after_it():
    start, _, _ = scout.snap(30.0, 6.0, [29.6, 31.9], [{"start": 29.0, "end": 31.5, "text": "x"}])
    assert start == 31.9                                              # not 0.3 s of a shot before the cut


def test_the_whole_picture_framing_renders_soft_bands_not_black_bars(tmp_path):
    src = tmp_path / "scope.mp4"                                     # a 2.39 film letterboxed in 16:9
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=1920x804:d=2:r=30",
                    "-vf", "pad=1920:1080:0:138:black", "-pix_fmt", "yuv420p", str(src)], check=True)
    out = tmp_path / "wide.mp4"
    subprocess.run([sys.executable, str(Path(clip_transform.__file__)), "--input", str(src), "--out", str(out),
                    "--start", "0.2", "--duration", "1", "--auto-crop", "--fit", "wide", "--look", "none"],
                   check=True, capture_output=True)
    img = callouts._grab(out, 0.5).convert("RGB")
    assert img.size == (960, 640)
    band, picture = img.getpixel((480, 20)), img.getpixel((480, 320))
    assert picture[0] > 180 and band[0] > 120                         # the band is the blurred film, not black


def test_a_pin_frame_is_on_the_sheet_however_short_the_pin(two_shots, tmp_path):
    pin = [{"emoji": "🚪", "label": "BOX", "at": [200, 300], "start": 1.1, "end": 1.4}]
    out = callouts.sheet(two_shots, tmp_path / "check.jpg", calls=pin, cols=4, width=240)
    from PIL import Image
    assert Image.open(out).size[1] == 3 * (160 + 28) + 2 * 6          # 8 half-second frames + 3 inside the pin


def test_a_split_second_of_the_next_shot_is_trimmed_off_the_finished_cut(tmp_path):
    out = tmp_path / "cut.mp4"                                       # 6 s of red, then 0.3 s of blue
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=960x640:d=6:r=30",
                    "-f", "lavfi", "-i", "color=c=blue:s=960x640:d=0.3:r=30", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=6.3", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]",
                    "-map", "[v]", "-map", "2:a", "-pix_fmt", "yuv420p", "-shortest", str(out)], check=True)
    plan = {"start": 10.0, "duration": 6.3, "notes": []}
    new = cf.trim_flashes(out, 6.3, plan)
    assert 5.8 < new < 6.05 and scout.shots(out, 0, 6.5) == [] and "end" in plan["notes"][-1]


def test_a_cut_never_opens_on_the_tail_of_a_heard_word():
    """Role Models, 2026-11-17: the cut started at 136.17 s, just after the heard end of "newbie" (136.19 s), and
    the Checker heard the clip open mid-word. Heard phrases get a margin before the cut's ends are placed."""
    import audio_check
    words = [["I", 133.91, 134.1], ["can", 134.1, 134.4], ["always", 134.4, 134.9], ["spot", 134.9, 135.3],
             ["a", 135.3, 135.4], ["newbie.", 135.4, 136.19], ["It's", 137.2, 137.4], ["my", 137.4, 137.5],
             ["fifth", 137.5, 137.7], ["year", 137.7, 137.9], ["with", 137.9, 138.0], ["wings.", 138.0, 138.2]]
    heard = {"words": words, "lines": []}
    start, dur, notes = scout.snap(136.17, 8.5, [], audio_check.snap_cues(heard), hi=14.0)
    assert start >= 136.45 and "out of the middle of a line" in notes[0]


def test_quick_dialogue_is_split_at_sentences_so_the_cut_keeps_the_payoff():
    """Role Models: joined on pauses, the back-and-forth after the song read as one 10 s line and the cut ended
    before "It's not a Wings song." The model's sentences keep the payoff in (real heard times)."""
    import audio_check
    lines = [(133.91, 136.19, "I can always spot a newbie."), (137.17, 138.17, "It's my fifth year with wings."),
             (138.81, 140.55, "I guess Paul McCartney's got nothing on me, huh?"),
             (140.93, 143.07, "Love, take me down to the streets."), (144.75, 145.67, "It's not a wings song."),
             (145.97, 148.03, "Yeah, it's one of their hits from the 70s.")]
    heard = {"lines": [{"start": a, "end": b, "text": t} for a, b, t in lines], "words": []}
    start, dur, _ = scout.snap(136.17, 8.48, [], audio_check.snap_cues(heard), hi=14.0, wait=4.0)
    assert 136.45 <= start and start + dur >= 145.9 and dur <= 10.5          # song and payoff, about 9.5 s


def test_a_line_that_finishes_never_runs_into_the_next_one():
    """Heartland, 2026-11-18 (real heard times): letting "There's no such thing as good girls." finish ran 0.05 s
    into the next sung word, "You", and the Maker's same pick was refused three times, its last try but one. The
    start had the same fault: just after "You're not alone." it dropped "Girl," of the next line."""
    import audio_check
    lines = [(80.67, 86.51, "You're not alone."), (86.73, 91.38, "Girl, just go all misty."),
             (96.5, 98.08, "There's no such thing as good girls."), (98.48, 99.74, "You gotta let your heart...")]
    words = [["alone.", 86.23, 86.51], ["Girl,", 86.73, 86.89], ["just", 90.38, 90.46],
             ["girls.", 97.7, 98.08], ["You", 98.48, 98.7], ["gotta", 98.7, 98.88]]
    heard = {"lines": [{"start": a, "end": b, "text": t} for a, b, t in lines], "words": words}
    start, dur, notes = scout.snap(85.73, 9.87, [], audio_check.snap_cues(heard), hi=14.0, wait=4.0)
    end = start + dur
    assert 86.51 <= start <= 86.73 and 98.08 <= end < 98.48 and "let the line finish" in notes[-1]
    assert audio_check.running_over(heard, end) is None                      # the check that refused it
    assert audio_check.running_over(heard, start, 0.1, 0.0) is None
