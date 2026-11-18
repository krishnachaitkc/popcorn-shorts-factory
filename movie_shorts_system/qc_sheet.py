# -*- coding: utf-8 -*-
"""QC sheet + final look: what a viewer sees on a phone, for the Checker, and the gate after it.

    py qc_sheet.py build <id> [--video PATH]      # key frames with YouTube's phone buttons drawn on top
    py qc_sheet.py check <id> [answer.json]       # verify an answer, change nothing
    py qc_sheet.py apply <id> [answer.json] [--by checker|t3]

`build` takes the rendered video (render.file on the card, or --video), picks the frames that matter
(the first frame people scroll past, the moment each emoji pin pops, the middle, the end) and draws the
Shorts player on each one: the top bar, the button column on the right, the channel, title and sound
line at the bottom (config phone_overlay). It also measures the facts a sheet can't show: length, size,
frame rate, loudness. Everything goes to pipeline/qc/<id>/: sheet.jpg, report.json and the Checker's task.

The Checker answers each question yes or no. A video passes only if every answer is yes and the verdict
is pass. A fail never throws the pick away: it goes back for a fix (to clip_ready for anything visual,
to drafted for the text), with the Checker's hint; it is rejected only if it can't be fixed.
"""
import argparse
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

QC = pl.PIPE / "qc"
QUESTIONS = {
    # Our first six Shorts (2026-11-17): the face close-up held 39% of viewers, the bright famous action 11%, the
    # dark or wide openings 3%, the black one never got shown. "Would a fan stop scrolling?" passed all of them.
    "first_frame_hooks": "In the first frames (0.15 s and 1 s), does a face, the action, or the thing the card is about "
                         "fill a big part of the clip, bright enough to see at a glance on a phone? Answer false for "
                         "a dark or murky shot, a wide shot where the people are small, someone seen from behind, an "
                         "empty set, a black screen or a title card.",
    "text_readable": "Can every word on the card and the label be read on a phone, at a glance?",
    "right_moment": "Does the clip show the moment the fact is about, or the scene it happens in?",
    "nothing_hidden": "Is nothing important under YouTube's buttons, title or progress bar (the drawn zones)?",
    "pin_ok": "Is the emoji at the spot, small, off every face, the label true of what is on screen (nothing "
              "the clip does not show), and in a calm corner?",
    "framed_ok": "Is everyone who matters fully in the clip (no face or head cut off by its edge), and does the "
                 "clip start and end cleanly (no split-second of another shot)?",
    "reaction_fits": "Does the presenter's reaction fit what happens in the clip?",
    "no_glitches": "No glitches: no black frames, stretched picture, leftover logo, cut-off text or broken cutout?",
    "worth_sharing": "Would a movie fan send this to a friend?",
}
FIX_TO = {"clip": "clip_ready", "look": "clip_ready", "text": "drafted"}
NO_PIN_NOTE = "This video has no emoji pin, on purpose (a wrong one was dropped): answer `pin_ok` true."


def run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def probe(video):
    r = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
             "-of", "json", str(video)])
    data = json.loads(r.stdout or "{}")
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    num, _, den = (v.get("r_frame_rate") or "0/1").partition("/")
    return {"duration": round(float(data.get("format", {}).get("duration") or 0), 2),
            "width": v.get("width"), "height": v.get("height"),
            "fps": round(float(num) / float(den or 1), 2) if num else 0,
            "audio": any(s.get("codec_type") == "audio" for s in data.get("streams", []))}


def loudness(video):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-af", "ebur128", "-f", "null", "-"], timeout=180)
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", r.stderr)
    return float(m[-1]) if m else None


def key_times(duration, callouts):
    """First frame, every pin's moment, the middle, three quarters, the end: what decides a scroll."""
    times = [0.15, 1.0, duration / 2, duration * 0.75, max(0.0, duration - 0.3)]
    try:
        pins = [c for c in json.loads(callouts or "[]") if isinstance(c, dict) and c.get("emoji")]
    except ValueError:
        pins = []
    clip_start = float(pl.CFG.get("layout", {}).get("clip_delay", 0) or 0)
    for c in pins:
        times.append(clip_start + float(c.get("start", 0)) + 0.6)      # emoji in, label rising
        times.append(clip_start + float(c.get("start", 0)) + 1.0)      # both settled
    out = []
    for t in sorted(t for t in times if 0 <= t <= duration):
        if all(abs(t - o) > 0.35 for o in out):
            out.append(round(t, 2))
    return out


def grab(video, t, width=1080):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                       capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    from PIL import Image
    return Image.open(io.BytesIO(r.stdout)).convert("RGB") if r.stdout else None


def phone(frame):
    """The frame as it looks in the Shorts player: YouTube's own buttons and text drawn on top, and the
    zones they cover outlined, so anything of ours underneath stands out."""
    from PIL import Image, ImageDraw, ImageFont
    zones = {k: v for k, v in pl.CFG.get("phone_overlay", {}).items() if not k.startswith("_")}
    w, h = frame.size
    sx, sy = w / 1080, h / 1920
    base = frame.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/seguisb.ttf", int(30 * sy))
        small = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", int(26 * sy))
    except OSError:
        font = small = ImageFont.load_default()

    def box(name):
        x0, y0, x1, y1 = zones[name]
        return (int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy))

    if "bottom_text" in zones:                       # the player's dark gradient behind its text
        x0, y0, x1, y1 = box("bottom_text")
        for i in range(y1 - y0):
            d.line([(0, y0 + i), (w, y0 + i)], fill=(0, 0, 0, int(110 * i / max(1, y1 - y0))))
        d.ellipse((x0 + 24 * sx, y0 + 30 * sy, x0 + 84 * sx, y0 + 90 * sy), fill=(255, 255, 255, 230))
        d.text((x0 + 100 * sx, y0 + 40 * sy), "@popcornbuddiesofficial", font=font, fill=(255, 255, 255, 255))
        d.rounded_rectangle((x0 + 500 * sx, y0 + 34 * sy, x0 + 680 * sx, y0 + 90 * sy), radius=int(28 * sy),
                            fill=(255, 255, 255, 240))
        d.text((x0 + 530 * sx, y0 + 42 * sy), "Subscribe", font=font, fill=(15, 15, 15, 255))
        d.text((x0 + 24 * sx, y0 + 120 * sy), "Video title shows here, one or two lines", font=small,
               fill=(255, 255, 255, 255))
        d.text((x0 + 24 * sx, y0 + 175 * sy), "\u266b Original sound", font=small, fill=(255, 255, 255, 230))
    if "right_buttons" in zones:
        x0, y0, x1, y1 = box("right_buttons")
        cx = (x0 + x1) // 2
        labels = ["Like", "Dislike", "Comments", "Share", "Remix"]
        step = (y1 - y0) / (len(labels) + 0.6)
        for i, lab in enumerate(labels):
            cy = int(y0 + step * (i + 0.5))
            r = int(42 * sx)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(40, 40, 40, 170))
            d.text((cx, cy + r + 4 * sy), lab, font=small, fill=(255, 255, 255, 255), anchor="mt")
        d.rounded_rectangle((cx - 36 * sx, y1 - 70 * sy, cx + 36 * sx, y1 + 2 * sy), radius=int(10 * sx),
                            fill=(60, 60, 60, 230))
    if "top" in zones:
        x0, y0, x1, y1 = box("top")
        for i, cx in enumerate((w - 210 * sx, w - 120 * sx, w - 40 * sx)):
            d.ellipse((cx - 22 * sx, y0 + 50 * sy, cx + 22 * sx, y0 + 94 * sy), outline=(255, 255, 255, 230),
                      width=max(2, int(4 * sx)))
    if "progress" in zones:
        x0, y0, x1, y1 = box("progress")
        d.rectangle((x0, y1 - int(8 * sy), x1, y1), fill=(255, 255, 255, 90))
        d.rectangle((x0, y1 - int(8 * sy), int(x1 * 0.35), y1), fill=(255, 0, 0, 230))
    for name in zones:                                 # outline every covered zone
        x0, y0, x1, y1 = box(name)
        for i in range(x0, x1, int(24 * sx) or 1):
            d.line([(i, y0), (min(i + 12 * sx, x1), y0)], fill=(255, 64, 64, 230), width=max(2, int(3 * sx)))
            d.line([(i, y1 - 1), (min(i + 12 * sx, x1), y1 - 1)], fill=(255, 64, 64, 230), width=max(2, int(3 * sx)))
        for j in range(y0, y1, int(24 * sy) or 1):
            d.line([(x0, j), (x0, min(j + 12 * sy, y1))], fill=(255, 64, 64, 230), width=max(2, int(3 * sx)))
            d.line([(x1 - 1, j), (x1 - 1, min(j + 12 * sy, y1))], fill=(255, 64, 64, 230), width=max(2, int(3 * sx)))
    return Image.alpha_composite(base, layer).convert("RGB")


def sheet_image(frames, cols=4, cell_w=360):
    from PIL import Image, ImageDraw, ImageFont
    cell_h = int(cell_w * 16 / 9)
    rows = (len(frames) + cols - 1) // cols
    gap, head = 10, 34
    img = Image.new("RGB", (cols * (cell_w + gap) + gap, rows * (cell_h + head + gap) + gap), (16, 18, 22))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    for i, (t, label, fr) in enumerate(frames):
        x = gap + (i % cols) * (cell_w + gap)
        y = gap + (i // cols) * (cell_h + head + gap)
        d.text((x + 2, y + 6), f"{t:5.2f}s  {label}", font=font, fill=(255, 212, 0))
        img.paste(fr.resize((cell_w, cell_h)), (x, y + head))
    return img


def build(cid, video=None):
    card = pl.load(cid)
    path = Path(video) if video else pl.resolve_file((card.get("render") or {}).get("file") or f"out/{cid}.mp4")
    if not path.exists():
        raise pl.CardError(f"no rendered video for {cid} ({path}); render it first or pass --video")
    info = probe(path)
    info["loudness_lufs"] = loudness(path) if info["audio"] else None
    times = key_times(info["duration"], card["content"].get("callouts"))
    frames, labels = [], {}
    pins = [round(float(pl.CFG.get("layout", {}).get("clip_delay", 0) or 0) + float(c.get("start", 0)), 2)
            for c in (json.loads(card["content"].get("callouts") or "[]") or []) if isinstance(c, dict)]
    for t in times:
        label = ("first frame" if t < 0.5 else "end" if t >= info["duration"] - 0.5 else
                 "pin" if any(0.4 <= t - p <= 1.1 for p in pins) else "")
        fr = grab(path, t)
        if fr:
            frames.append((t, label, phone(fr)))
            labels[t] = label
    folder = QC / cid
    folder.mkdir(parents=True, exist_ok=True)
    sheet_image(frames).save(folder / "sheet.jpg", quality=86)
    if frames:
        frames[0][2].save(folder / "first_frame.jpg", quality=90)
    warnings = []
    if info["width"] != 1080 or info["height"] != 1920:
        warnings.append(f"size is {info['width']}x{info['height']}, not 1080x1920")
    if not info["audio"]:
        warnings.append("no sound track")
    elif info["loudness_lufs"] is not None and abs(info["loudness_lufs"] + 16) > 2:
        warnings.append(f"loudness {info['loudness_lufs']} LUFS; the target is -16")
    if not 4 <= info["duration"] <= 60:
        warnings.append(f"length {info['duration']} s")
    report = {"id": cid, "built_at": pl.now(), "video": str(path), "facts": info, "frames": times,
              "labels": labels, "warnings": warnings, "look": pl.look_rendered(card),
              "content": {k: card["content"].get(k) for k in ("movie", "year", "fact", "title", "callouts")}}
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "task.md").write_text(task_text(report, folder), encoding="utf-8")
    return report


CLASSIC_PARTS = """- Ours, on purpose: the white fact card with its series tab; the clip with its emoji pin and small label
  (a clip that shows the whole picture has soft blurred bands above and below it: ours, not letterbox bars);
  our comment box (avatar, POPCORN BUDDIES, the take); the presenter; and our red SUBSCRIBE button with the
  bell, which pops in at about 3 s (so the earliest frames have no button, on purpose), turns into
  SUBSCRIBED with a small emoji burst once, and stays SUBSCRIBED to the end. The owner chose that button
  and where it sits; a frame caught mid-change can show both words blended. Judge whether these look right,
  not whether they should exist."""

FULL_PARTS = """- Ours, on purpose: this video is in the FULL-SCREEN look (the owner's test, 2026-11-19). The film fills
  the whole frame, cropped to a tall window that follows the faces shot by shot, with our hook in big white
  and yellow letters in the lower third over a soft dark fade. There is no fact card, no presenter, no
  comment box, no emoji pin and no subscribe button in this look, on purpose: answer `pin_ok` and
  `reaction_fits` true. `text_readable` is about the hook. `framed_ok` and `first_frame_hooks` matter most
  here: the crop must keep the face or the action that matters in frame, from the very first frame."""


def task_text(report, folder):
    qs = "\n".join(f"- `{k}`: {v}" for k, v in QUESTIONS.items())
    example = {"verdict": "pass", "answers": {k: True for k in QUESTIONS}, "problems": [], "fix": "", "fix_hint": "",
               "fixable": True}
    facts = report["facts"]
    return f"""# Final look: {report['content']['movie']} ({report['id']})

Look at `{folder / 'sheet.jpg'}` the way a viewer on a phone would. Each frame shows YouTube's own buttons
and text drawn on top, with the zones they cover outlined in red. Time and size: {facts['duration']} s,
{facts['width']}x{facts['height']}, {facts['fps']} fps, loudness {facts.get('loudness_lufs')} LUFS.
Script warnings: {'; '.join(report['warnings']) or 'none'}.
{NO_PIN_NOTE if str(report['content'].get('callouts') or '').strip() == pl.NO_PIN else ''}

What is on each frame:
- Drawn on the sheet for this check, NOT in the video, so never report them: the red dashed zone outlines;
  the three circles at the top right; the grey circles labelled Like, Dislike, Comments, Share, Remix and
  the grey square under them; at the bottom the white circle, "@popcornbuddiesofficial", the white
  "Subscribe" pill, "Video title shows here, one or two lines" and "Original sound"; the progress line along
  the bottom edge. They only show where YouTube's own player sits on a phone.
{FULL_PARTS if report.get('look') == 'full' else CLASSIC_PARTS}

The fact on the card: {report['content']['fact']}

Answer every question true or false:
{qs}

The verdict is pass only if every answer is true. If not, list the problems, say what needs fixing
(`fix`: "clip" for the moment or framing, "look" for the pin, reaction or layout, "text" for the words)
and how (`fix_hint`). A false `first_frame_hooks` is a "clip" fix: start the cut on such a shot. `fixable` is false only if no fix can save it. Write only JSON to
`{folder / 'answer.json'}`:

```json
{json.dumps(example, indent=2)}
```
"""


def verify(answer):
    problems = []
    if not isinstance(answer, dict):
        return {"verdict": "fail", "problems": ["the answer is not a JSON object"], "fix": "look", "fix_hint": "",
                "fixable": True}
    answers = answer.get("answers") or {}
    missing = [k for k in QUESTIONS if not isinstance(answers.get(k), bool)]
    if missing:
        problems.append(f"unanswered: {', '.join(missing)}")
    no = [k for k in QUESTIONS if answers.get(k) is False]
    problems += [f"{k}: {QUESTIONS[k]}" for k in no]
    if answer.get("verdict") != "pass":
        problems += [str(p) for p in (answer.get("problems") or ["the Checker's verdict is fail"])]
    elif no:
        problems.append("the Checker said pass but answered no to a question")
    fix = answer.get("fix") if answer.get("fix") in FIX_TO else "look"
    return {"verdict": "fail" if problems else "pass", "problems": problems, "answers": answers, "fix": fix,
            "fix_hint": str(answer.get("fix_hint") or ""), "fixable": answer.get("fixable") is not False}


def check(cid, answer_path=None):
    folder = QC / cid
    if not (folder / "report.json").exists():
        raise pl.CardError(f"no QC sheet for {cid}; run: py qc_sheet.py build {cid}")
    path = Path(answer_path) if answer_path else folder / "answer.json"
    if not path.exists():
        raise pl.CardError(f"no answer at {path}")
    try:
        answer = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        answer = None
    return verify(answer)


def apply(cid, answer_path=None, by="checker"):
    card = pl.load(cid)
    if card["status"] != "rendered":
        raise pl.CardError(f"{cid} is {card['status']}; the final look is applied to a rendered card")
    result = check(cid, answer_path)
    report = json.loads((QC / cid / "report.json").read_text(encoding="utf-8"))
    pl.record(card, "qc", {"verdict": result["verdict"], "answers": result.get("answers", {}),
                           "problems": result["problems"], "fix": result["fix"], "fix_hint": result["fix_hint"],
                           "facts": report["facts"], "warnings": report["warnings"]}, by)
    if result["verdict"] == "pass":
        pl.advance(card, "qc_passed", by, "final look passed")
        result["outcome"] = "passed"
    else:
        result["outcome"] = pl.fix_or_reject(card, by, "final look", FIX_TO[result["fix"]], result["problems"],
                                             result["fix_hint"], result["fixable"])
    pl.save(card)
    return card, result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build")
    p.add_argument("ref")
    p.add_argument("--video")
    for name in ("check", "apply"):
        p = sub.add_parser(name)
        p.add_argument("ref")
        p.add_argument("answer", nargs="?")
        if name == "apply":
            p.add_argument("--by", default="checker")
    args = ap.parse_args(argv)
    try:
        cid = pl.resolve(args.ref)
        if args.cmd == "build":
            r = build(cid, args.video)
            f = r["facts"]
            print(f"{cid}: {f['duration']} s, {f['width']}x{f['height']}, {f['fps']} fps, {f.get('loudness_lufs')} LUFS")
            print(f"  frames at: {', '.join(f'{t}s' + (f' ({r['labels'][t]})' if r['labels'].get(t) else '') for t in r['frames'])}")
            for w in r["warnings"]:
                print(f"  warning: {w}")
            print(f"Sheet: {QC / cid / 'sheet.jpg'}\nChecker's task: {QC / cid / 'task.md'}")
        elif args.cmd == "check":
            r = check(cid, args.answer)
            print(f"{cid}: {r['verdict'].upper()}")
            for p in r["problems"]:
                print(f"  problem: {p}")
        else:
            card, r = apply(cid, args.answer, args.by)
            print(f"{cid}: {r['verdict'].upper()} -> {card['status']}" +
                  (f" (fix round {card['rescue']['rounds']} of {card['rescue']['max']})" if r["outcome"] == "fix" else ""))
            for p in r["problems"]:
                print(f"  problem: {p}")
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
