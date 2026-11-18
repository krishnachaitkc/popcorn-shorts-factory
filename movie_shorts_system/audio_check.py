# -*- coding: utf-8 -*-
"""Hearing: what the viewer will HEAR in a clip, so the sound matches the card.

Every check before this one looked at frames only, and three videos went out wrong in ways no frame shows:
- Role Models: the card is about the song Martin sings; the cut ended one line BEFORE he sings it.
- Heartland: the card is about Chastain singing; the picture was her on stage, the sound an interviewer talking.
- Dr. No: the picture was the gun barrel, the sound a YouTube reviewer explaining it.

So the clip step now listens, with a local speech model (faster-whisper, no API, no cost):
- every candidate upload is transcribed once (`<vid>.heard.json`), so the Maker picks by what is said or sung
  and when, and an upload that is a review, interview or explainer is marked before anyone picks it;
- the cut ends wait for a heard line or sung phrase to finish (real audio times, not YouTube's subtitles);
- the cut itself is heard before the Checker sees it, and refused outright, no AI needed, when
    - the voice talks ABOUT the film (narrator, reviewer, interviewer, an actor in a press clip),
    - the card is about singing or a line and no voice is heard at all,
    - the card is about singing or a line and a word is cut off at the very end.

    py audio_check.py hear <clip.mp4>          # what is heard, with times
    py audio_check.py card <id>                # the card's own cut: what is heard and what is wrong
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

HEAR = pl.CFG.get("hearing", {})
MODEL_CUT = HEAR.get("model_cut", "small.en")      # a cut is short: the better model
MODEL_LONG = HEAR.get("model_long", "base.en")     # a whole candidate: the fast one (3.5 min in ~25 s on a CPU)
LONGEST = 900                                      # seconds of a candidate worth hearing
RATE = 16000
MAX_CUT = 14.0                                     # a song line or a joke may need longer than the old 10 s

_models = {}


# ---------------------------------------------------------------- listening

def _whisper(name):
    """The speech model, loaded once per process; None when faster-whisper is not installed."""
    if name not in _models:
        try:
            from faster_whisper import WhisperModel
            _models[name] = WhisperModel(name, device="cpu", compute_type="int8")
        except Exception:                           # (no model: hearing reports "not measured", never crashes)
            _models[name] = None
    return _models[name]


def pcm(path, start=0.0, duration=None):
    """The sound as 16 kHz mono floats, decoded by ffmpeg (faster-whisper's own decoder breaks on some PyAV)."""
    import numpy as np
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(path)]
    if duration:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    try:
        run = subprocess.run(cmd, capture_output=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    if run.returncode != 0 or not run.stdout:
        return None
    return np.frombuffer(run.stdout, np.int16).astype(np.float32) / 32768


def voice_spans(audio):
    """Where a human voice is heard (speech or singing, any language), as [(start, end)] seconds."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        spans = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=300, speech_pad_ms=100))
    except Exception:
        return None
    return [(round(s["start"] / RATE, 2), round(s["end"] / RATE, 2)) for s in spans]


def hear(path, start=0.0, duration=None, model=None):
    """What is heard in a media file: {"seconds", "lines": [{"start", "end", "text"}], "words": [[w, s, e]],
    "voice": [[s, e]], "voice_seconds"}. Times are seconds of the file. None when it cannot be heard (no
    sound track, no speech model): callers say "not measured" and never treat that as a pass or a fail."""
    model = _whisper(model or MODEL_CUT)
    if model is None:
        return None                                 # (no speech model: nothing to wait for, no lock taken)
    audio = pcm(path, start, duration)
    if audio is None or len(audio) < RATE // 2:
        return None
    # One hearing at a time on this machine: three side by side (the daily run, a clip search, an audit) ran
    # the CPU out of memory ("mkl_malloc: failed to allocate memory").
    try:
        with pl.lock(timeout=900, path=pl.ROOT / "ops" / "state" / "hearing.lock"):
            segs, _ = model.transcribe(audio, word_timestamps=True, vad_filter=True,
                                       condition_on_previous_text=False, language="en")
            segs = list(segs)
    except Exception:                               # (out of memory, a busy lock: "not measured", never a crash)
        return None
    lines, words = [], []
    for s in segs:
        if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8 or s.avg_logprob < -1.2:
            continue                                # (a guess on silence or noise, not something said)
        text = s.text.strip()
        if not re.search(r"[A-Za-z]{2}", text):
            continue
        lines.append({"start": round(float(start + s.start), 2), "end": round(float(start + s.end), 2),
                      "text": text})
        words += [[w.word.strip(), round(float(start + w.start), 2), round(float(start + w.end), 2)]
                  for w in (s.words or []) if w.word.strip()]
    spans = voice_spans(audio)
    return {"seconds": round(len(audio) / RATE, 2), "lines": lines, "words": words,
            "voice": [[round(start + a, 2), round(start + b, 2)] for a, b in spans] if spans is not None else None,
            "voice_seconds": round(sum(b - a for a, b in spans), 2) if spans is not None else None}


# ---------------------------------------------------------------- candidates

def heard_file(path, cache, model=None):
    """A file's sound heard once and kept in `cache` (a JSON file); None when it cannot be heard."""
    cache = Path(cache)
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    heard = hear(path, model=model)
    if heard is not None:
        cache.write_text(json.dumps(heard, ensure_ascii=False, indent=1), encoding="utf-8")
    return heard


def download_audio(vid, folder):
    """The sound of a candidate (the frame-sheet download has none)."""
    found = sorted(folder.glob(f"{vid}.audio.*"))
    if found:
        return found[0]
    try:
        subprocess.run(["yt-dlp", "--no-warnings", "-f", "ba[ext=m4a]/ba/b[height<=360]", "--no-playlist", "-o",
                        str(folder / f"{vid}.audio.%(ext)s"), f"https://www.youtube.com/watch?v={vid}"],
                       capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    found = sorted(folder.glob(f"{vid}.audio.*"))
    return found[0] if found else None


def heard_candidate(vid, folder, content=None):
    """A candidate's whole sound, heard once and kept in `<vid>.heard.json`; None when it cannot be heard."""
    cache = folder / f"{vid}.heard.json"
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    src = download_audio(vid, folder)
    if not src:
        return None
    heard = hear(src, 0.0, LONGEST, model=MODEL_LONG)
    if heard is None:
        return None
    if content is not None:
        heard["commentary"] = commentary(heard, content)
    cache.write_text(json.dumps(heard, ensure_ascii=False, indent=1), encoding="utf-8")
    return heard


def snap_cues(heard, before=0.1, after=0.3):
    """Heard phrases with a margin, for placing a cut's ends: the speech model clocks a word's end 0.1-0.3 s
    early, and a cut placed just after a heard line still caught the tail of "newbie" (Role Models, 2026-11-17:
    the Checker heard the clip open mid-word)."""
    # The model's own sentences, not pause-joined words: quick back-and-forth dialogue has no pause, and joined
    # it read as one 10 s line, so the end skipped the payoff ("It's not a Wings song").
    phrases = [{"start": q["start"], "end": q["end"], "text": q["text"]} for q in (heard or {}).get("lines") or []]
    return [{**q, "start": round(max(0.0, q["start"] - before), 2), "end": round(q["end"] + after, 2)}
            for q in phrases or cues(heard)]


def cues(heard, gap=0.45):
    """Phrases as heard (words joined while the gaps stay under `gap` s), for snapping a cut's ends: a cut never
    ends inside one. Sung lines count: YouTube's subtitles often only say [Music] there."""
    out, cur = [], None
    for w, s, e in (heard or {}).get("words") or []:
        if cur and s - cur["end"] <= gap:
            cur["end"], cur["text"] = e, cur["text"] + " " + w
        else:
            cur = {"start": s, "end": e, "text": w}
            out.append(cur)
    return out


def timeline(heard, a=None, b=None, limit=40, width=90):
    """Heard lines as `12.3-14.0 "text"`, between a and b seconds when given."""
    rows = [ln for ln in (heard or {}).get("lines") or []
            if (a is None or ln["end"] > a) and (b is None or ln["start"] < b)]
    if len(rows) > limit:
        rows = rows[:limit]
    return "\n".join(f'    {ln["start"]:.1f}-{ln["end"]:.1f} "{ln["text"][:width]}"' for ln in rows)


def _norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def _same(x, y):
    return x == y or (len(x) > 4 and len(y) > 4 and x[:5] == y[:5])


COMMON = set("""you your yours want some this that these those what with have has had they them their there here
just like know yeah okay come going gonna right well yes the and for are but not all can get got was were one out
about don't it's i'm you're that's what's let's look see now then when how who why its our hey his her him she he
will would could should did does doing been being from into over too very really think thing""".split())


def locate(ref, cand, min_share=0.4, min_words=4):
    """Where a proven Short's own spoken words are heard in a candidate upload: {"start", "end", "share",
    "words"} or None. The proven Short carries the film's sound, so its lines find the exact moment in a full
    scene upload (the Maker once picked the stretch after the song, or another scene of the same film). Only
    distinctive words count: "You want some of this?" matched a different scene on everyday words."""
    rw = [w for w in (_norm(x[0]) for x in (ref or {}).get("words") or []) if len(w) >= 3 and w not in COMMON]
    if len(rw) < min_words:
        return None                                   # a Short with no lines (music, effects): nothing to match
    cw = [(_norm(w), float(s), float(e)) for w, s, e in (cand or {}).get("words") or []]
    cw = [x for x in cw if len(x[0]) >= 3 and x[0] not in COMMON]
    span = float((ref or {}).get("seconds") or 10) + 6.0
    best = None
    for i, (w0, s0, e0) in enumerate(cw):
        k = next((n for n, r in enumerate(rw) if _same(w0, r)), None)
        if k is None:
            continue
        got, last, k = 1, e0, k + 1
        for w, s, e in cw[i + 1:]:
            if s - s0 > span or k >= len(rw):
                break
            hit = next((n for n in range(k, min(len(rw), k + 4)) if _same(w, rw[n])), None)
            if hit is not None:
                got, last, k = got + 1, e, hit + 1
        if got >= min_words and (best is None or got > best["words"]):
            best = {"start": round(s0, 2), "end": round(last, 2), "share": round(got / len(rw), 2), "words": got}
    return best if best and best["share"] >= min_share else None


def quote_line(heard, n=7):
    """A distinctive spoken line of a proven Short, for a search ("Movie "exact words""): its longest line,
    cut to n words."""
    lines = sorted(((ln["text"] or "").strip() for ln in (heard or {}).get("lines") or []),
                   key=lambda t: -len([w for w in t.split() if len(w) >= 3]))
    if not lines or len([w for w in lines[0].split() if len(w) >= 3]) < 3:
        return ""
    return " ".join(re.sub(r"[^\w' ]", "", lines[0]).split()[:n])


def find_words(heard, said, a=None, b=None):
    """The heard line(s) holding the words `said` (fuzzy: most of its longer words in order of time):
    (start, end) seconds or None."""
    want = [w for w in re.findall(r"[a-z']+", (said or "").lower()) if len(w) >= 3]
    if len(want) < 2:
        return None
    ws = [(re.sub(r"[^a-z']", "", w.lower()), float(s), float(e)) for w, s, e in (heard or {}).get("words") or []]
    ws = [x for x in ws if len(x[0]) >= 3]

    def same(x, y):
        return x == y or (len(x) > 4 and len(y) > 4 and x[:5] == y[:5])
    best = None
    for i, (w0, s0, _) in enumerate(ws):
        if (a is not None and s0 < a) or (b is not None and s0 > b) or not same(w0, want[0]) and \
                not (len(want) > 2 and same(w0, want[1])):
            continue
        k, got, last = 0, 0, i
        for j in range(i, min(len(ws), i + len(want) + 3)):
            hit = next((n for n in range(k, min(len(want), k + 3)) if same(ws[j][0], want[n])), None)
            if hit is not None:
                k, got, last = hit + 1, got + 1, j
        if got / len(want) >= 0.6 and (best is None or got > best[0]):
            best = (got, s0, ws[last][2])
    return (best[1], best[2]) if best else None


# ---------------------------------------------------------------- what the card needs to be heard

SINGING = re.compile(r"\b(sings?|sang|sung|singing|vocals?|lyrics?|duet|raps?|rapping|hums?|humming|chant\w*|"
                     r"prayer|prays?|recites?|reciting|serenad\w+|karaoke|yodel\w*|whistl\w+)\b", re.I)
LINE = re.compile(r"\b(says?|said|saying|line|lines|ad-?lib\w*|improvis\w*|shouts?|shouted|yell\w*|scream\w*|"
                  r"quote[sd]?|catchphrase|whisper\w*|dialogue|monologue|speech|joke|insult\w*|swear\w*|"
                  r"answers?|answered|repl(?:y|ies|ied)|asks?|asked|tells?|told|mutter\w*|mumbl\w*|exclaim\w*|"
                  r"blurts?|blurted|retorts?|retorted|brags?|bragged|boasts?|boasted)\b", re.I)
# A line in quotes on the card is something said (review: 12_spy "answers, 'Jesus...'" counted as a seen moment,
# so its cut waited only 1.5 s for a line to finish). Three words at least: a quoted name ("Bruce") is not a line.
QUOTED = re.compile(r"[\"“]([^\"”]{3,120})[\"”]|(?:^|(?<=[\s,:(]))['‘]([^'’]{3,120})['’](?=[\s.,!?;:)…]|$)")
MUSIC = re.compile(r"\b(songs?|tune|music|theme|score|soundtrack|melody|band|plays? the|piano|guitar)\b", re.I)


def quoted_lines(content):
    """The lines the card quotes (three words or more), as the viewer reads them."""
    text = " ".join(str(content.get(k) or "") for k in ("fact", "highlight", "title"))
    out = []
    for m in QUOTED.finditer(text):
        said = (m.group(1) or m.group(2) or "").strip()
        if len(re.findall(r"[A-Za-z']+", said)) >= 3:
            out.append(said)
    return out


def sound_need(content):
    """What the card says is HEARD in its moment: "singing" (a voice singing, praying, rapping...), "line" (a
    line said), "music", or "" (a card about something seen)."""
    # What the viewer READS decides it, never the Maker's search hint: "a glowing line" (Iron Man 3) and "A line
    # said..." (End of Oak Street) in the scene notes made every cut "need" a spoken line (2026-11-18).
    text = " ".join(str(content.get(k) or "") for k in ("fact", "highlight", "title"))
    for kind, rx in (("singing", SINGING), ("line", LINE), ("music", MUSIC)):
        m = rx.search(text)
        if m:
            return kind, m.group(0)
    quoted = quoted_lines(content)                         # (a sign or a nickname is shorter: "Welcome Home")
    return ("line", quoted[0]) if quoted else ("", "")


# ---------------------------------------------------------------- talk ABOUT the film

NARRATION = [r"\b(?:the|this|that|his|her|their|a) (?:film|movie)s?\b", r"\bfilm(?:ed|ing|makers?)\b",
             r"\bmovies\b", r"\bactors?\b", r"\bactress(?:es)?\b", r"\bdirector\b", r"\bdirected\b", r"\bcasting\b",
             r"\bthe cast\b", r"\bon set\b", r"\bbehind the scenes\b", r"\bcgi\b", r"\bstunt ?(?:man|men|double)s?\b",
             r"\bstuntman\b", r"\bfranchise\b", r"\bsequel\b", r"\bbox office\b", r"\bsubscribe\b",
             r"\bthe character\b", r"\bthe role\b", r"\bproducers?\b", r"\bscreenplay\b", r"\bthe script\b",
             r"\bthe audience\b", r"\bnetflix\b", r"\btrailer\b", r"\bpremiere\b", r"\boscars?\b", r"\breview\b",
             r"\bsoundtrack\b", r"\bthe studio\b", r"\bthis (?:scene|clip|video|channel|episode)\b",
             r"\bthe (?:opening|ending|first|final) scene\b", r"\bplayed by\b", r"\bportray\w*\b",
             r"\b(?:shoot|shooting) (?:the|this|that) scene\b", r"\bgun ?barrel (?:logo|sequence|opening)\b",
             r"\bfun fact\b", r"\bdid you know\b"]
NARRATION_RX = [re.compile(p, re.I) for p in NARRATION]
NOT_NAMES = set("""The This That These Those When Where While What Who Why How After Before During Since Until Then
There Here It Its In On At Of For From With Without And But Or So Yet A An As If Is Was Were Be Been Being
Not No Yes One Two Three Four Five Six Seven Eight Nine Ten First Second Third Last Next Every Each Both All
Mr Mrs Ms Dr Sir Lady Lord Saint St Oscar Oscars Netflix Disney Bond James Movie Film""".split())


def names_on_card(content):
    """Words of the real people the card names (actors, directors, stunt men): parts of multi-word names, minus
    the film's title and the characters ("as Misty Jones", "playing Martin")."""
    text = " ".join(str(content.get(k) or "") for k in ("fact", "highlight"))
    # (a quoted line is not a name: "the line Here's Johnny!")
    text = re.sub(r"[\"“”‘’][^\"“”‘’]{2,80}[\"“”‘’]|\b(?:line|says?|said|shouts?|yells?|screams?)\b[^.!?,;:]*"
                  r"[.!?,;:]", " ", text)
    scene = pl.scene_of(content) + " " + str(content.get("notes") or "")
    title = set(re.findall(r"[A-Za-z']+", str(content.get("movie") or "")))
    chars = set()
    for m in re.finditer(r"\b(?:as|playing|plays|played|character|characters)\s+((?:[A-Z][\w'.-]+\s?){1,3})",
                         text + " " + scene):
        chars |= set(re.findall(r"[A-Za-z']+", m.group(1)))
    out = set()
    for m in re.finditer(r"\b((?:[A-Z]\.){1,3}\s?[A-Z][a-z]+|[A-Z][a-z']+(?:[ -][A-Z][a-z']+)+)\b", text):
        for part in re.findall(r"[A-Za-z']+", m.group(1)):
            part = re.sub(r"'s$", "", part)
            if "'" not in part and len(part) >= 3 and part not in title and part not in chars and part not in NOT_NAMES:
                out.add(part)
    return out


def talk_hits(text, content):
    """(narration terms heard, card names heard) in some heard text."""
    terms = sorted({rx.search(text).group(0).lower() for rx in NARRATION_RX if rx.search(text)})
    names = sorted(n for n in names_on_card(content) if re.search(rf"\b{re.escape(n)}\b", text))
    return terms, names


def commentary(heard, content):
    """Is this upload someone talking ABOUT the film (a review, explainer, interview, press reel)? Returns a
    short reason, or "" for an upload that sounds like the film itself."""
    text = " ".join(ln["text"] for ln in (heard or {}).get("lines") or [])
    terms, names = talk_hits(text, content)
    if len(terms) >= 2 and len(terms) + len(names) >= 4:
        return "talks about the film: " + ", ".join(f'"{t}"' for t in (terms + names)[:6])
    return ""


# ---------------------------------------------------------------- the cut

def running_over(cand_heard, t, before=0.0, after=0.1):
    """The word heard in the upload across second t (a cut there chops it), or None: it starts before t and
    runs on `after` s past it (an end), or starts `before` s before it and runs past it (a start)."""
    return next((w for w in (cand_heard or {}).get("words") or [] if w[1] < t - before and w[2] > t + after), None)


def cut_report(card, heard=None, cand_heard=None, plan=None):
    """What the cut sounds like, for the Checker, and what is wrong with it beyond doubt. plan: the cut's
    cut.json (where in the upload it starts and how long it runs), so a chopped word is measured on the upload.
    Returns {"measured", "text", "hard": [problems that refuse the cut], "warn": [for the Checker to judge]}."""
    ct = card["content"]
    if heard is None:
        path = pl.resolve_file(ct["clip_path"]) if ct.get("clip_path") else None
        heard = hear(path) if path and path.exists() else None
    if heard is None:
        return {"measured": False, "text": "The sound could not be measured: listen for it in the frames' "
                "context and judge from the card.", "hard": [], "warn": []}
    length = float(ct.get("duration") or heard["seconds"])
    kind, cue = sound_need(ct)
    said = " ".join(ln["text"] for ln in heard["lines"])
    hard, warn = [], []
    terms, names = talk_hits(said, ct)
    if len(terms) >= 2 or (terms and names):
        hard.append("the voice in the cut is someone talking ABOUT the film (a narrator, reviewer or interview: "
                    f"it says {', '.join(repr(x) for x in terms + names)}), not the film's own sound. Use an "
                    "upload of the film itself (an official clip channel), never a review, explainer or press clip")
    elif cand_heard and cand_heard.get("commentary") and len(heard["words"]) >= 3:
        hard.append(f"this upload {cand_heard['commentary']}: the voice in the cut is that commentary, not the "
                    "film. Use an upload of the film itself")
    elif terms or names:
        warn.append(f"the cut says {', '.join(repr(x) for x in terms + names)}: if that is a real person's name "
                    "or film talk, the voice is someone talking ABOUT the film, which never goes out")
    voice = heard.get("voice_seconds")
    if kind in ("singing", "line"):
        if voice is not None and voice < 0.8 and len(heard["words"]) < 3:
            hard.append(f"the card is about {kind} (\"{cue}\") but no voice is heard in the cut: the viewer must "
                        f"HEAR it. Pick the stretch where it is {'sung' if kind == 'singing' else 'said'}")
    verb = "sung" if kind == "singing" else "said"
    if cand_heard and plan and plan.get("start") is not None:
        a = float(plan["start"])
        b = a + float(plan.get("duration") or length)
        chop_end, chop_start = running_over(cand_heard, b), running_over(cand_heard, a, 0.1, 0.0)
        if chop_end:                                   # a chopped word is heard by every viewer: never shown
            hard.append(f"a word is cut off at the end: \"{chop_end[0]}\" is still being {verb} when the clip ends "
                        f"({chop_end[2]:.1f} s of the upload). End after the phrase")
        if chop_start:
            hard.append(f"the clip starts in the middle of the word \"{chop_start[0]}\": start before the line or "
                        "after it")
        for said in quoted_lines(ct):                  # the line the card quotes is heard whole or not cut into
            span = find_words(cand_heard, said)        # (review: a trim to a shot change between two of its words
            if span and min(b, span[1]) > max(a, span[0]) and (span[0] < a - 0.1 or span[1] > b + 0.1):   # passed)
                hard.append(f"the card quotes \"{said[:60]}\", heard at {span[0]:.1f}-{span[1]:.1f} s of the "
                            f"upload, but the clip runs {a:.1f}-{b:.1f} s: only part of it is heard. Hold all of it")
    elif kind in ("singing", "line"):
        last = heard["words"][-1] if heard["words"] else None
        if last and last[2] >= min(length, heard["seconds"]) - 0.12:     # (its end is where the clip ends)
            hard.append(f"the {kind} is cut off at the end: \"{last[0]}\" is still being {verb} when the clip "
                        "ends. End after the phrase")
    lines = timeline(heard, limit=30) or "    (no words)"
    vtxt = (f"a voice is heard for {voice:.1f} s of the {length:.1f} s" if voice is not None else "voice not measured")
    need = {"singing": f"The card is about SINGING (\"{cue}\"): the viewer must hear it sung, not cut off.",
            "line": f"The card is about something SAID (\"{cue}\"): the viewer must hear that line, whole.",
            "music": f"The card is about MUSIC (\"{cue}\"): it should be heard in the clip.",
            "": "The card is about something seen; the sound must still be the film's own."}[kind]
    text = f"""What the viewer HEARS in the cut (measured by a speech model; {vtxt}):
{lines}
{need}""" + ("".join(f"\nWarning: {w}." for w in warn))
    return {"measured": True, "text": text, "hard": hard, "warn": warn, "kind": kind}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("hear")
    p.add_argument("path")
    p = sub.add_parser("card")
    p.add_argument("ref")
    args = ap.parse_args(argv)
    if args.cmd == "hear":
        print(json.dumps(hear(args.path), ensure_ascii=False, indent=1))
        return 0
    card = pl.load(pl.resolve(args.ref))
    folder = pl.PIPE / "clips" / card["id"]
    plan = json.loads((folder / "cut.json").read_text(encoding="utf-8")) if (folder / "cut.json").exists() else {}
    cand = None
    if plan.get("video") and (folder / f"{plan['video']}.heard.json").exists():
        cand = json.loads((folder / f"{plan['video']}.heard.json").read_text(encoding="utf-8"))
    rep = cut_report(card, cand_heard=cand, plan=plan)
    print(rep["text"])
    print("REFUSED: " + " | ".join(rep["hard"]) if rep["hard"] else "no hard problem")
    return 1 if rep["hard"] else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
