# -*- coding: utf-8 -*-
"""Logo check: a channel's logo or watermark burned into an upload's picture.

A logo stays put in every shot while the film moves under it. So the check samples frames across the whole
upload, takes each pixel's usual value (the median), and keeps the pixels that hold that value in nearly every
frame (an end card or an intro shows only in some frames) and draw a sharp edge: text and badges. A corner of
the picture full of them is a logo: the KineMaster badge on a fan upload, HBO Max's "max" bug. The black
letterbox bars are left out: a logo there ("FANDANGO MOVIECLIPS") is cropped off with the bars.

The checker kept finding these after a render ("a KineMaster watermark logo is visible in the top-right
corner of every frame"); now the clip finder marks such an upload before the Maker picks it.

    py logo_check.py <video>        # the corner a logo sits in, or none
"""
import json
import subprocess
import sys

WIDTH = 480           # analysis width: small logos still have a few pixels of edge at this size
FRAMES = 48
PERSIST = 0.85        # a logo pixel holds its value in at least this share of the frames
SHARP = 40            # edge strength of text and badges on the median picture (0-255 scale)
LOGO = 3.0            # % of a corner's pixels that are persistent and sharp: a logo (clean uploads stay under 2)
CORNER = 0.2          # a corner is this share of the picture's width and height


def _frames(path, n=FRAMES):
    import cv2
    import numpy as np
    run = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, timeout=60)
    try:
        dur = float(run.stdout.strip())
    except ValueError:
        return []
    cap, out = cv2.VideoCapture(str(path)), []
    for i in range(n):
        cap.set(cv2.CAP_PROP_POS_MSEC, dur * (0.03 + 0.94 * i / (n - 1)) * 1000)
        ok, fr = cap.read()
        if ok:
            h = int(fr.shape[0] * WIDTH / fr.shape[1])
            out.append(cv2.cvtColor(cv2.resize(fr, (WIDTH, h), interpolation=cv2.INTER_AREA),
                                    cv2.COLOR_BGR2GRAY).astype(np.float32))
    cap.release()
    return out


def corners(path):
    """Per corner of the picture, the % of pixels that are persistent and sharp; {} when it cannot be read."""
    import cv2
    import numpy as np
    frames = _frames(path)
    if len(frames) < 12:
        return {}
    stack = np.stack(frames)
    med = np.median(stack, axis=0)
    persist = (np.abs(stack - med) < 10).mean(axis=0)
    edge = np.hypot(cv2.Sobel(med, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(med, cv2.CV_32F, 0, 1, ksize=3))
    # the picture: the rows and columns where anything moves (black bars never do)
    std = stack.std(axis=0)
    rows, cols = np.where(std.mean(axis=1) > 3)[0], np.where(std.mean(axis=0) > 3)[0]
    if len(rows) < 20 or len(cols) < 20:
        return {}                                       # a still image or a black screen: nothing to judge
    y0, y1, x0, x1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    sharp = ((edge > SHARP) & (persist >= PERSIST))[y0:y1, x0:x1]
    h, w = sharp.shape
    ch, cw = max(1, int(h * CORNER)), max(1, int(w * CORNER))
    zones = {"top-left": sharp[:ch, :cw], "top-right": sharp[:ch, -cw:], "bottom-left": sharp[-ch:, :cw],
             "bottom-right": sharp[-ch:, -cw:]}
    return {k: round(float(v.mean()) * 100, 2) for k, v in zones.items()}


def find_logo(path, skip_bottom=False):
    """{"corner", "share"} of the strongest logo in an upload's picture, or None. skip_bottom: the cut trims the
    bottom of this channel's picture anyway (config official_clip_channels.trim_bottom: Movieclips' logo bar)."""
    try:
        scores = corners(path)
        if skip_bottom:
            scores = {k: v for k, v in scores.items() if not k.startswith("bottom")}
    except Exception:  # noqa: BLE001 - an unreadable file is judged by the Checker, never a crash
        return None
    if not scores:
        return None
    corner = max(scores, key=scores.get)
    return {"corner": corner, "share": scores[corner]} if scores[corner] >= LOGO else None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for p in sys.argv[1:]:
        print(p, json.dumps({"corners": corners(p), "logo": find_logo(p)}))
