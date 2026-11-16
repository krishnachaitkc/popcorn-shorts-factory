"""Remove the visible "Veo" watermark from the presenter clips, in both the source clips
(videos_emote/*.mp4) and the cutouts (persona_cutout/*.mkv), so it is gone everywhere and a
re-run of the cutout can never bring it back.

How: the watermark is static white-grey text, while everything else moves or is darker. A
pixel that stays bright and colourless in every sampled frame, in the lower part of the
frame, is watermark. That mask is grown a little and each frame is inpainted there.
Originals are copied to _veo_backup/ first.

  py clean_veo.py --preview          # detect only, write a mask sheet to check
  py clean_veo.py                    # clean every clip that has a watermark
  py clean_veo.py --only impressed_2,frustration
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
SRC = PROJECT / "videos_emote"
CUT = PROJECT / "persona_cutout"


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(num) / float(den)


def frames(path, w, h, ch):
    fmt = "rgba" if ch == 4 else "rgb24"
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", fmt, "-"],
                         stdout=subprocess.PIPE)
    size = w * h * ch
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        yield np.frombuffer(buf, np.uint8).reshape(h, w, ch)
    p.wait()


def detect(path):
    """Mask of static, bright, colourless pixels in the lower 45% of the frame."""
    w, h, _ = probe(path)
    allf = list(frames(path, w, h, 3))
    stack = np.stack(allf[::2]).astype(np.int16)
    lum = stack.mean(axis=3)
    spread = stack.max(axis=3) - stack.min(axis=3)
    bright = (lum > 165) & (spread < 40)
    # Marks can fade in at any point and then stay (some only in the last seconds), so a
    # pixel counts if it is bright and colourless in nearly every frame of ANY 2-second window.
    win = max(4, int(round(24 / 2 * 2)))  # 2 s of the sampled (every 2nd) frames at 24 fps
    mask = np.zeros(bright.shape[1:], bool)
    for start in range(0, max(1, bright.shape[0] - win + 1), max(1, win // 2)):
        mask |= bright[start:start + win].mean(axis=0) >= 0.9
    mask[: int(h * 0.55)] = False
    mask = mask.astype(np.uint8) * 255
    # keep text-sized blobs only (drop single noisy pixels and big flat areas)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    keep = np.zeros_like(mask)
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        bw, bh = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
        if 4 <= area <= 25000 and bw <= 420 and bh <= 260:
            keep[lab == i] = 255
    # the letters belong together: only keep blobs that have neighbours (a word, not a speck)
    if keep.any():
        grown = cv2.dilate(keep, np.ones((15, 31), np.uint8))
        n2, lab2, stats2, _ = cv2.connectedComponentsWithStats(grown, 8)
        final = np.zeros_like(keep)
        for i in range(1, n2):
            if stats2[i, cv2.CC_STAT_AREA] > 300:
                region = lab2 == i
                if (keep[region] > 0).sum() >= 20:
                    final[region & (keep > 0)] = 255
        keep = final
    return keep, (w, h)


def grow(mask, px):
    return cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1)))


def clean_file(path, mask, kind, out=None, gate=None):
    w, h, fps = probe(path)
    m = mask if mask.shape == (h, w) else cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    m = grow(m, 5)
    ys, xs = np.nonzero(m)
    if not len(ys):
        return False
    pad = 24
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    roi_mask = m[y0:y1, x0:x1]
    tmp = (out or path).with_suffix(".clean" + path.suffix)
    if kind == "mkv":
        enc = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps),
               "-i", "-", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra", str(tmp)]
        ch = 4
    else:
        enc = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
               "-i", "-", "-i", str(path), "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-preset", "slow",
               "-crf", "14", "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tmp)]
        ch = 3
    p = subprocess.Popen(enc, stdin=subprocess.PIPE)
    core = mask if mask.shape == (h, w) else cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    core = core[y0:y1, x0:x1] > 0
    gate_frames = frames(gate, w, h, 3) if gate is not None else None
    for f in frames(path, w, h, ch):
        f = f.copy()
        rgb = np.ascontiguousarray(f[y0:y1, x0:x1, :3])
        # only where the mark is showing in this frame (it fades in on some clips); for a
        # cutout, judge that on the original clip, where the letters are clearly bright
        ref = rgb
        if gate_frames is not None:
            g = next(gate_frames, None)
            if g is not None:
                ref = g[y0:y1, x0:x1]
        showing = core & (ref.mean(axis=2) > 140)
        if showing.sum() > 3:
            fm = grow(showing.astype(np.uint8) * 255, 5) & roi_mask
            f[y0:y1, x0:x1, :3] = cv2.inpaint(rgb, fm, 6, cv2.INPAINT_TELEA)
            if ch == 4:
                # the matting kept the letters as foreground where they cross the backdrop:
                # rebuild the transparency there from its surroundings too
                alpha = np.ascontiguousarray(f[y0:y1, x0:x1, 3])
                f[y0:y1, x0:x1, 3] = cv2.inpaint(alpha, fm, 6, cv2.INPAINT_TELEA)
        p.stdin.write(f.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"encode failed for {path}")
    return tmp


def redo_cutouts(names):
    """Re-clean the cutouts from the untouched backups (masks from the original clips)."""
    for n in names:
        orig_src, orig_cut = SRC / "_veo_backup" / f"{n}.mp4", CUT / "_veo_backup" / f"{n}.mkv"
        if not (orig_src.exists() and orig_cut.exists()):
            continue
        mask, _ = detect(orig_src)
        if not mask.any():
            continue
        tmp = clean_file(orig_cut, mask, "mkv", out=CUT / f"{n}.mkv", gate=orig_src)
        tmp.replace(CUT / f"{n}.mkv")
        print(f"  re-cleaned cutout {n}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--redo-cutouts", action="store_true", help="re-clean cutouts from _veo_backup")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    names = sorted(p.stem for p in SRC.glob("*.mp4") if not p.stem.startswith("_"))
    if args.only:
        names = [n for n in names if n in args.only.split(",")]
    if args.redo_cutouts:
        redo_cutouts(names)
        return
    sheet = []
    found = {}
    for n in names:
        mask, (w, h) = detect(SRC / f"{n}.mp4")
        px = int((mask > 0).sum())
        found[n] = mask
        print(f"{n:14} watermark pixels: {px}", flush=True)
        if args.preview:
            ys, xs = np.nonzero(mask)
            if len(ys):
                cy, cx = int(ys.mean()), int(xs.mean())
                y0, x0 = max(0, cy - 90), max(0, cx - 160)
                first = next(frames(SRC / f"{n}.mp4", w, h, 3))
                tile = first[y0:y0 + 180, x0:x0 + 320].copy()
                tile[mask[y0:y0 + 180, x0:x0 + 320] > 0] = (255, 0, 255)
                tile = cv2.putText(np.ascontiguousarray(tile), n, (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 0), 1)
                sheet.append(cv2.copyMakeBorder(tile, 0, 180 - tile.shape[0], 0, 320 - tile.shape[1], cv2.BORDER_CONSTANT))
    if args.preview:
        if sheet:
            rows = [np.hstack(sheet[i:i + 5] + [np.zeros_like(sheet[0])] * (5 - len(sheet[i:i + 5])))
                    for i in range(0, len(sheet), 5)]
            out = ROOT / "out" / "veo_masks.png"
            cv2.imwrite(str(out), cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR))
            print(f"Mask sheet: {out}")
        return

    (SRC / "_veo_backup").mkdir(exist_ok=True)
    (CUT / "_veo_backup").mkdir(exist_ok=True)
    for n, mask in found.items():
        if not mask.any():
            continue
        src, cut, meta = SRC / f"{n}.mp4", CUT / f"{n}.mkv", CUT / f"{n}.json"
        for f, bdir in ((src, SRC / "_veo_backup"), (cut, CUT / "_veo_backup")):
            if f.exists() and not (bdir / f.name).exists():
                shutil.copy2(f, bdir / f.name)
        new_src = clean_file(src, mask, "mp4")
        new_src.replace(src)
        if cut.exists():
            new_cut = clean_file(cut, mask, "mkv")
            new_cut.replace(cut)
            # the cutout already matches the cleaned source: record the new source time so the
            # cutout step does not redo 15 minutes of matting for nothing
            if meta.exists():
                data = json.loads(meta.read_text(encoding="utf-8"))
                data["source_mtime"] = src.stat().st_mtime
                data["veo_cleaned"] = True
                meta.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"  cleaned {n}", flush=True)


if __name__ == "__main__":
    main()
