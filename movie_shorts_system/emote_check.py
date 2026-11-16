"""Render the same Short once per available presenter emote, as a QC check.

    py emote_check.py                     # 06_shining, every emote with a cutout
    py emote_check.py --id 07_raiders
    py emote_check.py --emotes neutral,thumbs_up --time 3.0

Writes to out/emote_check/:
    <id>__<emote>.mp4    one real Short per emote, normal layout and subscribe CTA
    compare_emotes.jpg   one frame per emote, picked where his reaction peaks
Nothing in out/ itself or the upload queue is touched.
"""
import argparse
import csv
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import make_batch as mb  # noqa: E402

OUT = ROOT / "out" / "emote_check"
F_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
F_REG = r"C:\Windows\Fonts\arial.ttf"
# The order the persona was generated in; anything else is appended after it.
# Display order and what each reaction is for (PERSONA_FLOW.md section 4).
EMOTE_ORDER = ["laughing", "surprise", "mind_blown", "impressed", "nervous_laugh", "shocked", "aha",
               "cringe", "facepalm", "frustration", "heart", "victory", "chills", "skeptical", "secret",
               "thinking", "thumbs_up", "smiling", "sadness", "neutral"]
EMOTE_USE = {
    "laughing": "bloopers, gags, ad-libs",
    "surprise": "\"that was real?\"",
    "mind_blown": "changes how you see the movie",
    "impressed": "stunts, practical effects",
    "nervous_laugh": "creepy-but-funny, close calls",
    "shocked": "shocking facts, danger",
    "aha": "hidden details, easter eggs",
    "cringe": "injuries, awkward fails",
    "facepalm": "goofs, plot holes",
    "frustration": "studio interference",
    "heart": "wholesome, fan love",
    "victory": "wins, hero moments",
    "chills": "iconic scenes",
    "skeptical": "myths, dubious claims",
    "secret": "little-known facts",
    "thinking": "theories, \"how did they?\"",
    "thumbs_up": "good calls, smart fixes",
    "smiling": "touched, heartfelt (not a laugh)",
    "sadness": "deaths, tragedies",
    "neutral": "calm fallback",
}


def frame_at(mp4, t):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True
    ).stdout
    return Image.frombytes("RGB", (1080, 1920), raw)


def reaction_frame(mp4, probes=(1.8, 2.6, 3.4, 4.2)):
    """Pick the frame where the presenter differs most from his opening pose, so
    the sheet shows the actual reaction instead of the neutral start. Returns the
    frame and its timestamp."""
    base = frame_at(mp4, 0.4)
    box = (700, 1220, 1080, 1900)  # presenter area only, right of the comment strip
    ref = base.crop(box).convert("L")
    best = (None, -1, None)
    ref_arr = np.asarray(ref, dtype=np.int16)
    for t in probes:
        im = frame_at(mp4, t)
        a = im.crop(box).convert("L")
        diff = float(np.abs(np.asarray(a, dtype=np.int16) - ref_arr).mean())
        if diff > best[1]:
            best = (im, diff, t)
    return best[0], best[2]


def sheet(frames, labels, path, scale=0.36):
    w, h = int(1080 * scale), int(1920 * scale)
    head = 66
    out = Image.new("RGB", (w * len(frames) + 12 * (len(frames) - 1), h + head), (18, 18, 18))
    d = ImageDraw.Draw(out)
    f1 = ImageFont.truetype(F_BOLD, 22)
    f2 = ImageFont.truetype(F_REG, 16)
    for i, (im, (key, label)) in enumerate(zip(frames, labels)):
        x = i * (w + 12)
        out.paste(im.resize((w, h), Image.LANCZOS), (x, head))
        d.text((x + 8, 8), f"{i + 1}. {key}", font=f1, fill=(255, 214, 70))
        d.text((x + 8, 36), label, font=f2, fill=(230, 230, 230))
    out.save(path, quality=90)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", default="06_shining", help="content row to reuse for every render")
    ap.add_argument("--emotes", default="", help="comma-separated; default: all cutouts")
    ap.add_argument("--preset", default=None, help="persona layout (default: config preset)")
    ap.add_argument("--skip-render", action="store_true", help="only rebuild the comparison sheet")
    args = ap.parse_args()

    rows = {r["id"]: r for r in csv.DictReader((ROOT / "content.csv").open(encoding="utf-8"))}
    if args.id not in rows:
        print(f"No content row '{args.id}' in content.csv")
        return 1
    row = rows[args.id]

    available = mb.available_emotes()
    if not available:
        print(f"No persona cutouts found in {mb.CUTOUT_DIR}")
        print(f"Run: py {ROOT / 'persona_cutout.py'}")
        return 1

    if args.emotes.strip():
        emotes = [e.strip() for e in args.emotes.split(",") if e.strip()]
        missing = [e for e in emotes if e not in available]
        if missing:
            print(f"No cutout for: {', '.join(missing)} (available: {', '.join(available)})")
            return 1
    else:
        emotes = [e for e in EMOTE_ORDER if e in available]
        emotes += [e for e in available if e not in emotes]

    preset_name, _ = mb.get_preset(args.preset)
    background = mb.resolve_background(row, [])
    OUT.mkdir(parents=True, exist_ok=True)

    if not args.skip_render:
        prev_caption = None
        for i, emote in enumerate(emotes, 1):
            print(f"[{i}/{len(emotes)}] {emote}", flush=True)
            result = mb.render(row, emote, background, available, preset_name,
                               out_dir=OUT, stem=f"{args.id}__{emote}",
                               prev_caption=prev_caption)
            prev_caption = result["cta_caption"]
            # The background and card PNGs are intermediates; the MP4 is the deliverable.
            (OUT / f"{args.id}__{emote}_bg.png").unlink(missing_ok=True)
            (OUT / f"{args.id}__{emote}_overlay.png").unlink(missing_ok=True)

    frames, labels = [], []
    for emote in emotes:
        mp4 = OUT / f"{args.id}__{emote}.mp4"
        if not mp4.exists():
            print(f"missing {mp4}")
            continue
        im, t = reaction_frame(mp4)
        frames.append(im)
        labels.append((emote, f"{EMOTE_USE.get(mb.emote_base(emote), '')}  ·  frame {t:.1f}s"))
    if not frames:
        return 1

    path = sheet(frames, labels, OUT / "compare_emotes.jpg")
    print(f"\nComparison sheet: {path}")
    for emote in emotes:
        print(f"  {emote}: {OUT / f'{args.id}__{emote}.mp4'}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
