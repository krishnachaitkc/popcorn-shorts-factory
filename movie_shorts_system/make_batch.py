import argparse
import csv
import hashlib
import json
import math
import random
import re
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import callouts
import mood
import subscribe_cta
import safe_zones

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

W = int(CFG["video"]["width"])
H = int(CFG["video"]["height"])
FPS = int(CFG["video"]["fps"])
DURATION = float(CFG["video"]["duration"])
DURATION_MAX = float(CFG["video"].get("duration_max", 10))


def resolve_path(value):
    """Absolute paths are used as-is; relative ones resolve against this folder."""
    p = Path(value)
    return p if p.is_absolute() else (ROOT / p).resolve()


CUTOUT_DIR = resolve_path(CFG.get("persona_cutout_dir", "../persona_cutout"))
PRESETS = CFG.get("persona_presets", {})
DEFAULT_PRESET = CFG["layout"]["persona"].get("preset", "close")
MOTION = CFG.get("persona_motion", {})

F_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
F_REG = r"C:\Windows\Fonts\arial.ttf"
F_EMOJI = r"C:\Windows\Fonts\seguiemj.ttf"
WHITE = (255, 255, 255, 255)
BLACK = (17, 17, 17, 255)
YELLOW = (255, 212, 0, 255)
GRAY = (92, 92, 92, 255)
AVATAR = ROOT / "assets" / "avatar.png"


def font(path, size):
    return ImageFont.truetype(path, size)


def plain(text):
    return (text or "").replace("**", "").strip()


EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")
TITLE_MAX = 100          # YouTube's limit, counted in UTF-16 units so an emoji counts double


def title_with_emoji(title, emotion):
    """Memelogyz's title: 'Hook 😂 | Film (Year)' (87 of his last 100 titles carry one emoji, 80 of them right
    before ' | '). The emoji follows the presenter's emotion (config title_emoji), so the title, the presenter
    and the scene agree. A title that already has an emoji keeps it, and one that would pass 100 stays as it is."""
    title = plain(title)
    table = CFG.get("title_emoji") if isinstance(CFG.get("title_emoji"), dict) else {}
    mark = table.get(emotion, table.get("default", "")) if emotion != "_note" else ""
    if not title or not mark or EMOJI.search(title):
        return title[:TITLE_MAX]
    hook, sep, rest = title.partition(" | ")
    out = f"{hook.rstrip()} {mark}{sep}{rest}" if sep else f"{title} {mark}"
    return out if len(out.encode("utf-16-le")) // 2 <= TITLE_MAX else title[:TITLE_MAX]


def wrap_left(draw, text, fnt, max_width):
    words = text.split()
    lines, line = [], []
    for w in words:
        test = " ".join(line + [w])
        if draw.textlength(test, font=fnt) <= max_width:
            line.append(w)
        else:
            if line:
                lines.append(line)
            line = [w]
    if line:
        lines.append(line)
    return lines


def rich_tokens(text, highlight):
    text = plain(text)
    highlight = plain(highlight)
    parts = []
    if highlight and highlight in text:
        before, after = text.split(highlight, 1)
        parts = [(before, False), (highlight, True), (after, False)]
    else:
        parts = [(text, False)]
    # A highlight that touches a quote mark or punctuation with no space between ('band "Not Wings."')
    # stays one word with it: split apart, they were drawn as '" Not Wings ."'.
    tokens, touching = [], False
    for chunk, bold in parts:
        for i, word in enumerate(chunk.split()):
            glued = i == 0 and touching and not chunk[:1].isspace()
            if tokens and (glued or re.fullmatch(r"[.,!?;:)\]]+", word)):
                tokens[-1] = (tokens[-1][0] + word, tokens[-1][1] or bold)
            else:
                tokens.append((word, bold))
        if chunk:
            touching = not chunk[-1].isspace()
    return tokens


def rich_lines(draw, tokens, reg_font, bold_font, max_width):
    space_w = draw.textlength(" ", font=reg_font)
    lines, line, line_w = [], [], 0.0
    for word, bold in tokens:
        fnt = bold_font if bold else reg_font
        word_w = draw.textlength(word, font=fnt)
        add = word_w if not line else space_w + word_w
        if line and line_w + add > max_width:
            lines.append((line, line_w))
            line, line_w = [], 0.0
            add = word_w
        line.append((word, bold, word_w))
        line_w += add
    if line:
        lines.append((line, line_w))
    return lines


def draw_rich_left(draw, lines, left_x, top_y, line_h, reg_font, bold_font):
    space_w = draw.textlength(" ", font=reg_font)
    for i, (line, line_w) in enumerate(lines):
        x = left_x
        for word, bold, word_w in line:
            fnt = bold_font if bold else reg_font
            draw.text((x, top_y + i * line_h), word, font=fnt, fill=BLACK)
            x += word_w + space_w


def draw_rich_center(draw, lines, center_x, top_y, line_h, reg_font, bold_font, last_extra=0):
    """Centre each line. `last_extra` is the width of something that follows the last
    line (the emoji), so the last line and its emoji are centred together.
    Returns the x where the last line ends."""
    space_w = draw.textlength(" ", font=reg_font)
    end_x = center_x
    for i, (line, line_w) in enumerate(lines):
        extra = last_extra if i == len(lines) - 1 else 0
        x = center_x - (line_w + extra) / 2
        for word, bold, word_w in line:
            fnt = bold_font if bold else reg_font
            draw.text((x, top_y + i * line_h), word, font=fnt, fill=BLACK)
            end_x = x + word_w
            x += word_w + space_w
    return end_x


_EMOJI_CACHE = {}


def emoji_image(char, text_size):
    """The emoji rendered on its own and cropped to its pixels, sized to sit on a line of
    `text_size` text. Placing a measured image avoids the emoji font's own metrics,
    which put the glyph higher than Arial's letters."""
    key = (char, text_size)
    if key not in _EMOJI_CACHE:
        size = max(12, int(round(text_size * 0.95)))
        try:
            fnt = ImageFont.truetype(F_EMOJI, size)
        except OSError:
            _EMOJI_CACHE[key] = None
            return None
        im = Image.new("RGBA", (size * 3, size * 3), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((size // 2, size // 2), char, font=fnt, embedded_color=True)
        box = im.getbbox()
        _EMOJI_CACHE[key] = im.crop(box) if box else None
    return _EMOJI_CACHE[key]


def emoji_slot(char, text_size):
    """Horizontal room an emoji needs after a line: gap + glyph width."""
    im = emoji_image(char, text_size) if char else None
    return (int(text_size * 0.24) + im.width) if im else 0


def paste_emoji(canvas, char, line_end_x, line_top_y, text_font):
    """Put the emoji after a line of text, vertically centred on the letters
    (between cap height and baseline), with a gap of about a quarter of the type size."""
    im = emoji_image(char, text_font.size) if char else None
    if im is None:
        return
    _, cap_top, _, baseline = text_font.getbbox("H")
    center_y = line_top_y + (cap_top + baseline) / 2
    x = int(round(line_end_x + text_font.size * 0.24))
    y = int(round(center_y - im.height / 2 + text_font.size * 0.04))
    canvas.alpha_composite(im, (x, y))


def avatar_circle(size=64):
    if not AVATAR.exists():
        return None
    im = Image.open(AVATAR).convert("RGBA").resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def film_reel(draw, cx, cy, r, fill=(8, 10, 12, 255), ring=(255, 212, 0, 255), holes=(255, 212, 0, 255), eyes=True):
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill, outline=ring, width=max(3, r // 16))
    for a in range(0, 360, 60):
        ang = math.radians(a - 90)
        hx = cx + math.cos(ang) * r * 0.55
        hy = cy + math.sin(ang) * r * 0.55
        hr = r * 0.14
        draw.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=(0, 0, 0, 255), outline=holes, width=max(2, r // 36))
    hr = r * 0.12
    draw.ellipse((cx - hr, cy - hr, cx + hr, cy + hr), fill=ring)
    if eyes:
        er = r * 0.12
        draw.ellipse((cx - r * 0.32 - er, cy - r * 0.12 - er, cx - r * 0.32 + er, cy - r * 0.12 + er), fill=WHITE)
        draw.ellipse((cx + r * 0.32 - er, cy - r * 0.12 - er, cx + r * 0.32 + er, cy - r * 0.12 + er), fill=WHITE)
        draw.arc((cx - r * 0.28, cy + r * 0.02, cx + r * 0.28, cy + r * 0.40), start=20, end=160, fill=WHITE, width=max(3, r // 22))


def make_background(name, out_path, glow_xy=(540, 1480)):
    """The wall behind everything. `glow_xy` is the centre of his head, where a soft
    light hits the wall behind him (config `spot`: how much brighter it gets there)."""
    bg_cfg = CFG["backgrounds"][name]
    top = np.array(bg_cfg["top"], dtype=np.float32)
    bottom = np.array(bg_cfg["bottom"], dtype=np.float32)

    yy = np.linspace(0, 1, H)[:, None, None]
    bg = top * (1 - yy) + bottom * yy
    bg = np.repeat(bg, W, axis=1)

    Y, X = np.ogrid[:H, :W]
    nx = (X - W / 2) / (W / 2)
    ny = (Y - H / 2) / (H / 2)
    vig = np.clip(1.06 - 0.24 * (nx * nx + ny * ny), 0.60, 1.0)[..., None]
    bg = bg * vig

    # Soft light on the wall behind him, in the wall's own colour. On dark walls it is a
    # strong pool, so his dark hair does not melt into the wall.
    gx, gy = glow_xy
    gr = 560
    dist = np.sqrt((X - gx) ** 2 + (Y - gy) ** 2)
    glow = np.clip(1 - dist / gr, 0, 1)[..., None] ** 2
    bg = bg * (1 + float(bg_cfg.get("spot", 0.07)) * glow)

    seed = sum(ord(c) for c in name) + 77
    rng = np.random.default_rng(seed)
    bg = np.clip(bg + rng.normal(0, 2.0, (H, W, 1)), 0, 255).astype(np.uint8)
    im = Image.fromarray(bg, "RGB").convert("RGBA")

    # subtle bokeh for depth
    bokeh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bokeh)
    for _ in range(9):
        cx = int(rng.uniform(60, W - 60))
        cy = int(rng.uniform(420, H - 120))
        r = int(rng.uniform(30, 95))
        alpha = int(rng.uniform(8, 20))
        bd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 250, 240, alpha))
    bokeh = bokeh.filter(ImageFilter.GaussianBlur(24))
    im.alpha_composite(bokeh)

    # floor shadow under the persona
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.ellipse((gx - 240, 1760, gx + 240, 1900), fill=(0, 0, 0, 64))
    shadow = shadow.filter(ImageFilter.GaussianBlur(35))
    im.alpha_composite(shadow)

    # soft lower stage so the cutout does not float between the white strip and bottom
    stage_top = int(CFG["layout"]["comment"][3]) - 30
    stage = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    st = ImageDraw.Draw(stage)
    for y in range(stage_top, H):
        t = (y - stage_top) / max(1, H - stage_top)
        st.line((0, y, W, y), fill=(0, 0, 0, int(30 * t)))
    stage = stage.filter(ImageFilter.GaussianBlur(18))
    im.alpha_composite(stage)

    im.save(out_path)


def sample_frames(clip_path, vf, times):
    """Frames of the clip at the given times, through the same crop/scale as the render
    (960x640 RGB), for placing the emoji pin and its label."""
    import io
    frames = []
    for t in times:
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(clip_path), "-vf", vf,
                            "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if r.returncode == 0 and r.stdout:
            frames.append(Image.open(io.BytesIO(r.stdout)).convert("RGB"))
    return frames


def series_of(row):
    """The series a video belongs to (config "series"), or None for the plain look."""
    key = (row.get("series") or "").strip().lower()
    return CFG.get("series", {}).get(key) if key else None


TAB_H = 60   # how far the series tab sticks up above the fact card
ORPHAN_STEP = 4   # px the card's type may shrink to avoid a one/two-word last line


def card_top(ty0, series):
    """The fact card's top edge. Its series tab sticks up above it and must stay below YouTube's top
    strip, where a phone shows its clock (the tab once sat right under it), so the card starts lower."""
    if not series:
        return ty0
    top_strip = int((CFG.get("phone_overlay", {}).get("top") or [0, 0, 0, 0])[3])
    return max(ty0, top_strip + 6 + TAB_H)


def draw_series_tab(d, series, x0, y0, x1):
    """A folder tab on top of the fact card with the series name, plus a colour rule
    along the card's top edge. Each series has its own colour, so the channel page
    reads as a few distinct shows rather than one repeated template."""
    color = tuple(series["color"]) + (255,)
    ink = tuple(series.get("text", [12, 12, 14])) + (255,)
    fnt = font(F_BOLD, 38)
    label = series["name"]
    tw = d.textlength(label, font=fnt)
    d.rounded_rectangle((x0, y0 - TAB_H, x0 + tw + 48, y0 + 12), radius=14, fill=color)
    d.rectangle((x0, y0, x1, y0 + 8), fill=color)
    d.text((x0 + 24, y0 - TAB_H + 11), label, font=fnt, fill=ink)


def make_overlay(row, out_path, comment_box=None):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    tx0, ty0, tx1, ty1 = [int(v) for v in CFG["layout"]["text_card"]]
    cx0, cy0, cx1, cy1 = [int(v) for v in (comment_box or CFG["layout"]["comment"])]

    # top card: centered, regular body with one bold highlight
    series = series_of(row)
    ty0 = card_top(ty0, series)
    d.rectangle((tx0, ty0, tx1, ty1), fill=WHITE)
    if series:
        draw_series_tab(d, series, tx0, ty0, tx1)

    card_w = tx1 - tx0
    card_h = ty1 - ty0
    side_pad = int(CFG["layout"].get("text_side_pad", 56))
    max_text_w = card_w - side_pad
    tokens = rich_tokens(row["fact"], row.get("highlight", ""))
    # Memelogyz look: the biggest type that still fills the card instead of a fixed
    # small size floating in empty margins. Walk down from the cap until the wrapped
    # text fits both the width and the card height.
    size = None
    fallback = None
    max_size = int(CFG["layout"].get("text_max_size", 72))
    line_ratio = float(CFG["layout"].get("text_line_height", 1.14))
    v_pad = int(CFG["layout"].get("text_vertical_pad", 24))
    top_emoji = plain(row.get("top_emoji", ""))
    if top_emoji and not CFG.get("card_emoji_with_pin", False) and any(
            c.get("emoji") for c in callouts.parse(row.get("callouts"))):
        top_emoji = ""  # the reaction moves into the clip (emoji pin), so the screen keeps 3 emojis
    for candidate in range(max_size, 41, -2):
        reg_font = font(F_REG, candidate)
        bold_font = font(F_BOLD, candidate)
        lines = rich_lines(d, tokens, reg_font, bold_font, max_text_w)
        line_h = int(candidate * line_ratio)
        # The emoji is part of the last line, so that line plus emoji must fit the width.
        last_fits = lines[-1][1] + emoji_slot(top_emoji, candidate) <= max_text_w
        if len(lines) <= 7 and len(lines) * line_h <= card_h - v_pad and last_fits:
            if fallback is None:
                fallback = (candidate, reg_font, bold_font, lines, line_h)
            # A one/two-word last line reads as an accident, not a layout. Try a touch
            # smaller (at most ORPHAN_STEP px) so the card fills with full lines instead; never
            # more: big type wins. Unbounded, it once shrank a 22-word card from 66 to 54 px,
            # the size of a 38-word card, while Memelogyz's cards read at about 70 px.
            if len(lines) > 1 and len(lines[-1][0]) <= 2:
                if candidate > fallback[0] - ORPHAN_STEP:
                    continue
                break
            size = candidate
            break
    if size is None:
        if fallback is None:
            raise ValueError(f"{row['id']}: fact does not fit the card even at 42px; shorten it")
        size, reg_font, bold_font, lines, line_h = fallback

    text_y = ty0 + (card_h - len(lines) * line_h) / 2
    last_end = draw_rich_center(d, lines, (tx0 + tx1) / 2, text_y, line_h, reg_font, bold_font,
                                last_extra=emoji_slot(top_emoji, size))
    if top_emoji:
        last_font = bold_font if lines[-1][0][-1][1] else reg_font
        paste_emoji(ov, top_emoji, last_end, text_y + (len(lines) - 1) * line_h, last_font)

    hl = plain(row.get("highlight", ""))
    if hl and hl.lower() not in (row.get("title") or "").lower():
        print(f"  NOTE: {row['id']} title does not contain the highlighted phrase: {hl}")

    # bottom comment strip: avatar, name, handle, then the takeaway
    d.rectangle((cx0, cy0, cx1, cy1), fill=WHITE)
    d.line((cx0, cy0, cx1, cy0), fill=(232, 232, 232, 255), width=2)

    av_size = 76
    av = avatar_circle(av_size)
    av_x, av_y = cx0 + 28, cy0 + 18
    if av is not None:
        ov.paste(av, (av_x, av_y), av)
        d.ellipse((av_x, av_y, av_x + av_size - 1, av_y + av_size - 1), outline=(224, 224, 224, 255), width=2)
    else:
        film_reel(d, av_x + av_size // 2, av_y + av_size // 2, av_size // 2 - 2, eyes=True)

    name_x = av_x + av_size + 22
    name_fnt = font(F_BOLD, 34)
    if d.textlength(CFG["channel"]["name"], font=name_fnt) > 600:
        name_fnt = font(F_BOLD, 30)
    d.text((name_x, cy0 + 16), CFG["channel"]["name"], font=name_fnt, fill=BLACK)
    d.text((name_x, cy0 + 58), CFG["channel"]["handle"], font=font(F_REG, 24), fill=GRAY)

    # Bottom takeaway gets the same auto-fit treatment as the top card: biggest type
    # that fits the strip, and the emoji sized to match and kept inside the card. The
    # line budget comes from the strip height, so a narrower strip (persona beside it)
    # wraps to more lines instead of shrinking the type.
    comment = plain(row.get("comment", "")).rstrip(" ,.;:") + "."
    comment_w = (cx1 - cx0) - 40                      # 22 px left, 18 px right: the whole white box
    emoji = plain(row.get("comment_emoji", ""))
    start_y = cy0 + 100
    avail_h = (cy1 - 10) - start_y
    comment_fnt, max_lines = None, 3
    for cs in range(40, 21, -2):
        fnt = font(F_REG, cs)
        lines_allowed = max(1, avail_h // int(cs * 1.2))
        # Reserve the trailing emoji's width so it always fits at the end of the last line.
        if len(wrap_left(d, comment, fnt, comment_w - emoji_slot(emoji, cs))) <= lines_allowed:
            comment_fnt, max_lines = fnt, lines_allowed
            break
    if comment_fnt is None:
        comment_fnt = font(F_REG, 22)
        max_lines = max(1, avail_h // int(22 * 1.2))
    csize = comment_fnt.size
    line_h = int(csize * 1.2)
    wrap_w = comment_w - emoji_slot(emoji, csize)
    comment_lines = wrap_left(d, comment, comment_fnt, wrap_w)
    while len(comment_lines) > max_lines and len(comment) > 24:
        comment = comment.rsplit(" ", 1)[0].rstrip(" ,.;:")
        comment_lines = wrap_left(d, comment, comment_fnt, wrap_w)
    for i, words in enumerate(comment_lines):
        d.text((cx0 + 22, start_y + i * line_h), " ".join(words), font=comment_fnt, fill=BLACK)
    if emoji and comment_lines:
        last_w = d.textlength(" ".join(comment_lines[-1]), font=comment_fnt)
        paste_emoji(ov, emoji, cx0 + 22 + last_w, start_y + (len(comment_lines) - 1) * line_h, comment_fnt)

    ov.save(out_path)
    return len(lines)


def load_cutout_meta(emote):
    path = CUTOUT_DIR / f"{emote}.json"
    if not path.exists() or not (CUTOUT_DIR / f"{emote}.mkv").exists():
        return None
    meta = json.loads(path.read_text(encoding="utf-8"))
    return None if meta.get("partial") else meta


def available_emotes():
    """Emotes with a finished cutout from persona_cutout.py, minus the retired takes (config retired_emotes:
    laughing_3 was on too many videos and the owner was fed up with it)."""
    if not CUTOUT_DIR.exists():
        return []
    retired = set(CFG.get("retired_emotes") or [])
    return sorted(p.stem for p in CUTOUT_DIR.glob("*.json") if p.stem not in retired and load_cutout_meta(p.stem))


def emote_family(name):
    """Reactions that read the same on a phone: every laugh is one family (laughing, its takes, nervous_laugh)."""
    base = emote_base(name or "")
    for family, members in (CFG.get("emote_families") or {}).items():
        if base in members:
            return family
    return base


def persona_face(emote, available):
    """Face box used for placement. A clip where no face was found borrows one from
    another clip; the Flow clips share one camera setup, so the box is close."""
    meta = load_cutout_meta(emote)
    if meta and meta.get("face"):
        return meta
    for other in ["neutral"] + list(available):
        donor = load_cutout_meta(other)
        if donor and donor.get("face"):
            print(f"  NOTE: no face found in the '{emote}' clip; placing it with the '{other}' face box")
            return {**meta, "face": donor["face"]}
    raise ValueError(f"No face box in any persona cutout; re-run persona_cutout.py ({emote})")


def emote_base(name):
    """'laughing_2' -> 'laughing'. Extra takes of an emote are named <emote>_2, _3, ..."""
    return re.sub(r"_\d+$", "", name)


def resolve_emote(row, available, last_emotes, next_emotes=()):
    """Pick the presenter clip for a row: the reaction that fits the scene, then one
    of its takes (so the same reaction does not look identical video after video).
    `next_emotes`: the videos that publish right after this one (videos are made out of order)."""
    explicit = (row.get("emote") or "").strip()
    bases = {}
    for name in available:
        bases.setdefault(emote_base(name), []).append(name)
    if explicit and explicit.lower() != "auto":
        if explicit in available:
            return explicit
        if explicit not in bases:
            raise ValueError(f"{row['id']}: emote '{explicit}' not found in {CUTOUT_DIR}")
        base = explicit
    else:
        # The scene decides: the row's `emotion`, or, when it is empty/"auto", the mood
        # read from the row's own text and emojis (mood.py).
        emotion, detected = mood.emotion_for(row)
        if detected:
            print(f"  scene mood {row['id']}: {detected[0]} -> {emotion} "
                  f"({', '.join(detected[2][:4]) or 'no strong cues'})")
        # emotion_map lists emotes in order of preference for that scene, e.g. a scary
        # scene: ["shocked", "surprise", "neutral"]. The first one that has a clip wins,
        # so a missing emote falls back to one that cannot clash with the scene.
        prefs = CFG["emotion_map"].get(emotion) or CFG["emotion_map"].get("neutral") or ["neutral"]
        prefs = [prefs] if isinstance(prefs, str) else list(prefs)
        # Variety: a reaction family seen in the last few videos is skipped for the next one that fits the
        # scene (12 of 20 queued videos laughed, 6 of them the same laugh).
        spacing = int(CFG.get("emote_spacing", 3))
        recent = {emote_family(e) for e in list(last_emotes or [])[-spacing:] + list(next_emotes or [])[:spacing - 1]}
        have = [e for e in prefs if e in bases]
        base = next((e for e in have if emote_family(e) not in recent), None) or             next((e for e in have if emote_family(e) != emote_family((last_emotes or [""])[-1])), None) or             next(iter(have), None)
        if base is None:
            base = "neutral" if "neutral" in bases else next(iter(bases), None)
            if base is None:
                raise ValueError(f"No persona cutouts found in {CUTOUT_DIR}; run persona_cutout.py")
        if base != prefs[0]:
            print(f"  NOTE: {row['id']} wants emote '{prefs[0]}' (no clip yet); using '{base}'")
    takes = sorted(bases[base])
    pick = takes[stable_int(f"take:{row['id']}") % len(takes)]
    if last_emotes and pick == last_emotes[-1] and len(takes) > 1:
        pick = takes[(takes.index(pick) + 1) % len(takes)]
    if last_emotes and pick == last_emotes[-1]:
        print(f"  WARNING: {row['id']} repeats emote '{pick}' from the previous video")
    return pick


def wall_choices(value):
    """The walls a setting stands for: a family name ("bright", "calm", "moody" in
    config background_families), a single wall name, or a list of wall names."""
    families = CFG.get("background_families", {})
    if isinstance(value, list):
        names = value
    elif value in families:
        names = families[value]
    else:
        names = [value]
    missing = [n for n in names if n not in CFG["backgrounds"]]
    if missing or not names:
        raise ValueError(f"background(s) not in config backgrounds: {', '.join(missing) or value}")
    return list(names)


def resolve_background(row, last_backgrounds):
    """Wall for a video. The scene's mood picks a family of walls (feel-good scenes get
    a bright wall, twists a calm one, tense or sad scenes a moody one); inside the family
    each video gets its own wall, never the same as either of the last two videos.
    A wall named in the row's `background` column is used as is."""
    explicit = (row.get("background") or "").strip().lower()
    if explicit and explicit != "auto":
        if explicit in CFG["backgrounds"]:
            if last_backgrounds and explicit == last_backgrounds[-1]:
                print(f"  NOTE: {row['id']} repeats background '{explicit}' (set in content.csv)")
            return explicit
        if explicit not in CFG.get("background_families", {}):
            raise ValueError(f"{row['id']}: background '{explicit}' is not a wall or family in config")
        choices = wall_choices(explicit)
    else:
        emotion, _ = mood.emotion_for(row)
        table = CFG["emotion_background"]
        choices = wall_choices(table.get(emotion) or table.get("neutral") or "calm")
    start = stable_int(f"wall:{row['id']}") % len(choices)
    ordered = choices[start:] + choices[:start]
    recent = last_backgrounds[-2:]
    fresh = [b for b in ordered if b not in recent] or [b for b in ordered if b != recent[-1]] or ordered
    if fresh[0] == (recent[-1] if recent else None):
        print(f"  NOTE: {row['id']} repeats background '{fresh[0]}' (its family has no other wall)")
    return fresh[0]


def has_audio(path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True
    )
    return bool(p.stdout.strip())


def media_duration(path):
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True
    )
    return float(p.stdout.strip())


def get_preset(name=None):
    name = name or DEFAULT_PRESET
    if name not in PRESETS:
        raise ValueError(f"Unknown persona preset '{name}'. Choose from: {', '.join(PRESETS)}")
    return name, PRESETS[name]


def persona_geometry(meta, preset):
    """Scale and top-left position of the cutout for a preset.

    `face_w` sets the zoom (face box width in px). `center_x` is where the face is
    centred. Height: `face_bottom` puts the bottom of the face box on that line, or
    `crown_top` puts the top of his head there. Anything above the comment strip's
    bottom edge ends up under the strip, because the cards are drawn afterwards.
    """
    face = meta["face"]
    s = float(preset["face_w"]) / face["w"]
    px = int(round(float(preset.get("center_x", W / 2)) - (face["x"] + face["w"] / 2) * s))
    if "crown_top" in preset:
        crown = meta.get("crown_y") if meta.get("crown_y") is not None else face["y"] - 0.3 * face["h"]
        py = int(round(float(preset["crown_top"]) - crown * s))
    else:
        py = int(round(float(preset["face_bottom"]) - (face["y"] + face["h"]) * s))
    # Source rows below this never reach the frame, so the track can skip them.
    rows = min(int(meta["height"]), int(math.ceil((H - py) / s)) + 8)
    return s, px, py, rows


OUTFITS = CFG.get("outfits", {})
OUTFIT_BASE = CFG.get("outfit_base_color", [52, 52, 54])  # the charcoal sweatshirt in the clips


def _lab(rgb):
    """sRGB (0-255) -> CIE Lab, for judging how far apart two colours look."""
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124, 0.2126, 0.0193], [0.3576, 0.7152, 0.1192], [0.1805, 0.0722, 0.9505]])
    xyz = xyz / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def outfit_contrast(name, background):
    """Colour distance (CIE76) between an outfit and the background behind his shoulders."""
    bg = CFG["backgrounds"][background]
    t = 0.86  # shoulder height in the frame
    behind = np.array(bg["top"], np.float64) * (1 - t) + np.array(bg["bottom"], np.float64) * t
    color = OUTFITS[name].get("color") or OUTFIT_BASE
    return float(np.linalg.norm(_lab(color) - _lab(behind)))


def resolve_outfit(row, background):
    """Outfit for a video: the row's `outfit` if set, else the outfit of its publish day
    (a creator films a day's videos in one set of clothes). If that colour would
    disappear into this video's background, the day's next outfit is used."""
    if not OUTFITS:
        return None
    explicit = (row.get("outfit") or "").strip().lower()
    if explicit and explicit != "auto":
        if explicit not in OUTFITS:
            raise ValueError(f"{row['id']}: outfit '{explicit}' not in config outfits")
        return explicit
    # A fixed wardrobe order, worn one outfit per day in rotation, so neighbouring days
    # never match and every colour comes round once per cycle.
    order = sorted(OUTFITS)
    random.Random(stable_int("wardrobe")).shuffle(order)
    try:
        day = datetime.strptime(row.get("date", ""), "%Y-%m-%d").date().toordinal()
    except ValueError:
        day = stable_int(row["id"])
    names = order[day % len(order):] + order[:day % len(order)]
    need = float(CFG.get("outfit_min_contrast", 25))
    for name in names:
        if outfit_contrast(name, background) >= need:
            return name
    return max(names, key=lambda n: outfit_contrast(n, background))


def _box(a, radius):
    """Mean of a 0-1 map over a square of the given radius."""
    return np.asarray(Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8)).filter(
        ImageFilter.BoxBlur(radius)), np.float32) / 255.0


def _sweater_mask(rgba, meta):
    """Where the charcoal sweatshirt is: neutral (low saturation), dark, below the face.
    Skin, beard and hair fail the colour or position test.

    Two kinds of sweatshirt pixel fail a plain saturation test; on light outfits they
    showed as charcoal blotches (found 2026-11-13):
    - the deepest folds, where the video's colour noise makes near-black pixels look
      saturated (blocks of about 22,17,17). They count when they are near-black with
      little colour, both alone and averaged over their neighbourhood, growing out from
      sweatshirt. Near the chin the limit is strict, since a beard is dark brown.
    - a dark rim next to his hands, tinted by skin colour bleeding into it. It counts
      when it borders sweatshirt, except around the chin, where the beard is.
    The cutout's alpha is not applied, so the sweatshirt's outline is recoloured too
    (applying it left a thin charcoal line around his shoulders on light walls)."""
    k = meta["height"] / 1280
    face = meta["face"]
    out = np.zeros(rgba.shape[:2], np.float32)
    # Nothing above the chin is recoloured; skip those rows (keep a margin for the blurs).
    top = max(0, int(face["y"] + face["h"] * 1.05 - 40 * k))
    part = rgba[top:]
    rgb = part[..., :3].astype(np.float32) / 255.0
    solid = (part[..., 3] > 127).astype(np.float32)
    mx, mn = rgb.max(axis=2), rgb.min(axis=2)
    chroma = mx - mn
    sat = np.where(mx > 1e-3, chroma / np.maximum(mx, 1e-3), 0.0)
    base = np.clip((0.24 - sat) / 0.08, 0, 1)
    dark = np.clip((0.30 - mx) / 0.08, 0, 1)
    local = np.stack([_box(rgb[..., c], 6 * k) for c in range(3)], axis=2)
    local_chroma = local.max(axis=2) - local.min(axis=2)
    noise = dark * np.clip((0.065 - chroma) / 0.025, 0, 1) * np.clip((0.05 - local_chroma) / 0.02, 0, 1)
    bleed = dark * np.clip((0.17 - chroma) / 0.04, 0, 1)
    ys = np.arange(top, rgba.shape[0], dtype=np.float32)[:, None]
    xs = np.arange(rgba.shape[1], dtype=np.float32)[None, :]
    # Rows above face bottom + 5% are never recoloured (below); this zone covers where
    # the beard can reach when he lowers his head.
    chin = (((xs - face["x"] - face["w"] / 2) / (0.30 * face["w"])) ** 2
            + ((ys - face["y"] - face["h"] * 1.05) / (0.15 * face["h"])) ** 2)
    off_chin = np.sqrt(np.clip(chin - 1, 0, 1))
    # Away from the chin a dark patch of sweatshirt may be slightly warm (the video's
    # shadows are). Near the chin only the strict test applies, because the beard is
    # that colour; skin creases fail anyway, since skin around them colours their
    # neighbourhood.
    warm_shadow = dark * np.clip((0.10 - chroma) / 0.03, 0, 1) * np.clip((0.10 - local_chroma) / 0.03, 0, 1)
    # Near-black gaps where an arm meets the chest pick up the skin's tint but are far
    # darker than any lit skin.
    deep = np.clip((0.16 - mx) / 0.04, 0, 1)
    noise = np.maximum(noise, np.maximum(warm_shadow, deep) * off_chin)
    m = np.maximum(base, bleed * np.clip((_box(base * solid, 5 * k) - 0.30) / 0.25, 0, 1) * off_chin)
    for _ in range(4):
        m = np.maximum(m, noise * np.clip((_box(m * solid, 10 * k) - 0.15) / 0.25, 0, 1))
    m *= np.clip((0.46 - mx) / 0.10, 0, 1)
    m *= np.clip((ys - (face["y"] + face["h"] * 1.05)) / (0.03 * meta["height"]), 0, 1)
    out[top:] = m
    soft = Image.fromarray((out * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2 * k))
    return np.asarray(soft, np.float32) / 255.0


def _recolor(rgba, color, contrast, ref_y, meta):
    """Repaint the sweatshirt in `color`, keeping its folds and texture."""
    m = _sweater_mask(rgba, meta)[..., None]
    rgb = rgba[..., :3].astype(np.float32)
    y = rgb @ np.array([0.299, 0.587, 0.114], np.float32)
    tint = np.array(color, np.float32)[None, None, :] * (1 + contrast * (y / ref_y - 1))[..., None]
    out = rgba.copy()
    out[..., :3] = (rgb * (1 - m) + np.clip(tint, 0, 255) * m).round().astype(np.uint8)
    return out


def build_persona_track(emote, meta, duration, key, out_path, rows, outfit=None):
    """The presenter for one video, played the way the Flow clip was made: from its
    first frame, at its own speed, every frame a real frame.

    No frame is ever blended with another. Cross-fades between different poses showed
    as a ghosted double face (rejected 2026-11-12), and speed-ups looked unnatural.
    If a video runs longer than the clip, the clip plays on backwards from its last
    frame (then forwards again), so motion stays continuous with no cut and no ghost.
    `persona_motion.speed` stays at 1.0; it exists only for experiments.
    """
    w = int(meta["width"])
    src_fps = float(meta.get("fps", 24))
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(CUTOUT_DIR / f"{emote}.mkv"), "-vf", f"crop={w}:{rows}:0:0",
         "-f", "rawvideo", "-pix_fmt", "rgba", "-"], capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, rows, w, 4)
    n = len(frames)
    # Some clips end in a way that does not suit their emotion (the sad clip breaks into
    # a grin at ~4.6s). `emote_play_until` stops such a clip early; it then plays back
    # and forth inside that part, so there is still no cut.
    until = CFG.get("emote_play_until", {})
    limit = until.get(emote, until.get(emote_base(emote)))
    if limit:
        n = min(n, max(2, int(round(float(limit) * src_fps))))
    bounce = max(1, 2 * (n - 1))

    # Outfit: repaint the sweatshirt. The texture reference (median sweatshirt
    # brightness) is measured once per clip so the colour does not pulse frame to frame.
    spec = OUTFITS.get(outfit) if outfit else None
    color = spec.get("color") if spec else None
    cache = {}
    if color:
        m0 = _sweater_mask(frames[0], meta)
        y0 = frames[0][..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
        on = (m0 > 0.8) & (frames[0][..., 3] > 230)
        ref_y = float(np.median(y0[on])) if on.any() else 45.0

    def frame_at(i):
        k = i % bounce
        k = k if k < n else bounce - k
        if not color:
            return frames[k]
        if k not in cache:
            cache[k] = _recolor(frames[k], color, float(spec.get("contrast", 0.85)), ref_y, meta)
        return cache[k]

    speed = float(MOTION.get("speed", 1.0))
    total = int(math.ceil(duration * FPS))
    tmp = Path(out_path).with_suffix(".tmp.mkv")
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{rows}",
         "-r", str(FPS), "-i", "-", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra", str(tmp)],
        stdin=subprocess.PIPE)
    for j in range(total):
        # Same frame choice ffmpeg makes when it shows a 24fps clip at 30fps.
        enc.stdin.write(np.ascontiguousarray(frame_at(int(j / FPS * speed * src_fps + 1e-6))).tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed while writing the persona track for {key}")
    Path(tmp).replace(out_path)
    return speed


def persona_filter(meta, preset, bg_label, out_label, rows):
    """Scale and place the per-video persona track (see persona_geometry)."""
    s, px, py, _ = persona_geometry(meta, preset)
    pw = int(round(meta["width"] * s / 2)) * 2
    ph = int(round(rows * s / 2)) * 2
    sh = CFG["layout"]["persona"].get("shadow", {})
    opacity = float(sh.get("opacity", 0))
    chain = f"[1:v]format=rgba,scale={pw}:{ph}:flags=lanczos"
    # Light sharpening after the downscale: the Flow clips are soft 720p footage.
    # Applied to luma only (in yuva444p), so colours and the alpha edge are untouched.
    sharpen = float(CFG["layout"]["persona"].get("sharpen", 0))
    if sharpen > 0:
        chain += f",format=yuva444p,unsharp=5:5:{sharpen}:5:5:0,format=rgba"
    if opacity <= 0:
        return f"{chain}[emote];[{bg_label}][emote]overlay={px}:{py}:format=rgb[{out_label}];"
    # Soft shadow on the wall behind him, offset away from the key light (upper left).
    dx, dy, blur = int(sh.get("dx", 14)), int(sh.get("dy", 10)), float(sh.get("blur", 22))
    return (
        f"{chain},split[emote][shadow_src];"
        f"[shadow_src]colorchannelmixer=rr=0:gg=0:bb=0:aa={opacity},gblur=sigma={blur}[shadow];"
        f"[{bg_label}][shadow]overlay={px + dx}:{py + dy}:format=rgb[with_shadow];"
        f"[with_shadow][emote]overlay={px}:{py}:format=rgb[{out_label}];"
    )


def cta_for_video(row, duration, prev_caption=None):
    """Subscribe-button settings for one video, so it is not the same every time:
    the caption (row `cta_caption` if written, else one from the `captions` pool, never
    the previous video's), the caption emoji, and when the tap happens. A button that pops in
    (`appear_at`) is tapped once and stays SUBSCRIBED to the end; one shown from the start
    finishes every tap cycle before the end, so its last frame matches the first."""
    base = dict(CFG.get("subscribe_cta", {}))
    pool = base.pop("captions", None) or [base.get("caption", "")]
    emojis = base.pop("caption_emojis", None) or [base.get("caption_emoji", "")]
    rng = random.Random(stable_int(f"cta:{row['id']}"))
    caption = plain(row.get("cta_caption", ""))
    if not caption and any(pool):
        i = rng.randrange(len(pool))
        if pool[i] == prev_caption and len(pool) > 1:
            i = (i + 1) % len(pool)
        caption = pool[i]
    emoji = plain(row.get("cta_emoji", "")) or emojis[rng.randrange(len(emojis))]
    # The tap's little celebration: a style that rotates per video (never the previous video's,
    # which arrives here as prev_caption when there is no caption) and emojis from the video itself.
    cel = dict(base.pop("celebrate", {}) or {})
    styles = [s for s in cel.get("styles", []) if s]
    if styles:
        style = styles[stable_int(f"celebrate:{row['id']}") % len(styles)]
        if style == prev_caption and len(styles) > 1:
            style = styles[(styles.index(style) + 1) % len(styles)]
        own = [c.get("emoji") for c in callouts.parse(row.get("callouts")) if c.get("emoji")]
        own += [plain(row.get("comment_emoji", ""))]
        picks = list(dict.fromkeys(e for e in own + list(cel.get("extras", [])) if e))
        base["celebrate"] = {"style": style, "emojis": picks or ["🍿"], "count": int(cel.get("count", 9)),
                             "size": int(cel.get("size", 34)), "seconds": float(cel.get("seconds", 1.4)),
                             "seed": stable_int(f"celebrate-seed:{row['id']}") % 100000}
    hold = min(2.4, max(1.4, duration * 0.3))
    cycle = 0.55 + hold + 0.8
    # `appear_at`: the button pops in after the hook (the owner's call 2026-11-18, 3 s): the first second decides
    # stay-or-swipe and Memelogyz shows no button at all. Its first tap waits for the pop and the shine.
    appear = float(base.pop("appear_at", 0) or 0)
    base.pop("appear_note", None)
    first = appear + 1.2 if appear else min(2.6, max(1.2, duration * 0.32))
    taps, t = [], first + rng.uniform(-0.3, 0.3)
    if appear:
        # One tap, then SUBSCRIBED holds to the end: a button that turns back into SUBSCRIBE mid-video reads as the
        # channel unsubscribing itself (the final look refused 16_captain twice for it, 2026-11-18). The replay
        # starts without the button anyway, so there is no seamless loop to keep.
        if t + 0.85 <= duration - 0.2:
            taps, hold = [round(t, 2)], duration
    else:
        while t + cycle <= duration - 0.2:
            taps.append(round(t, 2))
            t += 5.2 + rng.uniform(-0.4, 0.4)
    base.update(caption=caption, caption_emoji=emoji, taps=taps, hold=round(hold, 2),
                duration=round(duration, 3), intro="pop" if appear else "none", start=appear)
    return base


def styled_pins(row):
    """The video's pins with the look they render with (series colours, label style): the clip check draws
    them the same way."""
    series = series_of(row)
    calls = callouts.parse(row.get("callouts"))
    for c in calls:
        if series:
            c.setdefault("color", series["color"])
            c.setdefault("ink", series.get("text", [12, 12, 14]))
        c.setdefault("label_look", CFG.get("pin_label_look", "glass"))
    return calls


def render(row, emote, background, available, preset_name=None, out_dir=None, stem=None, prev_caption=None):
    """Render one Short. `preset_name` picks a persona layout from config
    "persona_presets" (default: layout.persona.preset); `out_dir`/`stem` let previews
    render elsewhere without touching the real outputs."""
    from pipeline import look_of
    if look_of(row) == "full":
        return render_full(row, out_dir=out_dir, stem=stem)
    preset_name, preset = get_preset(preset_name)
    out_dir = Path(out_dir) if out_dir else OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or row["id"]
    clip_path = resolve_path(row["clip_path"])
    if not clip_path.exists():
        raise FileNotFoundError(f"{row['id']}: clip not found: {clip_path}")
    clip_filter = (row.get("clip_crop") or "").strip()
    if not clip_filter or clip_filter.lower() in {"none", "null"}:
        clip_filter = "scale=960:640,setsar=1"
    elif "scale=" not in clip_filter:
        raise ValueError(f"{row['id']}: clip_crop must be none or contain scale=")

    meta = persona_face(emote, available)
    calls = styled_pins(row)
    if any(c.get("emoji") for c in calls):
        # keep the pin off faces and put its label in the calmest corner of the shot
        callouts.place(calls, lambda times: sample_frames(clip_path, clip_filter, times),
                       blocked=safe_zones.clip_blocked(CFG))
    if calls:
        clip_filter += callouts.zoom_filter(calls, FPS)

    clip_dur = media_duration(clip_path)
    row_dur = float(row.get("duration") or DURATION)
    target = min(row_dur, clip_dur, DURATION_MAX)
    if target < 2.5:
        print(f"  WARNING: {row['id']} clip is only {target:.2f}s", flush=True)

    bg_path = out_dir / f"{stem}_bg.png"
    ov_path = out_dir / f"{stem}_overlay.png"
    mp4_path = out_dir / f"{stem}.mp4"
    jpg_path = out_dir / f"{stem}.jpg"

    # Where his head lands, so the light on the wall sits right behind him.
    s, px, py, rows = persona_geometry(meta, preset)
    face = meta["face"]
    head = (px + (face["x"] + face["w"] / 2) * s, py + (face["y"] + face["h"] / 2) * s)
    make_background(background, bg_path, head)
    n_lines = make_overlay(row, ov_path, preset.get("comment"))

    cx = int(CFG["layout"]["clip"][0])
    cy = int(CFG["layout"]["clip"][1])

    # The presenter track for this video: natural speed, seamless replay.
    track_path = out_dir / f"{stem}_persona.mkv"
    outfit = resolve_outfit(row, background)
    speed = build_persona_track(emote, meta, target, row["id"], track_path, rows, outfit)

    # Order matters: background, presenter, movie clip, then the cards on top, so the
    # comment strip covers the top of his head; the subscribe button goes last.
    filt = (
        persona_filter(meta, preset, "0:v", "base1", rows)
        + f"[2:v]setpts=PTS-STARTPTS,{clip_filter}[clip];"   # a cut whose picture starts a frame late (13_kiss:
        # 0.033 s) left the video's first frame with no clip at all, the frame a player shows before it plays
        f"[base1][clip]overlay={cx}:{cy}[base2];"
    )
    extra_inputs = []
    next_input = 4
    if calls:
        # The callout layer sits on the clip, under the cards, and stays inside the clip box.
        call_path = callouts.build(calls, target + 0.5, FPS)
        extra_inputs += ["-i", str(call_path)]
        filt = filt.replace("[base2];", f"[base2pre];[base2pre][{next_input}:v]overlay={cx}:{cy}[base2];")
        next_input += 1
    cta_caption = None
    if preset.get("subscribe"):
        cta = cta_for_video(row, target, prev_caption)
        cta_caption = cta["caption"] or (cta.get("celebrate") or {}).get("style")
        cta_path = subscribe_cta.build(cta, target + 0.5, FPS)
        sx, sy = preset.get("subscribe_xy", [cta.get("x", 70), cta.get("y", 1505)])
        extra_inputs += ["-i", str(cta_path)]
        filt += (
            f"[base2][3:v]overlay=0:0[base3];"
            f"[base3][{next_input}:v]overlay={int(sx)}:{int(sy)}:format=auto,format=yuv420p[out]"
        )
        next_input += 1
    else:
        filt += f"[base2][3:v]overlay=0:0,format=yuv420p[out]"

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-loop", "1", "-i", str(bg_path),
        "-i", str(track_path),
        "-i", str(clip_path),
        "-loop", "1", "-i", str(ov_path),
        *extra_inputs,
        "-filter_complex", filt,
        "-map", "[out]",
    ]

    clip_audio = has_audio(clip_path)
    # Level every video to the same loudness. YouTube turns loud videos down but never
    # turns quiet ones up, and the raw clips came out near -37 LUFS: barely audible.
    # The film's own sound is the soundtrack: no bed or whoosh (the user's call, 2026-11-13).
    lufs = CFG["video"].get("loudness_lufs", -16)
    loud = f",loudnorm=I={lufs}:TP=-1.5:LRA=11" if lufs else ""
    if clip_audio:
        cmd += ["-map", "2:a?", "-af", f"volume={CFG['video']['clip_audio_volume']}{loud}"]

    # Encode quality: YouTube re-encodes every upload, so feed it a high-quality master.
    # CRF 20 at "medium" gave only 2-3 Mbps and smeared the moving presenter.
    enc = CFG.get("encode", {})
    cmd += [
        "-t", str(target), "-r", str(FPS),
        "-c:v", "libx264", "-preset", str(enc.get("preset", "slow")), "-crf", str(enc.get("crf", 16)),
        "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
    ]
    if enc.get("tune"):
        cmd += ["-tune", str(enc["tune"])]
    if clip_audio:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    cmd += ["-shortest", str(mp4_path)]

    print(f"  rendering {stem} | layout={preset_name} | emote={emote} | outfit={outfit} | background={background} | "
          f"lines={n_lines} | {target:.2f}s" + (f" | cta='{cta_caption}'" if cta_caption else ""), flush=True)
    subprocess.run(cmd, check=True)
    track_path.unlink(missing_ok=True)
    if clip_audio and lufs and CFG["video"].get("loudness_second_pass"):
        level_audio(mp4_path, float(lufs))

    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-ss", str(min(2.0, target / 2)), "-i", str(mp4_path), "-frames:v", "1", str(jpg_path)
    ], check=True)

    dur = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4_path)],
        capture_output=True, text=True, check=True
    ).stdout.strip())
    size_mb = mp4_path.stat().st_size / (1024 * 1024)
    if dur < target - 0.15:
        raise ValueError(f"{row['id']}: render is only {dur:.2f}s, expected {target:.2f}s")
    flat = clip_box_flat(mp4_path)
    if flat:
        raise ValueError(f"{row['id']}: {flat}")
    return {
        "id": row["id"],
        "mp4": mp4_path,
        "jpg": jpg_path,
        "emote": emote,
        "background": background,
        "layout": preset_name,
        "cta_caption": cta_caption,
        "outfit": outfit,
        "duration": dur,
        "size_mb": size_mb,
        "lines": n_lines,
    }


# ---------------------------------------------------------------- the full-screen look (owner's test, 2026-11-19)

FULL_W, FULL_H = 1080, 1920
HOOK_BOTTOM = 1500             # the hook ends above YouTube's title and channel line (phone_overlay.bottom_text)
                               # (at the top it covered heads in medium shots: Just Go With It, 2026-11-19)
HOOK_MAX_W = 960
YELLOW = (255, 212, 0, 255)


def hook_lines(draw, words, max_w=HOOK_MAX_W, sizes=range(92, 62, -4), max_lines=3):
    """The hook wrapped centre-ready: (font, [line, ...]) at the biggest size that fits in max_lines."""
    for size in sizes:
        fnt = font(F_BOLD, size)
        lines, cur = [], ""
        for w in words.split():
            test = f"{cur} {w}".strip()
            if draw.textlength(test, font=fnt) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) <= max_lines:
            return fnt, lines
    return fnt, lines


def make_hook_overlay(row, out_path):
    """A transparent 1080x1920 layer: the hook in big white letters with a black edge (words in capitals in
    yellow, as the title stresses them) in the lower third, over a soft dark fade so it reads on any shot."""
    import fullframe
    words, emoji = fullframe.hook_text(row.get("title") or row.get("fact") or "")
    canvas = Image.new("RGBA", (FULL_W, FULL_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    fnt, lines = hook_lines(d, words)
    line_h = int(fnt.size * 1.18)
    top = HOOK_BOTTOM - line_h * len(lines)
    fade_top = max(0, top - 220)
    span = FULL_H - fade_top
    fade = Image.new("L", (1, span))
    for y in range(span):
        fade.putpixel((0, y), int(170 * min(1.0, y / 260) ** 1.3))
    shade = Image.new("RGBA", (FULL_W, span), (0, 0, 0, 255))
    shade.putalpha(fade.resize((FULL_W, span)))
    canvas.alpha_composite(shade, (0, fade_top))
    d = ImageDraw.Draw(canvas)
    stroke = max(5, fnt.size // 12)
    for i, line in enumerate(lines):
        y = top + i * line_h
        width = d.textlength(line, font=fnt) + (emoji_slot(emoji[:1], fnt.size) if i == len(lines) - 1 else 0)
        x = (FULL_W - width) / 2
        for word in line.split(" "):
            loud = len(re.sub(r"[^A-Za-z]", "", word)) >= 2 and word.upper() == word
            d.text((x, y), word, font=fnt, fill=YELLOW if loud else (255, 255, 255, 255),
                   stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
            x += d.textlength(word + " ", font=fnt)
        if i == len(lines) - 1 and emoji:
            paste_emoji(canvas, emoji[:1], x - d.textlength(" ", font=fnt), y, fnt)
    canvas.save(out_path)
    return len(lines)


def frame_flat(mp4_path, times=(0.0, 0.5)):
    """The full-screen render must show the clip from its first frame, as the clip box must in the classic look."""
    for t in times:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(mp4_path), "-frames:v", "1",
                              "-vf", "crop=1080:1200:0:600,scale=240:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True).stdout
        if raw and float(np.frombuffer(raw, np.uint8).std()) < 3.0:
            return f"the clip box is empty at {t:.1f} s (the frame shows no clip); the render is refused"
    return ""


def cut_plan(cid):
    """What clip_finder wrote about the cut (pipeline/clips/<id>/cut.json): fit, aspect, shots; {} without one."""
    from pipeline import PIPE
    try:
        return json.loads((PIPE / "clips" / cid / "cut.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def picture_band(plan, width, height):
    """The soft blurred band above and below a cut that shows the whole picture ("wide" fit, clip_transform), in
    clip pixels: the full-screen look crops it off, or it would fill the bottom of the phone."""
    import clip_transform
    if plan.get("fit") != "wide":
        return 0
    return clip_transform.band_height(float(plan.get("aspect") or width / height), width, height)


def render_full(row, out_dir=None, stem=None):
    """The full-screen look: the cut scaled to the phone's height, a window that follows the faces, the hook on
    top. No card, presenter, comment box, pin or subscribe button: that is the test."""
    import fullframe
    out_dir = Path(out_dir) if out_dir else OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or row["id"]
    clip_path = resolve_path(row["clip_path"])
    if not clip_path.exists():
        raise FileNotFoundError(f"{row['id']}: clip not found: {clip_path}")
    w, h = (int(v) for v in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
         str(clip_path)], capture_output=True, text=True, check=True).stdout.strip().split(",")[:2])
    plan = cut_plan(row["id"])
    band = picture_band(plan, w, h)
    pic_h = h - 2 * band
    scaled_w = int(round(w * FULL_H / pic_h / 2)) * 2
    if scaled_w < FULL_W:
        raise ValueError(f"{row['id']}: the clip is narrower than a phone at full height ({w}x{h})")
    x_expr, keys = fullframe.plan(clip_path, scaled_w, FULL_W, band=band, cuts=plan.get("shots") or ())

    clip_dur = media_duration(clip_path)
    target = min(float(row.get("duration") or DURATION), clip_dur, DURATION_MAX)
    ov_path = out_dir / f"{stem}_overlay.png"
    mp4_path = out_dir / f"{stem}.mp4"
    jpg_path = out_dir / f"{stem}.jpg"
    n_lines = make_hook_overlay(row, ov_path)

    filt = (f"[0:v]setpts=PTS-STARTPTS,crop={w}:{pic_h}:0:{band},scale={scaled_w}:{FULL_H}:flags=lanczos,"
            f"unsharp=5:5:0.5,"
            f"crop={FULL_W}:{FULL_H}:x='{x_expr}':y=0,setsar=1[clip];"
            f"[clip][1:v]overlay=0:0,format=yuv420p[out]")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip_path), "-loop", "1", "-i", str(ov_path),
           "-filter_complex", filt, "-map", "[out]"]
    clip_audio = has_audio(clip_path)
    lufs = CFG["video"].get("loudness_lufs", -16)
    loud = f",loudnorm=I={lufs}:TP=-1.5:LRA=11" if lufs else ""
    if clip_audio:
        cmd += ["-map", "0:a?", "-af", f"volume={CFG['video']['clip_audio_volume']}{loud}"]
    enc = CFG.get("encode", {})
    cmd += ["-t", str(target), "-r", str(FPS), "-c:v", "libx264", "-preset", str(enc.get("preset", "slow")),
            "-crf", str(enc.get("crf", 16)), "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if enc.get("tune"):
        cmd += ["-tune", str(enc["tune"])]
    if clip_audio:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    cmd += ["-shortest", str(mp4_path)]
    print(f"  rendering {stem} | layout=full | lines={n_lines} | {target:.2f}s | window "
          + ", ".join(f"{t:.1f}s@{c:.2f}" for t, c in keys), flush=True)
    subprocess.run(cmd, check=True)
    if clip_audio and lufs and CFG["video"].get("loudness_second_pass"):
        level_audio(mp4_path, float(lufs))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(min(2.0, target / 2)), "-i", str(mp4_path),
                    "-frames:v", "1", str(jpg_path)], check=True)
    dur = media_duration(mp4_path)
    if dur < target - 0.15:
        raise ValueError(f"{row['id']}: render is only {dur:.2f}s, expected {target:.2f}s")
    flat = frame_flat(mp4_path)
    if flat:
        raise ValueError(f"{row['id']}: {flat}")
    return {"id": row["id"], "mp4": mp4_path, "jpg": jpg_path, "emote": "", "background": "", "layout": "full",
            "cta_caption": None, "outfit": "", "duration": dur, "size_mb": mp4_path.stat().st_size / (1024 * 1024),
            "lines": n_lines}


def clip_box_flat(mp4_path, times=(0.0, 0.5)):
    """The clip box must show the clip from the very first frame: Kiss Kiss Bang Bang's first frame (2026-11-18) was
    the bare background, the frame a player shows before it plays. A box with almost no detail is no clip."""
    import numpy as np
    x, y, w, h = (int(v) for v in CFG["layout"]["clip"][:4])
    for t in times:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(mp4_path), "-frames:v", "1",
                              "-vf", f"crop={w}:{h}:{x}:{y},scale=240:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True).stdout
        if raw and float(np.frombuffer(raw, np.uint8).std()) < 3.0:
            return f"the clip box is empty at {t:.1f} s (the frame shows no clip); the render is refused"
    return ""


def publish_at(row):
    """Publish time (UTC) for a row's US date and slot. Slots are US Eastern clock times
    (config schedule_us), so they follow US daylight saving on their own: before this they
    were fixed UTC times and every video would have drifted an hour in March."""
    from zoneinfo import ZoneInfo  # needs the tzdata package on Windows
    if not str(row.get("slot") or "").strip():
        return ""                  # a spare: no slot, so no publish time until it covers one
    date = datetime.strptime(row["date"], "%Y-%m-%d").date()
    slot = int(row["slot"]) - 1
    hh, mm = map(int, CFG["schedule_us"][slot].split(":"))
    local = datetime.combine(date, time(hh, mm), tzinfo=ZoneInfo(CFG.get("schedule_tz", "America/New_York")))
    dt = local.astimezone(timezone.utc)
    # Stable per-video offset so uploads do not land on identical clock times every day.
    jitter = int(CFG.get("schedule_jitter_min", 0))
    if jitter:
        dt += timedelta(minutes=stable_int(row["id"]) % (2 * jitter + 1) - jitter)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def stable_int(text):
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)


def build_description(row):
    """A different description for every video: the take, the scene credit, the
    fact source, and a rotating hashtag set. Never the title or the card text."""
    lead = plain(row.get("description", "")) or plain(row.get("comment", ""))
    parts = [lead, f"Scene from {row['movie']} ({row['year']})."]
    sources = [u.strip() for u in (row.get("fact_source_url"), row.get("fact_source_2")) if (u or "").strip()]
    if len(sources) == 1:
        parts.append(f"Source: {sources[0]}")
    elif sources:
        parts.append("Sources:\n" + "\n".join(sources))
    pool = CFG.get("hashtag_pool") or CFG.get("hashtags", [])
    start = stable_int(row["id"]) % max(1, len(pool))
    picked = [pool[(start + i) % len(pool)] for i in range(min(2, len(pool)))]
    movie_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", row["movie"])
    parts.append(" ".join([movie_tag] + picked))
    # No AI sentence here: the `disclosure` column sets YouTube's own "altered or
    # synthetic content" flag on upload, which is what the rules require.
    return "\n\n".join(p for p in parts if p)


def make_queue(rows, rendered):
    """Add or refresh the rendered rows in out/upload_queue.csv.

    Rows from earlier runs are kept, so rendering one id never drops the rest of the
    queue. A row already marked uploaded keeps that status and its video_id.
    """
    rendered_by_id = {r["id"]: r for r in rendered}
    queue_path = OUT / "upload_queue.csv"
    fields = ["id", "file", "title", "description", "tags", "publish_at_utc", "status", "source_ok", "disclosure",
              "emote", "background", "outfit", "layout"]
    entries, order = {}, []
    if queue_path.exists():
        with queue_path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fields += [c for c in (reader.fieldnames or []) if c not in fields]
            for r in reader:
                entries[r["id"]] = r
                order.append(r["id"])
    for row in rows:
        if row["id"] not in rendered_by_id:
            continue
        tags = [row["movie"], row["year"], "movie facts", "film facts", "behind the scenes", "movie details", "did you know"]
        tags = [t for t in tags if t]
        prev = entries.get(row["id"], {})
        entry = dict(prev)
        entry.update({
            "id": row["id"],
            "file": f"out/{row['id']}.mp4",
            "title": title_with_emoji(row["title"], mood.emotion_for(row)[0]),
            "description": build_description(row)[:5000],
            "tags": "|".join(tags),
            "publish_at_utc": publish_at(row),
            "status": "review",
            "source_ok": row.get("source_ok", "no").strip().lower(),
            "disclosure": row.get("disclosure", "no").strip().lower(),
            # What this render actually used, for preflight's variety checks and analytics
            # (kept from the previous entry when the queue is rebuilt without rendering).
            **{k: rendered_by_id[row["id"]].get(k) or prev.get(k, "")
               for k in ("emote", "background", "outfit", "layout")},
        })
        if (prev.get("status") or "").strip().lower() == "uploaded":
            entry["status"] = "uploaded"
            print(f"  NOTE: {row['id']} is already uploaded; the new render does not replace it on YouTube")
        entries[row["id"]] = entry
        if row["id"] not in order:
            order.append(row["id"])
    with queue_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for rid in order:
            w.writerow({k: entries[rid].get(k, "") for k in fields})
    return queue_path


def make_contact_sheet(rendered):
    if not rendered:
        return None
    cell_w, cell_h, img_h, label_h = 360, 680, 640, 40
    cols = 3
    rows_n = math.ceil(len(rendered) / cols)
    sheet = Image.new("RGB", (cell_w * cols, cell_h * rows_n), (10, 10, 10))
    sd = ImageDraw.Draw(sheet)
    for idx, item in enumerate(rendered):
        im = Image.open(item["jpg"]).convert("RGB").resize((cell_w, img_h))
        x = (idx % cols) * cell_w
        y = (idx // cols) * cell_h
        sheet.paste(im, (x, y))
        sd.text((x + 10, y + img_h + 10), item["id"], font=font(F_REG, 18), fill=(230, 230, 230))
    path = OUT / "contact_sheet.jpg"
    sheet.save(path, quality=92)
    return path


def previous_looks(rows, after=2):
    """(emotes, backgrounds) of the last four videos in out/upload_queue.csv that publish
    before this batch does, and the emotes of the `after` videos that publish right after it.
    Videos are made out of order (on 2026-11-18 four videos made one at a time all smiled, each
    checked only against the videos before it). A spare (no slot yet) is checked against the
    latest videos in the queue, where it will most likely land."""
    queue_path = OUT / "upload_queue.csv"
    if not queue_path.exists():
        return [], [], []
    starts = []
    for r in rows:
        if (r.get("status") or "").strip().lower() == "done":
            continue
        try:
            starts.append(publish_at(r))
        except (KeyError, ValueError, IndexError):
            pass
    ids = {r["id"] for r in rows}
    with queue_path.open(newline="", encoding="utf-8") as f:
        queue = sorted((q for q in csv.DictReader(f)
                        if q["id"] not in ids and (q.get("publish_at_utc") or "")
                        and (q.get("status") or "").strip().lower() != "rejected"),
                       key=lambda q: q["publish_at_utc"])
    starts = [s for s in starts if s]
    if starts:
        prior = [q for q in queue if q["publish_at_utc"] < min(starts)][-4:]
        later = [q for q in queue if q["publish_at_utc"] > max(starts)][:after]
    else:
        prior, later = queue[-4:], []
    return ([q["emote"] for q in prior if q.get("emote")],
            [q["background"] for q in prior if q.get("background")],
            [q["emote"] for q in later if q.get("emote")])


def measured_lufs(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    found = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", r.stderr)
    return float(found[-1]) if found else None


def level_audio(mp4_path, target):
    """Second loudness pass. One-pass loudnorm misses on short clips (renders measured -13.7 to -16.1
    LUFS for a -16 target), so measure the finished video and correct the gain; a limiter keeps peaks
    under -1.5 dBTP. The picture is copied untouched."""
    now = measured_lufs(mp4_path)
    if now is None or abs(now - target) <= 0.5:
        return now
    tmp = mp4_path.with_name(mp4_path.stem + "_lvl" + mp4_path.suffix)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4_path), "-c:v", "copy",
                    "-af", f"volume={target - now:.2f}dB,alimiter=limit=0.84:level=false",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(mp4_path)
    after = measured_lufs(mp4_path)
    print(f"  loudness {now:.1f} -> {after:.1f} LUFS (target {target:.0f})", flush=True)
    return after


def apply_layout(name):
    """Use a named variant from config layout_variants for this run only (previews before you approve one)."""
    variant = CFG.get("layout_variants", {}).get(name)
    if not variant:
        raise SystemExit(f"no layout variant '{name}' in config layout_variants")

    def merge(dst, src):
        for k, v in src.items():
            if k.startswith("_"):
                continue
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                merge(dst[k], v)
            else:
                dst[k] = v
    merge(CFG, variant)


def rows_from_cards(ids):
    """content.csv rows straight from job cards, for preview renders of cards not yet merged."""
    import pipeline
    out = []
    for ref in ids:
        card = pipeline.load(pipeline.resolve(ref))
        out.append({**card["content"], "id": card["id"], "status": "pending", "source_ok": "no"})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--id", default=None, help="Render only one content id")
    ap.add_argument("--all", action="store_true", help="Ignore limit")
    ap.add_argument("--preset", default=None,
                    help=f"Persona layout from config persona_presets (default: {DEFAULT_PRESET})")
    ap.add_argument("--preview", default=None, metavar="DIR",
                    help="Render into DIR as <id>__<preset>.mp4 without touching out/ or the upload queue")
    ap.add_argument("--layout", default=None, help="a variant from config layout_variants, for this run only")
    ap.add_argument("--from-card", default=None, metavar="IDS",
                    help="comma-separated job cards to render (preview only; needs --preview)")
    args = ap.parse_args()
    if args.layout:
        apply_layout(args.layout)

    csv_path = ROOT / "content.csv"
    if args.from_card:
        if not args.preview:
            raise SystemExit("--from-card renders previews only; add --preview DIR")
        rows = rows_from_cards([i.strip() for i in args.from_card.split(",") if i.strip()])
    else:
        with csv_path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))

    if args.id:
        rows = [r for r in rows if r["id"] == args.id]
    if not args.all:
        rows = rows[: args.limit]
    if not rows:
        print("No rows to render.")
        return 1

    available = available_emotes()
    if not available:
        print(f"No persona cutouts found in {CUTOUT_DIR}")
        print(f"Run: py {ROOT / 'persona_cutout.py'}")
        return 1

    print(f"Persona emotes: {', '.join(available)}")
    print(f"Rendering {len(rows)} video(s)...")

    rendered = []
    # Start from the looks of the videos already rendered before this batch, so a new
    # day does not open with the previous day's last wall or emote take.
    last_emotes, last_backgrounds, next_emotes = previous_looks(rows)
    for row in rows:
        if (row.get("status") or "").strip().lower() == "done":
            print(f"  skipping {row['id']} (status=done)")
            continue
        emote = resolve_emote(row, available, last_emotes, next_emotes)
        background = resolve_background(row, last_backgrounds)
        prev_caption = rendered[-1]["cta_caption"] if rendered else None
        if args.preview:
            preset_name, _ = get_preset(args.preset)
            result = render(row, emote, background, available, preset_name,
                            out_dir=resolve_path(args.preview), stem=f"{row['id']}__{preset_name}",
                            prev_caption=prev_caption)
        else:
            result = render(row, emote, background, available, args.preset, prev_caption=prev_caption)
        rendered.append(result)
        last_emotes.append(emote)
        last_backgrounds.append(background)
        print(f"  OK {row['id']} | {result['duration']:.2f}s | {result['size_mb']:.2f} MB", flush=True)

    if args.preview:
        print(f"\nPreview renders in {resolve_path(args.preview)} (out/ and the upload queue were not touched).")
        return 0

    queue_path = make_queue(rows, rendered)
    sheet_path = make_contact_sheet(rendered)

    print("\nRendered:")
    for r in rendered:
        print(f"  {r['id']}: {r['mp4']}")
    print(f"\nReview sheet: {sheet_path}")
    print(f"Upload queue: {queue_path}")
    print("\nThe queue rows are status=review. Review the renders, then set status=approved")
    print("for the rows you want to upload. Preflight still blocks every internal-test row.")
    return 0


if __name__ == "__main__":
    # Logs redirected to a file default to cp1252 on Windows and crash on emoji.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
