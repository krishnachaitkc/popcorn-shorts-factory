"""Popcorn Buddies banner, "the popping subscribe button".

The centre is a giant SUBSCRIBE button built like a popcorn box (red with box stripes, a rim,
popcorn overflowing from the top) that has just gone POP!: kernels burst off it and a comic
burst shouts POP!. The channel name sits underneath with a funny line. The buddies react
from their own popcorn boxes on a cinema counter; two of them talk in speech bubbles.

YouTube shows: TV the whole 2560x1440; desktop the band y 508-931; phone only x 507-2053 of
that band. Nothing important crosses the phone edges. Run: py make_banner_sub.py
"""
import math
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import make_banner_crew as crew
from make_banner_crew import (BAND, H, INK, RED, RED_DARK, SAFE, W, WHITE, YEL, F_BLACK, F_BOLD,
                              buddy, counter, kernels, sunburst)
from make_logo import HERE, drop_shadow

OUT = HERE / "channel_kit"
BTN = (845, 568, 1715, 748)          # the subscribe button (inside the phone area)
NAME_Y = 772                          # top of the channel name
TAGLINE = "Side effects may include pausing every movie"

# (expression, second, outfit, centre x, row, tilt)
CREW = [
    ("secret", 3.0, "heather_gray", 125, "back", -3),       # desktop/TV only, with a bubble
    ("aha", 1.5, "dusty_blue", 300, "front", -3),
    ("surprise", 3.0, "burgundy", 672, "front", 2),          # phone area
    ("mind_blown", 3.0, "navy", 1888, "front", -2),         # phone area
    ("laughing_2", 6.0, "rust", 2260, "front", 3),
    ("facepalm", 1.5, "camel", 2435, "back", 3),             # with a bubble
]
BUBBLES = [  # (text, bubble centre x, tail tip x, tail tip y)
    ("Psst... hit subscribe", 250, 150, 598),
    ("Still not subscribed?!", 2300, 2405, 600),
]


def emoji(char, size):
    import sys
    sys.path.insert(0, str(HERE.parents[1]))
    import make_batch as mb
    return mb.emoji_image(char, size)


def popcorn_button(canvas, rng):
    x0, y0, x1, y1 = BTN
    w, h = x1 - x0, y1 - y0
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # 3D base, then the face with tonal popcorn-box stripes, clipped to a rounded shape
    d.rounded_rectangle((x0, y0 + 14, x1, y1 + 14), radius=44, fill=(120, 10, 18, 255))
    face = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(face)
    stripe = 62
    for i, sx in enumerate(range(-stripe, w + stripe, stripe)):
        fd.polygon([(sx, 0), (sx + stripe, 0), (sx + stripe - 18, h), (sx - 18, h)],
                   fill=(232, 30, 40, 255) if i % 2 == 0 else (206, 20, 30, 255))
    gloss = Image.new("L", (w, h), 0)
    ImageDraw.Draw(gloss).rounded_rectangle((14, 10, w - 14, h * 0.48), radius=36, fill=70)
    white = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    white.putalpha(gloss.filter(ImageFilter.GaussianBlur(10)))
    face.alpha_composite(white)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=44, fill=255)
    layer.paste(face, (x0, y0), mask)
    d.rounded_rectangle((x0, y0, x1, y1), radius=44, outline=(120, 10, 18, 255), width=6)
    d.rectangle((x0 + 30, y0 - 4, x1 - 30, y0 + 12), fill=RED_DARK + (255,))       # box rim
    d.rectangle((x0 + 30, y0 + 12, x1 - 30, y0 + 17), fill=(255, 196, 40, 255))     # gold trim
    canvas.alpha_composite(drop_shadow(layer, 0.4, 16), (8, 14))
    canvas.alpha_composite(layer)
    # the word
    d = ImageDraw.Draw(canvas)
    size = 150
    while size > 60:
        f = ImageFont.truetype(F_BLACK, size)
        if d.textlength("SUBSCRIBE", font=f) <= w - 110:
            break
        size -= 2
    f = ImageFont.truetype(F_BLACK, size)
    bb = d.textbbox((0, 0), "SUBSCRIBE", font=f)
    tw, th = d.textlength("SUBSCRIBE", font=f), bb[3] - bb[1]
    tx, ty = (x0 + x1) / 2 - tw / 2, y0 + 10 + (h - th) / 2 - bb[1]
    d.text((tx + 5, ty + 7), "SUBSCRIBE", font=f, fill=(100, 6, 12, 255))
    d.text((tx, ty), "SUBSCRIBE", font=f, fill=WHITE + (255,), stroke_width=5, stroke_fill=(120, 10, 18, 255))
    # popcorn overflowing from the top of the button
    heap = []
    for k in range(26):
        t = k / 25
        heap.append((x0 + 60 + t * (w - 120), y0 + 2 - 10 * math.sin(math.pi * t) + rng.uniform(-5, 5), rng.randint(40, 60)))
    kernels(canvas, sorted(heap, key=lambda s: s[1]), rng)


def burst_kernels(canvas, rng):
    """Kernels flying off the button in every direction, with little motion streaks."""
    cx, cy = (BTN[0] + BTN[2]) / 2, (BTN[1] + BTN[3]) / 2
    streaks = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(streaks)
    spots = []
    for x, y, size in [(800, 585, 54), (812, 700, 48), (1755, 660, 50), (1000, 552, 40), (1560, 550, 42),
                       (760, 640, 40), (1800, 720, 42)]:
        ang = math.atan2(y - cy, x - cx)
        for k in (0, 1):
            off = 28 + k * 14
            sd.line((x - math.cos(ang) * (size * 0.6 + off), y - math.sin(ang) * (size * 0.6 + off) + (k - 0.5) * 16,
                     x - math.cos(ang) * (size * 0.6 + off + 34), y - math.sin(ang) * (size * 0.6 + off + 34) + (k - 0.5) * 16),
                    fill=(255, 255, 255, 230), width=6)
        spots.append((x, y, size))
    canvas.alpha_composite(streaks)
    kernels(canvas, spots, rng)


def pop_burst(canvas, cx, cy, r_out=88, r_in=60, points=14, tilt=-12):
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = []
    for i in range(points * 2):
        r = r_out if i % 2 == 0 else r_in
        a = math.radians(tilt + 360 * i / (points * 2))
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=(255, 255, 255, 255))
    inner = [(cx + (p[0] - cx) * 0.86, cy + (p[1] - cy) * 0.86) for p in pts]
    d.polygon(inner, fill=(255, 120, 0, 255))
    canvas.alpha_composite(drop_shadow(layer, 0.35, 8), (5, 7))
    canvas.alpha_composite(layer)
    word = Image.new("RGBA", (300, 160), (0, 0, 0, 0))
    wd = ImageDraw.Draw(word)
    f = ImageFont.truetype(F_BLACK, 62)
    wd.text((150, 80), "POP!", font=f, fill=WHITE + (255,), anchor="mm", stroke_width=6, stroke_fill=INK + (255,))
    word = word.rotate(-tilt, resample=Image.BICUBIC)
    canvas.alpha_composite(word, (int(cx - 150), int(cy - 80)))


def channel_name(canvas):
    d = ImageDraw.Draw(canvas)
    size = 120
    while size > 50:
        f = ImageFont.truetype(F_BLACK, size)
        if d.textlength("POPCORN BUDDIES", font=f) <= (BTN[2] - BTN[0]) - 40:
            break
        size -= 2
    f = ImageFont.truetype(F_BLACK, size)
    full = d.textlength("POPCORN BUDDIES", font=f)
    bb = d.textbbox((0, 0), "POPCORN BUDDIES", font=f)
    x = 1280 - full / 2
    y = NAME_Y - bb[1]
    for word, col in (("POPCORN ", RED), ("BUDDIES", INK)):
        d.text((x + 4, y + 6), word, font=f, fill=(150, 100, 0, 160))
        d.text((x, y), word, font=f, fill=col + (255,), stroke_width=6, stroke_fill=WHITE + (255,))
        x += d.textlength(word, font=f)
    return NAME_Y + (bb[3] - bb[1])


def tagline(canvas, top):
    d = ImageDraw.Draw(canvas)
    f = ImageFont.truetype(F_BOLD, 36)
    em = emoji("🍿", 40)
    tw = d.textlength(TAGLINE, font=f)
    bb = d.textbbox((0, 0), TAGLINE, font=f)
    ew = (em.width + 14) if em else 0
    h = bb[3] - bb[1] + 28
    x0 = 1280 - (tw + ew) / 2 - 30
    box = (x0, top, x0 + tw + ew + 60, top + h)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius=h / 2, fill=INK + (255,))
    canvas.alpha_composite(drop_shadow(layer, 0.35, 8), (4, 6))
    canvas.alpha_composite(layer)
    d.text((x0 + 30, top + 14 - bb[1]), TAGLINE, font=f, fill=(255, 255, 255, 255))
    if em:
        canvas.alpha_composite(em, (int(x0 + 30 + tw + 14), int(top + (h - em.height) / 2)))


def speech_bubble(canvas, text, cx, tip_x, tip_y):
    d = ImageDraw.Draw(canvas)
    f = ImageFont.truetype(F_BOLD, 32)
    tw = d.textlength(text, font=f)
    bb = d.textbbox((0, 0), text, font=f)
    h = bb[3] - bb[1] + 26
    w = tw + 44
    y0 = 516
    box = (cx - w / 2, y0, cx + w / 2, y0 + h)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    base_x = min(max(tip_x, box[0] + 40), box[2] - 40)
    ld.polygon([(base_x - 16, box[3] - 4), (base_x + 16, box[3] - 4), (tip_x, tip_y)], fill=(255, 255, 255, 255))
    ld.rounded_rectangle(box, radius=h / 2, fill=(255, 255, 255, 255), outline=INK + (255,), width=4)
    ld.polygon([(base_x - 12, box[3] - 6), (base_x + 12, box[3] - 6), (tip_x, tip_y - 6)], fill=(255, 255, 255, 255))
    canvas.alpha_composite(drop_shadow(layer, 0.3, 6), (3, 5))
    canvas.alpha_composite(layer)
    d.text((cx - tw / 2, y0 + 13 - bb[1]), text, font=f, fill=INK + (255,))


def build():
    rng = random.Random(33)
    canvas = Image.new("RGBA", (W, H), YEL + (255,))
    sunburst(canvas, 1280, 650)

    # flying popcorn above the band (TV) and in its top corners
    spots, tries = [], 0
    while len(spots) < 120 and tries < 40000:
        tries += 1
        x, y = rng.uniform(0, W), rng.uniform(0, 600)
        if y > 470 and 480 < x < 2080:
            continue
        size = rng.choice([rng.randint(48, 74), rng.randint(70, 100), rng.randint(96, 128)])
        if any((x - p) ** 2 + (y - q) ** 2 < (0.48 * (size + r)) ** 2 for p, q, r in spots):
            continue
        spots.append((x, y, size))
    kernels(canvas, sorted(spots, key=lambda s: s[1]), rng)

    counter(canvas)
    for e, t, outfit, cx, row, tilt in sorted(CREW, key=lambda c: (c[4] == "front", -abs(c[3] - 1280))):
        buddy(canvas, e, t, outfit, cx, row, tilt, rng)

    # popcorn pile on the counter, under the name (TV)
    pile = []
    for _ in range(150):
        x = 1280 + rng.gauss(0, 250)
        if not 930 < x < 1630:
            continue
        top = crew.COUNTER_Y - 190 * math.exp(-((x - 1280) / 260) ** 2)
        pile.append((x, rng.uniform(top, crew.COUNTER_Y + 4), rng.randint(64, 108)))
    for _ in range(26):
        pile.append((rng.uniform(20, W - 20), crew.COUNTER_Y + rng.uniform(-14, 6), rng.randint(46, 76)))
    kernels(canvas, sorted(pile, key=lambda s: s[1]), rng)

    burst_kernels(canvas, rng)
    popcorn_button(canvas, rng)
    pop_burst(canvas, BTN[2] - 18, BTN[1] + 34, r_out=80, r_in=55)
    bottom = channel_name(canvas)
    tagline(canvas, bottom + 16)
    for text, cx, tx, ty in BUBBLES:
        speech_bubble(canvas, text, cx, tx, ty)

    OUT.mkdir(exist_ok=True)
    rgb = canvas.convert("RGB")
    rgb.save(OUT / "banner_subscribe_2560x1440.png", optimize=True)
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
    prev.save(OUT / "_banner_subscribe_preview.png")
    rgb.crop(SAFE).save(OUT / "_banner_subscribe_phone.png")
    rgb.crop(BAND).save(OUT / "_banner_subscribe_desktop.png")
    print("ok")


if __name__ == "__main__":
    build()
