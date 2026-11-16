"""Popcorn Buddies banner, "the crew": ten of him, each popping out of his own popcorn box with
a different expression and a different sweater colour, packed like a cinema audience either
side of a light-bulb marquee with the channel name. Sunburst behind, popcorn flying.

YouTube shows: TV the whole 2560x1440; desktop the middle band y 508-931; phone only the
centre 1546x423 (x 507-2053). The marquee and the four strongest faces sit in the phone
area; the rest of the crew fills desktop and TV. Run: py make_banner_crew.py
"""
import math
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from make_logo import HERE, drop_shadow, kernel

ROOT = HERE.parents[1]
PROJECT = ROOT.parent
sys.path.insert(0, str(ROOT))
import make_batch as mb  # noqa: E402  (sweater recolour)

W, H = 2560, 1440
SAFE = (507, 508, 2053, 931)
BAND = (0, 508, W, 931)
YEL = (255, 212, 0)
YEL_LIGHT = (255, 228, 84)
INK = (14, 16, 20)
RED = (226, 36, 44)
RED_DARK = (160, 18, 26)
WHITE = (255, 250, 240)
F_BLACK = "C:/Windows/Fonts/seguibl.ttf"
F_BOLD = "C:/Windows/Fonts/segoeuib.ttf"
OUT = HERE / "channel_kit"

# (expression clip, second, outfit, centre x, row, tilt degrees)
# Front row is big and low, back row smaller and higher, peeking between.
CREW = [
    # outside the phone area (desktop and TV only): boxes end before x 470 / start after 2090
    ("facepalm", 1.5, "camel", 125, "back", -3),
    ("aha", 1.5, "dusty_blue", 300, "front", -3),
    # inside the phone area: two each side of the marquee, fully visible
    ("laughing_2", 6.0, "rust", 672, "back", 3),
    ("surprise", 3.0, "burgundy", 782, "front", 0),
    ("mind_blown", 3.0, "navy", 1778, "front", 0),
    ("secret", 3.0, "heather_gray", 1888, "back", -3),
    # outside the phone area, right
    ("cringe", 3.0, "forest", 2260, "front", 3),
    ("victory", 3.0, "camel", 2435, "back", 3),
]
ROW = {"front": {"scale": 0.31, "rim": 868, "box": (300, 262)},
       "back": {"scale": 0.25, "rim": 792, "box": (244, 214)}}
COUNTER_Y = 1190               # top of the snack counter everything stands on (TV view)
CROP = (90, 30, 990, 1010)      # head, hands and upper chest in the 1080x1920 clips
RIM_SRC = 930                   # source row where the box rim sits (just below the hands)


def frame(emote, t):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(PROJECT / "persona_cutout" / f"{emote}.mkv"),
                          "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(1920, 1080, 4).copy()


def recolor(rgba, emote, outfit):
    spec = mb.OUTFITS.get(outfit) or {}
    color = spec.get("color")
    if not color:
        return rgba
    meta = mb.load_cutout_meta(emote)
    m0 = mb._sweater_mask(rgba, meta)
    y0 = rgba[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    on = (m0 > 0.8) & (rgba[..., 3] > 230)
    ref_y = float(np.median(y0[on])) if on.any() else 45.0
    return mb._recolor(rgba, color, float(spec.get("contrast", 0.85)), ref_y, meta)


def sunburst(canvas, cx, cy, rays=30):
    d = ImageDraw.Draw(canvas)
    r = 3000
    for k in range(rays):
        if k % 2:
            continue
        a0 = 2 * math.pi * k / rays
        a1 = 2 * math.pi * (k + 1) / rays
        d.polygon([(cx, cy), (cx + r * math.cos(a0), cy + r * math.sin(a0)),
                   (cx + r * math.cos(a1), cy + r * math.sin(a1))], fill=YEL_LIGHT + (255,))
    # warm the far edges a little for depth (alpha-only blur: no dark fringes)
    a = Image.new("L", (W, H), 0)
    ImageDraw.Draw(a).rectangle((0, 0, W, H), fill=70)
    ImageDraw.Draw(a).ellipse((cx - 1500, cy - 900, cx + 1500, cy + 900), fill=0)
    edge = Image.new("RGBA", (W, H), (240, 150, 0, 0))
    edge.putalpha(a.filter(ImageFilter.GaussianBlur(220)))
    canvas.alpha_composite(edge)


def popcorn_box(canvas, cx, rim, top_w, bottom_w, floor=None):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y0, y1 = rim, (floor if floor else H + 20)
    tl, tr = cx - top_w / 2, cx + top_w / 2
    bl, br = cx - bottom_w / 2, cx + bottom_w / 2
    stripes = 5
    for k in range(stripes):
        a0, a1 = k / stripes, (k + 1) / stripes
        d.polygon([(tl + (tr - tl) * a0, y0), (tl + (tr - tl) * a1, y0),
                   (bl + (br - bl) * a1, y1), (bl + (br - bl) * a0, y1)],
                  fill=(RED if k % 2 == 0 else WHITE) + (255,))
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    sd.polygon([(tl, y0), (tl + 34, y0), (bl + 28, y1), (bl, y1)], fill=(0, 0, 0, 70))
    sd.polygon([(tr - 34, y0), (tr, y0), (br, y1), (br - 28, y1)], fill=(0, 0, 0, 70))
    layer.alpha_composite(shade.filter(ImageFilter.GaussianBlur(10)))
    d.rectangle((tl - 4, y0 - 3, tr + 4, y0 + 13), fill=RED_DARK + (255,))
    if floor:  # a darker base where the box stands on the counter
        d.rectangle((bl, y1 - 10, br, y1), fill=RED_DARK + (255,))
    canvas.alpha_composite(drop_shadow(layer, 0.3, 9), (0, -5))
    canvas.alpha_composite(layer)


def kernels(canvas, spots, rng):
    for x, y, size in spots:
        k = kernel(size, rng)
        canvas.alpha_composite(drop_shadow(k, 0.28, 6), (int(x - k.width / 2 + 4), int(y - k.height / 2 + 5)))
        canvas.alpha_composite(k, (int(x - k.width / 2), int(y - k.height / 2)))


def buddy(canvas, emote, t, outfit, cx, row, tilt, rng):
    spec = ROW[row]
    s = spec["scale"]
    rgba = recolor(frame(emote, t), emote, outfit)
    im = Image.fromarray(rgba, "RGBA").crop(CROP)
    im = im.resize((int(im.width * s), int(im.height * s)), Image.LANCZOS)
    if tilt:
        im = im.rotate(tilt, resample=Image.BICUBIC, expand=True, center=(im.width / 2, im.height * 0.95))
    rim = spec["rim"]
    x = int(cx - im.width / 2)
    y = int(rim - (RIM_SRC - CROP[1]) * s - (im.height - (CROP[3] - CROP[1]) * s) / 2)
    canvas.alpha_composite(drop_shadow(im, 0.35, 12), (x + 8, y + 10))
    canvas.alpha_composite(im, (x, y))
    # a little heap of popcorn on the rim, then the box
    heap = [(cx + (k / 7 - 0.5) * spec["box"][0] * 0.95, rim + 6 - 12 * (1 - abs(k / 7 - 0.5) * 2) + rng.uniform(-6, 6),
             rng.randint(int(48 * s / 0.31), int(70 * s / 0.31))) for k in range(8)]
    kernels(canvas, heap, rng)
    popcorn_box(canvas, cx, rim, *spec["box"], floor=COUNTER_Y)


def counter(canvas):
    """Cinema snack counter across the bottom: dark red top, gold trim, red front with a row
    of glowing bulbs. Only TV shows it; it gives the boxes something to stand on."""
    d = ImageDraw.Draw(canvas)
    top = COUNTER_Y
    d.rectangle((0, top, W, H), fill=(196, 28, 38, 255))
    # soft vertical shading on the front panel
    shade = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shade).rectangle((0, top + 40, W, H), fill=90)
    dark = Image.new("RGBA", (W, H), (110, 10, 18, 0))
    dark.putalpha(shade.filter(ImageFilter.GaussianBlur(60)))
    canvas.alpha_composite(dark)
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, top, W, top + 30), fill=(128, 16, 24, 255))      # counter top
    d.rectangle((0, top + 30, W, top + 38), fill=(255, 196, 40, 255))  # gold trim
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    by = top + 120
    for bx in range(40, W, 80):
        gd.ellipse((bx - 22, by - 22, bx + 22, by + 22), fill=150)
    halo = Image.new("RGBA", (W, H), (255, 236, 150, 0))
    halo.putalpha(glow.filter(ImageFilter.GaussianBlur(10)))
    canvas.alpha_composite(halo)
    d = ImageDraw.Draw(canvas)
    for bx in range(40, W, 80):
        d.ellipse((bx - 11, by - 11, bx + 11, by + 11), fill=(255, 247, 214, 255))
    d.rectangle((0, top + 200, W, top + 206), fill=(255, 196, 40, 255))  # lower trim


def marquee(canvas, box):
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(box, radius=36, fill=RED_DARK + (255,))
    d.rounded_rectangle((x0 + 14, y0 + 14, x1 - 14, y1 - 14), radius=26, fill=RED + (255,))
    # light bulbs around the edge, with a soft glow
    glow = Image.new("L", (W, H), 0)
    gd = ImageDraw.Draw(glow)
    bulbs = []
    inset = 27
    per = 40
    for side in range(4):
        if side in (0, 2):
            n = int((x1 - x0 - 2 * inset) / per)
            for i in range(n + 1):
                bx = x0 + inset + i * (x1 - x0 - 2 * inset) / n
                bulbs.append((bx, y0 + inset if side == 0 else y1 - inset))
        else:
            n = int((y1 - y0 - 2 * inset) / per)
            for i in range(1, n):
                by = y0 + inset + i * (y1 - y0 - 2 * inset) / n
                bulbs.append((x0 + inset if side == 3 else x1 - inset, by))
    for bx, by in bulbs:
        gd.ellipse((bx - 18, by - 18, bx + 18, by + 18), fill=150)
    halo = Image.new("RGBA", (W, H), (255, 236, 150, 0))
    halo.putalpha(glow.filter(ImageFilter.GaussianBlur(9)))
    layer.alpha_composite(halo)
    for bx, by in bulbs:
        d.ellipse((bx - 9, by - 9, bx + 9, by + 9), fill=(255, 247, 214, 255))
    # the name: POPCORN in white, BUDDIES in brand yellow, two stacked lines that fill the board
    inner_w = (x1 - x0) - 2 * 70
    size = 200
    while size > 60:
        f = ImageFont.truetype(F_BLACK, size)
        if max(d.textlength("POPCORN", font=f), d.textlength("BUDDIES", font=f)) <= inner_w:
            break
        size -= 2
    f = ImageFont.truetype(F_BLACK, size)
    b1 = d.textbbox((0, 0), "POPCORN", font=f)
    b2 = d.textbbox((0, 0), "BUDDIES", font=f)
    h1, h2 = b1[3] - b1[1], b2[3] - b2[1]
    gap = int(size * 0.10)
    ty = (y0 + y1) / 2 - (h1 + gap + h2) / 2
    for word, col, bb, hh in (("POPCORN", WHITE, b1, h1), ("BUDDIES", YEL, b2, h2)):
        tw = d.textlength(word, font=f)
        tx = (x0 + x1) / 2 - tw / 2
        d.text((tx + 6, ty - bb[1] + 8), word, font=f, fill=(90, 8, 14, 255))          # drop shadow
        d.text((tx, ty - bb[1]), word, font=f, fill=col + (255,), stroke_width=6, stroke_fill=INK + (255,))
        ty += hh + gap
    canvas.alpha_composite(drop_shadow(layer, 0.4, 16), (8, 12))
    canvas.alpha_composite(layer)


def ribbon(canvas, text, cx, cy):
    d = ImageDraw.Draw(canvas)
    f = ImageFont.truetype(F_BOLD, 40)
    tw = d.textlength(text, font=f)
    bb = d.textbbox((0, 0), text, font=f)
    h = bb[3] - bb[1] + 30
    box = (cx - tw / 2 - 34, cy - h / 2, cx + tw / 2 + 34, cy + h / 2)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius=h / 2, fill=INK + (255,))
    canvas.alpha_composite(drop_shadow(layer, 0.35, 8), (4, 6))
    canvas.alpha_composite(layer)
    d.text((cx - tw / 2, cy - h / 2 + 15 - bb[1]), text, font=f, fill=(255, 255, 255, 255))


def build():
    rng = random.Random(21)
    canvas = Image.new("RGBA", (W, H), YEL + (255,))
    sunburst(canvas, 1280, 700)

    board = (895, 548, 1665, 842)
    # popcorn flying around: TV areas above/below the band, plus a few in the band's gaps
    keep_out = [(board[0] - 30, board[1] - 30, board[2] + 30, board[3] + 90)]
    spots, tries = [], 0
    while len(spots) < 130 and tries < 40000:
        tries += 1
        x, y = rng.uniform(0, W), rng.uniform(0, H)
        if any(a < x < c and b < y < e for a, b, c, e in keep_out):
            continue
        if y > BAND[1] + 92:
            continue  # the crew owns the band; the counter owns the bottom
        size = rng.choice([rng.randint(48, 74), rng.randint(70, 100), rng.randint(96, 130)])
        if any((x - p) ** 2 + (y - q) ** 2 < (0.48 * (size + r)) ** 2 for p, q, r in spots):
            continue
        spots.append((x, y, size))
    kernels(canvas, sorted(spots, key=lambda s: s[1]), rng)

    counter(canvas)

    # back row first, then the front row from the outside in, so inner boxes overlap outer ones
    order = sorted(CREW, key=lambda c: (c[4] == "front", -abs(c[3] - 1280)))
    for emote, t, outfit, cx, row, tilt in order:
        buddy(canvas, emote, t, outfit, cx, row, tilt, rng)

    # a big spilled pile of popcorn under the marquee (fills the TV view's bottom centre)
    pile = []
    for _ in range(150):
        x = 1280 + rng.gauss(0, 250)
        if not 930 < x < 1630:
            continue
        top = COUNTER_Y - 190 * math.exp(-((x - 1280) / 260) ** 2)
        pile.append((x, rng.uniform(top, COUNTER_Y + 4), rng.randint(64, 108)))
    # a few spilled kernels along the whole counter top
    for _ in range(26):
        pile.append((rng.uniform(20, W - 20), COUNTER_Y + rng.uniform(-14, 6), rng.randint(46, 76)))
    kernels(canvas, sorted(pile, key=lambda s: s[1]), rng)

    marquee(canvas, board)
    ribbon(canvas, "The movie & TV secrets you never noticed", 1280, 882)

    OUT.mkdir(exist_ok=True)
    rgb = canvas.convert("RGB")
    rgb.save(OUT / "banner_crew_2560x1440.png", optimize=True)

    prev = Image.new("RGB", (1300, 1000), (30, 30, 30))
    dd = ImageDraw.Draw(prev)
    lab = ImageFont.truetype(F_BOLD, 22)
    dd.text((20, 10), "TV (whole banner)", font=lab, fill=(255, 255, 255))
    prev.paste(rgb.resize((640, 360), Image.LANCZOS), (20, 40))
    marked = rgb.resize((600, 338), Image.LANCZOS)
    md = ImageDraw.Draw(marked)
    s = 600 / W
    md.rectangle([v * s for v in SAFE], outline=(255, 0, 255), width=2)
    md.rectangle([v * s for v in BAND], outline=(0, 200, 255), width=2)
    dd.text((680, 10), "Pink = phone, blue = desktop", font=lab, fill=(255, 255, 255))
    prev.paste(marked, (680, 40))
    dd.text((20, 420), "Desktop (middle band)", font=lab, fill=(255, 255, 255))
    prev.paste(rgb.crop(BAND).resize((1260, 208), Image.LANCZOS), (20, 450))
    dd.text((20, 690), "Phone (safe area only)", font=lab, fill=(255, 255, 255))
    prev.paste(rgb.crop(SAFE).resize((766, 210), Image.LANCZOS), (20, 720))
    prev.save(OUT / "_banner_crew_preview.png")
    rgb.crop(SAFE).save(OUT / "_banner_crew_phone_full.png")
    print("ok")


if __name__ == "__main__":
    build()
