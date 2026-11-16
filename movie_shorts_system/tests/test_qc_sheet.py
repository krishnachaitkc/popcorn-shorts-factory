# -*- coding: utf-8 -*-
"""Final look (qc_sheet.py): the answer rules and the fix loop, offline."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pipeline as pl  # noqa: E402
import qc_sheet as qc  # noqa: E402
from test_pipeline import ws, make, to_rendered  # noqa: E402,F401  (same throwaway folder)

ALL_YES = {k: True for k in qc.QUESTIONS}


@pytest.fixture
def card(ws, monkeypatch):
    monkeypatch.setattr(qc, "QC", ws / "pipeline" / "qc")
    c = to_rendered(make())
    pl.save(c)
    folder = qc.QC / c["id"]
    folder.mkdir(parents=True)
    (folder / "report.json").write_text(json.dumps({"facts": {"duration": 6}, "warnings": []}), encoding="utf-8")
    return c["id"]


def answer(cid, data):
    (qc.QC / cid / "answer.json").write_text(json.dumps(data), encoding="utf-8")


def test_every_question_yes_passes(card):
    answer(card, {"verdict": "pass", "answers": ALL_YES})
    c, r = qc.apply(card)
    assert r["outcome"] == "passed" and c["status"] == "qc_passed"


def test_a_pass_with_a_no_inside_is_a_fail(card):
    answer(card, {"verdict": "pass", "answers": {**ALL_YES, "nothing_hidden": False}})
    r = qc.check(card)
    assert r["verdict"] == "fail" and any("said pass but answered no" in p for p in r["problems"])


def test_unanswered_questions_fail():
    r = qc.verify({"verdict": "pass", "answers": {"text_readable": True}})
    assert r["verdict"] == "fail" and "unanswered" in r["problems"][0]


def test_a_visual_problem_goes_back_to_the_clip_step(card):
    answer(card, {"verdict": "fail", "answers": {**ALL_YES, "pin_ok": False}, "problems": ["emoji on his face"],
                  "fix": "look", "fix_hint": "move the emoji left of the hat"})
    c, r = qc.apply(card)
    assert r["outcome"] == "fix" and c["status"] == "clip_ready"
    assert c["rescue"]["hint"] == "move the emoji left of the hat" and c["render"] == {}


def test_a_text_problem_goes_back_to_writing(card):
    answer(card, {"verdict": "fail", "answers": {**ALL_YES, "text_readable": False}, "fix": "text",
                  "fix_hint": "shorten the card"})
    c, r = qc.apply(card)
    assert c["status"] == "drafted" and "facts" not in c["checks"]       # new words need a new fact check


def test_unfixable_is_rejected(card):
    answer(card, {"verdict": "fail", "answers": {**ALL_YES, "right_moment": False}, "fixable": False})
    c, r = qc.apply(card)
    assert r["outcome"] == "rejected" and c["status"] == "rejected"


def test_key_frames_cover_the_scroll_moment_and_every_pin():
    pins = json.dumps([{"start": 1.25, "end": 3.1, "emoji": "😱", "at": [1, 1], "label": "X"}])
    times = qc.key_times(6.0, pins)
    assert times[0] < 0.5 and times[-1] >= 5.5
    assert any(abs(t - 1.85) < 0.01 for t in times) and any(abs(t - 2.25) < 0.01 for t in times)
    assert all(b - a > 0.35 for a, b in zip(times, times[1:]))
