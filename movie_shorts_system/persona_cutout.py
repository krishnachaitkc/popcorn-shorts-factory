"""Cut the presenter out of the Flow studio clips so the renderer can place him on
whatever background a video uses.

    py persona_cutout.py                    # new or changed clips only
    py persona_cutout.py --force            # redo every clip
    py persona_cutout.py --only neutral,thumbs_up

Input:  ../videos_emote/<emote>.mp4 for every emote in config "canonical_emotes".
Output: ../persona_cutout/<emote>.mkv     lossless RGBA (FFV1), same size and fps
        ../persona_cutout/<emote>.json    face box, used to place him in the frame
        ../persona_cutout/_preview/<emote>.jpg   frames on each background, for review

How the matte is made:
1. isnet-general-use (rembg) gives a coarse person mask for every frame.
2. The camera is locked off and the backdrop is plain, so every frame where the
   backdrop is visible adds to a clean plate of the empty studio. Only pixels that
   look like the backdrop (light, low saturation) count, so a sleeve the model
   missed never gets painted into the plate. Parts the presenter always covers are
   filled smoothly from around them.
2b. The model sometimes drops a raised arm or a strip of sweatshirt for a few frames
   (found 2026-11-13: mind_blown, surprise, frustration, victory, ...), which showed
   as his sleeve vanishing. Pixels that cannot be backdrop (darker than any backdrop,
   or skin-coloured) and that touch his body are added back to the mask.
3. In a thin ring around the mask edge, alpha is solved from each pixel's colour
   against that plate (known-background matting), so hair stays soft.
4. Edge colours are decontaminated: the gray the backdrop mixed into hair and
   shoulders is subtracted, so there is no gray outline on dark or light backgrounds.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
SRC_DIR = (ROOT / CFG.get("persona_source_dir", "../videos_emote")).resolve()
OUT_DIR = (ROOT / CFG.get("persona_cutout_dir", "../persona_cutout")).resolve()
MODEL = "isnet-general-use"

# Distances in source pixels (the Flow clips are 720x1280).
SURE_FG_ERODE = 6      # inside the mask edge by this much is always opaque
RING_DILATE = 8        # alpha is solved up to this far outside the mask edge
CAP_DILATE = 5         # alpha fades to zero past this, which stops backdrop shadows
ML_FLOOR_ERODE = 2     # where the model is sure (this far inside its edge), stay opaque
PLATE_CLEARANCE = 12   # backdrop samples must be this far from the presenter
COLOR_EXTEND = 14      # transparent pixels near the edge keep edge colour for clean scaling
NOISE_FLOOR = 0.05     # compression noise on the backdrop must not become haze
K = 1.0                # the sizes above are for 1280px-tall clips; process() scales them per clip


def S(v):
    """A size from the table above, scaled to the current clip's resolution."""
    return max(1, int(round(v * K)))


def disk(r):
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.strip().split(",")
    num, den = out[2].split("/")
    return int(out[0]), int(out[1]), float(num) / float(den), out[2]


def read_frames(path, w, h):
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE)
    size = w * h * 3
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.wait()


def norm_blur(values, weight, sigma):
    """Weighted Gaussian average: spreads `values` from pixels where weight > 0."""
    num = cv2.GaussianBlur(values * weight[..., None], (0, 0), sigma)
    den = cv2.GaussianBlur(weight, (0, 0), sigma)
    return num / np.maximum(den, 1e-6)[..., None], den


def fill_plate(sums, counts):
    """Average the visible backdrop, then fill never-seen pixels from around them."""
    seen = counts > 0
    plate = np.zeros_like(sums)
    plate[seen] = sums[seen] / counts[seen][:, None]
    h, w = counts.shape
    small = (w // 8, h // 8)
    p_small = cv2.resize(plate, small, interpolation=cv2.INTER_AREA)
    s_small = cv2.resize(seen.astype(np.float32), small, interpolation=cv2.INTER_AREA)
    filled = p_small / np.maximum(s_small, 1e-6)[..., None]
    have = s_small > 0.5
    sigma = 3.0
    while not have.all():
        est, den = norm_blur(filled * have[..., None], have.astype(np.float32), sigma)
        grow = (~have) & (den > 0.02)
        filled[grow] = est[grow]
        have = have | grow
        sigma *= 1.6
        if sigma > 400:
            filled[~have] = filled[have].mean(axis=0)
            break
    full = cv2.resize(filled, (w, h), interpolation=cv2.INTER_CUBIC)
    plate = np.where(seen[..., None], plate, full)
    return cv2.GaussianBlur(plate, (0, 0), 1.5 * K)


def backdrop_like(c):
    """Pixels that could be the studio backdrop: light (it is never darker than about
    0.44) and low saturation. c is RGB float 0-1."""
    mx, mn = c.max(axis=2), c.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1e-3)
    return (mx > 0.40) & (sat < 0.25)


def rescue_dropped(frame, mask, plate):
    """The model mask plus pixels that cannot be backdrop and touch his body: darker
    than any backdrop (sweatshirt, hair) or skin-coloured, and clearly different from
    the plate. Real gaps (backdrop between his arm and head) stay out."""
    c = frame.astype(np.float32) / 255.0
    mx, mn = c.max(axis=2), c.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1e-3)
    d = np.sqrt(((c - plate) ** 2).sum(axis=2))
    not_bg = ((mx < 0.30) & (d > 0.15)) | ((sat > 0.24) & (d > 0.12))
    fg = mask > 127
    cand = cv2.morphologyEx((not_bg | fg).astype(np.uint8), cv2.MORPH_CLOSE, disk(S(4)))
    n, labels, _, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    touches = np.zeros(n, bool)
    touches[np.unique(labels[fg])] = True
    touches[0] = False
    out = mask.copy()
    out[touches[labels] & ~fg] = 255
    return out


def refine(frame, mask, plate):
    """Return (rgb float 0-1 decontaminated, alpha float 0-1) for one frame."""
    c = frame.astype(np.float32) / 255.0
    fg = mask > 127
    fg_u8 = fg.astype(np.uint8)

    # Per-frame exposure drift: scale the plate to this frame's visible backdrop.
    clear = cv2.dilate(fg_u8, disk(S(PLATE_CLEARANCE))) == 0
    sample = clear[::4, ::4]
    if sample.sum() > 500:
        ratio = c[::4, ::4][sample] / np.maximum(plate[::4, ::4][sample], 1e-3)
        gain = np.clip(np.median(ratio, axis=0), 0.85, 1.15)
    else:
        gain = np.ones(3, np.float32)
    b = plate * gain

    sure_fg = cv2.erode(fg_u8, disk(S(SURE_FG_ERODE))).astype(bool)
    ring_outer = cv2.dilate(fg_u8, disk(S(RING_DILATE))).astype(bool)
    ring = ring_outer & ~sure_fg

    # Local foreground colour, spread outward from the confident interior.
    f_hat, den = norm_blur(c, sure_fg.astype(np.float32), 8.0 * K)
    f_hat = np.where((den > 1e-3)[..., None], f_hat, c)

    d = c - b
    f = f_hat - b
    num = (d * f).sum(axis=2)
    sep2 = (f * f).sum(axis=2)
    a_kb = num / np.maximum(sep2, 1e-4)
    a_kb = np.clip((a_kb - NOISE_FLOOR) / (1.0 - 2 * NOISE_FLOOR), 0.0, 1.0)

    # Where foreground and backdrop colours are too close to tell apart, trust the model.
    a_ml = cv2.GaussianBlur(mask.astype(np.float32) / 255.0, (0, 0), 1.0 * K)
    trust = np.clip((np.sqrt(sep2) - 0.05) / 0.10, 0.0, 1.0)
    a_ring = trust * a_kb + (1.0 - trust) * a_ml
    cap = cv2.GaussianBlur(cv2.dilate(fg_u8, disk(S(CAP_DILATE))).astype(np.float32), (0, 0), 2.5 * K)
    a_ring = np.minimum(a_ring, cap)
    # Light hair highlights look like the gray backdrop to the colour solve. Where the
    # model is confident (a little inside its edge) keep them opaque; gaps between
    # curls, where the model is unsure, are still decided by colour.
    floor = np.clip((cv2.erode(mask.astype(np.float32) / 255.0, disk(S(ML_FLOOR_ERODE))) - 0.6) / 0.35, 0.0, 1.0)
    a_ring = np.maximum(a_ring, floor)

    alpha = np.zeros(mask.shape, np.float32)
    alpha[ring] = a_ring[ring]
    alpha[sure_fg] = 1.0

    # Drop specks that are not attached to the presenter.
    n, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0.02).astype(np.uint8), connectivity=8)
    if n > 2:
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        alpha[(labels != biggest) & (labels != 0)] = 0.0

    # Decontaminate: remove the backdrop's share from partially covered pixels.
    a3 = alpha[..., None]
    f_dec = np.clip((c - (1.0 - a3) * b) / np.maximum(a3, 0.05), 0.0, 1.0)
    t = np.clip((alpha - 0.1) / 0.2, 0.0, 1.0)[..., None]
    rgb = np.where(sure_fg[..., None], c, t * f_dec + (1.0 - t) * f_hat)

    # Keep edge colour just outside the edge so scaling never pulls in black or gray.
    extend = cv2.dilate(fg_u8, disk(S(COLOR_EXTEND))).astype(bool)
    rgb = np.where(extend[..., None], rgb, 0.0)
    return rgb, alpha


def face_box(frames_rgb):
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes = []
    for fr in frames_rgb:
        gray = cv2.cvtColor(fr, cv2.COLOR_RGB2GRAY)
        found = cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=6, minSize=(80, 80))
        if len(found):
            boxes.append(max(found, key=lambda r: r[2] * r[3]))
    if not boxes:
        return None
    x, y, w, h = np.median(np.array(boxes, dtype=np.float32), axis=0)
    return {"x": round(float(x), 1), "y": round(float(y), 1), "w": round(float(w), 1), "h": round(float(h), 1),
            "frames_detected": len(boxes)}


ANCHOR_FRAMES = 8  # first third of a second: the shared start pose, before any reaction


def crown_row(alpha):
    """Top of the head: first row with solid alpha in the middle third of the frame."""
    w = alpha.shape[1]
    rows = np.where((alpha[:, w // 3: 2 * w // 3] > 0.5).any(axis=1))[0]
    return int(rows[0]) if len(rows) else None


def refresh_anchors(emote):
    """Re-measure the placement anchors (face box, crown line) from the start pose.
    Every clip starts from the same frame, so this makes every emote land at exactly
    the same size and height; measuring mid-reaction (eyes shut laughing) varied 25%."""
    meta_path = OUT_DIR / f"{emote}.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    w, h = meta["width"], meta["height"]
    src = SRC_DIR / f"{emote}.mp4"
    if src.exists():
        firsts = [f.copy() for _, f in zip(range(ANCHOR_FRAMES), read_frames(src, w, h))]
    else:  # source gone: use the cutout's colour over a gray backdrop
        firsts = []
        for _, f in zip(range(ANCHOR_FRAMES), read_rgba(OUT_DIR / f"{emote}.mkv", w, h)):
            a = f[..., 3:4].astype(np.float32) / 255
            firsts.append((f[..., :3] * a + 120 * (1 - a)).astype(np.uint8))
    crowns = [crown_row(f[..., 3].astype(np.float32) / 255)
              for _, f in zip(range(ANCHOR_FRAMES), read_rgba(OUT_DIR / f"{emote}.mkv", w, h))]
    crowns = [c for c in crowns if c is not None]
    old = (meta.get("face") or {}).get("w"), meta.get("crown_y")
    meta["face"] = face_box(firsts) or meta.get("face")
    meta["crown_y"] = int(np.median(crowns)) if crowns else meta.get("crown_y")
    meta["anchor"] = "start_pose"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"  {emote}: face w {old[0]} -> {meta['face']['w']}, crown {old[1]} -> {meta['crown_y']}")


def read_rgba(path, w, h):
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                            stdout=subprocess.PIPE)
    size = w * h * 4
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 4)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.stdout.close()
        proc.wait()


def preview(path, samples):
    """Frames composited on one wall of each family (bright, calm, moody), side by side:
    a light wall shows a dark outline, a dark wall a light one."""
    tiles = []
    families = CFG.get("background_families") or {n: [n] for n in CFG["backgrounds"]}
    for name in [walls[0] for walls in families.values()]:
        bg = CFG["backgrounds"][name]
        top, bottom = np.array(bg["top"], np.float32), np.array(bg["bottom"], np.float32)
        for rgb, alpha in samples:
            h, w = alpha.shape
            yy = np.linspace(0, 1, h)[:, None, None]
            back = (top * (1 - yy) + bottom * yy) / 255.0
            out = rgb * alpha[..., None] + back * (1 - alpha[..., None])
            tiles.append((out[: int(h * 0.55)] * 255).astype(np.uint8))
    row = np.concatenate(tiles, axis=1)
    im = Image.fromarray(row)
    im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, quality=90)


def process(emote, session, max_frames=None):
    src = SRC_DIR / f"{emote}.mp4"
    w, h, fps, rate = probe(src)
    global K
    K = h / 1280.0  # 1080p clips get 1.5x wider edge bands
    t0 = time.time()

    from rembg import remove

    masks, sums, counts = [], np.zeros((h, w, 3), np.float64), np.zeros((h, w), np.float64)
    early = []
    for i, fr in enumerate(read_frames(src, w, h)):
        if max_frames and i >= max_frames:
            break
        m = np.asarray(remove(Image.fromarray(fr), session=session, only_mask=True), np.uint8)
        masks.append(m)
        clear = (cv2.dilate((m > 127).astype(np.uint8), disk(S(PLATE_CLEARANCE))) == 0) \
            & backdrop_like(fr.astype(np.float32) / 255.0)
        sums[clear] += fr[clear].astype(np.float64) / 255.0
        counts[clear] += 1
        if i < ANCHOR_FRAMES:
            early.append(fr.copy())
        if i % 48 == 0:
            print(f"    {emote}: masked {i} frames, {time.time() - t0:.0f}s", flush=True)
    plate = fill_plate(sums.astype(np.float32), counts.astype(np.float32))

    out = OUT_DIR / f"{emote}.mkv"
    tmp = OUT_DIR / f"{emote}.tmp.mkv"
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}",
         "-r", rate, "-i", "-", "-c:v", "ffv1", "-level", "3", "-slices", "4", "-pix_fmt", "bgra", str(tmp)],
        stdin=subprocess.PIPE)
    samples, crowns, dropped = [], [], []
    pick = {len(masks) // 4, (3 * len(masks)) // 4}
    for i, fr in enumerate(read_frames(src, w, h)):
        if i >= len(masks):
            break
        rgb, alpha = refine(fr, rescue_dropped(fr, masks[i], plate), plate)
        # Self-check: pixels darker than any backdrop can only be him, so they must be
        # opaque. Many transparent ones mean part of him vanished in this frame.
        dropped.append(int(((fr.max(axis=2) < 77) & (alpha < 0.5)).sum()))
        rgba = np.dstack([rgb, alpha])
        enc.stdin.write((rgba * 255.0 + 0.5).astype(np.uint8).tobytes())
        if i in pick:
            samples.append((rgb, alpha))
        if i < ANCHOR_FRAMES:
            crowns.append(crown_row(alpha))
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError(f"{emote}: ffmpeg encode failed")
    tmp.replace(out)

    meta = {
        "emote": emote,
        "source": src.name,
        "width": w, "height": h, "fps": fps, "frames": len(masks),
        "face": face_box(early),
        "crown_y": int(np.median([c for c in crowns if c is not None])) if any(c is not None for c in crowns) else None,
        "anchor": "start_pose",
        "model": MODEL,
        "source_mtime": src.stat().st_mtime,
        "partial": bool(max_frames),
        # frames where more than 3000 dark pixels ended up transparent (should be 0)
        "dropped_frames": sum(d > 3000 for d in dropped),
    }
    if meta["dropped_frames"]:
        worst = int(np.argmax(dropped))
        print(f"  WARNING {emote}: part of him is missing in {meta['dropped_frames']} frames "
              f"(worst: frame {worst}, {dropped[worst]} px). Check the clip before using it.", flush=True)
    (OUT_DIR / f"{emote}.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    preview(OUT_DIR / "_preview" / f"{emote}.jpg", samples)
    print(f"  {emote}: {len(masks)} frames in {time.time() - t0:.0f}s -> {out.name} | face {meta['face']}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="redo clips that are already cut out")
    ap.add_argument("--only", default="", help="comma-separated emotes")
    ap.add_argument("--max-frames", type=int, default=None, help="debug: stop after N frames")
    ap.add_argument("--anchors-only", action="store_true",
                    help="re-measure face box and crown from the start pose for existing cutouts (no re-matting)")
    args = ap.parse_args()

    # Every clip named after a library emote, including extra takes (laughing_2.mp4).
    canonical = set(CFG.get("canonical_emotes", []))
    emotes = sorted(p.stem for p in SRC_DIR.glob("*.mp4") if re.sub(r"_\d+$", "", p.stem) in canonical)
    if args.anchors_only:
        names = [e.strip() for e in args.only.split(",") if e.strip()] or sorted(p.stem for p in OUT_DIR.glob("*.json"))
        for e in names:
            refresh_anchors(e)
        return 0
    if args.only:
        wanted = [e.strip() for e in args.only.split(",") if e.strip()]
        emotes = [e for e in wanted if (SRC_DIR / f"{e}.mp4").exists()]
        missing = set(wanted) - set(emotes)
        if missing:
            print(f"No clip in {SRC_DIR} for: {', '.join(sorted(missing))}")
    todo = []
    for e in emotes:
        meta = OUT_DIR / f"{e}.json"
        if args.force or not meta.exists() or not (OUT_DIR / f"{e}.mkv").exists():
            todo.append(e)
            continue
        done = json.loads(meta.read_text(encoding="utf-8"))
        if done.get("partial") or done.get("source_mtime") != (SRC_DIR / f"{e}.mp4").stat().st_mtime:
            todo.append(e)
    if not todo:
        print("All clips are already cut out. Use --force to redo them.")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    from rembg import new_session

    session = new_session(MODEL)
    print(f"Cutting out: {', '.join(todo)}", flush=True)
    for e in todo:
        process(e, session, args.max_frames)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
