"""Channel logo: the presenter's smile on brand yellow, surrounded by popcorn.
Kernels are drawn here (no stock art). Run: py make_logo.py"""
import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
N = 800
SS = 2
YEL = (255, 212, 0, 255)


def kernel(size, rng):
    size = int(size * 0.62)
    """One puffed popcorn kernel: a few overlapping cream lobes with soft shading and a
    small golden hull at the base."""
    s = size * SS
    im = Image.new("RGBA", (s * 2, s * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = s
    lobes = []
    for i in range(rng.randint(5, 7)):
        a = rng.uniform(0, 2 * math.pi)
        dist = rng.uniform(0.15, 0.42) * s
        r = rng.uniform(0.34, 0.5) * s
        lobes.append((c + dist * math.cos(a), c + dist * math.sin(a) * 0.85, r))
    # shadow edge first, then the lit body, then highlights
    for x, y, r in lobes:
        d.ellipse((x - r, y - r, x + r, y + r), fill=(214, 172, 96, 255))
    for x, y, r in lobes:
        r2 = r * 0.9
        d.ellipse((x - r2 - r * 0.06, y - r2 - r * 0.08, x + r2 - r * 0.06, y + r2 - r * 0.08), fill=(255, 246, 220, 255))
    for x, y, r in lobes:
        r3 = r * 0.42
        hx, hy = x - r * 0.28, y - r * 0.32
        d.ellipse((hx - r3, hy - r3, hx + r3, hy + r3), fill=(255, 255, 248, 255))
    # golden hull peeking out underneath, buttery tint
    hx, hy = c + rng.uniform(-0.15, 0.15) * s, c + 0.38 * s
    d.ellipse((hx - 0.16 * s, hy - 0.1 * s, hx + 0.16 * s, hy + 0.12 * s), fill=(214, 140, 36, 255))
    im = im.filter(ImageFilter.GaussianBlur(0.6 * SS))
    im = im.rotate(rng.uniform(0, 360), resample=Image.BICUBIC)
    return im.resize((size * 2 // 1, size * 2 // 1), Image.LANCZOS)


def drop_shadow(im, alpha=0.3, blur=8):
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sh.putalpha(im.getchannel("A").point(lambda v: int(v * alpha)))
    return sh.filter(ImageFilter.GaussianBlur(blur))


def scatter(canvas, spots, rng):
    for x, y, size in spots:
        k = kernel(size, rng)
        canvas.alpha_composite(drop_shadow(k), (int(x - k.width / 2 + 5), int(y - k.height / 2 + 7)))
        canvas.alpha_composite(k, (int(x - k.width / 2), int(y - k.height / 2)))


def head_layer():
    src = Image.open(HERE / "_face_src.png").convert("RGBA")
    cx, top, side = 550, 40, 820
    head = src.crop((cx - side // 2, top, cx + side // 2, top + side))
    return head.resize((int(N * 0.98), int(N * 0.98)), Image.LANCZOS)


def build(name, back_spots, front_spots, seed, stripes=False):
    rng = random.Random(seed)
    bg = Image.new("RGBA", (N, N), YEL)
    if stripes:  # classic red-and-white popcorn box behind him, very soft
        d = ImageDraw.Draw(bg)
        for i, x in enumerate(range(-40, N + 40, 110)):
            if i % 2 == 0:
                d.rectangle((x, 0, x + 55, N), fill=(232, 52, 52, 255))
        glow = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse((90, 40, 710, 700), fill=YEL)
        bg.alpha_composite(glow.filter(ImageFilter.GaussianBlur(70)))
    scatter(bg, back_spots, rng)
    head = head_layer()
    x = (N - head.width) // 2
    y = N - head.height + 70
    bg.alpha_composite(drop_shadow(head, 0.35, 14), (x + 10, y + 12))
    bg.alpha_composite(head, (x, y))
    scatter(bg, front_spots, rng)
    mask = Image.new("L", (N * 2, N * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, N * 2 - 1, N * 2 - 1), fill=255)
    mask = mask.resize((N, N), Image.LANCZOS)
    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    out.paste(bg, (0, 0), mask)
    out.save(HERE / f"logo_{name}.png")
    return out


def fill_spots(seed, count=140, front_share=0.12):
    """Pack popcorn into every yellow area around him: random spots inside the circle
    that do not cover his head or face, big and small, bottom heavier like a full tub."""
    rng = random.Random(seed)
    head = head_layer()
    hx, hy = (N - head.width) // 2, N - head.height + 70
    alpha = Image.new("L", (N, N), 0)
    alpha.paste(head.getchannel("A"), (hx, hy))
    keep_out = alpha.filter(ImageFilter.MaxFilter(9)).point(lambda v: 255 if v > 40 else 0)
    face = (235, 135, 575, 712)  # never put popcorn over the face, beard or chin
    back, front, placed = [], [], []
    tries = 0
    while len(placed) < count and tries < 20000:
        tries += 1
        x, y = rng.uniform(10, N - 10), rng.uniform(10, N - 10)
        if (x - 400) ** 2 + (y - 400) ** 2 > 395 ** 2:
            continue
        if face[0] < x < face[2] and face[1] < y < face[3]:
            continue
        size = rng.choice([rng.randint(40, 62), rng.randint(56, 84), rng.randint(80, 112)]) if y > 520 else rng.choice([rng.randint(38, 58), rng.randint(52, 80), rng.randint(74, 100)])
        on_body = keep_out.getpixel((int(x), int(y))) > 0
        if on_body and not (y > 712 and rng.random() < front_share * 3):
            continue
        if any((x - px) ** 2 + (y - py) ** 2 < (0.42 * (size + ps)) ** 2 for px, py, ps in placed):
            continue
        placed.append((x, y, size))
        (front if on_body else back).append((x, y, size))
    back.sort(key=lambda p: p[1])
    front.sort(key=lambda p: p[1])
    return back, front


if __name__ == "__main__":
    back, front = fill_spots(21)
    a = build("A_popcorn_full", back, front, seed=4)
    back2, front2 = fill_spots(33, count=90)
    b = build("A_popcorn", back2, front2, seed=3)

    # preview at real sizes on light and dark
    pv = Image.new("RGB", (640, 560), (255, 255, 255))
    pv.paste((15, 15, 15), (0, 420, 640, 560))
    for i, im in enumerate((a, b)):
        big = im.resize((260, 260), Image.LANCZOS)
        pv.paste(big, (20 + i * 320, 20), big)
        for (sz, x, y) in ((98, 20, 300), (40, 140, 330), (98, 20, 440), (40, 140, 470)):
            s = im.resize((sz, sz), Image.LANCZOS)
            pv.paste(s, (x + i * 320, y), s)
    pv.save(HERE / "_logo_preview.png")
    print("ok")
