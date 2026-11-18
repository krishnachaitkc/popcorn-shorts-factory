import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fullframe as ff  # noqa: E402
import pipeline as pl  # noqa: E402
import qc_sheet  # noqa: E402


def at(expr, t):
    """ffmpeg's crop expression evaluated in Python (if/lt only, as crop_x writes them)."""
    return eval(expr.replace("if(", "iff("), {"iff": lambda c, a, b: a if c else b, "lt": lambda a, b: a < b, "t": t})


def lk(t, face=None, cut=False):
    return {"t": t, "face": face, "motion": None, "cut": cut}


def test_the_window_follows_the_faces_shot_by_shot_and_jumps_at_a_cut():
    looks = [lk(0.0, 0.30), lk(0.5, 0.31), lk(1.0, 0.29), lk(1.5, 0.86, cut=True), lk(2.0, 0.88), lk(2.5, 0.87)]
    keys = ff.keyframes(looks, 3.0, win=0.375)
    assert keys[0] == (0.0, 0.30) and keys[2][0] == 1.5 and abs(keys[2][1] - 0.8125) < 1e-9   # (clamped to the edge)
    expr = ff.crop_x(keys, 2880, 1080)
    assert at(expr, 0.2) == at(expr, 1.4) == round(0.30 * 2880 - 540)      # one place for the first shot
    assert at(expr, 1.6) == 2880 - 1080                                    # the second shot: right edge


def test_a_shot_with_no_face_keeps_the_place_before_it_and_the_window_never_leaves_the_picture():
    keys = ff.keyframes([lk(0.0, 0.02), lk(0.5, 0.03), lk(1.0, None, cut=True), lk(1.5, None)], 2.0, win=0.375)
    assert all(0.1875 <= c <= 0.8125 for _, c in keys)
    assert keys[-1][1] == keys[1][1]
    expr = ff.crop_x(keys, 2880, 1080)
    assert at(expr, 0.0) == 0 and at(expr, 1.9) == 0


def test_a_shot_whose_halves_look_apart_pans_between_them():
    looks = [lk(0.0, 0.3), lk(0.5, 0.3), lk(1.0, 0.6), lk(1.5, 0.6)]
    keys = ff.keyframes(looks, 2.0, win=0.375)
    expr = ff.crop_x(keys, 2880, 1080)
    assert at(expr, 0.0) < at(expr, 1.0) < at(expr, 1.99)


def test_the_hook_is_the_titles_words_before_the_film():
    assert ff.hook_text("Krypto Jumping on Superman Is Based on Gunn's REAL Dog \U0001F633 | Superman (2025)") == (
        "Krypto Jumping on Superman Is Based on Gunn's REAL Dog", "\U0001F633")
    assert ff.hook_text("Pattinson expected no stunt driving #shorts #tenet") == ("Pattinson expected no stunt driving", "")


def test_one_slot_a_day_takes_the_full_screen_look_from_its_date(monkeypatch):
    monkeypatch.setitem(pl.CFG, "full_look", {"from": "2026-11-20", "slots": ["6"]})
    assert pl.look_of({"date": "2026-11-20", "slot": "6"}) == "full"
    assert pl.look_of({"date": "2026-11-19", "slot": "6"}) == "classic"          # before the test starts
    assert pl.look_of({"date": "2026-11-20", "slot": "7"}) == "classic"
    assert pl.look_of({"date": "2026-11-20", "slot": ""}) == "classic"           # a spare
    assert pl.look_of({"date": "2026-11-19", "slot": "8", "look": "full"}) == "full"   # set on the card
    assert pl.look_of({"date": "2026-11-20", "slot": "6", "look": "classic"}) == "classic"
    assert pl.look_rendered({"content": {"date": "2026-11-20", "slot": "6"}, "render": {"look": "classic"}}) == "classic"


def test_the_final_look_is_told_which_look_it_judges(tmp_path):
    report = {"id": "x", "facts": {"duration": 9, "width": 1080, "height": 1920, "fps": 30}, "warnings": [],
              "content": {"movie": "M", "fact": "f", "callouts": ""}}
    assert "SUBSCRIBE button" in qc_sheet.task_text({**report, "look": "classic"}, tmp_path)
    full = qc_sheet.task_text({**report, "look": "full"}, tmp_path)
    assert "FULL-SCREEN" in full and "SUBSCRIBE button" not in full


def test_a_stray_face_in_the_leaves_does_not_pull_the_window_off_the_person():
    """Just Go With It (2026-11-19): her face at 0.43 twice, a "face" in the foliage at 0.94 once; the first
    half's median sat between them and the video opened on leaves."""
    looks = [lk(0.0, 0.43), lk(0.25), lk(0.5, 0.94), lk(0.75, 0.43), lk(1.0), lk(1.25), lk(1.5)]
    keys = ff.keyframes(looks, 1.7, win=0.32)
    assert abs(keys[0][1] - 0.43) < 1e-9


def test_a_long_shot_follows_people_as_they_move():
    looks = [lk(t / 4, 0.25 if t < 12 else 0.70) for t in range(24)]          # 6 s: they cross at 3 s
    keys = ff.keyframes(looks, 6.0, win=0.32)
    expr = ff.crop_x(keys, 3000, 1080)
    assert at(expr, 0.5) == round(0.25 * 3000 - 540) and at(expr, 5.9) == round(0.70 * 3000 - 540)
