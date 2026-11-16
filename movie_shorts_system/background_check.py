"""See every wall colour in a real Short, as a QC check after adding or changing walls.

    py background_check.py                    # every wall in config "backgrounds"
    py background_check.py --walls honey,plum

Each wall is shown with a content row and reaction from its own mood family (a bright
wall with a funny row, a moody wall with a tense one) and the outfit the system would
pick for it. Writes out/background_check/walls.jpg (one row per family) and one still
per wall. Nothing in out/ itself or the upload queue is touched.
"""
import argparse
import csv
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import make_batch as mb  # noqa: E402
import mood  # noqa: E402

OUT = ROOT / "out" / "background_check"
F_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
F_REG = r"C:\Windows\Fonts\arial.ttf"


def families():
    fams = mb.CFG.get("background_families") or {}
    listed = {w for walls in fams.values() for w in walls}
    rest = [w for w in mb.CFG["backgrounds"] if w not in listed]
    return {**fams, **({"other": rest} if rest else {})}


def sample_row(rows, family_walls):
    """A content row whose mood would put it on this family's walls."""
    for row in rows:
        emotion, _ = mood.emotion_for(row)
        value = mb.CFG["emotion_background"].get(emotion) or "calm"
        if set(mb.wall_choices(value)) <= set(family_walls) and Path(mb.resolve_path(row["clip_path"])).exists():
            return row
    return next(r for r in rows if Path(mb.resolve_path(r["clip_path"])).exists())


def sheet(tiles, path, scale=0.3):
    """tiles: [[(image, title, subtitle), ...] per family]"""
    w, h, head, gap = int(1080 * scale), int(1920 * scale), 54, 12
    cols = max(len(r) for r in tiles)
    out = Image.new("RGB", (cols * w + (cols - 1) * gap, len(tiles) * (h + head) + (len(tiles) - 1) * 16),
                    (18, 18, 18))
    d = ImageDraw.Draw(out)
    f1, f2 = ImageFont.truetype(F_BOLD, 20), ImageFont.truetype(F_REG, 15)
    for ri, row in enumerate(tiles):
        y = ri * (h + head + 16)
        for ci, (im, title, sub) in enumerate(row):
            x = ci * (w + gap)
            out.paste(im.resize((w, h), Image.LANCZOS), (x, y + head))
            d.text((x + 6, y + 6), title, font=f1, fill=(255, 214, 70))
            d.text((x + 6, y + 32), sub, font=f2, fill=(225, 225, 225))
    out.save(path, quality=90)
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--walls", default="", help="comma-separated wall names; default: all")
    ap.add_argument("--preset", default=None, help="persona layout (default: config preset)")
    args = ap.parse_args()

    rows = [r for r in csv.DictReader((ROOT / "content.csv").open(encoding="utf-8"))
            if (r.get("status") or "").strip().lower() != "done"] or \
        list(csv.DictReader((ROOT / "content.csv").open(encoding="utf-8")))
    available = mb.available_emotes()
    if not available:
        print(f"No persona cutouts in {mb.CUTOUT_DIR}; run persona_cutout.py")
        return 1
    wanted = {w.strip() for w in args.walls.split(",") if w.strip()}
    unknown = wanted - set(mb.CFG["backgrounds"])
    if unknown:
        print(f"Not in config backgrounds: {', '.join(sorted(unknown))}")
        return 1

    preset_name, _ = mb.get_preset(args.preset)
    OUT.mkdir(parents=True, exist_ok=True)
    tiles = []
    for fam, walls in families().items():
        walls = [w for w in walls if not wanted or w in wanted]
        if not walls:
            continue
        base = sample_row(rows, walls)
        emote = mb.resolve_emote(base, available, [])
        row_tiles = []
        for wall in walls:
            row = {**base, "background": wall, "duration": "4.0"}
            stem = f"{fam}__{wall}"
            print(f"[{fam}] {wall}: {base['id']} / {emote}", flush=True)
            result = mb.render(row, emote, wall, available, preset_name, out_dir=OUT, stem=stem)
            for suffix in (".mp4", "_bg.png", "_overlay.png"):
                (OUT / f"{stem}{suffix}").unlink(missing_ok=True)
            label = mb.CFG["backgrounds"][wall].get("label", wall)
            row_tiles.append((Image.open(result["jpg"]).convert("RGB"), f"{wall} ({fam})",
                              f"{label} · outfit {result['outfit']}"))
        tiles.append(row_tiles)

    path = sheet(tiles, OUT / "walls.jpg")
    print(f"\nWall sheet: {path}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
