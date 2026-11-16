"""Logo: his head popping out of a striped popcorn box that is overflowing, with popcorn
all around on brand yellow. Run: py make_logo_box.py"""
import math
import random

from PIL import Image, ImageDraw, ImageFilter

from make_logo import HERE, N, YEL, drop_shadow, head_layer, kernel, scatter

RED = (226, 36, 44, 255)
RED_DARK = (178, 22, 30, 255)
WHITE = (255, 250, 240, 255)


def box_layer(top_y=600, top_w=660, bottom_w=600, stripes=7):
    """Classic cinema popcorn box: red and white stripes, slightly tapered, a darker rim."""
    SS = 2
    im = Image.new("RGBA", (N * SS, N * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = N / 2 * SS
    y0, y1 = top_y * SS, (N + 40) * SS
    tl, tr = cx - top_w / 2 * SS, cx + top_w / 2 * SS
    bl, br = cx - bottom_w / 2 * SS, cx + bottom_w / 2 * SS
    for k in range(stripes):
        a0, a1 = k / stripes, (k + 1) / stripes
        poly = [(tl + (tr - tl) * a0, y0), (tl + (tr - tl) * a1, y0),
                (bl + (br - bl) * a1, y1), (bl + (br - bl) * a0, y1)]
        d.polygon(poly, fill=RED if k % 2 == 0 else WHITE)
    # shading at the sides so it reads as round, and a rim band at the top
    shade = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    sd.polygon([(tl, y0), (tl + 70 * SS, y0), (bl + 55 * SS, y1), (bl, y1)], fill=(0, 0, 0, 60))
    sd.polygon([(tr - 70 * SS, y0), (tr, y0), (br, y1), (br - 55 * SS, y1)], fill=(0, 0, 0, 60))
    im.alpha_composite(shade.filter(ImageFilter.GaussianBlur(18 * SS)))
    d.rectangle((tl - 6 * SS, y0 - 4 * SS, tr + 6 * SS, y0 + 22 * SS), fill=RED_DARK)
    return im.resize((N, N), Image.LANCZOS)


def build_box(name, seed, head_scale=0.9, head_up=120, bg_count=150, heap=34):
    rng = random.Random(seed)
    canvas = Image.new("RGBA", (N, N), YEL)

    head = head_layer()
    head = head.resize((int(head.width * head_scale / 0.98), int(head.height * head_scale / 0.98)), Image.LANCZOS)
    hx = (N - head.width) // 2
    hy = N - head.height + 70 - head_up

    # background popcorn everywhere except behind his face
    alpha = Image.new("L", (N, N), 0)
    alpha.paste(head.getchannel("A"), (hx, hy))
    keep_out = alpha.filter(ImageFilter.MaxFilter(9))
    spots, tries = [], 0
    while bg_count and len(spots) < bg_count and tries < 30000:
        tries += 1
        x, y = rng.uniform(5, N - 5), rng.uniform(5, 620)
        if (x - 400) ** 2 + (y - 400) ** 2 > 398 ** 2 or keep_out.getpixel((int(x), int(y))) > 40:
            continue
        size = rng.choice([rng.randint(36, 56), rng.randint(50, 76), rng.randint(70, 98)])
        if any((x - a) ** 2 + (y - b) ** 2 < (0.42 * (size + c)) ** 2 for a, b, c in spots):
            continue
        spots.append((x, y, size))
    spots.sort(key=lambda p: p[1])
    scatter(canvas, spots, rng)

    canvas.alpha_composite(drop_shadow(head, 0.35, 14), (hx + 10, hy + 12))
    canvas.alpha_composite(head, (hx, hy))

    # the overflowing heap: dense, big kernels piled over his shoulders and the box rim,
    # kept below the chin so the face stays clear
    chin_y = hy + int(head.height * 0.70)
    pile = []
    for k in range(heap):
        t = k / max(1, heap - 1)
        x = 400 + (t - 0.5) * 2 * rng.uniform(250, 330)
        arch = 40 * math.cos((t - 0.5) * math.pi)  # higher in the middle, like a mound
        y = max(chin_y + 40, 612 - arch + rng.uniform(-30, 25))
        pile.append((x, y, rng.randint(70, 112)))
    pile.sort(key=lambda p: p[1])
    scatter(canvas, pile, rng)

    box = box_layer()
    canvas.alpha_composite(drop_shadow(box, 0.35, 10), (0, -8))
    canvas.alpha_composite(box)
    # a few kernels spilling over the rim in front
    scatter(canvas, [(x, 600 + rng.uniform(-8, 10), rng.randint(64, 96)) for x in (215, 300, 395, 490, 585)], rng)

    mask = Image.new("L", (N * 2, N * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, N * 2 - 1, N * 2 - 1), fill=255)
    mask = mask.resize((N, N), Image.LANCZOS)
    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask)
    out.save(HERE / f"logo_{name}.png")
    return out


if __name__ == "__main__":
    build_box("popcorn_box", seed=8)                      # popcorn in the background too
    a = build_box("popcorn_box_clean", seed=8, bg_count=0)  # plain yellow behind him
    pv = Image.new("RGB", (360, 560), (255, 255, 255))
    pv.paste((15, 15, 15), (0, 420, 360, 560))
    big = a.resize((260, 260), Image.LANCZOS)
    pv.paste(big, (20, 20), big)
    for sz, x, y in ((98, 20, 300), (40, 140, 330), (98, 20, 440), (40, 140, 470)):
        s = a.resize((sz, sz), Image.LANCZOS)
        pv.paste(s, (x, y), s)
    pv.save(HERE / "_logo_box_preview.png")
    print("ok")
