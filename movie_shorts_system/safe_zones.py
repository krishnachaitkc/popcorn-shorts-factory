# -*- coding: utf-8 -*-
"""Safe zones: nothing of ours under YouTube's own buttons and text on a phone.

The zones are config phone_overlay (1080x1920 frame). Used by:
  - preflight.py: the layout (Subscribe button, clip, card, comment) and every emoji pin,
  - callouts.place: the label never takes a clip corner that sits under the button column,
  - qc_sheet.py: draws the same zones on the Checker's sheet.

    py safe_zones.py              # check the current layout
    py safe_zones.py --layout safe
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load_cfg():
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))


def zones(cfg):
    return {k: tuple(v) for k, v in cfg.get("phone_overlay", {}).items() if not k.startswith("_")}


def overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def clip_rect(cfg):
    x, y, w, h = cfg["layout"]["clip"]
    return (x, y, x + w, y + h)


def boxes(cfg, preset_name=None):
    """Where our own elements sit on the 1080x1920 frame."""
    layout = cfg["layout"]
    preset_name = preset_name or layout.get("persona", {}).get("preset")
    preset = cfg.get("persona_presets", {}).get(preset_name, {})
    out = {"text card": tuple(layout["text_card"]), "clip": clip_rect(cfg),
           "comment": tuple(preset.get("comment") or layout["comment"])}
    if preset.get("subscribe"):
        cta = cfg.get("subscribe_cta", {})
        k = float(cta.get("scale", 1.0))
        x, y = int(cta.get("x", 70)), int(cta.get("y", 1490))
        # subscribe_cta.CTA: headroom 16, caption chip 48, gap 14, button 80 (all times scale)
        out["subscribe button"] = (x, y, x + int(470 * k), y + int((16 + 48 + 14 + 80) * k))
    if "crown_top" in preset and "center_x" in preset:
        fw = float(preset.get("face_w", 225))
        cx, top = float(preset["center_x"]), float(preset["crown_top"])
        out["presenter's face"] = (int(cx - fw / 2), int(top), int(cx + fw / 2), int(top + fw * 1.35))
    return out


# Which of our elements may not touch which zone, and how serious it is.
# The Subscribe button is left out on purpose (your call, 2026-11-15): it stays in the classic place.
RULES = [("clip", ("bottom_text", "progress", "top"), "error"),
         ("text card", ("bottom_text", "progress"), "error"),
         ("comment", ("bottom_text", "progress"), "error"),
         ("presenter's face", ("right_buttons", "bottom_text"), "warning")]


def layout_problems(cfg, preset_name=None):
    z, b = zones(cfg), boxes(cfg, preset_name)
    found = []
    for element, bad, level in RULES:
        if element not in b:
            continue
        for name in bad:
            if name in z and overlap(b[element], z[name]):
                found.append((level, f"the {element} sits under YouTube's {name.replace('_', ' ')} on a phone"))
    return found


def clip_blocked(cfg):
    """The zones as rectangles in clip pixels (960x640), for the pin placement."""
    cx0, cy0, cx1, cy1 = clip_rect(cfg)
    out = []
    for name, (x0, y0, x1, y1) in zones(cfg).items():
        if overlap((cx0, cy0, cx1, cy1), (x0, y0, x1, y1)):
            out.append((max(x0, cx0) - cx0, max(y0, cy0) - cy0, min(x1, cx1) - cx0, min(y1, cy1) - cy0))
    return out


def pin_problems(cfg, callouts_json, size=72):
    try:
        calls = json.loads(callouts_json or "[]")
    except ValueError:
        return []
    half = size / 2 + 4
    blocked = clip_blocked(cfg)
    found = []
    for c in calls if isinstance(calls, list) else []:
        if isinstance(c, dict) and c.get("emoji") and isinstance(c.get("at"), list) and len(c["at"]) == 2:
            ax, ay = c["at"]
            if any(overlap((ax - half, ay - half, ax + half, ay + half), r) for r in blocked):
                found.append(("error", f"the {c['emoji']} pin at {c['at']} sits under YouTube's buttons on a phone"))
    return found


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", default=None)
    args = ap.parse_args(argv)
    cfg = load_cfg()
    if args.layout:
        sys.path.insert(0, str(ROOT))
        import make_batch
        make_batch.apply_layout(args.layout)
        cfg = make_batch.CFG
    problems = layout_problems(cfg)
    for level, msg in problems:
        print(f"  {level.upper():<8} {msg}")
    print("Layout is clear of YouTube's buttons." if not problems else f"{len(problems)} problem(s).")
    return 1 if any(l == "error" for l, _ in problems) else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
