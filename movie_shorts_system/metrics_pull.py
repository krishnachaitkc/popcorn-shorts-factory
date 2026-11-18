# -*- coding: utf-8 -*-
"""The numbers: YouTube's own status and the Analytics API, read back onto every job card.

    py metrics_pull.py pull [--dry-run]   # statuses, then views / retention / subscribers / country
    py metrics_pull.py live               # every round: scheduled videos whose time has passed turn published
    py metrics_pull.py show               # the measured videos at a glance

A card that has been uploaded (status scheduled, published or measured) is followed up here:

  * Data API `videos.list` says whether the video is still there, still processed, and under the
    privacy we set. A well-formed video id that is gone, or an upload YouTube rejected, failed or
    deleted, is an ALERT and pulls the kill switch through `publisher.kill`. A privacy change on a
    live video is an ALERT note only while `numbers.kill_on_privacy_change` is false. A card data
    problem (a malformed video id, no publish date) is a note and never a kill. A kill's reason is
    the problem text itself, and `upload.kill_done_at` is written only once `publisher.kill` really
    succeeded, so a failed kill is retried on the next pull.
  * A copyright claim that blocks the video in the US (`contentDetails.regionRestriction`; we never set
    one ourselves) is an ALERT and its slot's problem, never a kill: the rest of the world still sees it.
    A claim that only tracks the video (Studio's "Other notices": no impact on reach, not a strike)
    changes nothing for us, and the Data API does not show it.
  * A scheduled card whose video has gone public turns `published` (the uploader's step): YouTube
    published it at its slot, and `snippet.publishedAt` is the moment.
  * For `published` and `measured` cards the Analytics API gives views, engaged views, watch time,
    average % viewed, subscribers gained, likes, shares and comments for the video, plus the
    country split for the US share. A snapshot is kept under `metrics.d2`, `d7` and `d28` once the
    video is that old (never overwritten), and `metrics.latest` on every run until 60 days after
    publish. A snapshot is frozen only when the daily report reaches the window's last day; a
    metric no row carries is None ("-"), never zero.
  * With `metrics.d7` in hand a card turns `measured` (the numbers' step).

Analytics days are America/Los_Angeles (`numbers.analytics_tz`) and the report lags a few days
(`numbers.analytics_lag_days`, 3): a dN snapshot waits until the video is N + lag days old, and its
window is exactly N days, from the start day to start + N - 1. The start day is the card's
`content.date` (the US slot's day) when it has one, else the upload time converted to Pacific time.
"Today" for the lag check is today in Pacific time, never the US Eastern day.

Many videos are batched: the Data API takes 50 ids a call, and the daily latest numbers go in
Analytics queries of up to 200 video ids each.

The reach-collapse kill switch (`config.json` `numbers`): once at least `min_videos_for_collapse`
(17) videos have a complete d2 snapshot with views, if the median d2 views of the last 3 videos is
below `collapse_ratio` times the median of the 14 before them, the channel is losing reach and
uploads pause. Zero or missing snapshots never count, and a rejected card never counts.

The API clients are parameters, never globals, so every rule here runs offline in the tests. The
calls happen outside `pipeline.lock`; only the card writes take it.

Sign-in: the token must carry `yt-analytics.readonly` (youtube_upload.SCOPES asks for it). The
scopes recorded in the token file are read BEFORE `get_credentials`, because a refresh may rewrite
them, and only the "scopes" field is ever read - the token itself is never printed. If the scope is
missing, nothing runs and the message says to re-run `py youtube_upload.py --auth`.
"""
import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402
import publisher as pub  # noqa: E402

ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
PARTS = "status,statistics,snippet,contentDetails"   # contentDetails: a claim's block by country (same 1 unit)
MARKET = "US"                               # the viewers the slots are timed for: a block here loses the slot
BATCH = 50                                  # videos.list takes at most 50 ids a call
ANALYTICS_BATCH = 200                       # Analytics filters take many ids, but keep the URL sane
METRICS = ("views,engagedViews,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
           "subscribersGained,likes,shares,comments")
SNAPSHOTS = (("d2", 2), ("d7", 7), ("d28", 28))
LIVE = ("scheduled", "published", "measured")
MEASURED = ("published", "measured")
BAD_UPLOAD = ("rejected", "failed", "deleted")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
DEFAULT_TZ = "America/Los_Angeles"
DEFAULT_LAG = 3
DEFAULT_STOP = 60
DEFAULT_NEED = 17
NO_SCOPE = ("The saved YouTube login has no Analytics permission (yt-analytics.readonly), so the "
            "numbers cannot be read. Fix it with:  py youtube_upload.py --auth   "
            "(sign in again and allow YouTube Analytics).")


# ---------------------------------------------------------------- small helpers

def _dict(value):
    return value if isinstance(value, dict) else {}


def upload_of(card):
    return _dict(_dict(card).get("upload"))


def metrics_of(card):
    return _dict(_dict(card).get("metrics"))


def content_of(card):
    return _dict(_dict(card).get("content"))


def settings(override=None):
    return override if isinstance(override, dict) else _dict(pl.CFG.get("numbers"))


def setting(key, default, override=None):
    try:
        return float(settings(override).get(key, default))
    except (TypeError, ValueError):
        return float(default)


def median(values):
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _int(value):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _round(value, places=1):
    return None if value is None else round(value, places)


def as_day(value):
    """A date, a datetime or 'YYYY-MM-DD', or None."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def analytics_tz():
    name = str(settings().get("analytics_tz") or DEFAULT_TZ)
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return ZoneInfo(DEFAULT_TZ)


def analytics_today():
    """YouTube Analytics days are Pacific days; the lag check uses the same clock."""
    return datetime.now(analytics_tz()).date()


def pt_day(value):
    """An ISO timestamp in the Analytics time zone, as a date. A plain day passes through."""
    if isinstance(value, datetime):
        moment = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return as_day(raw)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(analytics_tz()).date()


def publish_date(card):
    """The video's first Analytics day: the card's US slot day, else the upload time in Pacific time."""
    day = as_day(content_of(card).get("date"))
    if day:
        return day
    upload = upload_of(card)
    for key in ("published_at_utc", "publish_at_utc"):
        day = pt_day(upload.get(key))
        if day:
            return day
    return None


def cards_to_pull(cards=None):
    return [c for c in (cards if cards is not None else pl.all_cards())
            if isinstance(c, dict) and c.get("status") in LIVE
            and str(upload_of(c).get("video_id") or "").strip()]


# ---------------------------------------------------------------- credentials and clients

def token_scopes(token_path):
    """The scopes the saved token really carries, or None when the file has no list.

    Only the "scopes" field is read, and nothing from the file is ever printed: it also holds the
    refresh token. Read before `get_credentials`, so a refresh cannot rewrite what we check.
    """
    if not token_path:
        return None
    try:
        raw = Path(token_path).read_bytes()
    except (OSError, TypeError, ValueError):
        return None
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None
    if isinstance(data, dict) and isinstance(data.get("scopes"), list):
        return {str(scope) for scope in data["scopes"]}
    return None


def services():
    """(YouTube Data client, YouTube Analytics client), from youtube_upload's one credential.

    A token without `yt-analytics.readonly` stops here with the one command that fixes it: nothing
    is read, and no partial numbers are written.
    """
    import youtube_upload

    recorded = token_scopes(getattr(youtube_upload, "TOKEN", None))
    if recorded is not None and ANALYTICS_SCOPE not in recorded:
        raise SystemExit(NO_SCOPE)
    creds = youtube_upload.get_credentials()
    scopes = recorded if recorded is not None else {str(s) for s in (getattr(creds, "scopes", None) or [])}
    if ANALYTICS_SCOPE not in scopes:
        raise SystemExit(NO_SCOPE)
    from googleapiclient.discovery import build

    return (build("youtube", "v3", credentials=creds),
            build("youtubeAnalytics", "v2", credentials=creds))


# ---------------------------------------------------------------- the two reads

def fetch_items(youtube, video_ids):
    """videos.list in batches of 50: {video id: item}. An id that is missing was removed or blocked.

    Only well-formed ids are sent: the real API rejects the whole call over one bad id, and a
    malformed id is the card's problem, reported by `inspect_card`, not a YouTube one.
    """
    items, ids = {}, [v for v in dict.fromkeys(str(v or "") for v in video_ids) if VIDEO_ID.fullmatch(v)]
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        response = youtube.videos().list(part=PARTS, id=",".join(batch)).execute() or {}
        for item in response.get("items") or []:
            if isinstance(item, dict) and item.get("id"):
                items[str(item["id"])] = item
    return items


def query(analytics, video_ids, start, end, metrics=METRICS, dimensions=None):
    """One Analytics report as a list of {column: value}. Empty rows mean "not yet", not zero."""
    ids = video_ids if isinstance(video_ids, (list, tuple, set)) else [video_ids]
    params = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(),
              "metrics": metrics, "filters": "video==" + ",".join(str(v) for v in ids if v)}
    if dimensions:
        params["dimensions"] = dimensions
    response = analytics.reports().query(**params).execute() or {}
    rows = response.get("rows") or []
    if not rows:
        return []
    names = [str(h.get("name") or "") for h in response.get("columnHeaders") or [] if isinstance(h, dict)]
    if not names:                                    # a plain fake may skip the headers
        names = ([dimensions] if dimensions else []) + [m.strip() for m in metrics.split(",")]
    return [dict(zip(names, row)) for row in rows]


def daily(analytics, video_id, start, end):
    """The day rows of one video in start..end, oldest first."""
    rows = query(analytics, video_id, start, end, dimensions="day")
    days = [{**row, "day": as_day(row.get("day"))} for row in rows]
    return sorted((row for row in days if row["day"]), key=lambda row: row["day"])


def _total(rows, key, cast=_int):
    values = [cast(row.get(key)) for row in rows]
    if all(value is None for value in values):
        return None
    return sum(value or 0 for value in values)


def _weighted(rows, key):
    pairs = [(_float(row.get(key)), _int(row.get("views")) or 0) for row in rows]
    pairs = [(value, weight) for value, weight in pairs if value is not None]
    if not pairs:
        return None
    total = sum(weight for _, weight in pairs)
    return sum(value * weight for value, weight in pairs) / total if total else pairs[0][0]


def snapshot_from(rows, start, to, complete=False):
    """One snapshot from day rows. A metric no row carries stays None, never 0."""
    return {
        "views": _total(rows, "views"),
        "engaged_views": _total(rows, "engagedViews"),
        "minutes_watched": _round(_total(rows, "estimatedMinutesWatched", _float)),
        "avg_view_duration": _round(_weighted(rows, "averageViewDuration")),
        "avg_view_percentage": _round(_weighted(rows, "averageViewPercentage")),
        "subscribers_gained": _total(rows, "subscribersGained"),
        "likes": _total(rows, "likes"),
        "shares": _total(rows, "shares"),
        "comments": _total(rows, "comments"),
        "days": (to - start).days + 1,
        "from": start.isoformat(),
        "to": to.isoformat(),
        "complete": bool(complete),
        "at": pl.now(),
    }


def us_share(analytics, video_id, start, end):
    """US views over all views in the window, or None when there is no country split yet."""
    countries = query(analytics, video_id, start, end, metrics="views", dimensions="country") or []
    total = sum(_int(c.get("views")) or 0 for c in countries)
    if not total:
        return None
    us = sum(_int(c.get("views")) or 0 for c in countries
             if str(c.get("country") or "").upper() == "US")
    return round(us / total, 4)


def snapshot(analytics, video_id, start, end):
    """The video's numbers over start..end, or None while the daily report stops short of `end`."""
    rows = daily(analytics, video_id, start, end)
    if not rows or rows[-1]["day"] != end:
        return None
    snap = snapshot_from(rows, start, end, complete=True)
    snap["us_share"] = us_share(analytics, video_id, start, end)
    return snap


def latest_one(analytics, video_id, start, day):
    """One video's running numbers, labelled with the last day Analytics really returned."""
    rows = daily(analytics, video_id, start, day)
    if not rows:
        return None
    last = rows[-1]["day"]
    snap = snapshot_from(rows, start, last)
    snap["partial"] = last != day
    snap["us_share"] = us_share(analytics, video_id, start, last)
    return snap


def latest_many(analytics, due, day):
    """One Analytics query per 200 videos: dimensions=video, filters=video==id1,id2,..."""
    out = {}
    ids = sorted(due)
    for start in range(0, len(ids), ANALYTICS_BATCH):
        chunk = ids[start:start + ANALYTICS_BATCH]
        first = min(due[video_id] for video_id in chunk)
        for row in query(analytics, chunk, first, day, dimensions="video"):
            video_id = str(row.get("video") or "")
            if video_id not in due:
                continue
            snap = snapshot_from([row], due[video_id], day)
            snap["partial"] = True                  # the totals are as of the last processed day
            snap["us_share"] = None                 # the country split is a separate report
            out[video_id] = snap
    return out


def fetch_latest(analytics, due, day):
    """{video id: latest snapshot} for every video whose running numbers are due."""
    if not due:
        return {}
    if len(due) == 1:
        (video_id, start), = due.items()
        snap = latest_one(analytics, video_id, start, day)
        return {video_id: snap} if snap else {}
    return latest_many(analytics, due, day)


def latest_start(card, day, override=None):
    """The day this card's latest numbers start, or None when they are not polled today."""
    if _dict(card).get("status") not in MEASURED:
        return None
    if not VIDEO_ID.fullmatch(str(upload_of(card).get("video_id") or "")):
        return None
    start = publish_date(card)
    if start is None or day < start:
        return None
    if (day - start).days > int(setting("latest_stop_days", DEFAULT_STOP, override)):
        return None                                  # 60 days on: the frozen snapshots are the record
    return start


def blocked_in(item, country=MARKET):
    """True when YouTube will not play the video in `country`. `allowed` lists the only countries that can watch
    it, `blocked` the ones that can't (contentDetails.regionRestriction: a copyright claim's block)."""
    rule = _dict(_dict(item.get("contentDetails")).get("regionRestriction"))
    if isinstance(rule.get("allowed"), list):
        return country not in rule["allowed"]
    return isinstance(rule.get("blocked"), list) and country in rule["blocked"]


def inspect_card(card, item, latest, analytics, day, override=None):
    """One card's work: any status problem, the publish moment, and the snapshots due. No writes."""
    video_id = str(upload_of(card).get("video_id") or "").strip()
    out = {"id": str(card.get("id") or ""), "video_id": video_id, "problem": "", "kill": False,
           "published_at": "", "snapshots": {}, "latest": None, "not_yet": False}
    if not VIDEO_ID.fullmatch(video_id):
        out["problem"] = f"the video id {video_id!r} is not a YouTube id (11 characters)"
        return out
    if item is None:
        out["problem"] = "no longer on YouTube (deleted or blocked)"
        out["kill"] = True
        return out
    status = _dict(item.get("status"))
    upload_status = str(status.get("uploadStatus") or "").lower()
    privacy = str(status.get("privacyStatus") or "").lower()
    if upload_status in BAD_UPLOAD:
        why = (status.get("rejectionReason") or status.get("failureReason")
               or status.get("uploadStatus") or "no reason given")
        out["problem"] = f"YouTube says the upload is {upload_status} ({why})"
        out["kill"] = True
        return out
    if blocked_in(item):                             # never a kill: the rest of the world still sees it
        out["problem"] = (f"a copyright claim blocks it in the {MARKET}, where its viewers are; "
                          "Studio's Notices column names the claim")
        return out
    live = card.get("status") in MEASURED
    if privacy == "public" and not live:
        out["published_at"] = str(_dict(item.get("snippet")).get("publishedAt") or "")
    elif privacy and privacy != ("public" if live else "private"):
        out["problem"] = (f"its privacy is {privacy}, but we left it "
                          f"{'public' if live else 'private and scheduled'}")
        out["kill"] = bool(setting("kill_on_privacy_change", 0, override))
        return out
    if not live:                                     # its numbers start next run
        return out
    start = publish_date(card)
    if start is None:
        out["problem"] = "the video is live, but the card has no publish date"
        return out
    if day < start:
        return out
    polled = latest_start(card, day, override) is not None
    if polled:
        out["latest"] = latest.get(video_id)
        out["not_yet"] = out["latest"] is None
    lag = int(setting("analytics_lag_days", DEFAULT_LAG, override))
    metrics = metrics_of(card)
    for name, days in SNAPSHOTS:
        if isinstance(metrics.get(name), dict):
            continue                                  # already kept, never overwritten
        if (day - start).days < days + lag:
            continue                                  # Analytics lags: not old enough to be complete
        end = start + timedelta(days=days - 1)        # the window is exactly `days` long
        taken = snapshot(analytics, video_id, start, end)
        if taken:
            out["snapshots"][name] = taken
    return out


def kill_reason(card, problem):
    """The kill switch's reason: the card and the actual problem text, never a retelling."""
    video_id = str(upload_of(card).get("video_id") or "")
    return f"{card.get('id')} ({video_id}): {problem}" if video_id else f"{card.get('id')}: {problem}"


# ---------------------------------------------------------------- the writes

def apply_card(result, notes):
    """Write one card's result under the caller's lock. Returns what actually landed."""
    info = {"id": result["id"], "problem": "", "kill_reason": "", "published": False,
            "measured": False, "taken": [], "not_yet": result["not_yet"]}
    card = pl.load(result["id"])
    upload = card.get("upload") if isinstance(card.get("upload"), dict) else {}
    card["upload"] = upload
    problem = result["problem"]
    if problem:
        info["problem"] = problem
        if upload.get("problem") != problem:         # a new problem: alert once, not every run
            upload["problem"] = problem
            upload["problem_at"] = pl.now()
            upload["problem_kill"] = bool(result.get("kill"))
            upload.pop("kill_done_at", None)
            upload.pop("kill_reason", None)
            pl.log(card, "uploader", "problem", problem)
        if result.get("kill") and not upload.get("kill_done_at"):
            info["kill_reason"] = kill_reason(card, problem)
    elif upload.get("problem"):
        pl.log(card, "uploader", "problem cleared", f"was: {upload['problem']}")
        for key in ("problem", "problem_at", "problem_kill", "kill_done_at", "kill_reason"):
            upload.pop(key, None)
    if not problem:
        if result["published_at"] and card["status"] == "scheduled":
            try:
                pl.record(card, "upload", {"published_at_utc": result["published_at"]}, "uploader")
                pl.advance(card, "published", "uploader", "YouTube published it at its slot")
                info["published"] = True
                notes.append(f"{result['id']}: now published ({result['published_at']})")
            except pl.CardError as e:
                notes.append(f"{result['id']}: could not mark it published: {e}")
        metrics = card.get("metrics") if isinstance(card.get("metrics"), dict) else {}
        card["metrics"] = metrics
        data = {name: snap for name, snap in result["snapshots"].items()
                if not isinstance(metrics.get(name), dict)}
        if result["latest"]:
            data["latest"] = result["latest"]
        if data and card["status"] in MEASURED:
            try:
                pl.record(card, "metrics", data, "numbers", ", ".join(sorted(data)))
                info["taken"] = sorted(data)
                notes.append(f"{result['id']}: " + ", ".join(
                    f"{name} {_views_label(snap)}" for name, snap in sorted(data.items())))
            except pl.CardError as e:
                notes.append(f"{result['id']}: could not record the numbers: {e}")
        if card["status"] == "published" and isinstance(metrics.get("d7"), dict):
            try:
                pl.advance(card, "measured", "numbers", "the d7 numbers are in")
                info["measured"] = True
                notes.append(f"{result['id']}: measured")
            except pl.CardError as e:
                notes.append(f"{result['id']}: stayed published: {e}")
    pl.save(card)
    return info


def _views_label(snap):
    views = _int(snap.get("views"))
    return f"{views:,} views" if views is not None else "no views yet"


def mark_killed(cid, reason, notes):
    """Record a kill that really happened. Nothing is written when it did not."""
    try:
        with pl.lock():
            card = pl.load(cid)
            upload = card.get("upload") if isinstance(card.get("upload"), dict) else {}
            card["upload"] = upload
            upload["kill_done_at"] = pl.now()
            upload["kill_reason"] = reason
            pl.log(card, "numbers", "kill", reason)
            pl.save(card)
    except pl.CardError as e:
        notes.append(f"{cid}: the kill was pressed, but the card could not record it: {e}")


def pending_kills(cards):
    """(card id, reason) for every live card whose kill-worthy problem was never actually killed."""
    rows = []
    for card in cards:
        if not isinstance(card, dict) or card.get("status") not in LIVE:
            continue
        upload = upload_of(card)
        problem = str(upload.get("problem") or "").strip()
        if problem and upload.get("problem_kill") and not upload.get("kill_done_at"):
            rows.append((str(card.get("id") or ""), kill_reason(card, problem)))
    return rows


def d2_rows(cards):
    """(publish day, d2 views, card id) for every complete d2 snapshot with views, oldest first."""
    rows = []
    for card in cards:
        if not isinstance(card, dict) or card.get("status") == pl.REJECTED:
            continue
        snap = metrics_of(card).get("d2")
        if not isinstance(snap, dict) or snap.get("days") != 2:
            continue                                  # not a complete 2-day window
        views = _int(snap.get("views"))
        if views is None or views <= 0:
            continue                                  # zero or missing views never count
        day = publish_date(card)
        if day is None:
            continue
        rows.append((day, views, str(card.get("id") or "")))
    return sorted(rows, key=lambda row: (row[0], row[2]))


def reach_collapse(cards, override=None):
    """The kill switch's reach test: the last 3 videos against the 14 before them, on d2 views."""
    need = int(setting("min_videos_for_collapse", DEFAULT_NEED, override))
    ratio = float(setting("collapse_ratio", 0.2, override))
    rows = d2_rows(cards)
    out = {"triggered": False, "videos": len(rows), "need": need, "ratio": ratio,
           "recent": None, "before": None, "message": ""}
    if len(rows) < need:
        out["message"] = (f"only {len(rows)} complete video(s) with d2 views; {need} are needed to "
                          "judge reach (the last 3 vs the 14 before)")
        return out
    before = [views for _, views, _ in rows[-17:-3]]
    recent = [views for _, views, _ in rows[-3:]]
    out["recent"], out["before"] = median(recent), median(before)
    if out["before"] <= 0:
        out["message"] = "the earlier videos have no d2 views to compare against"
        return out
    line = ratio * out["before"]
    if out["recent"] < line:
        out["triggered"] = True
        out["message"] = (f"reach collapse: 3 vs 14 on d2 views: the last 3 videos' median "
                          f"{out['recent']:,.0f} is below {ratio:g} x the 14 before "
                          f"({out['before']:,.0f} -> {line:,.0f})")
    else:
        out["message"] = (f"reach holds: 3 vs 14 on d2 views: the last 3 videos' median "
                          f"{out['recent']:,.0f} against {ratio:g} x the 14 before "
                          f"({out['before']:,.0f} -> {line:,.0f})")
    return out


# ---------------------------------------------------------------- the pull

def plan(cards, day, override=None):
    """What a dry run would ask for, worked out from the cards alone: no API, no writes."""
    rows, lag = [], int(setting("analytics_lag_days", DEFAULT_LAG, override))
    for card in cards:
        row = {"id": card.get("id"), "video_id": upload_of(card).get("video_id"),
               "status": card.get("status"), "snapshots": []}
        if card.get("status") in MEASURED:
            start = publish_date(card)
            if start is None:
                row["snapshots"] = ["(no publish date: the status is checked, nothing is read)"]
            else:
                if latest_start(card, day, override) is not None:
                    row["snapshots"].append("latest")
                metrics = metrics_of(card)
                for name, days in SNAPSHOTS:
                    if not isinstance(metrics.get(name), dict) and (day - start).days >= days + lag:
                        end = start + timedelta(days=days - 1)
                        row["snapshots"].append(f"{name} ({start} to {end})")
        rows.append(row)
    return rows


def pull(today=None, youtube=None, analytics=None, dry_run=False):
    """Read every uploaded video's status and numbers; write the cards. Returns what happened."""
    day = as_day(today) or analytics_today()
    cards = cards_to_pull()
    cfg = settings()
    out = {"date": day.isoformat(), "videos": len(cards), "notes": [], "problems": [], "kills": [],
           "measured": [], "published": [], "not_yet": [], "collapse": None, "dry_run": bool(dry_run),
           "plan": [], "message": ""}
    if not cards:
        out["message"] = "nothing to measure yet: no card has a YouTube video id"
        return out
    if dry_run:
        out["plan"] = plan(cards, day, cfg)
        out["message"] = (f"{len(cards)} video(s) would be checked; nothing was written and no API "
                          "was called")
        return out
    if youtube is None or analytics is None:
        youtube, analytics = services()
    items = fetch_items(youtube, [upload_of(c).get("video_id") for c in cards])
    due = {}
    for card in cards:
        start = latest_start(card, day, cfg)
        if start is not None:
            due[str(upload_of(card).get("video_id"))] = start
    try:
        latest = fetch_latest(analytics, due, day) if due else {}
    except Exception as e:                           # a batch that fails costs the latest, not the run
        latest = {}
        out["notes"].append(f"the latest numbers could not be read ({type(e).__name__}: {e})")
    results = []
    for card in cards:                               # one unreadable card never stops the rest
        try:
            results.append(inspect_card(card, items.get(str(upload_of(card).get("video_id") or "")),
                                        latest, analytics, day, cfg))
        except Exception as e:
            out["notes"].append(f"{card.get('id')}: could not be checked "
                                f"({type(e).__name__}: {e})")
    infos = []
    with pl.lock():                                  # the calls are done; only the writes are serial
        for result in results:
            try:
                infos.append(apply_card(result, out["notes"]))
            except pl.CardError as e:
                out["notes"].append(f"{result['id']}: {e}")
    for info in infos:
        if info["problem"]:
            out["problems"].append({"id": info["id"], "problem": info["problem"]})
        if info["published"]:
            out["published"].append(info["id"])
        if info["measured"]:
            out["measured"].append(info["id"])
        if info["not_yet"]:
            out["not_yet"].append(info["id"])
    pending = {info["id"]: info["kill_reason"] for info in infos if info["kill_reason"]}
    for cid, reason in pending_kills(pl.all_cards()):   # a kill that failed on an earlier run
        pending.setdefault(cid, reason)
    if any("d2" in info["taken"] for info in infos):
        out["collapse"] = reach_collapse(pl.all_cards(), cfg)
        if out["collapse"]["triggered"]:
            pending[""] = out["collapse"]["message"]
    for cid, reason in pending.items():              # outside the lock: the pause must never wait on us
        try:
            pub.kill(reason)
        except Exception as e:
            out["notes"].append(f"kill FAILED, will retry: {reason} ({type(e).__name__}: {e})")
            continue
        out["kills"].append(reason)
        if cid:
            mark_killed(cid, reason, out["notes"])
    return out


# ---------------------------------------------------------------- the hourly live check

def due_live(cards=None, now=None):
    """Scheduled cards whose YouTube publish time has passed: the only videos the live check reads."""
    now = now or datetime.now(timezone.utc)
    due = []
    for card in cards_to_pull(cards):
        if card.get("status") != "scheduled":
            continue
        try:
            at = datetime.strptime(str(upload_of(card).get("publish_at_utc") or ""), "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
        if at.replace(tzinfo=timezone.utc) <= now:
            due.append(card)
    return due


def went_live(now=None, youtube=None):
    """The conductor's check at every round (stage `live`): a scheduled video whose publish time has passed is read
    back from YouTube and turns `published`. The morning pull alone left the Pattinson video `scheduled` all day:
    it went public at 05:40 India time, ten minutes after the 05:30 pull (2026-11-18).

    One videos.list call for just those videos (1 quota unit), no Analytics, and no call at all when no scheduled
    video has reached its time. What it finds follows the pull's rules: `inspect_card` and `apply_card` decide, and
    a video YouTube removed or rejected pulls the kill switch the same way."""
    cards = due_live(now=now)
    out = {"checked": [c["id"] for c in cards], "published": [], "problems": [], "kills": [], "notes": []}
    if not cards:
        return out
    if youtube is None:
        youtube = services()[0]
    items = fetch_items(youtube, [upload_of(c).get("video_id") for c in cards])
    day = analytics_today()
    results = []
    for card in cards:
        try:
            results.append(inspect_card(card, items.get(str(upload_of(card).get("video_id") or "")), {}, None, day))
        except Exception as e:  # noqa: BLE001 - one unreadable card never stops the rest
            out["notes"].append(f"{card.get('id')}: could not be checked ({type(e).__name__}: {e})")
    infos = []
    with pl.lock():
        for result in results:
            try:
                infos.append(apply_card(result, out["notes"]))
            except pl.CardError as e:
                out["notes"].append(f"{result['id']}: {e}")
    for info in infos:
        if info["published"]:
            out["published"].append(info["id"])
        if info["problem"]:
            out["problems"].append({"id": info["id"], "problem": info["problem"]})
        if info["kill_reason"]:                      # outside the lock: the pause must never wait on us
            try:
                pub.kill(info["kill_reason"])
            except Exception as e:  # noqa: BLE001 - the morning pull retries a kill that failed
                out["notes"].append(f"kill FAILED, will retry: {info['kill_reason']} ({type(e).__name__}: {e})")
                continue
            out["kills"].append(info["kill_reason"])
            mark_killed(info["id"], info["kill_reason"], out["notes"])
    return out


def print_live(out):
    if not out["checked"]:
        print("No scheduled video has reached its time.")
        return
    print(f"Checked {len(out['checked'])} scheduled video(s) past their time: {', '.join(out['checked'])}")
    for cid in out["published"]:
        print(f"  {cid}: live")
    for line in out["notes"]:
        print(f"  {line}")
    for problem in out["problems"]:
        print(f"ALERT {problem['id']}: {problem['problem']}")
    for reason in out["kills"]:
        print(f"KILL {reason}")
    if not (out["published"] or out["problems"] or out["notes"]):
        print("  not public on YouTube yet; the next round checks again")


# ---------------------------------------------------------------- show

def measured_rows(cards=None):
    """One row per card with numbers, best first. d7 is the score; latest is the fallback."""
    rows = []
    for card in (cards if cards is not None else pl.all_cards()):
        if not isinstance(card, dict):
            continue
        metrics = metrics_of(card)
        snap = metrics.get("d7") if isinstance(metrics.get("d7"), dict) else None
        snap = snap or (metrics.get("latest") if isinstance(metrics.get("latest"), dict) else None)
        if not snap:
            continue
        content = content_of(card)
        rows.append({"id": str(card.get("id") or ""),
                     "title": content.get("title") or content.get("movie") or "",
                     "views": _int(snap.get("views")),
                     "avg_view_percentage": _float(snap.get("avg_view_percentage")),
                     "subscribers_gained": _int(snap.get("subscribers_gained")),
                     "us_share": _float(snap.get("us_share")),
                     "snapshot": "d7" if metrics.get("d7") is snap else "latest"})
    return sorted(rows, key=lambda r: (-(r["views"] if r["views"] is not None else -1), r["id"]))


def show():
    rows = measured_rows()
    if not rows:
        print("nothing measured yet: no card has numbers; run py metrics_pull.py pull once a video "
              "is live")
        return 0
    print(f"{'video':<20} {'views':>9} {'avg %':>7} {'subs (watch page)/1k':>21} {'US':>6}  title")
    for row in rows:
        views, subs = row["views"], row["subscribers_gained"]
        count = f"{views:,}" if views is not None else "-"
        per_k = f"{subs / views * 1000:.1f}" if (views and subs is not None) else "-"
        avg = f"{row['avg_view_percentage']:.1f}%" if row["avg_view_percentage"] is not None else "-"
        us = f"{row['us_share'] * 100:.0f}%" if row["us_share"] is not None else "-"
        print(f"{row['id']:<20} {count:>9} {avg:>7} {per_k:>21} {us:>6}  {row['title'][:48]}")
    return 0


# ---------------------------------------------------------------- command line

def print_pull(out):
    if out["dry_run"]:
        print(out["message"])
        for row in out["plan"]:
            print(f"  {row['id']:<18} {str(row['video_id']):<14} {row['status']:<10} "
                  f"-> {', '.join(row['snapshots']) or 'status only'}")
        return
    if not out["videos"]:
        print(out["message"])
        return
    print(f"Checked {out['videos']} video(s).")
    for line in out["notes"]:
        print(f"  {line}")
    for problem in out["problems"]:
        print(f"ALERT {problem['id']}: {problem['problem']}")
    for reason in out["kills"]:
        print(f"KILL {reason}")
    if out["not_yet"]:
        print(f"Not yet in Analytics (it lags 2-3 days): {', '.join(out['not_yet'])}")
    shown = bool(out["notes"] or out["problems"] or out["kills"] or out["not_yet"])
    collapse = out["collapse"] or {}
    if collapse and not collapse["triggered"] and collapse["videos"] >= collapse["need"]:
        print(collapse["message"])                   # the reach test, once it can judge
        shown = True
    if not shown:
        print("Nothing new.")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pull")
    p.add_argument("--dry-run", action="store_true", help="report what would be fetched; write nothing")
    p.add_argument("--today", default="", help="the day to measure against (YYYY-MM-DD); default today")
    sub.add_parser("show")
    sub.add_parser("live", help="mark scheduled videos whose time has passed live (one cheap call)")
    args = ap.parse_args(argv)

    if args.cmd == "show":
        return show()
    if args.cmd == "live":
        try:
            out = went_live()
        except SystemExit:
            raise
        except Exception as e:                   # a quota or network error: the next round tries again
            print(f"the live check stopped: {type(e).__name__}: {e}")
            return 1
        print_live(out)
        return 0
    try:
        out = pull(today=args.today or None, dry_run=args.dry_run)
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    except SystemExit:
        raise                                    # the sign-in message is already the whole answer
    except Exception as e:                       # a quota or network error must not print a traceback
        print(f"the pull stopped: {type(e).__name__}: {e}")
        return 1
    print_pull(out)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
