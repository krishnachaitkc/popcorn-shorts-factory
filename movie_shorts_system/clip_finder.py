# -*- coding: utf-8 -*-
"""Clip finder: the official clip, the exact moment, and frame sheets for the Maker.

    py clip_finder.py find <id>                      # search, rank, subtitles, frame sheets
    py clip_finder.py cut <id> --video VID --start 12.5 --duration 6 [--by maker]

`find` searches YouTube (yt-dlp, no API quota) with the film and the words of the fact, and ranks
what it finds. Official studio and licensed clip channels (config official_clip_channels, verified
badge required for a name match) come first; reactions, reviews, edits, compilations and re-uploads
sink. For the best candidates it reads the subtitles to find where the fact's words are said, and
makes frame sheets: the whole clip every 2 seconds, plus a close sheet every half second around each
subtitle match, every frame stamped with its time. Everything goes to pipeline/clips/<id>/.

`cut` makes the 960x640 clip with clip_transform.py (crop, grade, levelled sound) from the moment the
Maker picked, and writes clip_path, clip_source, clip_channel and duration onto the job card.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

CLIPS = pl.PIPE / "clips"
CFG = pl.CFG
TOP_N = 3                   # candidates that get subtitles and frame sheets
MAX_FRAMES = 90             # per sheet; the step widens for long clips so a sheet always spans the whole clip
MIN_LEN, MAX_LEN = 20, 900  # seconds: shorter is usually a Short re-upload, longer a full film or essay
BAD = re.compile(r"\b(reaction|reacts?|reactors?|review|explained|explain|breakdown|analysis|essay|edit|amv|"
                 r"compilation|ranking|ranked|top \d+|what[- ]if|fan ?made|parody|recap|theory|vs\.? the|"
                 r"behind the scenes|bts|interview|trailer|teaser|#shorts|tiktok|meme|full movie|4k archives|"
                 r"recreat\w*|remake|making|tutorial|diy|baby edition|how .{0,40}\b(?:made|shot|done|filmed)|"
                 r"discuss\w*|revisit\w*|retrospective|podcast|junket|premiere|red carpet|everything you|"
                 r"things you|did you know|facts?|trivia|easter eggs?|cast (?:&|and) release|news|updates?|"
                 r"talks|reveals?)\b", re.I)
# (a review, interview or explainer: its sound is someone talking ABOUT the film, which never goes out)
MIN_CUT, MAX_CUT = 6.0, 14.0  # a cut: target 9 s (8-10), Memelogyz's length: 341 of his Shorts measured on
                              # 2026-11-17, median 9 s, middle half 8-10 s, 10% under 6-7 s, longest recent 14 s
                              # (only so a song line or joke plays out); never under 6 s. His last 30 days (183
                              # Shorts): 8 s 39%, 9 s 24%; 9-10 s got the most views per day, 11-14 s the fewest
STOP = set("""a an and are as at be been but by for from had has have he her his how i in into is it its of on or
our she so than that the their them then there they this to was were what when where which who why will with
would you your about after again also because before being both could did does doing down during each few just
like made make more most much never only other over same should some such through under until very while not
movie film scene clip""".split())


def ytdlp(args, timeout=300):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(["yt-dlp", "--no-warnings", "--encoding", "utf-8", *args], env=env, capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
    return run.stdout.splitlines()


# ---------------------------------------------------------------- what to look for

def stem(w):
    """Crude but enough: 'swordsman', 'swords' and 'sword' meet at 'sword'; 'shoots' and 'shooting' at 'shoot'."""
    return w[:5] if len(w) > 5 else w


def words(text):
    return [stem(w) for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) >= 4 and w not in STOP]


def keywords(content):
    """The fact's own words, the highlight counted twice; the film's title words are left out."""
    film = set(words(content.get("movie")))
    out = {}
    for w in words(content.get("highlight")) * 2 + words(content.get("fact")) + words(content.get("title")):
        if w not in film and not re.fullmatch(r"(19|20)\d\d", w):
            out[w] = out.get(w, 0) + 1
    return out


def ref_words(title, movie=""):
    """The proven Short's title as a search: its words without hashtags, emoji, the year or the film's name
    (they name the moment: "the rewind handshake", "the prop gun in his pants")."""
    t = re.sub(r"#\w+|\(\d{4}\)|[^\w\s'.-]", " ", title or "")
    film = {w.lower() for w in re.findall(r"\w+", movie or "")}
    kept = [w for w in t.split() if w.lower() not in film and w.lower() not in STOP and len(w) > 2]
    return " ".join(kept[:8])


def queries(content, scene="", wide=False, ref_title="", ref_quote=""):
    """The scene as seen on screen (the Maker's words) first, then the fact's words, then the film's
    official clips in general: a 'how they did it' fact often uses words the scene's title never has.
    After a miss (`wide`), more angles: the lines said in it, plain 'scene' searches, extended and
    deleted scenes, behind-the-scenes footage, from any channel."""
    movie, year, hl = content.get("movie", ""), content.get("year", ""), content.get("highlight", "")
    key = " ".join(sorted(keywords(content), key=lambda w: -keywords(content)[w])[:3])
    out = [f"{movie} {year} movie clip {scene}".strip()] if scene else []
    rw = ref_words(ref_title, movie)
    if rw:                              # the proven Short names its moment: search for that first
        out += [f"{movie} {rw} scene", f"{movie} {year} {rw}"]
    if ref_quote:                       # the proven Short's own words: the scene's uploads say them too
        out.insert(0, f'{movie} "{ref_quote}"')
    out += [f"{movie} {year} {hl} scene".strip(), f"{movie} {year} movie clip {key}".strip(),
            f"{movie} {year} movie clip", f"{movie} official clip {key}".strip()]
    if wide:
        lines = re.findall(r'"([^"]{6,80})"', content.get("fact") or "")
        out += [f'{movie} "{ln}"' for ln in lines[:2]]
        out += [f"{movie} {scene}".strip(), f"{movie} {key} scene".strip(), f"{movie} {hl}".strip(),
                f"{movie} extended scene {key}".strip(), f"{movie} behind the scenes {hl}".strip()]
    return list(dict.fromkeys(q for q in out if q.strip()))


# ---------------------------------------------------------------- search and rank

def official(channel, channel_id, verified):
    oc = CFG.get("official_clip_channels", {})
    if channel_id and channel_id in oc.get("ids", {}):
        return True
    names = {n.lower() for n in oc.get("names", [])}
    return (channel or "").strip().lower() in names and str(verified) == "True"


def search(content, per_query=12, scene="", wide=False, ref_title="", ref_quote=""):
    seen, found = set(), []
    for q in queries(content, scene, wide, ref_title, ref_quote):
        for line in ytdlp(["--flat-playlist", "--print",
                           "%(id)s\t%(channel)s\t%(channel_id)s\t%(channel_is_verified)s\t%(duration)s\t"
                           "%(view_count)s\t%(title)s", f"ytsearch{per_query}:{q}"], timeout=90):
            parts = line.split("\t", 6)
            if len(parts) < 7 or parts[0] in seen:
                continue
            seen.add(parts[0])
            vid, ch, cid, ver, dur, views, title = parts
            found.append({"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "channel": ch,
                          "channel_id": cid, "verified": ver == "True",
                          "duration": float(dur) if dur.replace(".", "", 1).isdigit() else 0,
                          "views": int(views) if views.isdigit() else 0, "title": title})
    fill_channels(found)
    return found


def fill_channels(found, limit=40):
    """YouTube's search listing stopped naming the channel (late 2026: every field 'NA'), and without it no
    clip can be called official. Look each unnamed result up on its own page, a few at a time."""
    from concurrent.futures import ThreadPoolExecutor
    todo = [c for c in found[:limit] if c["channel"] in ("", "NA") or c["channel_id"] in ("", "NA")]

    def look(c):
        out = ytdlp(["--skip-download", "--no-playlist", "--print",
                     "%(channel)s\t%(channel_id)s\t%(channel_is_verified)s\t%(duration)s\t%(view_count)s", c["url"]],
                    timeout=60)
        parts = out[-1].split("\t") if out else []
        if len(parts) == 5 and parts[1] not in ("", "NA"):
            c.update(channel=parts[0], channel_id=parts[1], verified=parts[2] == "True")
            if not c["duration"] and parts[3].replace(".", "", 1).isdigit():
                c["duration"] = float(parts[3])
            if not c["views"] and parts[4].isdigit():
                c["views"] = int(parts[4])

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(look, todo))


def scene_words(scene):
    """The Maker's description of what is on screen; short words count here ('rex', 'gun')."""
    return {stem(w) for w in re.findall(r"[a-z0-9]+", (scene or "").lower()) if len(w) >= 3 and w not in STOP}


def score(c, content, scene=""):
    keys = keywords(content)
    title_words = set(words(c["title"]))
    s = 0.0
    c["official"] = official(c["channel"], c["channel_id"], c["verified"])
    s += 100 if c["official"] else 0
    film = [w for w in words(content.get("movie"))]
    if film and all(w in title_words for w in film):
        s += 25                                                      # the right film
    years = set(re.findall(r"\b(?:19|20)\d\d\b", c["title"]))
    if years and content.get("year") and content["year"] not in years:
        s -= 50                                                      # a sequel or another film of the same name
    s += 8 * sum(min(n, 2) for w, n in keys.items() if w in title_words)
    short_title = {stem(w) for w in re.findall(r"[a-z0-9]+", c["title"].lower()) if len(w) >= 3}
    s += 12 * len(scene_words(scene) & short_title)
    if re.search(r"\b(clip|scene)\b", c["title"], re.I):
        s += 6
    if BAD.search(c["title"]) or BAD.search(c["channel"]):
        s -= 60
    if c["duration"] and c["duration"] < MIN_LEN:
        s -= 25
    if c["duration"] > MAX_LEN:
        s -= 60
    s += min(10, math.log10(max(c["views"], 1)))
    c["score"] = round(s, 1)
    return c


def rank(found, content, scene=""):
    return sorted((score(dict(c), content, scene) for c in found), key=lambda c: -c["score"])


# ---------------------------------------------------------------- the moment: subtitles

def parse_vtt(text):
    cues, start, end, buf = [], None, None, []
    stamp = re.compile(r"(\d+:)?(\d+):(\d+)\.(\d+)\s*-->\s*(\d+:)?(\d+):(\d+)\.(\d+)")

    def secs(h, m, s, ms):
        return int((h or "0:")[:-1] or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    def flush():
        line = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", " ".join(buf))).strip()
        if start is not None and line and (not cues or cues[-1]["text"] != line):
            cues.append({"start": round(start, 2), "end": round(end, 2), "text": line})

    for raw in text.splitlines():
        m = stamp.search(raw)
        if m:
            flush()
            g = m.groups()
            start, end, buf = secs(*g[:4]), secs(*g[4:]), []
        elif raw.strip() and not raw.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) and start is not None:
            buf.append(raw.strip())
        elif not raw.strip():
            flush()
            buf = []
    flush()
    return cues


def moments(cues, keys, window=8.0, top=3):
    """Windows of `window` seconds where the fact's words are said, best first."""
    hits = []
    for c in cues:
        found = [w for w in words(c["text"]) if w in keys]
        if found:
            hits.append((c["start"], c["end"], sum(keys[w] for w in found), found, c["text"]))
    best = []
    for start, _, _, _, _ in hits:
        inside = [h for h in hits if start - 1 <= h[0] < start + window]
        best.append({"start": max(0.0, round(start - 1.0, 2)), "end": round(start + window, 2),
                     "score": sum(h[2] for h in inside), "words": sorted({w for h in inside for w in h[3]}),
                     "lines": [h[4] for h in inside][:4]})
    best.sort(key=lambda b: -b["score"])
    out = []
    for b in best:
        if all(abs(b["start"] - o["start"]) >= window / 2 for o in out):
            out.append(b)
        if len(out) == top:
            break
    return out


def subtitles(vid, folder):
    ytdlp(["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "en.*,en", "--sub-format", "vtt",
           "-o", str(folder / f"{vid}.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"], timeout=120)
    return cues_for(folder, vid)


# ---------------------------------------------------------------- frame sheets

def download_low(vid, folder):
    out = folder / f"{vid}.mp4"
    if not out.exists():
        ytdlp(["-f", "bv*[height<=360][ext=mp4]/b[height<=360]/bv*[height<=480]", "--no-playlist", "-o", str(out),
               f"https://www.youtube.com/watch?v={vid}"], timeout=600)
    return out if out.exists() else None


def sheet(video, folder, name, start, end, step, cols=6, width=300):
    """A grid of frames from start to end every `step` seconds, each stamped with its time."""
    from PIL import Image, ImageDraw, ImageFont
    step = max(step, (end - start) / (MAX_FRAMES - 1)) if end > start else step   # always the whole span
    times = [round(start + i * step, 2) for i in range(int((end - start) / step) + 1)][:MAX_FRAMES]
    frames = []
    for t in times:
        run = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                              "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.stdout:
            import io
            frames.append((t, Image.open(io.BytesIO(run.stdout)).convert("RGB")))
    if not frames:
        return None
    w, h = frames[0][1].size
    rows, gap = math.ceil(len(frames) / cols), 4
    img = Image.new("RGB", (cols * (w + gap) - gap, rows * (h + gap) - gap), (16, 18, 22))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 17)
    except OSError:
        font = ImageFont.load_default()
    for i, (t, fr) in enumerate(frames):
        x, y = (i % cols) * (w + gap), (i // cols) * (h + gap)
        img.paste(fr, (x, y))
        label = f"{int(t // 60)}:{t % 60:05.2f}"          # stamped on its own frame: no row to misread
        box = d.textbbox((x + 5, y + 4), label, font=font)
        d.rectangle((box[0] - 4, box[1] - 3, box[2] + 4, box[3] + 3), fill=(0, 0, 0))
        d.text((x + 5, y + 4), label, fill=(255, 212, 0), font=font)
    path = folder / f"{name}.jpg"
    img.save(path, quality=82)
    return path.name


def media_length(video):
    run = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                         capture_output=True, text=True, timeout=60)
    try:
        return float(run.stdout.strip())
    except ValueError:
        return 0.0


# ---------------------------------------------------------------- commands

def find(cid, top_n=TOP_N, scene=""):
    card = pl.load(cid)
    content = card["content"]
    scene = scene or pl.scene_of(content)           # the Maker writes "scene: ..." into the notes
    if not scene and card["status"] == "idea":       # clips first: not written yet, so the idea names the moment
        scene = ref_words((card.get("backing") or {}).get("idea", ""), content.get("movie", ""))
    folder = CLIPS / cid
    folder.mkdir(parents=True, exist_ok=True)
    misses = sum(1 for h in card.get("history") or []
                 if h.get("event") == "no clip" or h.get("note") == "no clip shows it: a new search")
    wide = misses > 0                               # a miss: search wider and give the Maker more to look at
    import scout
    try:                                            # the proven Short: our map to the moment
        ref = scout.reference(cid) if pl.uses_reference(card) else None
    except (OSError, ValueError, subprocess.SubprocessError) as e:   # (a bad link must not cost the search)
        ref = {"error": str(e)[:200]}
    ref_title = (ref or {}).get("title", "")
    import audio_check
    # The proven Short carries the film's own sound: what is said in it finds the scene (a search for its
    # words) and the exact moment in each upload (audio_check.locate), so the pick starts at the right second.
    ref_heard = None
    if ref and ref.get("video") and (folder / ref["video"]).exists():
        ref_heard = audio_check.heard_file(folder / ref["video"], folder / f"ref_{ref['id']}.heard.json")
    ref_quote = audio_check.quote_line(ref_heard)
    ranked = rank(search(content, scene=scene, wide=wide, ref_title=ref_title, ref_quote=ref_quote), content, scene)
    keys = keywords(content)
    top_n = top_n + 2 if wide else top_n
    # The official clips first, plus the 2 best other uploads of the film: when no official clip shows the
    # moment, a re-upload often does, and a video is never stuck for want of a clip (the owner's call).
    picks = ranked[:top_n] + [c for c in ranked[top_n:] if not c["official"] and c["score"] > 0][:3 if wide else 2]
    import audio_check
    for c in picks:
        cues = subtitles(c["id"], folder)
        video = download_low(c["id"], folder)
        c["sheets"] = []
        if not video:
            c["note"] = "could not be downloaded (unavailable, age-restricted or blocked); skipped"
        # What is said or sung in it, and when, heard from its own sound (a song is often only [Music] in the
        # subtitles); a review or interview is marked here, before anyone picks it.
        heard = audio_check.heard_candidate(c["id"], folder, content) if video else None
        if heard:
            c["heard"] = f"{c['id']}.heard.json"
            cues = [{"start": q["start"], "end": q["end"], "text": q["text"]} for q in heard["lines"]] or cues
            if heard.get("commentary"):
                c["commentary"] = heard["commentary"]
                c["score"] = round(c["score"] - 80, 1)
                c["note"] = (c.get("note", "") + f" SOUND: {heard['commentary']} (a review, interview or "
                             "explainer): its sound never goes out").strip()
        c["moments"] = moments(cues, keys)
        if video:                       # a channel logo burned into the picture (logo_check.py): sinks, and says so
            import logo_check
            logo = logo_check.find_logo(video, skip_bottom=c["channel"] in CFG.get("official_clip_channels", {})
                                        .get("trim_bottom", {}))
            if logo:
                c["logo"] = logo
                c["score"] = round(c["score"] - 40, 1)
                c["note"] = (c.get("note", "") + f" LOGO: a channel logo sits {logo['corner']} in every shot, so its "
                             "picture is not clean: use another upload when one shows the moment").strip()
        match = audio_check.locate(ref_heard, heard) if heard and ref_heard else None
        if match:
            c["ref_match"] = match
            c["score"] = round(c["score"] + 60, 1)
            c["note"] = (c.get("note", "") + f" PROVEN MOMENT: the proven Short's own lines are heard here at "
                         f"{match['start']:.1f}-{match['end']:.1f} s; cut around them").strip()
        if video:
            length = media_length(video) or c["duration"]
            overview = sheet(video, folder, f"{c['id']}_all", 0, max(0.0, length - 0.5), 2.0)
            if overview:
                c["sheets"].append({"name": overview, "what": "whole clip, every 2 s"})
            for i, m in enumerate(c["moments"][:2]):
                close = sheet(video, folder, f"{c['id']}_m{i + 1}", m["start"], min(m["end"], length - 0.2), 0.5)
                if close:
                    c["sheets"].append({"name": close, "what": f"{m['start']}-{m['end']} s, every 0.5 s: "
                                                                f"{', '.join(m['words'])}"})
    picks.sort(key=lambda c: -c["score"])            # (a commentary upload sinks below the film's own)
    result = {"id": cid, "found_at": pl.now(), "queries": queries(content, scene, wide, ref_title, ref_quote),
              "scene": scene, "ref_heard": " / ".join(ln["text"] for ln in (ref_heard or {}).get("lines") or []),
              "keywords": keys, "candidates": (picks + [c for c in ranked if c not in picks])[:12], "wide": wide,
              "has_official": any(c["official"] for c in picks), "reference": ref}
    (folder / "candidates.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def close(cid, vid, start, end):
    """A close sheet, every 0.5 s, for any stretch the Maker wants to see (scenes without dialogue)."""
    folder = CLIPS / cid
    video = download_low(vid, folder)
    if not video:
        raise pl.CardError(f"{vid} could not be downloaded")
    if not 0 <= start < end or end - start > 45:
        raise pl.CardError("a close sheet covers up to 45 seconds")
    name = sheet(video, folder, f"{vid}_{int(start)}-{int(end)}", start, end, 0.5)
    return folder / name


def top_bar(video, start, duration):
    """Height of the black bar at the top, as a share of the frame (0 if none or unknown)."""
    if not video.exists():
        return 0.0
    run = subprocess.run(["ffmpeg", "-v", "info", "-ss", f"{start}", "-t", f"{duration}", "-i", str(video),
                          "-vf", "cropdetect=24:2:0", "-f", "null", "-"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=120)
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", run.stderr)
    if not found:
        return 0.0
    _, _, _, y = map(int, found[-1])
    height = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                             "-of", "csv=p=0", str(video)], capture_output=True, text=True, timeout=60).stdout.strip()
    return round(y / int(height), 4) if height.isdigit() and int(height) else 0.0


def cues_for(folder, vid):
    """The spoken lines of a downloaded candidate (its saved subtitles), [] when it has none."""
    files = sorted(folder.glob(f"{vid}*.vtt"), key=lambda p: ("orig" in p.name or "-" in p.stem.split(".")[-1], p.name))
    return parse_vtt(files[0].read_text(encoding="utf-8", errors="replace")) if files else []


def plan_cut(cid, vid, start, duration, frame=None):
    """Measure the cut on the downloaded footage before making it: ends on shot changes and never mid-line, and
    a window that keeps the people in. frame: None/"auto" (measured), "wide" (the whole picture) or 0-1 (the
    window's place across a wide picture). Returns the plan; the notes say what moved and why."""
    import scout
    folder = CLIPS / cid
    low = download_low(vid, folder)
    plan = {"start": float(start), "duration": float(duration), "notes": [], "fit": "fill", "x": 0.5, "shots": []}
    if not low:
        plan["notes"].append("the footage could not be measured (download failed): cut as asked, centred")
        return plan
    import audio_check
    content = pl.load(cid)["content"]
    heard = audio_check.heard_candidate(vid, folder, content)
    cues = audio_check.snap_cues(heard) or cues_for(folder, vid)  # real audio times; sung lines count
    sound = audio_check.sound_need(content)[0] in ("singing", "line")
    cuts = scout.shots(low, max(0.0, start - 1.5), start + duration + 4.5)
    plan["start"], plan["duration"], notes = scout.snap(float(start), float(duration), cuts, cues,
                                                        lo=MIN_CUT, hi=MAX_CUT, wait=4.0 if sound else 1.5)
    plan["notes"] += notes
    plan["shots"] = [round(c - plan["start"], 2) for c in cuts if plan["start"] + 0.2 < c < plan["start"] + plan["duration"]]
    box = scout.picture_box(low, plan["start"], plan["duration"])
    plan["aspect"] = round(box[2] / box[3], 3) if box[3] else 0
    if isinstance(frame, (int, float)) and not isinstance(frame, bool):
        plan.update(fit="fill", x=min(1.0, max(0.0, float(frame))))
        plan["notes"].append(f"window placed by the Maker at {plan['x']:.2f} across")
    elif frame == "wide":
        plan.update(fit="wide")
        plan["notes"].append("the whole picture, by the Maker")
    else:
        fr = scout.framing(box, scout.people(low, plan["start"], plan["duration"], box))
        plan.update(fit=fr["fit"], x=fr["x"])
        plan["notes"].append(fr["why"])
    return plan


def trim_flashes(path, duration, plan, head=0.4, tail=0.6):
    """The finished cut never opens or ends on a split-second of another shot: snapping is measured on the small
    download, whose times are ~0.2 s off the real cut, and the Checker kept catching the flash (Batman,
    Twilight). Measured on the cut itself and trimmed off. Returns the new duration."""
    import scout
    found = scout.shots(path, 0, duration + 0.5)
    a = max([t for t in found if 0 < t < head], default=0.0)
    b = min([t for t in found if duration - tail < t < duration], default=None)
    end = (b - 0.04) if b else duration
    if (not a and not b) or end - a < 4.0:
        return duration
    tmp = path.with_suffix(".trim.mp4")
    run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a + 0.02:.2f}", "-i", str(path), "-t",
                          f"{end - a - 0.02:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(tmp)],
                         capture_output=True, timeout=300)
    if run.returncode != 0 or not tmp.exists():
        return duration
    tmp.replace(path)
    plan["start"] = round(plan["start"] + a, 2)
    plan["duration"] = round(end - a - 0.02, 2)
    plan["notes"].append(f"trimmed a split-second of another shot ({'start' if a else ''}"
                         f"{' and ' if a and b else ''}{'end' if b else ''}) off the cut")
    return plan["duration"]


def mend_words(cid, vid, path, duration, plan, most=1.5):
    """A cut never starts or ends inside a word. After the trims, an end that lands inside a word heard in the
    upload moves in to the gap before that word, and a start to the gap after it: at most `most` s, never under
    MIN_CUT, measured on the same word times the sound check uses (review, 2026-11-18: 12_spy's cut was refused
    twice for the same "I" at 127.1 s, then searched again for a card that was right). It only shrinks, so no new
    footage is needed. Returns the new duration."""
    import audio_check
    try:                                                # heard once when the cut was planned: only read here
        heard = json.loads((CLIPS / cid / f"{vid}.heard.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return duration                                 # nothing heard: the sound check judges the cut as it is
    if not heard or not heard.get("words"):
        return duration
    a = float(plan["start"])
    b = a + float(duration)
    new_a, new_b = a, b
    for _ in range(6):                                  # past each word still running, while speech runs on
        w = audio_check.running_over(heard, new_b)
        if not w:
            break
        new_b = float(w[1]) - 0.05
    for _ in range(6):
        w = audio_check.running_over(heard, new_a, 0.1, 0.0)
        if not w:
            break
        new_a = float(w[2]) + 0.05
    if (new_a, new_b) == (a, b) or new_b - new_a < MIN_CUT or b - new_b > most or new_a - a > most:
        return duration

    def held(x, y, span):
        return max(0.0, min(y, span[1]) - max(x, span[0]))
    try:
        content = pl.load(cid)["content"]
    except pl.CardError:
        content = {}
    for said in audio_check.quoted_lines(content):         # never by dropping words of the line the card quotes:
        span = audio_check.find_words(heard, said)         # the sound check then refuses it with the times (D5)
        if span and held(new_a, new_b, span) < held(a, b, span) - 0.05:
            return duration
    tmp = path.with_suffix(".words.mp4")
    run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{new_a - a:.3f}", "-i", str(path), "-t",
                          f"{new_b - new_a:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(tmp)],
                         capture_output=True, timeout=300)
    if run.returncode != 0 or not tmp.exists():
        return duration
    tmp.replace(path)
    plan["start"] = round(new_a, 2)
    plan["duration"] = round(new_b - new_a, 2)
    plan["notes"].append("moved " + " and ".join(x for x in (
        f"the start {new_a - a:.2f} s later, past a word it began inside" if new_a != a else "",
        f"the end {b - new_b:.2f} s earlier, before a word it cut off" if new_b != b else "") if x))
    return plan["duration"]


BLACK_LEVEL = 16      # a frame whose brightest tenth is darker than this shows nothing (luma 0-255)


def black_start(path, most=2.0, fps=30):
    """Seconds of black screen the cut opens on (0.0 when its first frame shows a picture), up to `most`. Measured
    on the brightest tenth of each frame, so a dim scene, letterbox bars or a small white dot do not count as a
    picture or as black wrongly: Dr. No opened on 0.9 s of the gun-barrel black (two white dots)."""
    import numpy as np
    w, h = 160, 90
    run = subprocess.run(["ffmpeg", "-v", "error", "-t", f"{most:.2f}", "-i", str(path), "-vf",
                          f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"], capture_output=True)
    if run.returncode != 0 or not run.stdout:
        return 0.0
    frames = np.frombuffer(run.stdout, np.uint8)
    frames = frames[:len(frames) // (w * h) * w * h].reshape(-1, h, w)
    dark = 0
    for f in frames:
        if np.percentile(f, 90) >= BLACK_LEVEL:
            break
        dark += 1
    return round(dark / fps, 2)


def trim_black(path, duration, plan, keep=4.0):
    """The cut never opens on a black screen: the viewer swipes before any picture shows. Dr. No opened on 0.9 s of
    black and stalled at 16 views on 2026-11-17 while the feed tested its siblings with 1,200-1,800 people each.
    Trimmed off the cut itself, when at least `keep` seconds stay. Returns the new duration."""
    black = black_start(path)
    if black <= 0 or duration - black < keep:       # even one black frame opens on nothing
        return duration
    tmp = path.with_suffix(".trim.mp4")
    run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{black:.2f}", "-i", str(path), "-t",
                          f"{duration - black:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                          "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", str(tmp)],
                         capture_output=True, timeout=300)
    if run.returncode != 0 or not tmp.exists():
        return duration
    tmp.replace(path)
    plan["start"] = round(plan["start"] + black, 2)
    plan["duration"] = round(duration - black, 2)
    plan["notes"].append(f"trimmed {black:.1f} s of black screen off the start (a viewer swipes before it shows)")
    return plan["duration"]


def cut(cid, vid, start, duration, by="maker", preview=False, frame=None):
    card = pl.load(cid)
    data = json.loads((CLIPS / cid / "candidates.json").read_text(encoding="utf-8"))         if (CLIPS / cid / "candidates.json").exists() else {"candidates": []}
    cand = next((c for c in data["candidates"] if c["id"] == vid), None)
    if not cand:
        raise pl.CardError(f"{vid} is not among {cid}'s candidates; run find first")
    if not MIN_CUT <= duration <= MAX_CUT:
        raise pl.CardError(f"a clip is {MIN_CUT:g} to {MAX_CUT:g} seconds (target 9)")
    plan = plan_cut(cid, vid, start, duration, frame)
    start, duration = plan["start"], plan["duration"]
    out = Path("clips") / ("_preview" if preview else "") / f"{cid}.mp4"
    dest = pl.ROOT / out                            # (where the card's clip_path resolves)
    dest.parent.mkdir(parents=True, exist_ok=True)
    trim = CFG.get("official_clip_channels", {}).get("trim_bottom", {}).get(cand["channel"], 0)
    if trim:
        # This channel puts its logo inside the bottom letterbox bar, which fools black-bar detection.
        # Measure the clean top bar instead and cut the same off both edges (letterboxing is symmetric):
        # both bars and the logo go, nothing is stretched.
        bar = top_bar(CLIPS / cid / f"{vid}.mp4", start, duration)
        cut_pct = round(max(trim, bar + 0.01), 4)
        import scout
        w, h = scout.video_size(CLIPS / cid / f"{vid}.mp4")
        if w and h and bar < 0.45:                  # (the logo in the bottom bar fools cropdetect)
            plan["aspect"] = round(w / (h * (1 - 2 * bar)), 3)
        framing = ["--trim-top-pct", f"{bar + 0.005 if bar else 0:.4f}", "--trim-bottom-pct", f"{cut_pct}"]
    else:
        framing = ["--auto-crop"]
    framing += ["--crop-x-pct", f"{plan['x']:.3f}", "--fit", plan["fit"]]
    run = subprocess.run([sys.executable, str(ROOT / "clip_transform.py"), "--input", cand["url"], "--out", str(dest),
                          "--start", f"{start}", "--duration", f"{duration}", *framing],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if run.returncode != 0 or not dest.exists():
        raise pl.CardError(f"clip_transform failed: {(run.stderr or run.stdout)[-400:]}")
    if preview:
        return dest
    import scout                                    # the pin's shot changes, measured on the cut itself (the
    duration = trim_black(dest, duration, plan)     # download's times were 0.2 s off the real cut)
    duration = trim_flashes(dest, duration, plan)
    duration = mend_words(cid, vid, dest, duration, plan)   # (the trims can land an end inside a word)
    plan["shots"] = [t for t in scout.shots(dest, 0, duration + 0.5) if 0.2 < t < duration]
    (CLIPS / cid / "cut.json").write_text(json.dumps({"video": vid, **plan}, indent=2), encoding="utf-8")
    with pl.lock():                                 # (the card may have changed during the minutes of cutting)
        card = pl.load(cid)
        pl.edit(card, {"clip_path": out.as_posix(), "clip_crop": "none", "duration": f"{duration:g}",
                       "clip_source": f"{cand['url']}&t={int(start)}s", "clip_channel": cand["channel"]}, by,
                note=(f"cut {start}s +{duration}s from {cand['channel']}" + (" (official)" if cand["official"] else "")
                      + (": " + "; ".join(plan["notes"]) if plan["notes"] else ""))[:300])
        pl.save(card)
    return card


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("find")
    p.add_argument("ref")
    p.add_argument("--scene", default="", help="the scene as seen on screen, e.g. water glass ripples T-Rex")
    p = sub.add_parser("cut")
    p.add_argument("ref")
    p.add_argument("--video", required=True)
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--by", default="maker")
    p.add_argument("--frame", default=None, help="auto (default), wide, or 0-1: the window's place across")
    p.add_argument("--preview", action="store_true", help="write clips/_preview/<id>.mp4; leave the card alone")
    p = sub.add_parser("close")
    p.add_argument("ref")
    p.add_argument("--video", required=True)
    p.add_argument("--start", type=float, required=True)
    p.add_argument("--end", type=float, required=True)
    args = ap.parse_args(argv)
    try:
        cid = pl.resolve(args.ref)
        if args.cmd == "find":
            r = find(cid, scene=args.scene)
            for c in r["candidates"][:6]:
                tag = "OFFICIAL" if c["official"] else "        "
                print(f"  {c['score']:>6} {tag} {c['channel'][:22]:<22} {int(c['duration']):>4}s  {c['title'][:70]}")
                for m in c.get("moments", []):
                    print(f"           moment {m['start']}-{m['end']} s ({', '.join(m['words'])}): {m['lines'][0][:70]}")
                if c.get("note"):
                    print(f"           {c['note']}")
                for s in c.get("sheets", []):
                    print(f"           sheet {s['name']}: {s['what']}")
            if not r["has_official"]:
                print("  note: no official channel among the best candidates; a re-upload is the highest reuse risk")
            print(f"Frame sheets and candidates: {CLIPS / cid}")
            if not r["candidates"]:                    # (a blocked search: retried, never "done" with nothing)
                print("no candidate found: the search is tried again")
                return 1
        elif args.cmd == "close":
            print(f"Close sheet: {close(cid, args.video, args.start, args.end)}")
        else:
            frame = float(args.frame) if args.frame and args.frame.replace(".", "", 1).isdigit() else args.frame
            made = cut(cid, args.video, args.start, args.duration, args.by, args.preview, frame)
            if args.preview:
                print(f"Preview clip (card unchanged): {made}")
            else:
                print(f"{made['id']}: {made['content']['clip_path']} from {made['content']['clip_channel']}")
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
