"""Read the mood of a video from its own text, so the presenter's emote matches the scene.

The signals are the emojis the writer chose (strong) and words in the fact, title and
comment (weaker). Used by make_batch.py when a row's `emotion` is empty or "auto", and
by preflight.py to block an emote that contradicts the scene (a sad face on a joke).
The text cannot see the clip: when the picture says something else (a horror scene told
as fun trivia), set `emotion` by hand. See PERSONA_FLOW.md for the emote library.

    py mood.py            # show the detected mood for every row in content.csv
"""
import csv
import re
import sys
from pathlib import Path

# mood -> (emojis, phrases). Phrases are matched as whole words, case-insensitive.
LEXICON = {
    "funny": ("😂😆😄😁😹",
              ["hilarious", "funny", "joke", "laugh", "prank", "ad-lib", "ad-libbed", "improvised", "gag",
               "goofy", "cheap answer", "comedy", "off script", "unscripted"]),
    # A real blooper earns the big laugh; any other funny card gets a calm smile (Memelogyz's presenter smirks).
    "blooper": ("🤣",
                ["blooper", "bloopers", "broke character", "break character", "breaks character", "breaking character",
                 "cracked up", "couldn't stop laughing", "burst out laughing", "laughing", "corpsed",
                 "ruined the take"]),
    "awkward": ("😅😬🫣",
                ["awkward", "unhinged", "uncomfortable", "close call", "nervous", "yikes", "oops", "barely"]),
    "amazed": ("🤯😳😮😲😯",
               ["no cgi", "not a computer effect", "not cgi", "practical effect", "actually real", "was real",
                "real-life", "insane", "unbelievable", "wasn't fake", "for real", "turns out", "all practical"]),
    "reveal": ("👀🔍",
               ["hidden detail", "nobody noticed", "never noticed", "easter egg", "look closely", "in the background",
                "foreshadow", "foreshadowing", "clue", "you missed", "subtle detail"]),
    "secret": ("🤫",
               ["secret", "secretly", "little-known", "nobody knows", "few people know", "behind closed doors"]),
    "curious": ("🤔🧐",
                ["theory", "mystery", "what if", "wondered"]),
    "skeptical": ("🤨",
                  ["plot hole", "doesn't make sense", "makes no sense", "supposedly", "allegedly", "myth", "debunked"]),
    "impressed": ("👏💪🙌🫡👍",
                  ["one take", "single take", "did his own", "did her own", "own stunts", "trained", "dedication",
                   "genius", "masterpiece", "nailed", "brilliant", "learned to", "for months"]),
    "epic": ("🔥🥶⚡",
             ["goosebumps", "chills", "epic", "iconic", "legendary", "greatest", "best scene"]),
    "tense": ("😱😨😰👻🔪💀",
              ["horror", "scary", "terrifying", "creepy", "scream", "screaming", "knife", "axe", "killer",
               "murder", "monster", "jump scare", "haunted", "possessed", "nightmare", "suspense", "dangerous"]),
    "painful": ("🤕🩹",
                ["injured", "injury", "broke his", "broke her", "broken", "stitches", "hospital", "hurt",
                 "painful", "bleeding", "real blood"]),
    "goof": ("🤦",
             ["mistake", "goof", "continuity error", "nobody caught", "anachronism", "wrong"]),
    "angry": ("😡🤬😤🙄",
              ["ruined", "studio forced", "fired", "refused", "lawsuit", "hated", "cut from", "disrespect",
               "wasted", "lazy", "recast"]),
    "wholesome": ("🥰🤗😊💕",
                  ["kind", "gift", "gifted", "friendship", "hugged", "surprised the crew", "wholesome", "sweet",
                   "generous", "donated"]),
    "touched": ("❤️🥹💖",
                ["tribute", "honor", "in memory", "dedicated to", "emotional", "tears", "cried"]),
    "triumphant": ("🏆🥇🎉",
                   ["won", "oscar", "record", "beat the", "victory", "comeback"]),
    "sad": ("😢😭💔🥲😞",
            ["died", "death", "passed away", "tragic", "heartbreaking", "last film", "final role", "cancer",
             "funeral", "goodbye"]),
}

# Detected mood -> `emotion` word (the words content.csv uses; config emotion_map turns
# each into a preference list of emote clips).
MOOD_EMOTION = {
    "funny": "funny", "blooper": "blooper", "awkward": "awkward", "amazed": "amazed", "reveal": "reveal", "secret": "secret",
    "curious": "curious", "skeptical": "skeptical", "impressed": "impressed", "epic": "epic",
    "tense": "shocked", "painful": "painful", "goof": "goof", "angry": "angry", "wholesome": "wholesome",
    "touched": "touched", "triumphant": "win", "sad": "sad", "neutral": "neutral",
}
# Strong cues get the bigger reaction: a jaw-dropping fact (score 8+) gets "mind blown".
STRONG_UP = {"amazed": ("mindblown", 8)}

# Every emotion word, by feeling. Positive vs negative is a hard clash (a laugh on a
# death); other mismatches only warn.
EMOTION_GROUP = {
    "funny": "positive", "blooper": "positive", "amused": "positive", "impressed": "positive", "like": "positive", "win": "positive",
    "love": "positive", "wholesome": "positive", "touched": "positive", "epic": "positive",
    "amazed": "wonder", "mindblown": "wonder", "surprise": "wonder", "curious": "wonder", "thinking": "wonder",
    "reveal": "wonder", "secret": "wonder", "skeptical": "wonder",
    "shocked": "tense", "awkward": "tense", "painful": "tense",
    "sad": "negative", "angry": "negative", "goof": "negative",
    "neutral": "neutral",
}
EMOTION_MOOD = {
    "funny": "funny", "blooper": "blooper", "amused": "funny", "awkward": "awkward", "amazed": "amazed", "mindblown": "amazed",
    "surprise": "amazed", "reveal": "reveal", "secret": "secret", "curious": "curious", "thinking": "curious",
    "skeptical": "skeptical", "impressed": "impressed", "like": "impressed", "epic": "epic",
    "shocked": "tense", "painful": "painful", "goof": "goof", "angry": "angry", "wholesome": "wholesome",
    "love": "wholesome", "touched": "touched", "win": "triumphant", "sad": "sad", "neutral": "neutral",
}
MOOD_GROUP = {m: EMOTION_GROUP[MOOD_EMOTION[m]] for m in MOOD_EMOTION}


def _text(row):
    return " ".join((row.get(k) or "") for k in ("fact", "title", "comment")).replace("**", "")


def scene_mood(row):
    """Return (mood, score, evidence). Emojis count 3, matching phrases count 1."""
    emojis = (row.get("top_emoji") or "") + (row.get("comment_emoji") or "")
    text = _text(row)
    low = " " + text.lower() + " "
    scores, evidence = {}, {}
    for mood, (marks, phrases) in LEXICON.items():
        s, ev = 0, []
        for ch in set(emojis + text):
            if ch.strip() and ch in marks:
                s += 3
                ev.append(ch)
        for ph in phrases:
            if re.search(r"(?<![a-z])" + re.escape(ph.strip()) + r"(?![a-z])", low):
                s += 1
                ev.append(ph.strip())
        if s:
            scores[mood], evidence[mood] = s, ev
    if not scores:
        return "neutral", 0, []
    best = max(scores, key=scores.get)
    return best, scores[best], evidence[best]


def emotion_for(row):
    """The `emotion` to use: the row's own, unless it is empty or 'auto'.
    Returns (emotion, detection) where detection is (mood, score, evidence) or None."""
    declared = (row.get("emotion") or "").strip().lower()
    if declared and declared != "auto":
        return declared, None
    mood, score, ev = scene_mood(row)
    emotion = MOOD_EMOTION.get(mood, "neutral")
    if mood in STRONG_UP and score >= STRONG_UP[mood][1]:
        emotion = STRONG_UP[mood][0]
    return emotion, (mood, score, ev)


def clash(row):
    """("error"|"warning", message) if the declared emotion does not fit the scene, else None.

    error:   positive vs negative (a laugh on a death, a sad face on a joke).
    warning: a clearly different kind of reaction when the text leaves no doubt (6+).
    """
    declared = (row.get("emotion") or "").strip().lower()
    if not declared or declared == "auto":
        return None
    mood, score, ev = scene_mood(row)
    a, b = EMOTION_GROUP.get(declared), MOOD_GROUP.get(mood)
    why = f"the scene reads as {mood} ({', '.join(ev[:4])})"
    if score >= 3 and a and b and {a, b} == {"positive", "negative"}:
        return "error", f"emotion '{declared}' contradicts the scene: {why}. Fix the emotion or the text"
    if score >= 6 and EMOTION_MOOD.get(declared, mood) != mood:
        return "warning", f"emotion '{declared}' may not fit: {why}. Consider '{MOOD_EMOTION[mood]}' or 'auto'"
    return None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    root = Path(__file__).resolve().parent
    for r in csv.DictReader((root / "content.csv").open(encoding="utf-8")):
        mood, score, ev = scene_mood(r)
        c = clash(r)
        print(f"{r['id']:16s} declared={r.get('emotion') or '-':10s} detected={mood:10s} score={score:2d} "
              f"-> {emotion_for(r)[0]:10s} {ev[:5]}" + (f"\n{'':16s} {c[0].upper()}: {c[1]}" if c else ""))
