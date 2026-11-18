# -*- coding: utf-8 -*-
"""Renderer: one clip_ready job card into a finished video, checked by preflight.

    py renderer.py 09_titanic

1. merge (so content.csv has the card's row), under the pipeline lock;
2. make_batch.py renders out/<id>.mp4 (no lock held: a render takes minutes);
3. preflight checks the row (variety, copy guard, mix, cadence, emoji pin, series);
4. under the lock again: if the card changed while it rendered, nothing is recorded (the next run
   renders the new version); otherwise render + preflight are recorded and the card is `rendered`.
   A preflight error sends the card back for a fix (title and wording to the Maker's writing,
   everything else to the clip step), never straight to the bin.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

TEXT_WORDS = ("title", "fact", "comment", "description", "copy", "similar", "wording", "highlight")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def run_make_batch(cid, timeout=1800):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, str(ROOT / "make_batch.py"), "--id", cid, "--all"], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       creationflags=NO_WINDOW, check=False)
    return r.returncode, (r.stdout + r.stderr)[-4000:]


def run_preflight(cid):
    import preflight
    rows = [r for r in preflight.read_csv(preflight.CONTENT) if r["id"] == cid]
    if not rows:
        return {"passed": False, "errors": [f"{cid} is not in content.csv"], "warnings": []}
    report = preflight.check_batch(rows, preflight.read_csv(preflight.UPLOAD_LOG))[cid]
    return {"passed": not report["errors"], "errors": report["errors"], "warnings": report["warnings"]}


def fix_target(errors):
    return "drafted" if any(w in e.lower() for e in errors for w in TEXT_WORDS) else "clip_ready"


def render(cid, make=run_make_batch, check=run_preflight):
    with pl.lock():
        card = pl.load(cid)
        if card["status"] != "clip_ready":
            return {"id": cid, "result": "skipped", "why": f"it is {card['status']}, not clip_ready"}
        pl.merge()
        version = len(card["history"])
        look = pl.look_of(card["content"])           # (make_batch decides from the same row, merged just now)
    code, output = make(cid)
    mp4 = ROOT / "out" / f"{cid}.mp4"
    refused = next((ln.strip() for ln in (output or "").splitlines()
                    if "the clip box is empty" in ln or "render is only" in ln), "")
    if code != 0 and refused:                      # the cut itself is wrong: a new pick, never a dead end
        with pl.lock():
            card = pl.load(cid)
            result = pl.fix_or_reject(card, "renderer", "render", "fact_checked", [refused[-300:]],
                                      "pick a stretch that shows the clip from its first frame")
            pl.save(card)
        return {"id": cid, "result": result, "why": refused}
    if code != 0 or not mp4.exists():
        return {"id": cid, "result": "failed", "why": f"make_batch exit {code}", "output": output}
    pre = check(cid)
    with pl.lock():
        card = pl.load(cid)
        if card["status"] != "clip_ready" or len(card["history"]) != version:
            return {"id": cid, "result": "stale", "why": "the card changed while it rendered; it renders again"}
        pl.record(card, "render", {"file": f"out/{cid}.mp4", "size_mb": round(mp4.stat().st_size / 1e6, 2),
                                   "look": look}, "renderer")
        pl.record(card, "preflight", pre, "renderer")
        if pre["passed"]:
            pl.advance(card, "rendered", "renderer", note="; ".join(pre["warnings"][:3]))
            result = "rendered"
        else:
            result = pl.fix_or_reject(card, "renderer", "preflight", fix_target(pre["errors"]), pre["errors"])
        pl.save(card)
    return {"id": cid, "result": result, "preflight": pre}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        out = render(pl.resolve(argv[0]))
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["result"] in ("rendered", "fix", "skipped") else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
