"""The full-screen look (the owner's test, 2026-11-19): the clip fills the phone, with a short hook on top.

New movie channels breaking out in Nov 2026 (Detective Pasini, ViewReel, HoshiDetails) show the film full screen;
ours sat in a box a third of the screen tall under a card. One slot a day tries their look; the rest stay classic.

A 3:2 cut is scaled to the phone's height and a 9:16 window slides across it. Where the window sits, shot by shot:
  1. on the faces (OpenCV's face finders, frontal and profile), the biggest one leading;
  2. with no face in a shot, on where things move (frame differences, column by column);
  3. with neither, the middle.
A shot keeps one place, or pans slowly from where its first half looks to where its second half looks, so the
picture never wobbles; at a cut the window jumps with the picture, as an editor would.
"""
from __future__ import annotations

import re
from statistics import median

STEP = 0.25            # seconds between the frames looked at
CUT_CORR = 0.55        # histogram correlation below this between two looks: a new shot
PAN_MIN = 0.08         # a shot pans only when its halves look this far apart (share of the frame's width)

_CASCADES = None


def _cascades():
    global _CASCADES
    if _CASCADES is None:
        import cv2
        base = cv2.data.haarcascades
        _CASCADES = (cv2.CascadeClassifier(base + "haarcascade_frontalface_default.xml"),
                     cv2.CascadeClassifier(base + "haarcascade_profileface.xml"))
    return _CASCADES


def faces_in(gray):
    """[(x, y, w, h)] of the faces in a grey frame: frontal, profile, and profile facing the other way."""
    import cv2
    h, w = gray.shape[:2]
    small = max(24, h // 14)
    front, profile = _cascades()
    found = [tuple(f) for f in front.detectMultiScale(gray, 1.1, 6, minSize=(small, small))]
    found += [tuple(f) for f in profile.detectMultiScale(gray, 1.1, 6, minSize=(small, small))]
    flipped = cv2.flip(gray, 1)
    found += [(w - x - fw, y, fw, fh) for x, y, fw, fh in profile.detectMultiScale(flipped, 1.1, 6,
                                                                                     minSize=(small, small))]
    return found


def face_center(faces, width):
    """Where the faces are, as a share of the width: the area-weighted middle of the faces within reach of the
    biggest one (two people talking stay in one window), else the biggest face alone."""
    if not faces:
        return None
    big = max(faces, key=lambda f: f[2] * f[3])
    reach = width * 0.18
    near = [f for f in faces if abs((f[0] + f[2] / 2) - (big[0] + big[2] / 2)) <= reach]
    area = sum(f[2] * f[3] for f in near)
    return sum((f[0] + f[2] / 2) * f[2] * f[3] for f in near) / area / width


def look(path, step=STEP, band=0, cuts=()):
    """One look every `step` seconds: {t, face (share of width or None), motion (per-column energy), cut}.
    `band`: rows at the top and the bottom that are not the picture (a whole-picture cut's soft bands).
    `cuts`: shot changes already measured on the cut (cut.json "shots"); a look is a cut when one falls just
    before it, as well as when the colours jump (two shots of one setting can look alike to the histogram)."""
    pending = sorted(float(c) for c in cuts or ())
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frames / fps if frames else 0
    looks, prev_hist, prev_gray, t = [], None, None, 0.0
    while t < max(duration - 0.05, 0.01):
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            break
        if band:
            frame = frame[band:frame.shape[0] - band]
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        hist = cv2.calcHist([cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)], [0, 1], None, [32, 32], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        cut = prev_hist is not None and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < CUT_CORR
        if pending and pending[0] <= t:
            cut = bool(looks)
            while pending and pending[0] <= t:
                pending.pop(0)
        motion = None
        if prev_gray is not None and not cut:
            motion = np.abs(gray.astype(np.int16) - prev_gray.astype(np.int16)).sum(axis=0).astype(float)
        looks.append({"t": round(t, 3), "face": face_center(faces_in(gray), gray.shape[1]), "motion": motion,
                      "cut": bool(cut)})
        prev_hist, prev_gray, t = hist, gray, t + step
    cap.release()
    return looks, duration


def shots(looks):
    """The looks split where the picture cuts."""
    out = []
    for lk in looks:
        if not out or lk["cut"]:
            out.append([])
        out[-1].append(lk)
    return out


def where(shot_looks):
    """One place for a run of looks: the faces' median, else the middle of the motion, else None."""
    faces = [lk["face"] for lk in shot_looks if lk["face"] is not None]
    if faces:
        return median(faces)
    moving = [lk["motion"] for lk in shot_looks if lk["motion"] is not None]
    if moving:
        energy = sum(moving)
        total = float(energy.sum())
        if total > 0:
            cols = len(energy)
            return float((energy * [(i + 0.5) / cols for i in range(cols)]).sum() / total)
    return None


def keyframes(looks, duration, win):
    """[(t, center)] with the window's center as a share of the width, clamped so the window stays inside.
    Each shot gives its start and end; a shot with nothing to follow takes the shot before it, or the middle."""
    lo, hi = win / 2, 1 - win / 2
    keys, last = [], 0.5
    groups = shots(looks)
    for i, shot in enumerate(groups):
        start = shot[0]["t"]
        end = groups[i + 1][0]["t"] if i + 1 < len(groups) else duration
        half = max(1, len(shot) // 2)
        a, b, whole = where(shot[:half]), where(shot[half:]) if len(shot) > 1 else None, where(shot)
        whole = last if whole is None else whole
        a = whole if a is None else a
        b = whole if b is None else b
        if abs(a - b) < PAN_MIN:
            a = b = whole
        a, b = min(hi, max(lo, a)), min(hi, max(lo, b))
        keys.append((start, a))
        keys.append((max(start, end - 0.001), b))
        last = b
    return keys or [(0.0, 0.5), (duration, 0.5)]


def crop_x(keys, scaled_w, win_w):
    """ffmpeg's crop x for the keyframes: straight lines between a shot's two keys, a jump at each cut."""
    def px(c):
        return max(0, min(scaled_w - win_w, round(c * scaled_w - win_w / 2)))
    expr = str(px(keys[-1][1]))
    for (t0, c0), (t1, c1) in reversed(list(zip(keys, keys[1:]))):
        x0, x1 = px(c0), px(c1)
        seg = str(x0) if x0 == x1 or t1 <= t0 else f"{x0}+({x1 - x0})*(t-{t0:.3f})/{t1 - t0:.3f}"
        expr = f"if(lt(t,{t1:.3f}),{seg},{expr})"
    return expr


def plan(path, scaled_w, win_w, band=0, cuts=()):
    """The crop's x expression for a clip, and the keyframes it came from (for the log and the tests)."""
    looks, duration = look(path, band=band, cuts=cuts)
    keys = keyframes(looks, duration, win_w / scaled_w)
    return crop_x(keys, scaled_w, win_w), keys


HASHTAG = re.compile(r"\s*#\S+")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]+")


def hook_text(title):
    """The hook on screen: the title's words before " | Film (Year)", without hashtags. Returns (words, emoji)."""
    head = (title or "").split(" | ")[0]
    head = HASHTAG.sub("", head).strip()
    emoji = "".join(EMOJI.findall(head))[:2]
    words = re.sub(r"\s+", " ", EMOJI.sub("", head)).strip()
    return words, emoji
