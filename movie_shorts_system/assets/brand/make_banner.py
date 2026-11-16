"""YouTube channel banner for Popcorn Buddies (2560x1440).

YouTube shows different parts of the banner per device:
  TV       the whole 2560x1440
  desktop  a 2560x423 band through the middle (y 508-931)
  phone    only the 1546x423 centre (x 507-2053, y 508-931): the "safe area"
So the name, the line and the presenter all sit inside the safe area; the popcorn fills the
rest so desktop and TV look full. Run: py make_banner.py
"""
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from make_logo import HERE, drop_shadow, kernel

sys.path.insert(0, str(HERE.parents[1]))
import make_batch as mb  # noqa: E402  (emoji helper)

W, H = 2560, 1440
SAFE = (507, 508, 2053, 931)
BAND = (0, 508, W, 931)
YEL = (255, 212, 0, 255)
INK = (14, 16, 20, 255)
RED = (226, 36, 44, 255)
RED_DARK = (178, 22, 30, 255)
WHITE = (255, 250, 240, 255)
F_TITLE = "C:/Windows/Fonts/seguibl.ttf"   # Segoe UI Black
F_LINE = "C:/Windows/Fonts/segoeuib.ttf"   # Segoe UI Bold
OUT = HERE / "channel_kit"


def font(path, size):
    return ImageFont.truetype(path, size)


def popcorn_box(width_top, width_bottom, top, bottom, stripes=7):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    return im, d


def draw_box(canvas, cx, rim_y, top_w, bottom_w, stripes=7):
    """Red-and-white striped cinema popcorn box from rim_y down past the bottom edge."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    y0, y1 = rim_y, H + 20
    tl, tr = cx - top_w / 2, cx + top_w / 2
    bl, br = cx - bottom_w / 2, cx + bottom_w / 2
    for k in range(stripes):
        a0, a1 = k / stripes, (k + 1) / stripes
        d.polygon([(tl + (tr - tl) * a0, y0), (tl + (tr - tl) * a1, y0),
                   (bl + (br - bl) * a1, y1), (bl + (br - bl) * a0, y1)],
                  fill=RED if k % 2 == 0 else WHITE)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    sd.polygon([(tl, y0), (tl + 50, y0), (bl + 40, y1), (bl, y1)], fill=(0, 0, 0, 60))
    sd.polygon([(tr - 50, y0), (tr, y0), (br, y1), (br - 40, y1)], fill=(0, 0, 0, 60))
    layer.alpha_composite(shade.filter(ImageFilter.GaussianBlur(16)))
    d.rectangle((tl - 5, y0 - 3, tr + 5, y0 + 18), fill=RED_DARK)
    canvas.alpha_composite(drop_shadow(layer, 0.3, 10), (0, -6))
    canvas.alpha_composite(layer)


def place_kernels(canvas, spots, rng):
    for x, y, size in spots:
        k = kernel(size, rng)
        canvas.alpha_composite(drop_shadow(k, 0.28, 7), (int(x - k.width / 2 + 5), int(y - k.height / 2 + 6)))
        canvas.alpha_composite(k, (int(x - k.width / 2), int(y - k.height / 2)))


def build():
    rng = random.Random(14)
    canvas = Image.new("RGBA", (W, H), YEL)
    # soft light behind the text so it reads as a stage, not a flat fill
    # (blur only the alpha: blurring colour against transparent black leaves a dark ring)
    glow_a = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow_a).ellipse((380, 300, 1700, 1140), fill=200)
    glow = Image.new("RGBA", (W, H), (255, 238, 130, 0))
    glow.putalpha(glow_a.filter(ImageFilter.GaussianBlur(160)))
    canvas.alpha_composite(glow)

    # --- text block (left part of the safe area) ---
    tx0, tx1 = SAFE[0] + 70, 1500
    d = ImageDraw.Draw(canvas)
    size = 170
    while size > 60:
        ft = font(F_TITLE, size)
        if d.textlength("POPCORN BUDDIES", font=ft) <= tx1 - tx0:
            break
        size -= 4
    ft = font(F_TITLE, size)
    line_f = font(F_LINE, int(size * 0.42))
    pill_f = font(F_TITLE, int(size * 0.3))
    t_box = d.textbbox((0, 0), "POPCORN BUDDIES", font=ft)
    title_h = t_box[3] - t_box[1]
    line = "The movie & TV secrets you never noticed"
    while d.textlength(line, font=line_f) > tx1 - tx0 and line_f.size > 30:
        line_f = font(F_LINE, line_f.size - 2)
    l_box = d.textbbox((0, 0), line, font=line_f)
    line_h = l_box[3] - l_box[1]
    pill_text = "NEW SHORTS EVERY DAY"
    p_box = d.textbbox((0, 0), pill_text, font=pill_f)
    pill_h = (p_box[3] - p_box[1]) + 34
    gap1, gap2 = 26, 30
    block_h = title_h + gap1 + line_h + gap2 + pill_h
    y = (SAFE[1] + SAFE[3]) / 2 - block_h / 2

    # title: POPCORN in red, BUDDIES in ink, with a white outline so it pops on yellow
    x = tx0
    for word, col in (("POPCORN ", RED), ("BUDDIES", INK)):
        d.text((x, y - t_box[1]), word, font=ft, fill=col, stroke_width=max(4, size // 22), stroke_fill=WHITE)
        x += d.textlength(word, font=ft)
    y += title_h + gap1
    d.text((tx0 + 4, y - l_box[1]), line, font=line_f, fill=INK)
    y += line_h + gap2
    pw = d.textlength(pill_text, font=pill_f)
    emoji = mb.emoji_image("🍿", int(pill_f.size * 1.5))
    ew = (emoji.width + 16) if emoji else 0
    pill = (tx0, y, tx0 + pw + 56 + ew, y + pill_h)
    d.rounded_rectangle(pill, radius=pill_h // 2, fill=RED)
    d.text((tx0 + 28, y + 17 - p_box[1]), pill_text, font=pill_f, fill=WHITE)
    if emoji:
        canvas.alpha_composite(emoji, (int(tx0 + 28 + pw + 16), int(y + (pill_h - emoji.height) / 2)))
    text_area = (tx0 - 40, SAFE[1] - 10, tx1 + 40, SAFE[3] + 10)

    # --- presenter: "shh, a secret" pose rising out of a popcorn box (right of the safe area)
    src = Image.open(HERE / "_pose_secret.png").convert("RGBA")
    crop = src.crop((540 - 490, 0, 540 + 490, 980))            # head, hand, shoulders
    scale = 0.55
    crop = crop.resize((int(980 * scale), int(980 * scale)), Image.LANCZOS)
    cx = 1790
    px, py = int(cx - crop.width / 2), int(557 - 95 * scale)  # hair clear of the band's top edge
    rim_y = py + int(730 * scale)
    person_area = (px - 30, py, px + crop.width + 30, H)

    # --- popcorn everywhere except behind the text and the presenter
    spots, tries = [], 0
    while len(spots) < 210 and tries < 40000:
        tries += 1
        x, y2 = rng.uniform(0, W), rng.uniform(0, H)
        if text_area[0] < x < text_area[2] and text_area[1] < y2 < text_area[3]:
            continue
        if person_area[0] < x < person_area[2] and person_area[1] - 40 < y2 < person_area[3]:
            continue
        inside_safe = SAFE[0] < x < SAFE[2] and SAFE[1] < y2 < SAFE[3]
        size = rng.choice([rng.randint(50, 80), rng.randint(76, 110), rng.randint(104, 140)])
        if inside_safe:
            size = int(size * 0.75)
        if any((x - a) ** 2 + (y2 - b) ** 2 < (0.45 * (size + c)) ** 2 for a, b, c in spots):
            continue
        spots.append((x, y2, size))
    spots.sort(key=lambda s: s[1])
    place_kernels(canvas, spots, rng)

    canvas.alpha_composite(drop_shadow(crop, 0.35, 14), (px + 10, py + 12))
    canvas.alpha_composite(crop, (px, py))
    # heap on the rim, the box, then a few kernels spilling over the front
    heap = []
    for k in range(22):
        t = k / 21
        heap.append((cx + (t - 0.5) * 2 * rng.uniform(230, 300),
                     rim_y + 10 - 26 * (1 - abs(t - 0.5) * 2) + rng.uniform(-12, 12), rng.randint(70, 104)))
    heap.sort(key=lambda s: s[1])
    place_kernels(canvas, heap, rng)
    draw_box(canvas, cx, rim_y, 620, 560)
    place_kernels(canvas, [(cx + dx, rim_y + rng.uniform(-6, 8), rng.randint(62, 92)) for dx in (-210, -105, 15, 125, 225)], rng)

    OUT.mkdir(exist_ok=True)
    rgb = canvas.convert("RGB")
    rgb.save(OUT / "banner_2560x1440.png", optimize=True)
    rgb.save(OUT / "banner_2560x1440.jpg", quality=92)

    # previews: what TV, desktop and phone actually show
    prev = Image.new("RGB", (1280, 980), (30, 30, 30))
    dd = ImageDraw.Draw(prev)
    lab = font(F_LINE, 22)
    tv = rgb.resize((640, 360), Image.LANCZOS)
    prev.paste(tv, (20, 40)); dd.text((20, 10), "TV (whole banner)", font=lab, fill=(255, 255, 255))
    g = ImageDraw.Draw(tv)
    desk = rgb.crop(BAND).resize((1240, 205), Image.LANCZOS)
    prev.paste(desk, (20, 450)); dd.text((20, 420), "Desktop (middle band)", font=lab, fill=(255, 255, 255))
    phone = rgb.crop(SAFE).resize((749, 205), Image.LANCZOS)
    prev.paste(phone, (20, 720)); dd.text((20, 690), "Phone (safe area only)", font=lab, fill=(255, 255, 255))
    marked = rgb.resize((640, 360), Image.LANCZOS)
    md = ImageDraw.Draw(marked)
    s = 640 / W
    md.rectangle([v * s for v in SAFE], outline=(255, 0, 255), width=2)
    md.rectangle([v * s for v in BAND], outline=(0, 200, 255), width=2)
    prev.paste(marked, (680, 40)); dd.text((680, 10), "Pink = phone area, blue = desktop band", font=lab, fill=(255, 255, 255))
    prev.save(OUT / "_banner_preview.png")
    print("ok", OUT / "banner_2560x1440.png")


if __name__ == "__main__":
    build()
