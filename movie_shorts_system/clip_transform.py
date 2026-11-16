import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
TMP = Path(tempfile.gettempdir()) / "opencode" / "clip_transform"

LOOKS = {
    "clean": "eq=contrast=1.06:saturation=1.08:brightness=0.015,unsharp=5:5:0.6",
    "cinematic": "eq=contrast=1.08:saturation=1.14:brightness=0.03,unsharp=5:5:0.7,vignette=PI/6",
    "punch": "eq=contrast=1.10:saturation=1.18:brightness=0.03,unsharp=5:5:1.0",
    "none": "",
}


def run(cmd):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True)


def download(url, cookies_from_browser=None):
    TMP.mkdir(parents=True, exist_ok=True)
    for old in TMP.glob("*.mp4"):
        old.unlink()
    outtmpl = TMP / "%(id)s.%(ext)s"
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f", "bv*[height<=1080]+ba/b[height<=1080]",
        "--merge-output-format", "mp4",
        "-o", str(outtmpl),
    ]
    if cookies_from_browser:
        cmd += ["--cookies-from-browser", cookies_from_browser]
    cmd.append(url)
    run(cmd)
    files = sorted(TMP.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError(f"yt-dlp produced no mp4 for {url}")
    return files[0]


def detect_crop(src, start, duration):
    cmd = [
        "ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(duration),
        "-i", str(src), "-vf", "cropdetect=24:16:0", "-f", "null", "-",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    matches = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", p.stderr)
    if not matches:
        return None
    return tuple(int(v) for v in matches[-1])


def crop_to_aspect(box, aspect):
    x, y, w, h = box
    if w > h * aspect:
        nw = int(h * aspect)
        x += (w - nw) // 2
        w = nw
    elif h > w / aspect:
        nh = int(w / aspect)
        y += (h - nh) // 2
        h = nh
    return x, y, w, h


def main():
    ap = argparse.ArgumentParser(description="Download + transform a movie clip into a 960x640 Shorts layer.")
    ap.add_argument("--input", required=True, help="Local video path or public URL")
    ap.add_argument("--out", default=None, help="Output mp4; default clips/<source>_<look>.mp4")
    ap.add_argument("--look", default="cinematic", choices=sorted(LOOKS))
    ap.add_argument("--start", default="0", help="Start timestamp, e.g. 00:00:12 or 12")
    ap.add_argument("--duration", type=float, default=6.0, help="Trim length in seconds")
    ap.add_argument("--mirror", action="store_true", help="Mirror the clip (skip this for clips with burned-in text/watermarks)")
    ap.add_argument("--trim-bottom-pct", type=float, default=0.0, help="Crop this fraction off the source bottom before the 3:2 crop")
    ap.add_argument("--trim-top-pct", type=float, default=0.0, help="Crop this fraction off the source top before the 3:2 crop (letterbox bar)")
    ap.add_argument("--crop-y-pct", type=float, default=0.5, help="Vertical center of the 3:2 crop, 0=top, 1=bottom")
    ap.add_argument("--trim-final-bottom-pct", type=float, default=0.0, help="Crop this fraction off the final 3:2 frame, e.g. 0.05 to remove a bottom watermark")
    ap.add_argument("--crop-box", default=None, help="Exact source crop as x,y,w,h, e.g. 0,560,1080,500 for the movie area")
    ap.add_argument("--auto-crop", action="store_true", help="Detect and remove baked-in black bars before the 3:2 crop")
    ap.add_argument("--cookies-from-browser", default=None, help="e.g. chrome, edge, firefox")
    ap.add_argument("--width", type=int, default=960)
    ap.add_argument("--height", type=int, default=640)
    ap.add_argument("--mute", action="store_true", help="Remove source audio (default: keep)")
    ap.add_argument("--crf", default="18", help="H.264 quality; lower is better")
    args = ap.parse_args()

    if args.input.startswith(("http://", "https://")):
        src = download(args.input, args.cookies_from_browser)
    else:
        src = Path(args.input).expanduser()
        if not src.exists():
            raise FileNotFoundError(src)

    if args.out:
        out = Path(args.out).expanduser()
    else:
        CLIPS.mkdir(exist_ok=True)
        out = CLIPS / f"{src.stem}_{args.look}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    vf = []
    if args.mirror:
        vf.append("hflip")
    crop_y = min(1.0, max(0.0, args.crop_y_pct))
    box = None
    if args.crop_box:
        try:
            box = tuple(int(v.strip()) for v in args.crop_box.split(","))
        except ValueError as exc:
            raise ValueError("--crop-box must be x,y,w,h in source pixels") from exc
    elif args.auto_crop:
        detected = detect_crop(src, args.start, args.duration)
        if detected:
            cw, ch, cx, cy = detected
            box = crop_to_aspect((cx, cy, cw, ch), args.width / args.height)
            print(f"auto-crop: {detected} -> {box}", flush=True)

    if box:
        bx, by, bw, bh = box
        vf += [f"crop={bw}:{bh}:{bx}:{by}", f"scale={args.width}:{args.height}", "setsar=1", "fps=30"]
        if args.trim_final_bottom_pct > 0:
            keep = max(0.7, 1.0 - args.trim_final_bottom_pct)
            vf.append(f"crop={args.width}:{args.height}*{keep:.4f}:0:0")
            vf.append(f"scale={args.width}:{args.height}")
    else:
        if args.trim_bottom_pct > 0 or args.trim_top_pct > 0:
            keep = max(0.5, 1.0 - args.trim_bottom_pct - args.trim_top_pct)
            vf.append(f"crop=iw:ih*{keep:.4f}:0:ih*{args.trim_top_pct:.4f}")
        vf += [
            f"scale={args.width}:{args.height}:force_original_aspect_ratio=increase",
            f"crop={args.width}:{args.height}:0:(ih-{args.height})*{crop_y:.4f}",
            "setsar=1",
            "fps=30",
        ]
        if args.trim_final_bottom_pct > 0:
            keep = max(0.7, 1.0 - args.trim_final_bottom_pct)
            vf.append(f"crop={args.width}:{args.height}*{keep:.4f}:0:0")
            vf.append(f"scale={args.width}:{args.height}")
    look = LOOKS[args.look]
    if look:
        vf.append(look)

    cmd = [
        "ffmpeg", "-y", "-loglevel", "warning",
        "-ss", str(args.start),
        "-i", str(src),
        "-t", str(args.duration),
        "-vf", ",".join(vf),
        "-c:v", "libx264", "-preset", "medium", "-crf", str(args.crf),
        "-pix_fmt", "yuv420p",
    ]
    if args.mute:
        cmd += ["-an"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    cmd.append(str(out))
    run(cmd)

    print(f"\nSource: {src}")
    print(f"Output: {out}")
    print(f"Look: {args.look} | mirror: {args.mirror} | audio: {not args.mute} | crop_y: {crop_y:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
