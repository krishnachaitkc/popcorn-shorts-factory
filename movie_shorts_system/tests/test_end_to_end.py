# -*- coding: utf-8 -*-
"""One video from the clip pick to the render, on real media: a synthetic two-shot film, the real cut
(ffmpeg, framing, shot changes), the pin settled on the cut, the clip check's drawn sheet, and the real
render. Only the model's answers are fixed. (Slow: about a minute.)"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ai  # noqa: E402
import clip_finder  # noqa: E402
import make_batch  # noqa: E402
import pipeline as pl  # noqa: E402
from test_ai import FIELDS, fake, idea_card, ws  # noqa: E402,F401


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    return data["streams"][0]["width"], data["streams"][0]["height"], float(data["format"]["duration"])


def test_a_video_goes_from_the_pick_through_the_cut_pin_and_check_to_the_render(ws, monkeypatch, tmp_path):
    available = make_batch.available_emotes()
    if not available:
        pytest.skip("no presenter cutouts on this machine")
    monkeypatch.setattr(clip_finder, "CLIPS", pl.PIPE / "clips")
    card = idea_card()
    card["status"] = "fact_checked"
    card["content"].update(FIELDS)
    card["checks"]["facts"] = {"verdict": "pass"}
    card["content"]["notes"] = "scene: the white box on the red wall"
    pl.save(card)
    folder = pl.PIPE / "clips" / card["id"]
    folder.mkdir(parents=True)
    src = folder / "v1.mp4"                                          # the "download": a 16:9 film, cut at 6 s
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=1280x720:d=6:r=30",
                    "-f", "lavfi", "-i", "color=c=navy:s=1280x720:d=6:r=30", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=12", "-filter_complex",
                    "[0:v]drawbox=x=160:y=260:w=200:h=200:color=white:t=fill[a];[a][1:v]concat=n=2:v=1[v]",
                    "-map", "[v]", "-map", "2:a", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src)],
                   check=True)
    (folder / "candidates.json").write_text(json.dumps({"candidates": [
        {"id": "v1", "url": str(src), "channel": "Test", "official": False, "title": "the box scene"}]}),
        encoding="utf-8")

    def answer(prompt):
        if "## Task: pick the clip" in prompt:
            return {"found": True, "video_id": "v1", "start": 1.0, "duration": 7.0, "frame": "auto", "why": "box"}
        if "look at your pin" in prompt:                              # place, look, adjust: moved onto the box
            assert "pin_look.jpg" in prompt
            return {"on_target": False, "x": 0.22, "y": 0.5, "note": "onto the box"}
        assert "pin_grid.jpg" in prompt
        return {"pin": {"emoji": "📦", "label": "THE BOX", "x": 0.6, "y": 0.5, "start": 1.0, "end": 6.5}}

    out = ai.maker_clip(engine_fn=fake(answer))
    c = pl.load(card["id"])
    assert out[0]["result"] == "clip_ready", out
    clip = pl.resolve_file(c["content"]["clip_path"])
    w, h, dur = probe(clip)
    assert (w, h) == (960, 640) and 6.5 <= dur <= 7.5
    plan = json.loads((folder / "cut.json").read_text(encoding="utf-8"))
    assert any(abs(t - 5.0) < 0.15 for t in plan["shots"])        # the film's cut, 5 s into the clip
    pin = json.loads(c["content"]["callouts"])[0]
    assert pin["end"] <= 5.0 and pin["label"] == "THE BOX"          # gone before the shot changes
    assert abs(pin["at"][0] - 0.22 * 960) < 30                        # where the look-again moved it
    assert (folder / "pin_look.jpg").exists()

    assert ai.checker_clip(engine_fn=fake({"sound_ok": True, "shows_moment": True, "pin_true": True, "framing_ok": True,
                                           "cut_clean": True, "opens_strong": True, "shown_true": True, "problems": []}))[0]["result"] \
        == "clip passed"
    assert (folder / "cut_check.jpg").exists() and ai.clip_ok(pl.load(card["id"]))

    row = {**pl.load(card["id"])["content"], "id": card["id"], "clip_path": str(clip)}
    emote = make_batch.resolve_emote(row, available, [])
    result = make_batch.render(row, emote, make_batch.resolve_background(row, []), available,
                               out_dir=tmp_path / "out")
    rw, rh, rdur = probe(result["mp4"])
    assert (rw, rh) == (1080, 1920) and abs(rdur - dur) < 0.3
