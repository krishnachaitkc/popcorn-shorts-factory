# -*- coding: utf-8 -*-
"""Upload extras: the control room's buttons and the one upload run, behind the kill switch.

    py publisher.py status                              # paused? pending commands? takedowns needed?
    py publisher.py veto 07 [--reason TEXT]             # reject the card; its queue row stops being approved
    py publisher.py pause [--reason TEXT]               # the kill switch: publish does nothing
    py publisher.py resume
    py publisher.py apply                               # run the command files waiting in ops/commands
    py publisher.py publish [--live]                    # youtube_upload.py --all, a dry run unless --live
    py publisher.py kill --reason TEXT                  # pause, and name the scheduled videos still going out
    py publisher.py takedown [--live]                   # make rejected uploads private on YouTube

The control room writes one JSON command file per button press (`write_command`), and
`apply_commands` runs them oldest first under `pipeline.lock`, so a click and a background run
never edit the same card at once. Every file moves to `ops/commands/done/` with its result; a
broken file is never a crash.

`ops/state/paused.json` is the kill switch. While it says paused, `publish` does nothing at all.
The pause is one atomic write and is made before any lock, so pressing Pause or Kill always
engages, even while another run holds the pipeline. A live run needs both `--live` and `config
upload.live_enabled`, which ships false, so nothing can reach YouTube by accident. `takedown` is
not blocked by the pause: taking a video down is the safe direction. YouTube's API cannot pin a
comment, so `first_comment` gives the text to pin by hand.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

OPS = ROOT / "ops"
PAUSED = OPS / "state" / "paused.json"
COMMANDS = OPS / "commands"
DONE = COMMANDS / "done"
COMMANDS_ALLOWED = ("veto", "pause", "resume")
COMMENT_QUESTION = "Did you know this one? 👇"


# ---------------------------------------------------------------- commands

def _stamp():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")


def write_command(cmd, cid="", reason="", by="you"):
    """Leave one command file for apply_commands (this is what the control room's buttons do)."""
    if cmd not in COMMANDS_ALLOWED:
        raise pl.CardError(f"unknown command {cmd!r}; one of: {', '.join(COMMANDS_ALLOWED)}")
    path = COMMANDS / f"{_stamp()}_{cmd}.json"
    payload = {"cmd": cmd, "id": cid or "", "reason": reason or "", "by": by, "at": pl.now()}
    pl._write_atomic(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def pending_commands():
    return sorted(COMMANDS.glob("*.json")) if COMMANDS.exists() else []


def _veto(payload):
    ref = str(payload.get("id") or "").strip()
    if not ref:
        raise pl.CardError("a veto needs a card id")
    cid = pl.resolve(ref)
    card = pl.load(cid)
    if card["status"] == pl.REJECTED:
        raise pl.CardError(f"{cid} is already rejected")
    if pl.step_index(card["status"]) >= pl.step_index("published"):
        raise pl.CardError(f"{cid} is already on YouTube ({card['status']}); "
                           "take the video down instead of vetoing it")
    reason = str(payload.get("reason") or "").strip() or "vetoed in the control room"
    pl.reject(card, "you", reason)
    pl.save(card)
    note = ("; it is scheduled, so status now lists it for takedown"
            if (card.get("upload") or {}).get("needs_takedown") else "")
    try:
        pl.merge()                                  # the queue row stops being approved
    except pl.CardError as e:
        return "error", f"{cid} rejected, but the upload queue could not be updated: {e}"
    return "ok", f"{cid} rejected ({reason}){note}; its upload queue row is not approved any more"


def _run_command(payload):
    """One command file's work: (result, message). Raises CardError for a clean refusal."""
    cmd = payload.get("cmd")
    if cmd not in COMMANDS_ALLOWED:
        raise pl.CardError(f"unknown command {cmd!r}; one of: {', '.join(COMMANDS_ALLOWED)}")
    if cmd == "veto":
        return _veto(payload)
    by, reason = str(payload.get("by") or "you"), str(payload.get("reason") or "").strip()
    if cmd == "pause":
        state = _write_paused(True, reason or "paused in the control room", by)
        return "ok", f"uploads paused: {state['reason']}"
    _write_paused(False, reason or "resumed in the control room", by)
    return "ok", "uploads are allowed again"


def apply_commands(only=None, timeout=None):
    """Run every pending command file oldest first under the pipeline lock. Nothing here crashes.

    `only` limits the run to one file name (the control room applies exactly the command it wrote).

    The pending list is taken *inside* the lock: a concurrent run may have applied a file a moment
    ago, and listing before the lock would then report a file that is already gone (and overwrite
    its saved done/ result with an error).
    """
    results = []
    try:
        with pl.lock(timeout=timeout):
            paths = [p for p in pending_commands() if only is None or p.name == only]
            if not paths:
                return results
            results = _apply_files(paths)
    except pl.CardError as e:                       # a lock timeout reads like any other refusal
        results.append({"file": only or "?", "cmd": "?", "result": "error", "message": str(e),
                        "busy": True})
    return results


def _already_applied(name):
    """The saved done/ result of a file another run applied, or a clean error entry for one."""
    saved = command_result(name)
    if saved is not None:
        return saved
    return {"file": name, "cmd": "?", "result": "error",
            "message": "the command file is gone and no saved result was found"}


def _apply_files(paths):
    results = []
    for path in paths:
        # Another run may have applied this file between our listing and our turn with it: its
        # saved result is the answer, and its done/<name> record is never overwritten.
        if not path.exists():
            results.append(_already_applied(path.name))
            continue
        raw = ""
        try:
            raw = path.read_text(encoding="utf-8")
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("the command is not a JSON object")
            result, message = _run_command(payload)
        except pl.CardError as e:
            payload, result, message = {}, "error", str(e)
        except Exception as e:                     # one bad file must never stop the rest of the queue
            payload, result, message = {}, "error", f"unreadable command: {type(e).__name__}: {e}"
        entry = dict(payload)
        entry.update(result=result, message=message, done_at=pl.now())
        if raw and not entry.get("cmd"):
            entry["raw"] = raw[:2000]
        try:
            pl._write_atomic(DONE / path.name,
                             (json.dumps(entry, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            path.unlink(missing_ok=True)
        except (OSError, pl.CardError) as e:
            result, message = "error", f"{message} (the file could not be moved to done: {e})"
        results.append({"file": path.name, "cmd": entry.get("cmd") or "?", "result": result,
                        "message": message})
    return results


def command_result(name):
    """The saved result of a command file already in done/, or None."""
    done = DONE / name
    if not done.exists():
        return None
    try:
        entry = json.loads(done.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(entry, dict):
        return None
    return {"file": name, "cmd": entry.get("cmd") or "?", "result": entry.get("result") or "error",
            "message": entry.get("message") or ""}


# ---------------------------------------------------------------- the kill switch

KILL_LOCK_WAIT = 10          # a kill wants to cancel pending commands, but only if the lock is free soon


def _write_paused(on, reason, by="you"):
    payload = {"paused": bool(on), "reason": reason or "", "by": by, "at": pl.now()}
    pl._write_atomic(PAUSED, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return payload


def set_paused(on, reason, by="you"):
    """Flip the kill switch without the pipeline lock: the emergency stop must always engage.

    `paused.json` is one atomic write, so it needs no lock; taking the lock here would let a busy
    pipeline refuse a pause. The reply says whether the queued pause/resume files were cancelled.
    """
    payload = _write_paused(on, reason, by)
    cancelled = []
    try:
        with pl.lock(timeout=KILL_LOCK_WAIT):
            cancelled = _cancel_pending(("pause", "resume"), "cancelled by kill switch" if on
                                        else "superseded by a resume")
    except pl.CardError:
        if on:
            payload["note"] = "paused; pending commands not cancelled (pipeline busy)"
    return payload, cancelled


def paused():
    """The pause state as written, or {} while uploads run. A broken file keeps uploads paused."""
    if not PAUSED.exists():
        return {}
    try:
        state = json.loads(PAUSED.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        return {"paused": True, "reason": f"{PAUSED} is unreadable ({e}); fix or delete it",
                "by": "publisher", "at": pl.now()}
    if not isinstance(state, dict):
        return {"paused": True, "reason": f"{PAUSED} is not a JSON object; fix or delete it",
                "by": "publisher", "at": pl.now()}
    return state if state.get("paused") else {}


def upload_allowed():
    """(True, '') while uploads may run; (False, why) while the kill switch is on."""
    state = paused()
    if state:
        return False, (f"uploads are paused: {state.get('reason') or 'no reason given'} "
                       f"(by {state.get('by') or 'someone'}, {state.get('at') or 'time unknown'})")
    return True, ""


def _publish_at(value):
    try:
        return datetime.strptime(str(value or ""), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def kill(reason):
    """The kill switch: pause first, then cancel pending commands, then name what still goes public.

    The pause file is written *before* the lock, because it is an atomic write and the emergency
    stop must always engage: waiting for a busy pipeline would leave uploads allowed. Only the
    cancellation of queued pause/resume files needs the lock, and it waits a few seconds at most;
    if the pipeline is busy the pause still stands and that is reported, never refused.
    """
    reason = (reason or "").strip()
    if not reason:
        raise pl.CardError("the kill switch needs a reason")
    state = _write_paused(True, f"kill switch: {reason}")
    cancelled = []
    try:
        with pl.lock(timeout=KILL_LOCK_WAIT):
            cancelled = _cancel_pending(("pause", "resume"), "cancelled by kill switch")
    except pl.CardError:
        state["note"] = "paused; pending commands not cancelled (pipeline busy)"
    moment, soon = datetime.now(timezone.utc), []
    for card in pl.all_cards():
        upload = card.get("upload") or {}
        when = _publish_at(upload.get("publish_at_utc"))
        if card["status"] == "scheduled" and when and when > moment:
            soon.append({"id": card["id"], "movie": card["content"].get("movie", ""),
                         "publish_at_utc": upload.get("publish_at_utc"), "video_id": upload.get("video_id", "")})
    return state, soon, cancelled


def _cancel_pending(cmds, message):
    """Move pending command files of these kinds to done/ as cancelled. The lock must be held."""
    cancelled = []
    for path in pending_commands():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            payload = {}
        if isinstance(payload, dict) and payload.get("cmd") in cmds:
            entry = dict(payload)
            entry.update(result="error", message=message, done_at=pl.now())
            try:
                pl._write_atomic(DONE / path.name,
                                 (json.dumps(entry, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                path.unlink(missing_ok=True)
                cancelled.append(path.name)
            except (OSError, pl.CardError):
                pass
    return cancelled


# ---------------------------------------------------------------- the upload run

def live_enabled():
    return pl.CFG.get("upload", {}).get("live_enabled") is True


def run_uploader(live=False):
    """Call youtube_upload.py as its own process, as a dry run unless a live run is allowed.

    A live run passes --live, which the uploader itself requires (with upload.live_enabled and no
    pause) before it ever asks Google for a service.
    """
    args = [sys.executable, str(ROOT / "youtube_upload.py")] + (["--live", "--all"] if live else ["--dry-run", "--all"])
    try:
        run = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=6 * 3600,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "", "error": "the uploader ran for 6 hours and was stopped"}
    except OSError as e:
        return {"ok": False, "output": "", "error": f"the uploader could not be started: {type(e).__name__}: {e}"}
    return {"ok": run.returncode == 0, "output": ((run.stdout or "") + (run.stderr or "")).strip(),
            "error": "" if run.returncode == 0 else f"the uploader exited with code {run.returncode}"}


def publish(live=False):
    """Commands, merge, then the uploader. A dry run unless live is asked for and allowed.

    The lock covers only the card work (commands, merge, sync); the uploader runs unlocked because
    it re-reads the queue before every row and stops on a pause, so a kill switch pressed mid-run
    still lands. Whatever happens to the uploader, a live run tries to read its work back with sync.
    """
    out = {"ran": False, "ok": False, "live": bool(live), "message": "", "output": "",
           "commands": [], "changes": [], "sync": []}
    allowed, why = upload_allowed()
    if not allowed:
        out["message"] = f"nothing ran: {why}"
        return out
    if live and not live_enabled():
        out["message"] = ("nothing ran: a live upload needs config upload.live_enabled true "
                          "(it is false, so nothing can reach YouTube by accident)")
        return out
    try:
        out["commands"] = apply_commands()
        if any(r.get("busy") for r in out["commands"]):   # the lock was taken: no command was applied
            out["message"] = f"nothing ran: {out['commands'][0]['message']}"
            return out
        with pl.lock():
            out["changes"] = pl.merge()
    except pl.CardError as e:
        out["message"] = f"nothing was uploaded: {e}"
        return out
    allowed, why = upload_allowed()                 # a pause command may have run just now
    if not allowed:
        out["message"] = f"nothing ran: {why}"
        return out
    try:
        result = run_uploader(live=live)
    except Exception as e:                          # a broken uploader call still reports, never crashes
        result = {"ok": False, "output": "", "error": f"{type(e).__name__}: {e}"}
    out.update(ran=True, ok=result["ok"], output=result.get("output", ""))
    if result["ok"]:
        out["message"] = "uploader finished"
    elif result.get("error"):
        out["message"] = f"the uploader failed: {result['error']}"
    else:
        out["message"] = "the uploader reported a problem; read its output"
    if live:
        try:
            with pl.lock():
                out["sync"] = pl.sync()
        except Exception as e:                      # the uploads stand; only the read-back failed
            out["sync"] = [f"could not read the uploads back into the cards: {e}"]
            out["ok"] = False
            out["message"] += "; the uploads may need: py pipeline.py sync"
    return out


# ---------------------------------------------------------------- takedown and comments

def takedown_cards():
    """Cards whose rejected video is still on YouTube and has to be made private."""
    cards = []
    for card in pl.all_cards():
        upload = card.get("upload") or {}
        if upload.get("needs_takedown") and upload.get("video_id"):
            cards.append(card)
    return cards


def takedown(live=False):
    """Make a rejected video private on YouTube, which also clears its publishAt."""
    out = {"ran": False, "ok": False, "live": bool(live), "message": "", "planned": [], "done": [], "failed": []}
    out["planned"] = [{"id": c["id"], "video_id": c["upload"]["video_id"], "movie": c["content"].get("movie", "")}
                      for c in takedown_cards()]
    if not out["planned"]:
        out.update(ok=True, message="nothing needs taking down")
        return out
    if not live:
        out.update(ok=True, message=f"dry run: {len(out['planned'])} video(s) would be made private")
        return out
    if not live_enabled():
        out["message"] = ("refused: a live takedown needs config upload.live_enabled true "
                          "(it is false, so nothing can reach YouTube by accident)")
        return out
    import youtube_upload                          # Google's libraries are only needed for a real call
    service = youtube_upload.get_service()
    for card in takedown_cards():
        video_id = card["upload"]["video_id"]
        try:
            service.videos().update(part="status", body={"id": video_id,
                                                         "status": {"privacyStatus": "private"}}).execute()
        except Exception as e:                     # it stays flagged, so the next run tries again
            out["failed"].append(f"{card['id']} ({video_id}): {type(e).__name__}: {e}")
            continue
        card["upload"]["needs_takedown"] = False
        pl.log(card, "uploader", "takedown", f"{video_id} is private on YouTube; the scheduled publish was cleared")
        with pl.lock():
            pl.save(card)
        out["done"].append({"id": card["id"], "video_id": video_id})
    out.update(ran=True, ok=not out["failed"], message=f"{len(out['done'])} video(s) made private"
               + (f", {len(out['failed'])} failed" if out["failed"] else ""))
    return out


def first_comment(card):
    """The pinned comment, copied and pinned by hand: YouTube's API cannot pin one."""
    take = str((card.get("content") or {}).get("comment") or "").strip()
    return f"{take}\n\n{COMMENT_QUESTION}" if take else COMMENT_QUESTION


# ---------------------------------------------------------------- status

def status():
    allowed, why = upload_allowed()
    return {"allowed": allowed, "why": why, "paused": paused(), "live_enabled": live_enabled(),
            "pending": [p.name for p in pending_commands()],
            "takedown": [{"id": c["id"], "video_id": c["upload"]["video_id"]} for c in takedown_cards()]}


def print_status(s):
    print(f"Uploads: {'allowed' if s['allowed'] else 'PAUSED'}")
    if not s["allowed"]:
        print(f"  {s['why']}")
    print(f"Live uploads: {'enabled' if s['live_enabled'] else 'off (config upload.live_enabled is false)'}")
    print(f"Pending commands: {len(s['pending'])}" + (f" ({', '.join(s['pending'])})" if s["pending"] else ""))
    if s["takedown"]:
        print(f"Needs takedown: {len(s['takedown'])}")
        for t in s["takedown"]:
            print(f"  {t['id']}  {t['video_id']}")
    else:
        print("Needs takedown: none")


# ---------------------------------------------------------------- command line

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("veto")
    p.add_argument("ref")
    p.add_argument("--reason", default="")
    p = sub.add_parser("pause")
    p.add_argument("--reason", default="")
    sub.add_parser("resume")
    sub.add_parser("apply")
    p = sub.add_parser("publish")
    p.add_argument("--live", action="store_true")
    p = sub.add_parser("kill")
    p.add_argument("--reason", required=True)
    p = sub.add_parser("takedown")
    p.add_argument("--live", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "status":
            print_status(status())
        elif args.cmd in COMMANDS_ALLOWED:
            ref = getattr(args, "ref", "")
            if ref:
                pl.resolve(ref)                     # refuse now, not after the file is queued
            path = write_command(args.cmd, ref, getattr(args, "reason", ""))
            result = next((r for r in apply_commands(only=path.name) if r["file"] == path.name), None)
            if result is None:
                print(f"queued: {path}")
                return 0
            print(f"{result['result']}: {result['message']}")
            return 0 if result["result"] == "ok" else 1
        elif args.cmd == "apply":
            results = apply_commands()
            print(f"{len(results)} command(s) applied." if results else "No pending commands.")
            for r in results:
                print(f"  {r['result']:<5} {r['file']}: {r['message']}")
            return 1 if any(r["result"] == "error" for r in results) else 0
        elif args.cmd == "publish":
            out = publish(live=args.live)
            print(out["message"])
            for line in out["changes"]:
                print(f"  {line}")
            if out["output"]:
                print(out["output"])
            for line in out["sync"]:
                print(f"  {line}")
            return 0 if out["ok"] else 1
        elif args.cmd == "kill":
            state, soon, cancelled = kill(args.reason)
            print(f"Killed: {state['reason']}")
            if state.get("note"):
                print(f"{state['note']}")
            if cancelled:
                print(f"{len(cancelled)} pending command(s) cancelled: {', '.join(cancelled)}")
            if soon:
                print(f"{len(soon)} scheduled video(s) still go public unless taken down:")
                for s in soon:
                    print(f"  {s['id']}  {s['movie']}  {s['publish_at_utc']}  {s['video_id']}")
            else:
                print("No scheduled video is still waiting to go public.")
        elif args.cmd == "takedown":
            out = takedown(live=args.live)
            for p in out["planned"]:
                print(f"  {p['id']}  {p['video_id']}  {p['movie']}")
            for line in out["failed"]:
                print(f"  FAILED {line}")
            print(out["message"])
            return 0 if out["ok"] else 1
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
