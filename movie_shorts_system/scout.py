# -*- coding: utf-8 -*-
"""The proven video as a map, and the cut done right (2026-11-16 rebuild).

    py scout.py reference <id>          # the proven Short this pick copies: sheet, title, its own words

A proven pick stands on a competitor's Short that already worked. That Short shows exactly which moment of the
film it used, so it is the best guide there is: the card is written about that moment, and the clip is the same
footage found in a clean upload (we never re-use the competitor's own edit: it carries their text and frame).

The Maker finds the same footage by eye, the Short's sheet next to each candidate's (a thumbnail matcher was
tried on 2026-11-16 and could not tell the film from a competitor's talking presenter, so it is not used).

The rest is the cut itself, all measured on the downloaded footage, never guessed:
- `framing`: where the 3:2 clip window sits across a wide picture so nobody who matters is cut off; when the
  people span more than the window, the whole picture is shown ("wide": soft bands above and below).
- `shots` and `snap`: the cut starts and ends on shot changes and never in the middle of a spoken line.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import clip_finder as cf  # noqa: E402
import pipeline as pl  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ASPECT = 960 / 640          # our clip window


def _run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)


def video_size(video):
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                "-of", "csv=p=0", str(video)], timeout=60).stdout.decode().strip()
    try:
        w, h = (int(v) for v in out.split(",")[:2])
        return w, h
    except ValueError:
        return 0, 0


# ---------------------------------------------------------------- the proven Short

def reference(cid):
    """The proven Short a pick copies: downloaded small, a sheet every 0.5 s, its title and description.
    Saved to pipeline/clips/<id>/reference.json (once; the Short does not change)."""
    card = pl.load(cid)
    url = (card.get("content") or {}).get("inspired_by") or ""
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", url)
    if not m:
        return None
    vid = m.group(1)
    folder = cf.CLIPS / cid
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "reference.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("id") == vid and (folder / f"ref_{vid}.mp4").exists():
            return data
    video = folder / f"ref_{vid}.mp4"
    if not video.exists():
        cf.ytdlp(["-f", "bv*[height<=640][ext=mp4]+ba/b[height<=640]/b", "--merge-output-format", "mp4",
                  "--no-playlist", "-o", str(video), f"https://www.youtube.com/watch?v={vid}"], timeout=300)
    info = cf.ytdlp(["--skip-download", "--no-playlist", "--print", "%(title)s\t%(channel)s\t%(duration)s\t"
                     "%(view_count)s\t%(description)s", f"https://www.youtube.com/watch?v={vid}"], timeout=60)
    parts = (" ".join(info)).split("\t") if info else []
    data = {"id": vid, "url": f"https://www.youtube.com/shorts/{vid}", "title": parts[0] if parts else "",
            "channel": parts[1] if len(parts) > 1 else "", "views": parts[3] if len(parts) > 3 else "",
            "description": (parts[4] if len(parts) > 4 else "")[:500], "sheet": None, "video": None}
    if video.exists():
        length = cf.media_length(video)
        data["video"] = video.name
        data["sheet"] = cf.sheet(video, folder, "reference", 0, max(0.0, length - 0.1), 0.5, cols=6, width=220)
        data["length"] = round(length, 1)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


# ---------------------------------------------------------------- framing: nobody cut off

def picture_box(video, start, duration):
    """The film picture inside a frame, without letterbox bars: (x, y, w, h) in the file's pixels."""
    run = _run(["ffmpeg", "-v", "info", "-ss", f"{start}", "-t", f"{duration}", "-i", str(video),
                "-vf", "cropdetect=24:2:0", "-f", "null", "-"], timeout=180)
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", run.stderr.decode("utf-8", "replace"))
    w, h = video_size(video)
    if not found:
        return 0, 0, w, h
    cw, ch, cx, cy = map(int, found[-1])
    if cw < w * 0.5 or ch < h * 0.4:                                # a dark shot fooled it
        return 0, 0, w, h
    return cx, cy, cw, ch


_CASCADES = {}


def people(video, start, duration, box, n=8):
    """The faces in the picture over the cut, as fractions of the picture width: [(x0, x1, size)]. A face must
    be found in at least two of the n frames (one-frame finds are mostly curtains and lamps)."""
    import cv2
    for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        if name not in _CASCADES:
            _CASCADES[name] = cv2.CascadeClassifier(cv2.data.haarcascades + name)
    bx, by, bw, bh = box
    if not (bw and bh):
        return []
    hits = []                                                        # (frame, x0, x1, size)
    for k in range(n):
        t = start + (k + 0.5) * duration / n
        raw = _run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                    "-vf", f"crop={bw}:{bh}:{bx}:{by},format=gray", "-f", "rawvideo", "-"], timeout=60).stdout
        if len(raw) < bw * bh:
            continue
        img = np.frombuffer(raw[:bw * bh], np.uint8).reshape(bh, bw)
        for name, flip in (("haarcascade_frontalface_default.xml", False), ("haarcascade_profileface.xml", False),
                           ("haarcascade_profileface.xml", True)):
            src = np.ascontiguousarray(img[:, ::-1] if flip else img)
            for x, _, fw, _ in _CASCADES[name].detectMultiScale(src, 1.1, 5, minSize=(max(16, bh // 14),) * 2):
                x = bw - x - fw if flip else x
                hits.append((k, x / bw, (x + fw) / bw, fw / bw))
    out = []
    for k, x0, x1, size in hits:
        mid = (x0 + x1) / 2
        seen = {h[0] for h in hits if abs((h[1] + h[2]) / 2 - mid) <= max(0.06, size) and 0.6 <= h[3] / size <= 1.6}
        if len(seen) >= 2:
            out.append((round(float(x0), 3), round(float(x1), 3), round(float(size), 3)))
    return out


def framing(box, faces, aspect=ASPECT):
    """Where the 3:2 window sits across the picture. Returns {"fit": "fill"|"wide", "x": 0-1, "why"}: x is the
    window's position across the spare width (0 left edge, 0.5 centre, 1 right edge)."""
    _, _, bw, bh = box
    if not bw or not bh or bw / bh <= aspect + 0.01:
        return {"fit": "fill", "x": 0.5, "why": "the picture is no wider than the window"}
    win = (bh * aspect) / bw                                         # the window's width, as a share of the picture
    if not faces:
        return {"fit": "fill", "x": 0.5, "why": "no faces found: centred"}
    big = max(f[2] for f in faces)                                   # the faces that matter: a crowd in the back
    main = [f for f in faces if f[2] >= big * 0.45]                  # does not steer the frame
    left, right = min(f[0] for f in main), max(f[1] for f in main)
    if right - left > win * 0.98:
        return {"fit": "wide", "x": 0.5, "why": f"the people span {right - left:.0%} of the picture, the window "
                                                f"{win:.0%}: the whole picture is shown"}
    pos = min(max((left + right) / 2 - win / 2, 0.0), 1.0 - win)      # the window's left edge, centred on them
    return {"fit": "fill", "x": round(float(pos / (1.0 - win)), 3),
            "why": f"window on the people ({left:.0%}-{right:.0%})"}


# ---------------------------------------------------------------- clean cuts

def shots(video, start, end, threshold=0.2):
    """Times (in the file) where the shot changes between start and end. 0.2: a cut between two dark shots
    scores well under 0.3 (13 Kiss Kiss Bang Bang's cut to Harry at 7.6 s was missed at 0.32)."""
    run = _run(["ffmpeg", "-v", "info", "-ss", f"{max(0.0, start):.2f}", "-t", f"{end - start:.2f}", "-i", str(video),
                "-vf", f"select='gt(scene\\,{threshold})',showinfo", "-f", "null", "-"], timeout=180)
    out = []
    for t in re.findall(r"pts_time:([\d.]+)", run.stderr.decode("utf-8", "replace")):
        t = round(max(0.0, start) + float(t), 2)
        if not out or t - out[-1] >= 0.3:                            # a flash or a whip pan counts once
            out.append(t)
    return out


def snap(start, duration, cuts, cues=(), lo=4.0, hi=14.0, wait=1.5):
    """Clean ends for a cut, keeping it lo-hi s. cuts: shot-change times; cues: [{"start", "end"}] lines said or
    sung (heard by audio_check, else the subtitles). wait: how far the end may move to let a line finish (longer
    for a card about singing or a line: the viewer must hear it whole).
    - The start goes onto a nearby shot change, and out of the middle of a line: back to the line's start when
      that is close and in the same shot, else just after the line when that is close; a long speech is joined
      mid-way rather than moving far from the picked moment.
    - The end never cuts a line in half: it waits for the line to finish, or comes before it.
    - Then the end goes onto a nearby shot change, or before a split-second of the next shot, when that cuts no
      line. Returns (start, duration, notes)."""
    notes = []

    def mid_line(t):
        return next((q for q in cues if q["start"] + 0.05 < t < q["end"] - 0.05), None)

    def clear_of_next(q, t):
        """t, moved back when the next line begins before it: between the two lines, never inside the next one.
        Heard lines carry margins (audio_check.snap_cues) that overlap when one follows close on another: letting
        "There's no such thing as good girls." finish ran into the next sung word, "You", and the same cut was
        refused three times (Heartland, 2026-11-18)."""
        nxt = min((n["start"] for n in cues if n["start"] > q["start"] and q["end"] - 0.5 < n["start"] < t),
                  default=None)
        if nxt is None:
            return t
        return nxt if nxt >= q["end"] else round((q["end"] + nxt) / 2, 2)

    near = [c for c in cuts if abs(c - start) <= 0.6 and not mid_line(c)]
    if near:
        new = min(near, key=lambda c: abs(c - start))
        if abs(new - start) > 0.05:
            notes.append(f"start moved {new - start:+.2f}s onto the shot change")
        start = new
    q = mid_line(start)
    if q:
        crossed = [c for c in cuts if q["start"] + 0.05 < c <= start]     # going back would show the old shot
        if start - q["start"] <= 1.5 and not crossed:
            new = q["start"]
        elif q["end"] + 0.1 - start <= 2.0:
            new = clear_of_next(q, q["end"] + 0.1)
        else:
            new = None                                                # a long speech: joined mid-way, as picked
        if new is not None:
            if new > start:                                           # just after the line: onto a shot change
                after = [c for c in cuts if new <= c <= new + 0.6 and not mid_line(c)]   # right after it, if any
                new = after[0] if after else new
            notes.append(f"start moved {new - start:+.2f}s out of the middle of a line")
            start = new
    end = start + duration
    q = mid_line(end)
    if q:
        if q["end"] + 0.15 - start <= hi and q["end"] - end <= wait:
            new = clear_of_next(q, q["end"] + 0.15)
            notes.append(f"end moved {new - end:+.2f}s to let the line finish")
            end = new
        elif q["start"] - 0.1 - start >= lo:
            notes.append(f"end moved {q['start'] - 0.1 - end:+.2f}s to before an unfinished line")
            end = q["start"] - 0.1
    near = [c for c in cuts if lo <= c - 0.04 - start <= hi and not mid_line(c - 0.04) and abs(c - end) <= 0.8]
    if near:
        new = min(near, key=lambda c: abs(c - end)) - 0.04              # the last frame of the old shot
        if abs(new - end) > 0.05:
            notes.append(f"end moved {new - end:+.2f}s onto the shot change")
        end = new
    duration = min(max(end - start, lo), hi)
    return round(start, 2), round(duration, 2), notes


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("reference")
    p.add_argument("ref")
    args = ap.parse_args(argv)
    cid = pl.resolve(args.ref)
    print(json.dumps(reference(cid), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
