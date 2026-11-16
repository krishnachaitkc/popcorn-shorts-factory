# -*- coding: utf-8 -*-
"""Safe zones (safe_zones.py): nothing of ours under YouTube's buttons and text on a phone."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import safe_zones as sz  # noqa: E402

CFG = sz.load_cfg()


def test_the_default_layout_has_no_blocking_problem_and_levels_twice():
    assert [p for p in sz.layout_problems(CFG) if p[0] == "error"] == []
    assert CFG["video"]["loudness_second_pass"] is True


def test_the_subscribe_button_is_not_checked():
    assert not any("subscribe" in msg for _, msg in sz.layout_problems(CFG))


def test_pins_under_the_button_column_are_caught():
    blocked = sz.clip_blocked(CFG)
    assert blocked and all(b[0] >= 800 for b in blocked)                 # the right edge of the clip
    under = json.dumps([{"emoji": "😂", "at": [930, 500], "label": "X"}])
    clear = json.dumps([{"emoji": "😂", "at": [500, 300], "label": "X"}])
    assert sz.pin_problems(CFG, under) and not sz.pin_problems(CFG, clear)


def test_the_label_never_takes_a_blocked_corner():
    import numpy as np
    from PIL import Image
    import callouts
    flat = [Image.fromarray(np.full((640, 960, 3), 128, np.uint8)) for _ in range(8)]
    calls = [{"start": 0, "end": 3, "emoji": "😂", "at": [300, 300], "label": "NO SWORD FIGHT"}]
    callouts.place(calls, lambda times: flat, blocked=[(875, 280, 960, 640)])
    assert calls[0]["label_at"] != "bottom-right"
    calls = [{"start": 0, "end": 3, "emoji": "😂", "at": [920, 500], "label": "X"}]
    callouts.place(calls, lambda times: flat, blocked=[(875, 280, 960, 640)])
    assert calls[0]["at"][0] < 875                                       # the emoji moved out, to the left


def test_every_celebration_style_draws_and_stays_small():
    import subscribe_cta as sc
    cfg = CFG["subscribe_cta"]
    for style in cfg["celebrate"]["styles"]:
        c = dict(cfg, caption="", taps=[0.5], hold=1.8, duration=6,
                 celebrate={"style": style, "emojis": ["😂", "🍿"], "count": 9, "size": 34, "seconds": 1.4, "seed": 3})
        cta = sc.CTA(c)
        quiet, busy = cta.frame(0.2), cta.frame(1.6)
        assert busy.getbbox() and quiet.size == busy.size               # draws something after the tap
        assert cta.chip is None                                          # no caption line any more
