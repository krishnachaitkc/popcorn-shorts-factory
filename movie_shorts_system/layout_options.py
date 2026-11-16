"""Render one Short in every persona layout and put them side by side to pick from.

    py layout_options.py                      # 06_shining, all presets in config
    py layout_options.py --id 07_raiders --time 2.8
    py layout_options.py --skip-render        # only rebuild the comparison sheets

Writes to out/layout_options/:
    <id>__<preset>.mp4          each layout as a real video (see the animation)
    compare_<id>.jpg            the layouts side by side
    compare_<id>_phone.jpg      same, with an approximate YouTube app overlay
                                (buttons on the right, channel row and title bottom-left)
Nothing in out/ itself or the upload queue is touched.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
OUT = ROOT / "out" / "layout_options"
F_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
F_REG = r"C:\Windows\Fonts\arial.ttf"


def frame_at(mp4, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(mp4), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return Image.frombytes("RGB", (1080, 1920), raw)


def phone_overlay(im, title):
    """Approximate Shorts player UI. Positions vary by phone and app version."""
    im = im.convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    for y in range(1560, 1920):
        a = int(120 * (y - 1560) / 360)
        d.line((0, y, 1080, y), fill=(0, 0, 0, a))
    small = ImageFont.truetype(F_BOLD, 22)
    for i, label in enumerate(["12K", "Dislike", "301", "Share", "Remix"]):
        cy = 1050 + i * 135
        d.ellipse((971, cy - 34, 1039, cy + 34), fill=(0, 0, 0, 70), outline=(255, 255, 255, 235), width=5)
        w = d.textlength(label, font=small)
        d.text((1005 - w / 2, cy + 42), label, font=small, fill=(255, 255, 255, 240))
    d.rounded_rectangle((968, 1735, 1042, 1809), radius=14, fill=(70, 70, 70, 230), outline=(255, 255, 255, 200), width=3)
    d.ellipse((60, 1668, 118, 1726), fill=(150, 150, 150, 255), outline=(255, 255, 255, 230), width=3)
    name = ImageFont.truetype(F_BOLD, 30)
    handle = CFG["channel"]["handle"]
    d.text((132, 1679), handle, font=name, fill=(255, 255, 255, 255))
    hx = 132 + d.textlength(handle, font=name) + 20
    d.rounded_rectangle((hx, 1666, hx + 160, 1728), radius=31, fill=(255, 255, 255, 255))
    sub = ImageFont.truetype(F_BOLD, 26)
    d.text((hx + 80 - d.textlength("Subscribe", font=sub) / 2, 1682), "Subscribe", font=sub, fill=(15, 15, 15, 255))
    tfont = ImageFont.truetype(F_REG, 30)
    while d.textlength(title, font=tfont) > 860 and len(title) > 10:
        title = title[:-2].rstrip() + "…"
    d.text((60, 1752), title, font=tfont, fill=(255, 255, 255, 255))
    im.alpha_composite(ov)
    return im.convert("RGB")


def sheet(frames, labels, path, scale=0.4):
    w, h = int(1080 * scale), int(1920 * scale)
    head = 70
    out = Image.new("RGB", (w * len(frames) + 12 * (len(frames) - 1), h + head), (18, 18, 18))
    d = ImageDraw.Draw(out)
    f1 = ImageFont.truetype(F_BOLD, 22)
    f2 = ImageFont.truetype(F_REG, 17)
    for i, (im, (key, label)) in enumerate(zip(frames, labels)):
        x = i * (w + 12)
        out.paste(im.resize((w, h), Image.LANCZOS), (x, head))
        d.text((x + 8, 8), f"{i + 1}. {key}", font=f1, fill=(255, 214, 70))
        d.text((x + 8, 38), label, font=f2, fill=(230, 230, 230))
    out.save(path, quality=90)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--id", default="06_shining")
    ap.add_argument("--time", type=float, default=2.75, help="moment to show (2.75s = right after the subscribe tap)")
    ap.add_argument("--presets", default="", help="comma-separated; default: all in config")
    ap.add_argument("--skip-render", action="store_true")
    args = ap.parse_args()

    presets = [p.strip() for p in args.presets.split(",") if p.strip()] or list(CFG["persona_presets"])
    OUT.mkdir(parents=True, exist_ok=True)
    if not args.skip_render:
        for p in presets:
            subprocess.run([sys.executable, str(ROOT / "make_batch.py"), "--id", args.id, "--preset", p,
                            "--preview", str(OUT)], check=True)
    rows = {r["id"]: r for r in __import__("csv").DictReader((ROOT / "content.csv").open(encoding="utf-8"))}
    title = rows.get(args.id, {}).get("title", "")
    frames = [frame_at(OUT / f"{args.id}__{p}.mp4", args.time) for p in presets]
    labels = [(p, CFG["persona_presets"][p].get("label", "")) for p in presets]
    a = sheet(frames, labels, OUT / f"compare_{args.id}.jpg")
    b = sheet([phone_overlay(f, title) for f in frames], labels, OUT / f"compare_{args.id}_phone.jpg")
    print(a)
    print(b)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
