import argparse
import csv
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import preflight

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
CFG = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
QUEUE_DEFAULT = ROOT / "out" / "upload_queue.csv"
PAUSED = ROOT / "ops" / "state" / "paused.json"
import pipeline as _pl  # noqa: E402
CLIENT_SECRET = _pl.secret_path("client_secret.json")
TOKEN = _pl.secret_path("token.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    # Needed to add videos to playlists and to fix a video's details after upload.
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def load_queue(path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def queue_fields(path):
    with Path(path).open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
    if "video_id" not in fields:
        fields.append("video_id")
    return fields


def row_status(row):
    return (row.get("status") or "").strip().lower()


def still_approved(queue_path, cid):
    """Is this row still approved on disk right now? Re-read: the control room may have vetoed it."""
    return any(row.get("id") == cid and row_status(row) == "approved" for row in load_queue(queue_path))


def is_paused():
    """The kill switch, read straight from disk: `publisher.py` owns the file's meaning."""
    if not PAUSED.exists():
        return False
    try:
        state = json.loads(PAUSED.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return True                                   # a broken switch keeps uploads off
    return bool(state.get("paused")) if isinstance(state, dict) else True


MARK_TRIES = 5              # tries to write the queue row after a successful upload
MARK_DELAY = 2.0            # seconds between those tries (Excel or a sync tool may hold the file)


def mark_uploaded(queue_path, cid, video_id):
    """Change this row and only this row in whatever queue is on disk now (atomic write).

    The start-of-run list is never written back: another run or a veto may have changed other
    rows since, and flipping one of them would upload a video nobody approved. Raises when the
    row is gone (so a silent no-op can never make the next run upload the same video again) and
    removes its temp file when the write fails.
    """
    fields = queue_fields(queue_path)
    rows = load_queue(queue_path)
    found = False
    for row in rows:
        if row.get("id") == cid:
            row["status"] = "uploaded"
            row["video_id"] = video_id
            found = True
            break
    if not found:
        raise LookupError(f"{cid} is no longer in {queue_path}; the queue row was not marked as uploaded")
    tmp = Path(queue_path).with_name(f"{Path(queue_path).name}.{secrets.token_hex(4)}.tmp")
    try:
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for row in rows:
                w.writerow({k: row.get(k, "") for k in fields})
        os.replace(tmp, queue_path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def mark_uploaded_with_retries(queue_path, cid, video_id, tries=None, delay=None):
    """mark_uploaded, retried a few times: a queue open in Excel fails, then works once it closes."""
    tries = MARK_TRIES if tries is None else tries
    delay = MARK_DELAY if delay is None else delay
    last = None
    for attempt in range(1, max(1, tries) + 1):
        try:
            return mark_uploaded(queue_path, cid, video_id)
        except LookupError:
            raise                                  # the row is gone; retrying cannot bring it back
        except (OSError, csv.Error, ValueError) as e:
            last = e
            if attempt < tries:
                print(f"  could not update the queue ({attempt}/{tries}): {e}; retrying in {delay:g}s")
                time.sleep(delay)
    raise last


def logged_ids():
    """Every id already in uploads_log.csv: the double-upload guard."""
    return {str(row.get("id") or "") for row in preflight.read_csv(preflight.UPLOAD_LOG)}


def already_logged(cid):
    """Is this id already in uploads_log.csv? Then it was uploaded, whatever the queue says."""
    return str(cid) in logged_ids()


def resolve_file(file_value):
    p = Path(file_value)
    if p.is_absolute():
        return p
    return ROOT / p


def parse_publish_at(value):
    value = (value or "").strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def get_credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRET.exists():
        raise SystemExit(
            f"Missing {CLIENT_SECRET}. Create a Google Cloud OAuth Desktop client "
            "and download it as client_secret.json in this folder."
        )

    creds = None
    if TOKEN.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN.parent.mkdir(parents=True, exist_ok=True)
        TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return creds


def get_service():
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=get_credentials())


def log_upload(row, content_row, video_id):
    """Append to uploads_log.csv: the provenance ledger preflight and analytics read."""
    clip = preflight.resolve_path(content_row.get("clip_path") or "")
    rendered = resolve_file(row["file"])
    entry = {
        "id": row["id"],
        "video_id": video_id,
        "uploaded_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "publish_at_utc": row.get("publish_at_utc", ""),
        "title": row.get("title", ""),
        "movie": content_row.get("movie", ""),
        "year": content_row.get("year", ""),
        "emotion": preflight.mood.emotion_for(content_row)[0],
        # What the render used (the queue records it; "auto" rows pick when rendered).
        "background": row.get("background") or content_row.get("background", ""),
        "emote": row.get("emote", ""),
        "outfit": row.get("outfit", ""),
        "slot_type": content_row.get("slot_type", ""),
        "inspired_by": content_row.get("inspired_by", ""),
        "duration": f"{preflight.media_duration(rendered) or 0:.2f}",
        "fact": preflight.plain(content_row.get("fact", "")),
        "clip_md5": preflight.file_md5(clip) if clip.exists() else "",
        "fact_source_url": content_row.get("fact_source_url", ""),
        "clip_source": content_row.get("clip_source", ""),
    }
    new_file = not preflight.UPLOAD_LOG.exists()
    with preflight.UPLOAD_LOG.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=preflight.LOG_FIELDS)
        if new_file:
            w.writeheader()
        w.writerow(entry)


def locked_channel_id():
    return (CFG.get("upload", {}).get("channel_id") or "").strip()


def lock_channel(channel_id, title):
    """Remember which channel the uploads belong to (written once, on --auth)."""
    text = CONFIG_PATH.read_text(encoding="utf-8-sig")
    # Insert into the existing "upload" block so the rest of config.json keeps its layout.
    marker = '"upload": {'
    if marker not in text or '"channel_id"' in text:
        raise SystemExit("config.json: could not add upload.channel_id automatically; add it by hand.")
    entry = f'{marker}\n    "channel_id": {json.dumps(channel_id)},\n    "channel_title": {json.dumps(title, ensure_ascii=False)},'
    text = text.replace(marker, entry, 1)
    json.loads(text)  # never write a broken config
    CONFIG_PATH.write_text(text, encoding="utf-8")
    CFG.setdefault("upload", {}).update(channel_id=channel_id, channel_title=title)


def check_channel(service):
    """Channel lock: the Gmail may own more than one channel, so before any upload make sure
    the login points at the channel we locked. A login for the wrong channel stops everything."""
    items = service.channels().list(part="snippet", mine=True).execute().get("items", [])
    got = items[0]["id"] if items else ""
    want = locked_channel_id()
    if not want:
        raise SystemExit("No channel locked yet. Run: py youtube_upload.py --auth and pick the new channel.")
    if got != want:
        title = items[0]["snippet"]["title"] if items else "none"
        raise SystemExit(f"WRONG CHANNEL: this login is for '{title}' ({got}), but uploads are locked to "
                         f"{CFG['upload'].get('channel_title', '')} ({want}). Nothing was uploaded. "
                         f"Delete token.json and run --auth again, choosing the right channel.")
    return items[0]


def show_channel(service):
    response = service.channels().list(part="snippet,statistics", mine=True).execute()
    items = response.get("items", [])
    if not items:
        print("No channel found for this authorization.")
        return
    for ch in items:
        snippet = ch.get("snippet", {})
        stats = ch.get("statistics", {})
        print(f"Channel: {snippet.get('title')}")
        print(f"  id: {ch.get('id')}")
        print(f"  handle: {snippet.get('customUrl')}")
        print(f"  subs: {stats.get('subscriberCount')}")
        print(f"  videos: {stats.get('videoCount')}")


def add_to_series_playlist(service, content_row, video_id):
    """Put the video into its series playlist (config series.<key>.playlist_id), if it has one."""
    key = (content_row.get("series") or "").strip().lower()
    series = CFG.get("series", {}).get(key) or {}
    playlist_id = series.get("playlist_id") if key else None
    if not playlist_id:
        return
    try:
        service.playlistItems().insert(
            part="snippet",
            body={"snippet": {"playlistId": playlist_id,
                              "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
        ).execute()
        print(f"  added to playlist: {series.get('name', key)}")
    except Exception as e:  # a playlist problem must never undo or block an upload
        print(f"  WARNING: could not add {video_id} to playlist {playlist_id}: {e}")


def upload_one(service, row):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    video_file = resolve_file(row["file"])
    if not video_file.exists():
        raise FileNotFoundError(f"Video not found: {video_file}")

    publish_dt = parse_publish_at(row.get("publish_at_utc"))
    if publish_dt and publish_dt <= datetime.now(timezone.utc):
        raise ValueError(
            f"{row['id']}: publish_at_utc is in the past ({row['publish_at_utc']}); "
            "update the queue before uploading."
        )

    tags = [t for t in (row.get("tags") or "").split("|") if t.strip()]
    body = {
        "snippet": {
            "title": row["title"][:100],
            "description": row.get("description", "")[:5000],
            "tags": tags,
            "categoryId": str(CFG["channel"].get("category_id", "24")),
            "defaultLanguage": CFG["channel"].get("language", "en-US"),
            "defaultAudioLanguage": CFG["channel"].get("language", "en-US"),
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False,
            # Studio's "Allow embedding" is a per-video setting, not an upload default; set it explicitly.
            "embeddable": True,
            # YouTube's altered/synthetic content label; set from the row's disclosure flag.
            "containsSyntheticMedia": row.get("disclosure", "").strip().lower() == "yes",
        },
    }
    if publish_dt:
        body["status"]["publishAt"] = publish_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    media = MediaFileUpload(str(video_file), chunksize=-1, resumable=True)
    request = service.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
        notifySubscribers=True,
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"  {row['id']}: {int(status.progress() * 100)}%", flush=True)

    print(f"  uploaded: https://youtu.be/{response['id']}")
    return response


def live_gate_problem(live_flag):
    """Why a real upload may not run now, or '' when it may. Nothing here talks to Google.

    Three locks stand between a click and YouTube: the --live flag on the command line,
    config upload.live_enabled (which ships false), and the control room's kill switch.
    """
    if not live_flag:
        return ("refused: a real upload needs --live. Nothing was uploaded. "
                "Use --dry-run to inspect the queue, or py publisher.py publish --live.")
    if CFG.get("upload", {}).get("live_enabled") is not True:
        return ("refused: a real upload needs config upload.live_enabled true "
                "(it is false, so nothing can reach YouTube by accident). Nothing was uploaded.")
    if is_paused():
        reason = ""
        try:
            state = json.loads(PAUSED.read_text(encoding="utf-8"))
            reason = str((state or {}).get("reason") or "") if isinstance(state, dict) else ""
        except (ValueError, OSError):
            pass
        return ("refused: uploads are paused" + (f" ({reason})" if reason else "") +
                ". Nothing was uploaded; resume in the control room or with: py publisher.py resume")
    return ""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--auth", action="store_true", help="Authorize and show the selected channel")
    ap.add_argument("--dry-run", action="store_true", help="Show the queue without uploading")
    ap.add_argument("--live", action="store_true",
                    help="Really upload (also needs config upload.live_enabled true and no pause)")
    ap.add_argument("--queue", default=str(QUEUE_DEFAULT))
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--all", action="store_true", help="Process every approved row")
    args = ap.parse_args(argv)

    if not Path(args.queue).exists():
        raise SystemExit(f"Queue not found: {args.queue}. Run make_batch.py first.")

    rows = load_queue(args.queue)

    if args.auth:
        service = get_service()
        show_channel(service)
        items = service.channels().list(part="snippet", mine=True).execute().get("items", [])
        if items:
            ch = items[0]
            if not locked_channel_id():
                lock_channel(ch["id"], ch["snippet"]["title"])
                print()
                print(f"Locked uploads to this channel: {ch['snippet']['title']} ({ch['id']})")
            elif locked_channel_id() != ch["id"]:
                print()
                print(f"WARNING: uploads are locked to {CFG['upload'].get('channel_title')} "
                      f"({locked_channel_id()}), not this channel. Uploads will refuse to run.")
        return 0

    if args.dry_run:
        print(f"Queue: {args.queue}")
        print(f"Rows: {len(rows)}")
        approved = [r for r in rows if row_status(r) == "approved"]
        ready = [r for r in approved if r.get("source_ok", "").strip().lower() == "yes"]
        blocked = [r for r in rows if r.get("source_ok", "").strip().lower() != "yes"]
        logged = logged_ids()
        repeated = [r["id"] for r in ready if r["id"] in logged]
        print(f"Approved: {len(approved)}")
        print(f"Upload-ready (approved + source_ok=yes): {len(ready) - len(repeated)}")
        print(f"Blocked by source_ok!=yes: {len(blocked)}")
        if repeated:
            print(f"Already in uploads_log.csv, refused: {', '.join(repeated)}")
        print(f"Uploads needed: {len(ready) - len(repeated)} (uploads have their own API quota: 100 a day)")
        if args.live:                                  # a dry run with --live asks the gate directly
            problem = live_gate_problem(True)
            print("Real uploads: " + ("allowed" if not problem else f"would be refused: {problem}"))
        print("\nFirst rows:")
        for r in rows[:10]:
            print(
                f"  {r['id']} | {r.get('status')} | source_ok={r.get('source_ok')} | "
                f"{r.get('publish_at_utc')} | {r.get('title')}"
            )
        return 0

    problem = live_gate_problem(args.live)         # before any Google call: nothing reaches YouTube by accident
    if problem:
        raise SystemExit(problem)

    approved = [r for r in rows if row_status(r) == "approved"]
    ready = [r for r in approved if r.get("source_ok", "").strip().lower() == "yes"]
    # Double-upload guard: an id already in uploads_log.csv went to YouTube, whatever its row says.
    logged = logged_ids()
    repeated = [r["id"] for r in ready if r["id"] in logged]
    if repeated:
        print(f"Refusing rows already in uploads_log.csv (uploaded before): {', '.join(repeated)}")
        ready = [r for r in ready if r["id"] not in logged]
    if not args.all:
        ready = ready[: args.limit]
    if not ready:
        print("No upload-ready rows. Set status=approved and source_ok=yes in the queue first.")
        print("Use --dry-run to inspect the queue.")
        return 1

    # Monetization gate: every row must pass preflight against the upload history.
    content = {r["id"]: r for r in preflight.read_csv(preflight.CONTENT)}
    unknown = [r["id"] for r in ready if r["id"] not in content]
    if unknown:
        print(f"Not in content.csv, skipped: {', '.join(unknown)}")
        ready = [r for r in ready if r["id"] in content]
    report = preflight.check_batch([content[r["id"]] for r in ready], preflight.read_csv(preflight.UPLOAD_LOG))
    blocked = [r for r in ready if report[r["id"]]["errors"]]
    for r in blocked:
        print(f"BLOCKED by preflight: {r['id']}")
        for msg in report[r["id"]]["errors"]:
            print(f"  {msg}")
    ready = [r for r in ready if not report[r["id"]]["errors"]]
    if not ready:
        print("\nNothing passed preflight. Run: py preflight.py")
        return 1
    if blocked:
        print()

    same_day = {}
    for row in ready:
        day = (row.get("publish_at_utc") or "")[:10]
        same_day[day] = same_day.get(day, 0) + 1
    if any(n > 1 for n in same_day.values()):
        print("VOLUME MODE: more than one upload is scheduled on the same day.")
        print("This is the planned ramp (2/day, then 3-4, then 6), not a 1/day safety plan.")
        print("Monitor demonetization and Content ID weekly.\n")

    print(f"Uploading {len(ready)} video(s). Upload quota: 1 unit each, 100 a day.")
    print(f"Daily cap (config upload.max_per_day): {CFG.get('upload', {}).get('max_per_day', 'none')}\n")

    service = get_service()
    show_channel(service)
    check_channel(service)
    print()

    ok = 0
    for row in ready:
        # Re-read before every row: a veto or a pause pressed mid-run must land before the next upload.
        if is_paused():
            print("\nStopping: uploads were paused while this run was going.")
            break
        if not still_approved(args.queue, row["id"]):
            print(f"Skipping {row['id']}: it is no longer approved in the queue (vetoed during this run).")
            continue
        if already_logged(row["id"]):
            print(f"Refusing {row['id']}: it is already in uploads_log.csv, so it was uploaded before.")
            continue
        print(f"Uploading {row['id']} -> {row.get('publish_at_utc')}")
        try:
            response = upload_one(service, row)
        except Exception as e:
            print(f"  FAILED {row['id']}: {e}")
            if "quotaExceeded" in str(e):
                print("  Daily API quota used up. The rest waits until midnight Pacific time.")
                break
            if "uploadLimitExceeded" in str(e):
                print("  YouTube's daily upload limit for this channel is reached. The rest waits until tomorrow.")
                break
            continue
        ok += 1                                     # counted only because the upload itself worked
        video_id = response["id"]
        # The bookkeeping comes first and in this order: uploads_log.csv is what makes the next run
        # refuse this id, so it is written before anything else can fail.
        try:
            log_upload(row, content[row["id"]], video_id)
            mark_uploaded_with_retries(args.queue, row["id"], video_id)
        except Exception as e:
            print()
            print("!" * 78)
            print(f"STOPPING THE RUN: {row['id']} IS ON YOUTUBE as {video_id}, but its bookkeeping failed:")
            print(f"  {type(e).__name__}: {e}")
            print(f"  Fix the queue file, then check uploads_log.csv for {row['id']} and the queue row by hand.")
            print("  No further video was uploaded: the same one must not go out twice.")
            print("!" * 78)
            return 1
        row["status"] = "uploaded"
        row["video_id"] = video_id
        add_to_series_playlist(service, content[row["id"]], video_id)

    print(f"\nDone: {ok}/{len(ready)} uploaded.")
    return 0


if __name__ == "__main__":
    # Logs redirected to a file default to cp1252 on Windows and crash on emoji.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
