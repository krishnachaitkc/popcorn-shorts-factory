"""On-clip callouts: the "commentary on the footage" layer. It shows the viewer where to
look, in our own words, without a voice-over.

The standard since 2026-11-14 is the EMOJI PIN: a small emoji reacting right at the spot the
fact is about, and a small label (1-3 words) that pops in on its own in a calm corner of the
clip. No ring, no arrow, no zoom, nothing that follows the picture, and nothing over a face:
  [{"start": 0.8, "end": 3.4, "emoji": "🤯", "at": [700, 392], "label": "GUITAR STRING"}]
`at` is the emoji's centre in clip pixels (960x640, after clip_crop). Optional: "label_at"
(top-left / top-right / bottom-left / bottom-right / [x, y]; default: place() picks the calmest
corner with no face), "size" (emoji height, default 72), "label_look" (glass / white / series;
make_batch sets the config default). `end` should be the shot change, so the pin never sits on
the wrong picture. When the picture has no one spot (an ad-lib), put the emoji by the action.

The older ring callout still renders (x/y/rx/ry, zoom, label_xy, sub; without x/y it is a
label only), so videos made with it keep working.
"""
import hashlib
import json
import math
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
CW, CH = 960, 640
SS = 2  # supersampling for smooth lines
YELLOW = (255, 212, 0, 255)
INK = (12, 12, 14, 255)
F_BOLD = "C:/Windows/Fonts/arialbd.ttf"
F_REG = "C:/Windows/Fonts/arial.ttf"
F_LABEL = "C:/Windows/Fonts/seguibl.ttf"   # Segoe UI Black: the small pin labels
F_EMOJI = "C:/Windows/Fonts/seguiemj.ttf"
LABEL_LOOKS = ("glass", "white", "series")
WHITE = (255, 255, 255, 255)
DARK = (16, 16, 20, 255)
VERSION = 5


def parse(value):
    value = (value or "").strip()
    if not value or value.lower() in {"none", "null"}:
        return []
    items = json.loads(value)
    return items if isinstance(items, list) else [items]


def ease(p):
    p = min(1.0, max(0.0, p))
    return p * p * (3 - 2 * p)


def back_out(p):
    p = min(1.0, max(0.0, p))
    c = 1.9
    return 1 + (c + 1) * (p - 1) ** 3 + c * (p - 1) ** 2


def zoom_at(c, t):
    """Push-in factor at time t: eases in over 0.55 s from `start`, holds to `end`."""
    z = float(c.get("zoom", 1.0))
    if "x" not in c or z <= 1.0 or not (float(c["start"]) <= t < float(c["end"])):
        return 1.0
    return 1.0 + (z - 1.0) * ease((t - float(c["start"])) / 0.55)


def zoom_filter(callouts, fps):
    """ffmpeg filter chain (after the clip is 960x640) for the push-ins. Upscaled 3x first
    so zoompan's whole-pixel steps are a third of a pixel on screen: no shake."""
    zs = [c for c in callouts if "x" in c and float(c.get("zoom", 1.0)) > 1.0]
    if not zs:
        return ""
    k = 3
    t = f"(on/{fps})"
    z_expr, x_expr, y_expr = "1", "0", "0"
    for c in reversed(zs):
        s, e, z = float(c["start"]), float(c["end"]), float(c["zoom"])
        p = f"min(1\\,max(0\\,({t}-{s})/0.55))"
        zc = f"(1+{z - 1:.4f}*({p}*{p}*(3-2*{p})))"
        inside = f"between({t}\\,{s}\\,{e - 0.0001:.4f})"
        tx, ty = float(c["x"]) * k, float(c["y"]) * k
        z_expr = f"if({inside}\\,{zc}\\,{z_expr})"
        x_expr = f"if({inside}\\,{tx}-{tx}/zoom\\,{x_expr})"
        y_expr = f"if({inside}\\,{ty}-{ty}/zoom\\,{y_expr})"
    return (f",scale={CW * k}:{CH * k}:flags=lanczos,"
            f"zoompan=z={z_expr}:x={x_expr}:y={y_expr}:d=1:s={CW}x{CH}:fps={fps}")


def _font(path, size):
    return ImageFont.truetype(path, size)


def _label_box(c):
    head = c.get("label", "")
    sub = c.get("sub", "")
    fh, fs = _font(F_BOLD, 46 * SS), _font(F_REG, 30 * SS)
    tmp = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w = max(tmp.textlength(head, font=fh), tmp.textlength(sub, font=fs) if sub else 0)
    pad_x, pad_y = 26 * SS, 16 * SS
    h = 50 * SS + (40 * SS if sub else 0)
    return int(w + 2 * pad_x), int(h + 2 * pad_y - 6 * SS), fh, fs, pad_x, pad_y


def _arc_points(cx, cy, rx, ry, frac, start_deg=-140):
    n = max(2, int(120 * frac))
    return [(cx + rx * math.cos(math.radians(start_deg + 360 * frac * i / n)),
             cy + ry * math.sin(math.radians(start_deg + 360 * frac * i / n))) for i in range(n + 1)]


# ---------------------------------------------------------------- emoji pin (the standard)
# A small emoji pops in right at the spot; the label pops in on its own a moment later in a
# calm corner of the clip, never attached to the emoji and never over a face.
_EMO, _EL = {}, {}
LABEL_MARGIN = 18                       # clip px between the label and the clip's edge
CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")


def _emoji(char, px):
    """The emoji alone, cropped to its pixels and exactly px tall."""
    key = (char, px)
    if key not in _EMO:
        fnt = ImageFont.truetype(F_EMOJI, px)
        im = Image.new("RGBA", (px * 3, px * 3), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((px, px), char, font=fnt, embedded_color=True)
        box = im.getbbox()
        im = im.crop(box) if box else Image.new("RGBA", (px, px), (0, 0, 0, 0))
        if im.height != px:
            im = im.resize((max(1, round(im.width * px / im.height)), px), Image.LANCZOS)
        _EMO[key] = im
    return _EMO[key]


def _spaced_len(text, fnt, track):
    tmp = ImageDraw.Draw(Image.new("RGBA", (4, 4)))
    return sum(tmp.textlength(ch, font=fnt) for ch in text) + track * max(0, len(text) - 1)


def _spaced(d, x, y, text, fnt, fill, track):
    for ch in text:
        d.text((x, y), ch, font=fnt, fill=fill)
        x += d.textlength(ch, font=fnt) + track


def _caps_y(fnt, box_h):
    """Top y that centres capital letters in a box of height box_h."""
    _, top, _, base = fnt.getbbox("H")
    return (box_h - (base - top)) / 2 - top


def _shadowed(el, blur, alpha, dy):
    """(el with a soft drop shadow, where el sits inside it, el width, el height)."""
    pad = blur * 3
    out = Image.new("RGBA", (el.width + 2 * pad, el.height + 2 * pad + dy), (0, 0, 0, 0))
    sh = Image.new("RGBA", el.size, (0, 0, 0, 0))
    sh.putalpha(el.getchannel("A").point(lambda v: int(v * alpha)))
    out.alpha_composite(sh, (pad, pad + dy))
    out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(el, (pad, pad))
    return out, (pad, pad), el.width, el.height


def _label_chip(text, look, dot, fill=None, ink=None):
    """Small pill label. look: glass (dark see-through, white text; default), white, or series."""
    s = SS
    fnt = ImageFont.truetype(F_LABEL, 28 * s)
    track = 1.5 * s
    h, padx, r_dot, gap = 48 * s, 17 * s, 5 * s, 9 * s
    if look == "white":
        bg, fg, edge = WHITE, DARK, None
    elif look == "series":
        bg, fg, edge, dot = fill, ink, None, None
    else:
        bg, fg, edge = (14, 14, 18, 168), WHITE, (255, 255, 255, 46)
    dot_w = (2 * r_dot + gap) if dot else 0
    w = int(_spaced_len(text, fnt, track) + 2 * padx + dot_w)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=bg,
                        outline=edge, width=max(1, int(1.5 * s)) if edge else 0)
    x = padx
    if dot:
        d.ellipse((x, h / 2 - r_dot, x + 2 * r_dot, h / 2 + r_dot), fill=dot)
        x += dot_w
    _spaced(d, x, _caps_y(fnt, h), text, fnt, fg, track)
    return im


def _pin_parts(c):
    """Emoji and label images with their shadows baked in (cached per look)."""
    col = tuple(c.get("color", YELLOW[:3]))[:3] + (255,)
    ink = tuple(c.get("ink", INK[:3]))[:3] + (255,)
    px = int(float(c.get("size", 72)) * SS)
    text = (c.get("label") or "").strip().upper()
    look = c.get("label_look") or "glass"
    key = (c["emoji"], px, text, look, col, ink)
    if key not in _EL:
        em = _shadowed(_emoji(c["emoji"], px), 4 * SS, 0.38, 3 * SS)
        lab = _shadowed(_label_chip(text, look, col, col, ink), 5 * SS, 0.30, 3 * SS) if text else None
        _EL[key] = {"em": em, "lab": lab}
    return _EL[key]


def label_size(c):
    """Label chip size in clip pixels (for placing it)."""
    lab = _pin_parts(c)["lab"]
    return (lab[2] / SS, lab[3] / SS) if lab else (0, 0)


def label_origin(c):
    """Top-left of the label in clip pixels: a corner name or an explicit [x, y]."""
    w, h = label_size(c)
    where = c.get("label_at") or "top-left"
    if isinstance(where, (list, tuple)):
        return float(where[0]), float(where[1])
    m = LABEL_MARGIN
    x = m if "left" in where else CW - m - w
    y = m if "top" in where else CH - m - h
    return x, y


def _composite(canvas, im, x, y):
    """alpha_composite that tolerates an element hanging over the canvas edge."""
    x, y = int(round(x)), int(round(y))
    sx, sy = max(0, -x), max(0, -y)
    if sx or sy:
        im = im.crop((sx, sy, im.width, im.height))
        x, y = x + sx, y + sy
    if im.width <= 0 or im.height <= 0 or x >= canvas.width or y >= canvas.height:
        return
    im = im.crop((0, 0, min(im.width, canvas.width - x), min(im.height, canvas.height - y)))
    canvas.alpha_composite(im, (x, y))


def _place(canvas, pack, cx, cy, scale=1.0, alpha=1.0):
    """Put a shadowed element so the element itself (not its shadow) is centred on (cx, cy)."""
    img, (ox, oy), w, h = pack
    if scale <= 0.02 or alpha <= 0.01:
        return
    if abs(scale - 1) > 0.005:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        ox, oy, w, h = ox * scale, oy * scale, w * scale, h * scale
    if alpha < 0.999:
        img = img.copy()
        img.putalpha(img.getchannel("A").point(lambda v: int(v * alpha)))
    _composite(canvas, img, cx - w / 2 - ox, cy - h / 2 - oy)


def _draw_pin(img, c, t):
    """The emoji pops in on the spot; the label fades and rises into its corner a beat later;
    both fade out just before the shot change."""
    s, e = float(c["start"]), float(c["end"])
    parts = _pin_parts(c)
    fade = ease((e - t) / 0.12)
    pe = (t - (s + float(c.get("delay", 0.10)))) / 0.28
    if parts["lab"]:
        pl = (t - (s + float(c.get("label_delay", 0.38)))) / 0.26
        if pl > 0:
            _, _, lw, lh = parts["lab"]
            x0, y0 = [v * SS for v in label_origin(c)]
            rise = (1 - ease(pl)) * 10 * SS
            _place(img, parts["lab"], x0 + lw / 2, y0 + lh / 2 + rise, 1.0, fade * ease(pl))
    if pe > 0:
        _place(img, parts["em"], float(c["at"][0]) * SS, float(c["at"][1]) * SS, back_out(pe), fade)


# ---------------------------------------------------------------- automatic placement
_FACES = None


def _faces(gray):
    """Face boxes (x0, y0, x1, y1) in a grey 960x640 frame; empty if OpenCV is missing."""
    global _FACES
    try:
        import cv2
    except ImportError:
        return []
    if _FACES is None:
        _FACES = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    found = _FACES.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(60, 60))
    return [(x, y, x + w, y + h) for x, y, w, h in found]


def _overlap(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def place(calls, grab, blocked=()):
    """Keep pins off the characters. grab(times) returns 960x640 RGB frames of the clip.
    - An emoji that would sit on a detected face is moved to the side of that face.
    - A label with no label_at (or "auto") goes to the calmest corner: little movement (where a
      character walks in, the picture changes), little detail, no face, not under the emoji.
    - blocked: rectangles in clip pixels that YouTube's own buttons cover on a phone
      (safe_zones.clip_blocked); neither the emoji nor the label goes there."""
    import numpy as np
    for c in calls:
        if not c.get("emoji"):
            continue
        s, e = float(c["start"]), float(c["end"])
        span = max(0.05, e - s - 0.3)
        frames = grab([s + 0.15 + k * span / 7 for k in range(8)])
        if not frames:
            continue
        grays = [np.asarray(f.convert("L"), dtype=np.float32) for f in frames]
        faces = [b for g in grays for b in _faces(g.astype(np.uint8))]
        half = float(c.get("size", 72)) / 2 + 8
        ax, ay = float(c["at"][0]), float(c["at"][1])
        for bx0, by0, bx1, by1 in blocked:
            if not _overlap((ax - half, ay - half, ax + half, ay + half), (bx0, by0, bx1, by1)):
                continue
            if bx1 - bx0 >= CW * 0.9:                      # a band across the clip: out of it, up or down
                ay = by1 + half + 6 if by0 <= 0 else by0 - half - 6
            elif bx0 - half - 6 >= half:                   # out from under YouTube's buttons, to the left
                ax = bx0 - half - 6
        for fx0, fy0, fx1, fy1 in faces:                   # then off every face (sideways keeps it in the clear
            if _overlap((ax - half, ay - half, ax + half, ay + half), (fx0, fy0, fx1, fy1)):   # rows above)
                left, right = fx0 - half - 6, fx1 + half + 6
                options = [x for x in (left, right) if half <= x <= CW - half and not any(
                    _overlap((x - half, ay - half, x + half, ay + half), b) for b in blocked)]
                if options:
                    ax = min(options, key=lambda x: abs(x - ax))
        c["at"] = [round(ax), round(ay)]
        if c.get("label") and (c.get("label_at") in (None, "", "auto")):
            w, h = label_size(c)
            emoji_box = (ax - half, ay - half, ax + half, ay + half)
            best = None
            for rank, corner in enumerate(CORNERS):
                x0, y0 = label_origin(dict(c, label_at=corner))
                box = (x0 - 6, y0 - 6, x0 + w + 6, y0 + h + 6)
                bx0, by0, bx1, by1 = [int(max(0, v)) for v in box]
                detail = sum(float(np.abs(np.diff(g[by0:by1, bx0:bx1], axis=1)).mean()
                                   + np.abs(np.diff(g[by0:by1, bx0:bx1], axis=0)).mean()) for g in grays) / len(grays)
                motion = (sum(float(np.abs(a[by0:by1, bx0:bx1] - b[by0:by1, bx0:bx1]).mean())
                              for a, b in zip(grays, grays[1:])) / max(1, len(grays) - 1))
                score = (detail + 0.5 * motion) * (1 + 0.04 * rank)
                if any(_overlap(box, f) for f in faces):
                    score += 1000
                if _overlap(box, emoji_box):
                    score += 1000
                if any(_overlap(box, b) for b in blocked):
                    score += 1000
                if best is None or score < best[0]:
                    best = (score, corner)
            c["label_at"] = best[1]
    return calls


def frame(callouts, t):
    img = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for c in callouts:
        s, e = float(c["start"]), float(c["end"])
        if not (s <= t < e):
            continue
        if c.get("emoji"):
            _draw_pin(img, c, t)
            continue
        z = zoom_at(c, t)
        ring_t = s + float(c.get("ring_delay", 0.45))
        fade = ease((e - t) / 0.12)  # quick fade right before the cut
        col = tuple(c.get("color", YELLOW[:3]))[:3]
        ink = tuple(c.get("ink", INK[:3]))[:3] + (255,)
        pointed = "x" in c
        if pointed:
            cx, cy = float(c["x"]) * SS, float(c["y"]) * SS
            rx, ry = float(c["rx"]) * z * SS, float(c["ry"]) * z * SS
        else:
            ring_t = s + 0.15  # label only: show it sooner

        # ring: drawn on like a pen stroke, then stays
        frac = ease((t - ring_t) / 0.32) if pointed else 0
        if frac > 0:
            pts = _arc_points(cx, cy, rx, ry, frac)
            d.line(pts, fill=(0, 0, 0, int(110 * fade)), width=15 * SS, joint="curve")
            d.line(pts, fill=col + (int(255 * fade),), width=9 * SS, joint="curve")

        # label: pops in after the ring
        lab_t = ring_t + 0.22
        lp = (t - lab_t) / 0.22
        if lp > 0 and c.get("label"):
            sc = back_out(lp)
            bw, bh, fh, fs, pad_x, pad_y = _label_box(c)
            lx, ly = [v * SS for v in c.get("label_xy", [28, 28])]
            box = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
            bd = ImageDraw.Draw(box)
            bd.rounded_rectangle((0, 0, bw - 1, bh - 1), radius=18 * SS, fill=col + (255,))
            bd.text((pad_x, pad_y - 4 * SS), c["label"], font=fh, fill=ink)
            if c.get("sub"):
                bd.text((pad_x, pad_y + 50 * SS), c["sub"], font=fs, fill=ink)
            if abs(sc - 1) > 0.001:
                box = box.resize((max(1, int(bw * sc)), max(1, int(bh * sc))), Image.LANCZOS)
            if fade < 1:
                box.putalpha(box.getchannel("A").point(lambda v: int(v * fade)))
            shadow = Image.new("RGBA", box.size, (0, 0, 0, 0))
            shadow.putalpha(box.getchannel("A").point(lambda v: int(v * 0.35)))
            ox = int(lx + (bw - box.width) / 2)
            oy = int(ly + (bh - box.height) / 2)
            img.alpha_composite(shadow, (max(0, ox + 6 * SS), max(0, oy + 8 * SS)))
            img.alpha_composite(box, (max(0, ox), max(0, oy)))

            # arrow: from the label to the ring's edge, drawn after the label lands
            ap = ease((t - lab_t - 0.18) / 0.25) if pointed else 0
            if ap > 0:
                x0, y0 = lx + bw * 0.55, ly + bh + 10 * SS
                ang = math.atan2(y0 - cy, x0 - cx)
                x1 = cx + (rx + 16 * SS) * math.cos(ang)
                y1 = cy + (ry + 16 * SS) * math.sin(ang)
                xe, ye = x0 + (x1 - x0) * ap, y0 + (y1 - y0) * ap
                a = int(255 * fade)
                d.line((x0, y0, xe, ye), fill=(0, 0, 0, int(110 * fade)), width=13 * SS)
                d.line((x0, y0, xe, ye), fill=col + (a,), width=8 * SS)
                if ap >= 1:
                    hd = math.atan2(y1 - y0, x1 - x0)
                    L = 30 * SS
                    d.polygon([(x1, y1),
                               (x1 - L * math.cos(hd - 0.5), y1 - L * math.sin(hd - 0.5)),
                               (x1 - L * math.cos(hd + 0.5), y1 - L * math.sin(hd + 0.5))],
                              fill=col + (a,))
    return img.resize((CW, CH), Image.LANCZOS)


def _grab(video, t):
    """One 960x640 frame of the cut clip at t seconds (None past its end)."""
    import io
    run = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          "-vf", f"scale={CW}:{CH}", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return Image.open(io.BytesIO(run.stdout)).convert("RGBA") if run.stdout else None


def _draw_grid(img):
    """A light 10x10 grid numbered in tenths, so a position can be read off the frame as x, y (0-1)."""
    d = ImageDraw.Draw(img)
    fnt = ImageFont.truetype(F_BOLD, 22)
    for k in range(1, 10):
        x, y = CW * k / 10, CH * k / 10
        for line in (((x, 0), (x, CH)), ((0, y), (CW, y))):
            d.line(line, fill=(0, 0, 0, 120), width=3)
            d.line(line, fill=(255, 255, 255, 150), width=1)
        for (tx, ty), text in (((x + 3, 2), f".{k}"), ((3, y + 1), f".{k}")):
            d.rectangle((tx - 2, ty, tx + 30, ty + 24), fill=(0, 0, 0, 150))
            d.text((tx, ty), text, font=fnt, fill=(255, 230, 80, 255))


def sheet(video, out, calls=None, grid=False, step=0.5, cols=3, width=480):
    """The cut clip as it will be seen: a frame every `step` seconds, each stamped with its time. With `grid`, a
    10x10 grid in tenths (where the Maker reads a pin's x and y); with `calls`, the pins drawn exactly as they
    will render (what the Checker judges). Returns the path, or None when no frame could be read."""
    import clip_finder
    length = clip_finder.media_length(video)
    times = [round(i * step, 2) for i in range(int(max(0.0, length - 0.05) / step) + 1)]
    for c in calls or []:                          # every pin shows on the sheet, however short it is
        if c.get("emoji"):
            s, e = float(c["start"]), float(c["end"])
            times += [round(s + (e - s) * k, 2) for k in (0.1, 0.5, 0.9) if s + (e - s) * k < length]
    times = sorted(set(times))
    tiles, strip = [], 28                 # the time sits on a strip above the frame, never over a label
    try:
        fnt = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 20)
    except OSError:
        fnt = ImageFont.load_default()
    for t in times:
        img = _grab(video, t)
        if img is None:
            continue
        if calls:
            img.alpha_composite(frame(calls, t))
        if grid:
            _draw_grid(img)
        pic = img.convert("RGB").resize((width, round(width * CH / CW)), Image.LANCZOS)
        tile = Image.new("RGB", (width, pic.height + strip), (0, 0, 0))
        tile.paste(pic, (0, strip))
        ImageDraw.Draw(tile).text((6, 3), f"{t:4.1f}s", font=fnt, fill=(255, 212, 0))
        tiles.append(tile)
    if not tiles:
        return None
    w, h, gap = tiles[0].width, tiles[0].height, 6
    rows = math.ceil(len(tiles) / cols)
    out_img = Image.new("RGB", (cols * (w + gap) - gap, rows * (h + gap) - gap), (16, 18, 22))
    for i, tile in enumerate(tiles):
        out_img.paste(tile, ((i % cols) * (w + gap), (i // cols) * (h + gap)))
    out = Path(out)
    out_img.save(out, quality=85)
    return out


def close_look(video, out, calls, times):
    """A few frames at full size, stacked, with the pins drawn as they render and the grid: where a pin's
    position is judged (the small sheet is for the whole clip). Returns the path or None."""
    tiles = []
    for t in times:
        img = _grab(video, t)
        if img is None:
            continue
        img.alpha_composite(frame(calls, t))
        _draw_grid(img)
        tiles.append(img.convert("RGB"))
    if not tiles:
        return None
    out_img = Image.new("RGB", (CW, len(tiles) * (CH + 8) - 8), (16, 18, 22))
    for i, tile in enumerate(tiles):
        out_img.paste(tile, (0, i * (CH + 8)))
    out = Path(out)
    out_img.save(out, quality=88)
    return out


def end_at_shot(calls, shot_times, lead=0.3):
    """A pin lives inside one shot: the thing it points at is gone after a cut, and a pin left on showed its
    label over the wrong picture (13, 2026-11-16). A start just before a shot change moves into the new shot;
    the end comes forward to the next shot change, however short that leaves the pin."""
    for c in calls:
        if not c.get("emoji"):
            continue
        s, e = float(c["start"]), float(c["end"])
        early = [t for t in shot_times if s < t <= s + lead and t < e - 0.3]
        if early:
            s = c["start"] = round(early[-1] + 0.05, 2)
        nxt = [t for t in shot_times if s < t < e]
        if nxt:
            c["end"] = round(nxt[0] - 0.05, 2)
        if float(c["end"]) - s < 1.2:                 # a short shot: emoji and label pop in together, at once
            c["delay"], c["label_delay"] = 0.0, 0.05
    return calls


def build(callouts, duration, fps, out_dir=None):
    """Transparent 960x640 track with every callout of one video; cached by content."""
    out_dir = Path(out_dir or ROOT / "assets" / "callouts")
    out_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(json.dumps({"c": callouts, "d": duration, "f": fps, "v": VERSION},
                                 sort_keys=True).encode()).hexdigest()[:10]
    path = out_dir / f"callout_{key}.mkv"
    if path.exists():
        return path
    tmp = path.with_suffix(".tmp.mkv")
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{CW}x{CH}",
         "-r", str(fps), "-i", "-", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra", str(tmp)],
        stdin=subprocess.PIPE)
    blank = Image.new("RGBA", (CW, CH), (0, 0, 0, 0)).tobytes()
    for i in range(int(math.ceil(duration * fps))):
        t = i / fps
        live = any(float(c["start"]) <= t < float(c["end"]) for c in callouts)
        enc.stdin.write(frame(callouts, t).tobytes() if live else blank)
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding the callout track")
    tmp.replace(path)
    return path
