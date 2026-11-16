"""Popcorn-box logo in different poses, to pick the best one. Plain yellow, him popping out
of the overflowing box. Run: py make_logo_poses.py  -> logo_pose_<name>.png + _poses_preview.png"""
import random

from PIL import Image, ImageDraw, ImageFont, ImageFilter

from make_logo import HERE, N, YEL, drop_shadow, scatter
from make_logo_box import box_layer

# name: (source frame, crop centre x, crop top, crop size, box rim y, heap kernels)
# Source frames are 1080x1920; the face sits around x 330-770, y 175-615.
POSES = {
    "smile":     ("_face_src.png", 550, 40, 820, 600, 34),
    "secret":    ("_pose_secret.png", 540, 0, 980, 640, 26),     # finger on lips: "shh, a secret"
    "surprise":  ("_pose_surprise.png", 545, 20, 940, 650, 26),  # hands on cheeks: "WOW"
    "aha":       ("_pose_aha.png", 520, 0, 980, 640, 26),        # finger to temple: "did you know"
    # positioning ideas (extra: angle in degrees, x shift, y shift, zoom)
    "tilt":      ("_face_src.png", 550, 40, 820, 600, 34, 9, 30, 10, 1.0),     # head tilted, playful
    "closeup":   ("_face_src.png", 550, 120, 640, 660, 30, 0, 0, 0, 1.0),     # bigger face, closer
    "peek":      ("_pose_wide_eyes.png", 545, 60, 760, 470, 40, 0, 0, 60, 1.0),  # eyes peeking over the popcorn
}


def build_pose(name, src, cx, top, side, rim, heap, angle=0, dx=0, dy=0, zoom=1.0, seed=8):
    rng = random.Random(seed)
    img = Image.open(HERE / src).convert("RGBA")
    crop = img.crop((cx - side // 2, top, cx + side // 2, top + side)).resize((N, N), Image.LANCZOS)
    if angle or dx or dy or zoom != 1.0:
        moved = Image.new("RGBA", (N, N), (0, 0, 0, 0))
        rot = crop.rotate(angle, resample=Image.BICUBIC, center=(N / 2, N * 0.75))
        if zoom != 1.0:
            rot = rot.resize((int(N * zoom), int(N * zoom)), Image.LANCZOS)
        moved.alpha_composite(rot, (int(dx - (rot.width - N) / 2), int(dy - (rot.height - N) / 2)))
        crop = moved
    canvas = Image.new("RGBA", (N, N), YEL)
    canvas.alpha_composite(drop_shadow(crop, 0.35, 14), (10, 12))
    canvas.alpha_composite(crop)
    # heap of popcorn sitting on the rim, then the box in front
    pile = []
    for k in range(heap):
        t = k / max(1, heap - 1)
        x = 400 + (t - 0.5) * 2 * rng.uniform(250, 320)
        pile.append((x, rim + 12 - 30 * (1 - abs(t - 0.5) * 2) + rng.uniform(-14, 14), rng.randint(64, 100)))
    pile.sort(key=lambda p: p[1])
    scatter(canvas, pile, rng)
    box = box_layer(top_y=rim)
    canvas.alpha_composite(drop_shadow(box, 0.35, 10), (0, -8))
    canvas.alpha_composite(box)
    scatter(canvas, [(x, rim + rng.uniform(-8, 8), rng.randint(60, 90)) for x in (230, 330, 470, 570)], rng)
    mask = Image.new("L", (N * 2, N * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, N * 2 - 1, N * 2 - 1), fill=255)
    out = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    out.paste(canvas, (0, 0), mask.resize((N, N), Image.LANCZOS))
    out.save(HERE / f"logo_pose_{name}.png")
    return out


if __name__ == "__main__":
    built = {name: build_pose(name, *args) for name, args in POSES.items()}
    cols = 4
    cell_w, cell_h = 300, 400
    rows = (len(built) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    try:
        f = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 22)
    except OSError:
        f = None
    for i, (name, im) in enumerate(built.items()):
        x0, y0 = (i % cols) * cell_w, (i // cols) * cell_h
        big = im.resize((260, 260), Image.LANCZOS)
        sheet.paste(big, (x0 + 20, y0 + 40), big)
        s = im.resize((98, 98), Image.LANCZOS)
        sheet.paste(s, (x0 + 30, y0 + 300), s)
        s2 = im.resize((40, 40), Image.LANCZOS)
        sheet.paste(s2, (x0 + 150, y0 + 330), s2)
        d.text((x0 + 20, y0 + 8), f"{i + 1}. {name}", fill=(0, 0, 0), font=f)
    sheet.save(HERE / "_poses_preview.png")
    print("ok")
