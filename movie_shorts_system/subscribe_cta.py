"""Animated subscribe call-to-action, rendered once to a transparent clip and overlaid
by make_batch.py.

Sequence (calm, no flashing): the caption chip and red SUBSCRIBE pill pop in, a light
shine runs across the pill, then every `period` seconds a hand taps it: the pill turns
gray "SUBSCRIBED" with a check, a few sparkles burst, and the bell rings. It then
resets and breathes gently until the next tap.

    py subscribe_cta.py            # (re)build the clip for the current config and show its path

Settings live in config.json "subscribe_cta" (text, colours, timing, scale, position).
The clip is cached under assets/cta/ by a hash of its settings, so it is only rebuilt
when something changes.
"""
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
F_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
F_EMOJI = r"C:\Windows\Fonts\seguiemj.ttf"
VERSION = 6  # bump when the drawing code changes so cached clips are rebuilt


def _emoji(char, size):
    """Render one emoji glyph to a tight RGBA image."""
    fnt = ImageFont.truetype(F_EMOJI, size)
    im = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((size // 2, size // 4), char, font=fnt, embedded_color=True)
    return im.crop(im.getbbox()) if im.getbbox() else im


def _shadow(layer, blur, alpha=0.28, offset=(0, 4)):
    a = layer.getchannel("A").point(lambda v: int(v * alpha))
    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sh.putalpha(a)
    pad = blur * 3
    big = Image.new("RGBA", (layer.width + 2 * pad, layer.height + 2 * pad), (0, 0, 0, 0))
    big.paste(sh, (pad + offset[0], pad + offset[1]), sh)
    return big.filter(ImageFilter.GaussianBlur(blur)), pad


def _ease_out_back(x):
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def _ease_out_cubic(x):
    return 1 - (1 - x) ** 3


def _clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


class CTA:
    def __init__(self, cfg):
        self.cfg = cfg
        k = float(cfg.get("scale", 1.0))
        self.S = S = lambda v: int(round(v * k))
        self.canvas_size = (S(600), S(290))
        top = S(16)  # headroom so the pop-in overshoot never clips the caption chip
        self.red = tuple(cfg.get("color", [229, 36, 36]))
        self.gray = tuple(cfg.get("done_color", [96, 96, 96]))
        btn_font = ImageFont.truetype(F_BOLD, S(36))
        cap_font = ImageFont.truetype(F_BOLD, S(25))
        probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

        # Caption chip: white, rounded, dark text, optional leading emoji. No caption, no chip:
        # the button sits at the top and the tap's emoji celebration does the talking.
        caption = cfg.get("caption", "")
        cap_emoji = cfg.get("caption_emoji", "🎬")
        tw = int(probe.textlength(caption, font=cap_font))
        e = _emoji(cap_emoji, S(26)) if cap_emoji else None
        ew = (e.width + S(10)) if e else 0
        chip = Image.new("RGBA", (tw + ew + S(36), S(48)), (0, 0, 0, 0))
        cd = ImageDraw.Draw(chip)
        cd.rounded_rectangle((0, 0, chip.width - 1, chip.height - 1), radius=S(24), fill=(255, 255, 255, 245))
        x = S(18)
        if e:
            chip.alpha_composite(e, (x, (chip.height - e.height) // 2))
            x += ew
        cd.text((x, (chip.height - cap_font.size) // 2 - S(1)), caption, font=cap_font, fill=(20, 20, 20, 255))
        self.chip = chip if caption else None

        # Pill sized for the wider of the two labels so it never jumps in width.
        self.label = cfg.get("button", "SUBSCRIBE")
        self.done_label = cfg.get("done", "SUBSCRIBED")
        lw = max(probe.textlength(self.label, font=btn_font), probe.textlength(self.done_label, font=btn_font) + S(40))
        self.pill_size = (int(lw) + S(64), S(80))
        self.pill_red = self._pill(self.red, self.label, btn_font, check=False)
        self.pill_done = self._pill(self.gray, self.done_label, btn_font, check=True)

        bd = S(80)
        bell = Image.new("RGBA", (bd, bd), (0, 0, 0, 0))
        ImageDraw.Draw(bell).ellipse((0, 0, bd - 1, bd - 1), fill=(255, 255, 255, 245))
        b = _emoji("🔔", S(42))
        bell.alpha_composite(b, ((bd - b.width) // 2, (bd - b.height) // 2))
        self.bell = bell
        self.hand = _emoji("👆", S(64))

        self.chip_pos = (0, top)
        self.pill_pos = (0, top + (self.chip.height + S(14) if self.chip else 0))
        self.celebrate = cfg.get("celebrate") or None
        self._emoji_cache = {}
        self.bell_pos = (self.pill_size[0] + S(14), self.pill_pos[1])

    def _pill(self, color, label, fnt, check):
        S = self.S
        w, h = self.pill_size
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=h // 2, fill=color + (255,))
        tw = d.textlength(label, font=fnt)
        total = tw + (S(40) if check else 0)
        x = (w - total) / 2
        if check:
            cy = h / 2
            d.line([(x + S(4), cy + S(1)), (x + S(13), cy + S(11)), (x + S(30), cy - S(10))],
                   fill=(255, 255, 255, 255), width=S(6), joint="curve")
            x += S(40)
        d.text((x, (h - fnt.size) / 2 - S(3)), label, font=fnt, fill=(255, 255, 255, 255))
        return im

    def frame(self, t):
        S, cfg = self.S, self.cfg
        intro = cfg.get("intro", "none")
        start = float(cfg.get("start", 0.0 if intro == "none" else 0.8))
        period = float(cfg.get("period", 5.0))
        first_tap = float(cfg.get("first_tap", 2.0))
        taps = cfg.get("taps") or [first_tap + k * period for k in range(40)]
        hold = float(cfg.get("hold", period - 1.1))
        duration = float(cfg.get("duration", 0) or 0)
        canvas = Image.new("RGBA", self.canvas_size, (0, 0, 0, 0))
        if t < start:
            return canvas
        if intro == "pop":
            pop = _clamp((t - start) / 0.38)
            pop_scale = 0.55 + 0.45 * _ease_out_back(pop)
            pop_alpha = _clamp(pop * 1.6)
        else:
            # Visible from the first frame, so the Short's replay has no flicker.
            pop_scale, pop_alpha = 1.0, 1.0

        # Time since the most recent tap.
        last = max((T for T in taps if T <= t), default=None)
        c = t - last if last is not None else None
        period = 0.55 + hold + 0.8  # tap, hold, fade back, shine
        done, press = 0.0, 1.0
        hand_xy, hand_alpha, hand_scale = None, 0.0, 1.0
        bell_angle, sparkle = 0.0, None
        if c is not None:
            if c < 0.45:  # hand slides in
                k = _ease_out_cubic(c / 0.45)
                hand_xy, hand_alpha = (1 - k, 1 - k), k
            elif c < 0.62:  # tap
                hand_xy, hand_alpha = (0, 0), 1.0
                k = (c - 0.45) / 0.17
                press = 1 - 0.08 * math.sin(math.pi * k)
                hand_scale = 1 - 0.1 * math.sin(math.pi * k)
            elif c < 1.05:  # hand leaves
                k = (c - 0.62) / 0.43
                hand_xy, hand_alpha = (0.6 * k, 0.9 * k), 1 - k
            done = _clamp((c - 0.55) / 0.08) * (1 - _clamp((c - (0.55 + hold)) / 0.25))
            if 0.58 <= c < 1.5:
                k = (c - 0.58) / 0.92
                bell_angle = 22 * math.sin(2 * math.pi * 5 * k) * (1 - k)
            if 0.55 <= c < 1.0:
                sparkle = (c - 0.55) / 0.45
        # Gentle breathing. When the video length is known, lock the rhythm to it so
        # the last frame matches the first and the replay is seamless.
        bp = 1.6
        if duration > 0:
            bp = duration / max(1, round(duration / 1.6))
        breathe = 1 + 0.02 * math.sin(2 * math.pi * (t - start) / bp) if done < 0.5 else 1.0

        group = Image.new("RGBA", self.canvas_size, (0, 0, 0, 0))
        if self.chip:
            sh, pad = _shadow(self.chip, S(7), offset=(0, S(4)))
            group.alpha_composite(sh, (self.chip_pos[0] - pad, self.chip_pos[1] - pad))
            group.alpha_composite(self.chip, self.chip_pos)

        if done >= 1:
            pill = self.pill_done
        elif done > 0:
            pill = Image.blend(self.pill_red, self.pill_done, done)
        else:
            pill = self.pill_red
        # Shine sweep across the red pill: once near the start, once after each reset.
        shine_t = None
        intro_shine = start + (0.45 if intro == "pop" else 0.3)
        if 0 <= t - intro_shine < 0.7:
            shine_t = (t - intro_shine) / 0.7
        elif c is not None and period - 0.3 <= c < period:
            shine_t = (c - (period - 0.3)) / 0.3
        if shine_t is not None and done < 0.5:
            pill = pill.copy()
            band = Image.new("RGBA", pill.size, (0, 0, 0, 0))
            bdraw = ImageDraw.Draw(band)
            cx = -S(60) + shine_t * (pill.width + S(120))
            bdraw.polygon([(cx, 0), (cx + S(34), 0), (cx + S(8), pill.height), (cx - S(26), pill.height)],
                          fill=(255, 255, 255, 90))
            band.putalpha(Image.composite(band.getchannel("A"), Image.new("L", pill.size, 0), pill.getchannel("A")))
            pill.alpha_composite(band)
        scale = press * breathe
        pw, ph = pill.size
        sp = pill.resize((max(1, int(pw * scale)), max(1, int(ph * scale))), Image.LANCZOS) if scale != 1 else pill
        px = self.pill_pos[0] + (pw - sp.width) // 2
        py = self.pill_pos[1] + (ph - sp.height) // 2
        sh, pad = _shadow(sp, S(7), offset=(0, S(4)))
        group.alpha_composite(sh, (px - pad, py - pad))
        group.alpha_composite(sp, (px, py))

        bw = self.bell.width
        bell = self.bell.rotate(bell_angle, resample=Image.BICUBIC, center=(bw // 2, S(8))) if bell_angle else self.bell
        sh, pad = _shadow(self.bell, S(7), offset=(0, S(4)))
        group.alpha_composite(sh, (self.bell_pos[0] - pad, self.bell_pos[1] - pad))
        group.alpha_composite(bell, self.bell_pos)

        if sparkle is not None and not self.celebrate:
            sd = ImageDraw.Draw(group)
            cx0 = self.pill_pos[0] + pw * 0.72
            cy0 = self.pill_pos[1] + ph * 0.5
            for i in range(10):
                ang = 2 * math.pi * i / 10 + 0.3
                r = S(30) + S(70) * _ease_out_cubic(sparkle)
                x, y = cx0 + r * math.cos(ang), cy0 + r * math.sin(ang) * 0.7
                rad = S(5) * (1 - sparkle) + 1
                a = int(230 * (1 - sparkle))
                col = (255, 214, 70, a) if i % 2 else (255, 255, 255, a)
                sd.ellipse((x - rad, y - rad, x + rad, y + rad), fill=col)

        # Pop-in: scale the whole group around the pill's left-centre, fade it in.
        if pop_scale != 1 or pop_alpha < 1:
            ax, ay = self.pill_pos[0], self.pill_pos[1] + ph // 2
            gw, gh = group.size
            g = group.resize((max(1, int(gw * pop_scale)), max(1, int(gh * pop_scale))), Image.LANCZOS)
            if pop_alpha < 1:
                g.putalpha(g.getchannel("A").point(lambda v: int(v * pop_alpha)))
            group = Image.new("RGBA", self.canvas_size, (0, 0, 0, 0))
            group.alpha_composite(g, (int(ax - ax * pop_scale), int(ay - ay * pop_scale)))
        canvas.alpha_composite(group)
        if self.celebrate and c is not None:
            self._celebrate(canvas, c - 0.55)

        if hand_xy is not None and hand_alpha > 0:
            tip_x = self.pill_pos[0] + pw * 0.72
            tip_y = self.pill_pos[1] + ph * 0.55
            hand = self.hand
            if hand_scale != 1:
                hand = hand.resize((int(hand.width * hand_scale), int(hand.height * hand_scale)), Image.LANCZOS)
            hx = int(tip_x - hand.width / 2 + hand_xy[0] * S(110))
            hy = int(tip_y + hand_xy[1] * S(90))
            if hand_alpha < 1:
                hand = hand.copy()
                hand.putalpha(hand.getchannel("A").point(lambda v: int(v * hand_alpha)))
            canvas.alpha_composite(hand, (hx, hy))
        return canvas


def _particles(cel, area_w, area_h, tap, S):
    """Deterministic emoji particles for one tap: [(emoji, size, start, path(k) -> (x, y, rot, scale))]."""
    import random
    rng = random.Random(cel.get("seed", 0))
    style, emojis = cel.get("style", "rain"), cel.get("emojis") or ["🍿"]
    n, base = int(cel.get("count", 9)), S(int(cel.get("size", 34)))
    out = []
    for i in range(n):
        e = emojis[i % len(emojis)] if i < len(emojis) else rng.choice(emojis)
        size = int(base * rng.uniform(0.82, 1.15))
        if style == "burst":                       # pop out of the tap point, arc up, fall like confetti
            ang = math.radians(rng.uniform(-170, -55))     # up and to the left: away from the presenter
            v = rng.uniform(0.8, 1.2) * S(300)
            g = S(900)
            delay = rng.uniform(0, 0.08)

            def path(s, ang=ang, v=v, g=g):
                return (tap[0] + v * math.cos(ang) * s, tap[1] + v * math.sin(ang) * s + 0.5 * g * s * s,
                        20 * math.sin(6 * s + ang), 1.0)
        elif style == "sprinkle":                  # twinkle in around the button, drift up, fade
            ang = 2 * math.pi * i / n + rng.uniform(-0.3, 0.3)
            r = rng.uniform(0.75, 1.05)
            cx, cy = tap[0] - S(40) + math.cos(ang) * S(210) * r, tap[1] + abs(math.sin(ang)) * S(70) * r
            delay = i * 0.07

            def path(s, cx=cx, cy=cy):
                pop = min(1.0, s / 0.22)
                return (cx, cy + S(24) * s, 0.0, 0.4 + 0.7 * pop - 0.1 * max(0.0, pop - 0.9))
        elif style == "float":                     # bubbles: rise from below toward the button, wobble, fade
            x0 = rng.uniform(S(20), area_w - S(20))
            y0 = area_h + base
            delay = rng.uniform(0, 0.5)
            wob, phase = rng.uniform(6, 14), rng.uniform(0, 6.3)

            def path(s, x0=x0, y0=y0, wob=wob, phase=phase):
                rise = 1 - (1 - min(1.0, s / 1.1)) ** 2
                return (x0 + S(wob) * math.sin(6 * s + phase), y0 - rise * (y0 - tap[1] - S(30)), 0.0, 1.0)
        elif style == "orbit":                     # circle once around the button, then fade
            a0 = 2 * math.pi * i / n
            delay = 0.0
            rx, ry = S(250), S(44)          # flat, so it never rises over the comment box
            cx, cy = area_w / 2 - S(10), tap[1]

            def path(s, a0=a0, rx=rx, ry=ry, cx=cx, cy=cy):
                a = a0 + 2 * math.pi * min(1.0, s / 1.2) * 0.75
                grow = min(1.0, s / 0.2)
                return (cx + rx * grow * math.cos(a), cy + ry * grow * math.sin(a), 0.0, 0.6 + 0.4 * grow)
        elif style == "leaf":                      # falling leaves: slow, wide zigzag down from the button
            x0 = rng.uniform(S(30), area_w - S(30))
            delay = rng.uniform(0, 0.4)
            amp, phase = rng.uniform(22, 40), rng.uniform(0, 6.3)

            def path(s, x0=x0, amp=amp, phase=phase):
                return (x0 + S(amp) * math.sin(3.2 * s + phase), tap[1] + s * S(190),
                        25 * math.sin(3.2 * s + phase + 1.2), 1.0)
        else:                                      # rain: drops fall past the button, slight sway
            x0 = rng.uniform(0, area_w)
            delay = rng.uniform(0, 0.45)
            sway, phase = rng.uniform(4, 10), rng.uniform(0, 6.3)

            def path(s, x0=x0, sway=sway, phase=phase):
                fall = (s / 1.0) ** 1.5
                return (x0 + S(sway) * math.sin(5 * s + phase), -base + fall * (area_h + base), 8 * math.sin(4 * s + phase), 1.0)
        out.append((e, size, delay, path))
    return out


def _paste_clipped(canvas, im, x, y):
    """alpha_composite that accepts positions partly outside the canvas (rain starts above it)."""
    l, tp = max(0, -x), max(0, -y)
    r, b = min(im.width, canvas.width - x), min(im.height, canvas.height - y)
    if r > l and b > tp:
        canvas.alpha_composite(im.crop((l, tp, r, b)), (x + l, y + tp))


def _celebrate_frame(self, canvas, s):
    """Draw the tap's emojis s seconds after the tap. Small, a few, gone within cel.seconds."""
    cel = self.celebrate
    total = float(cel.get("seconds", 1.4))
    if s < 0 or s > total:
        return
    S = self.S
    pw, ph = self.pill_size
    area_w = self.bell_pos[0] + self.bell.width
    tap = (self.pill_pos[0] + pw * 0.72, self.pill_pos[1] + ph * 0.5)
    if not hasattr(self, "_parts"):
        self._parts = _particles(cel, area_w, self.canvas_size[1], tap, S)
    for e, size, delay, path in self._parts:
        k = s - delay
        if k < 0:
            continue
        span = total - delay
        x, y, rot, scale = path(k)
        alpha = 1.0 if k < span * 0.7 else max(0.0, 1 - (k - span * 0.7) / (span * 0.3))
        if alpha <= 0 or scale <= 0:
            continue
        px = max(4, int(size * scale))
        key = (e, px)
        if key not in self._emoji_cache:
            self._emoji_cache[key] = _emoji(e, px)
        im = self._emoji_cache[key]
        if rot:
            im = im.rotate(rot, resample=Image.BICUBIC, expand=True)
        if alpha < 1:
            im = im.copy()
            im.putalpha(im.getchannel("A").point(lambda v, a=alpha: int(v * a)))
        _paste_clipped(canvas, im, int(x - im.width / 2), int(y - im.height / 2))


CTA._celebrate = _celebrate_frame


def build(cfg, duration, fps, out_dir=None):
    """Return the path of a transparent CTA clip for these settings, building it if needed."""
    out_dir = Path(out_dir or ROOT / "assets" / "cta")
    out_dir.mkdir(parents=True, exist_ok=True)
    look = {k: v for k, v in cfg.items() if k not in ("x", "y")}  # position does not change the clip
    key = hashlib.md5(json.dumps(look | {"_v": VERSION, "_d": duration, "_fps": fps}, sort_keys=True,
                                 ensure_ascii=False).encode("utf-8")).hexdigest()[:10]
    path = out_dir / f"cta_{key}.mkv"
    if path.exists():
        return path
    cta = CTA(cfg)
    w, h = cta.canvas_size
    tmp = path.with_suffix(".tmp.mkv")
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
         "-r", str(fps), "-i", "-", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra", str(tmp)],
        stdin=subprocess.PIPE)
    for i in range(int(math.ceil(duration * fps))):
        enc.stdin.write(cta.frame(i / fps).tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding the subscribe CTA")
    tmp.replace(path)
    return path


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    conf = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
    p = build(conf.get("subscribe_cta", {}), float(conf["video"].get("duration_max", 16)) + 1, int(conf["video"]["fps"]))
    print(p)
