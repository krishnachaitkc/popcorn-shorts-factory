# -*- coding: utf-8 -*-
"""Fact report + quote proof: how the Checker proves every claim, and how the script checks the Checker.

    py fact_report.py build <id> [--refresh]   # fetch both sources, list the statements, write the Checker's task
    py fact_report.py check <id> [answer.json] # verify an answer without touching the card
    py fact_report.py apply <id> [answer.json] # verify, record it on the card, then pass or reject (drafted cards)

`build` saves each source's readable text in pipeline/facts/<id>/source1.txt (and source2.txt, a bonus)
and splits everything the viewer reads into statements: the fact card must be proven; the title, our take
and the description may restate it or hold opinion, but a fact or number in them must be proven too.

The Checker answers in pipeline/facts/<id>/answer.json. For every statement it copies the exact
sentence(s) from a source that prove it, or calls it "shown" when it only says what the clip shows (the clip
check proves that against the cut). The script then confirms each quote really is in that source.
A video passes only when:
  - every statement is answered and nothing is "unsupported"; a card statement is "supported" or "shown",
  - at least one card statement is proven by a quote found word for word in one readable source,
  - every number on the card is in its quotes, and the title adds no number the card or a quote lacks,
  - the Checker's own verdict is pass.
A light check, on purpose (the owner, 2026-11-18): it stops false claims, never good clips over wording.
"""
import argparse
import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import pipeline as pl  # noqa: E402

FACTS = pl.PIPE / "facts"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")
MIN_TEXT = 300            # a source with less readable text than this can't prove anything
MIN_QUOTE = 20            # characters; shorter quotes prove nothing
MIN_PIECE = 12            # each part of a quote split by "..."
# Which statements must be proven, and which may be our opinion.
# The title is a hook that restates the card (2026-11-18, the owner: the fact check's back-and-forth was costing
# good videos): it is never quote-proven word by word, but a claim in it that a source contradicts still fails.
PARTS = (("card", "fact", True), ("title", "title", False), ("take", "comment", False),
         ("description", "description", False))
VERDICTS = ("supported", "opinion", "unsupported", "shown")
# "shown": the statement only says what the viewer sees and hears in the clip (who is there, what they do, the line
# said). The clip check proves it against the cut, so no source must describe it (2026-11-18: 31_end, written about
# the moment its own clip shows, was sent back because no article says when the f-word lands; the owner: the fact
# check must not cost good clips). A number is never "shown", and the card still needs one quote-proven statement.


# ---------------------------------------------------------------- text

def norm(text):
    t = unicodedata.normalize("NFKC", text or "")
    t = (t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
          .replace("–", "-").replace("—", "-").replace("…", "...").replace(" ", " "))
    return re.sub(r"\s+", " ", t).strip().lower()


def sentences(text):
    """Split on . ! ? followed by a space and a capital or a quote ('T. rex' and "Johnny! while" stay whole)."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“])", text) if s.strip()]


def page_text(raw_html):
    """Readable text of a page: headings, paragraphs, list items and quotes of its article."""
    from lxml import html as lh
    doc = lh.fromstring(raw_html)
    for bad in doc.xpath("//script|//style|//noscript|//nav|//footer|//header|//aside|//form|//svg|//iframe"):
        bad.drop_tree()
    title = (doc.xpath("string(//meta[@property='og:title']/@content)") or doc.xpath("string(//title)")).strip()

    def blocks(root):
        out = []
        for el in root.xpath(".//h1|.//h2|.//h3|.//p|.//li|.//blockquote|.//figcaption"):
            line = re.sub(r"\s+", " ", el.text_content()).strip()
            if line and (not out or out[-1] != line) and line not in out[-3:]:
                out.append(line)
        return out

    articles = sorted(doc.xpath("//article"), key=lambda a: -len(a.text_content()))
    lines = blocks(articles[0]) if articles else []
    if sum(len(x) for x in lines) < 800:
        body = doc.xpath("//body")
        lines = blocks(body[0] if body else doc)
    return title, "\n".join(lines)


def fetch(url):
    import requests
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}, timeout=30)
    r.raise_for_status()
    return r.text


ARCHIVE_API = "https://archive.org/wayback/available"


def archived(url):
    """The Internet Archive's newest snapshot of a page: (raw html, timestamp) or None."""
    import requests
    try:
        r = requests.get(ARCHIVE_API, params={"url": url}, headers={"User-Agent": UA}, timeout=30)
        snap = (r.json().get("archived_snapshots") or {}).get("closest") or {}
        if not snap.get("available") or not snap.get("url"):
            return None
        raw = re.sub(r"/web/(\d+)/", r"/web/\1id_/", snap["url"].replace("http://", "https://", 1), count=1)
        page = requests.get(raw, headers={"User-Agent": UA}, timeout=45)   # (id_: the page as archived)
        page.raise_for_status()
        return page.text, snap.get("timestamp", "")
    except Exception:  # noqa: BLE001 - no snapshot is an answer, not a crash
        return None


def read_source(url):
    """(title, text, via) of a source page: the site itself, or its Internet Archive snapshot when the site blocks
    readers or serves almost no text (Twilight's USA Today page answered 402 seven times; Inquisitr 403). The
    card keeps the original link; `via` says where the text was read."""
    error, title, text = None, "", ""
    try:
        title, text = page_text(fetch(url))
        if len(text) >= MIN_TEXT:
            return title, text, ""
    except Exception as e:  # noqa: BLE001 - tried again from the archive below
        error = e
    snap = archived(url)
    if snap:
        t2, x2 = page_text(snap[0])
        if len(x2) >= MIN_TEXT and len(x2) > len(text):
            return t2 or title, x2, f"web.archive.org snapshot {snap[1]}"
    if error:
        raise error
    return title, text, ""


def site(url):
    host = (urlparse(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-3:]) if len(parts) > 2 and parts[-2] in ("co", "com", "org", "net") and len(parts[-1]) == 2 \
        else ".".join(parts[-2:])


# ---------------------------------------------------------------- build

EMOJI = re.compile("\\s*[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")    # with the space before it


def statements_of(card):
    """Everything the viewer reads, as statements. An emoji is a mood, never a claim, so it is left out: the
    Checker is never asked to prove a 😂 (the uploader adds one to every title)."""
    out, n = [], 0
    content = card["content"]
    for part, field, must in PARTS:
        for s in sentences(re.sub(r"\s+", " ", EMOJI.sub("", content.get(field, "") or ""))):
            n += 1
            out.append({"id": f"S{n}", "part": part, "text": s, "must_prove": must})
    return out


def text_hash(statements):
    return hashlib.sha256(json.dumps([s["text"] for s in statements], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def source_urls(card):
    content = card["content"]
    return [(content.get(f) or "").strip() for f in ("fact_source_url", "fact_source_2")]


def sources_current(card, report):
    """A report is only good for the source URLs it was built from: the Maker may replace a source
    that would not load, and the old report must not be used to bounce the card on that old source."""
    given = report.get("given")
    if given is None:
        given = [(s.get("url") or "").strip() for s in report.get("sources", [])]
    return given == source_urls(card)


def build(cid, refresh=False):
    card = pl.load(cid)
    content = card["content"]
    folder = FACTS / cid
    folder.mkdir(parents=True, exist_ok=True)
    old = json.loads((folder / "report.json").read_text(encoding="utf-8")) if (folder / "report.json").exists() else {}
    old_sources = {s["n"]: s for s in old.get("sources", [])}
    sources, problems, unread = [], [], []
    for n, field in ((1, "fact_source_url"), (2, "fact_source_2")):
        url = (content.get(field) or "").strip()
        path = folder / f"source{n}.txt"
        entry = {"n": n, "url": url, "file": path.name, "site": site(url) if url else ""}
        if not url:
            if n == 1:
                problems.append("source 1 is empty")
            continue                                    # one solid source is enough; a second is a bonus
        elif not refresh and path.exists() and old_sources.get(n, {}).get("url") == url:
            entry.update({k: old_sources[n][k] for k in ("title", "fetched_at", "chars", "sha256") if k in old_sources[n]})
        else:
            try:
                title, text, via = read_source(url)
                path.write_text(text, encoding="utf-8")
                entry.update(title=title, fetched_at=pl.now(), chars=len(text),
                             sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], **({"via": via} if via else {}))
            except Exception as e:
                path.unlink(missing_ok=True)
                unread.append(f"source {n} could not be read ({type(e).__name__}: {str(e)[:120]})")
                continue
        if path.exists() and len(path.read_text(encoding="utf-8")) < MIN_TEXT:
            unread.append(f"source {n} has almost no readable text; it can't prove anything")
            continue
        sources.append(entry)
    if len(sources) == 2 and sources[0]["site"] and sources[0]["site"] == sources[1]["site"]:
        sources = sources[:1]                           # the same site twice adds nothing: the first one checks
    if not sources:
        problems += unread or ["no source could be read"]
    warnings = [] if not sources else unread           # an unreadable extra source never sends the video back
    statements = statements_of(card)
    report = {"id": cid, "built_at": pl.now(), "movie": f"{content.get('movie')} ({content.get('year')})",
              "statements": statements, "text_hash": text_hash(statements), "sources": sources, "problems": problems,
              "warnings": warnings, "given": source_urls(card), "highlight": (content.get("highlight") or "").strip()}
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder / "task.md").write_text(task_text(report, folder), encoding="utf-8")
    return report


def task_text(report, folder):
    point = point_of(report)
    rows = "\n".join(f"- **{s['id']}** ({s['part']}{', must be proven' if s['must_prove'] else ''}"
                     f"{', the card' + chr(39) + 's point: prove it by a quote' if point and s['id'] == point['id'] else ''}"
                     f"): {s['text']}" for s in report["statements"])
    srcs = "\n".join(f"- Source {s['n']}: {s['url']} -> `{folder / s['file']}`" for s in report["sources"])
    example = {"verdict": "pass", "reason": "", "fixable": True, "fix_hint": "", "statements": [
        {"id": "S1", "verdict": "supported", "quotes": [{"source": 1, "text": "exact sentence copied from the source"}]},
        {"id": "S2", "verdict": "shown", "note": "says only what the clip shows: who is there and what they do"},
        {"id": "S3", "verdict": "opinion", "note": "the title's hook words restate the card"},
        {"id": "S5", "verdict": "opinion", "note": "our reaction, states no fact"}]}
    return f"""# Fact check: {report['movie']} ({report['id']})

You check facts for a movie Short before it is made. You see only the statements and the source(s).
Read the source file(s) in full. The video is about a moment of the film the viewer SEES in the clip; your
job is only to make sure we say nothing false. For every statement decide:

- **supported**: copy one or more sentences from a source that prove it, word for word. Copy exactly;
  do not fix spelling or paraphrase. To skip words inside a sentence use "..." . Each quote names its
  source number. One good quote from one source is enough.
- **shown**: the statement only describes what the viewer sees and hears in the clip itself (which character
  is on screen, what they do, where they are, the line they say). The clip check later answers, for each such
  sentence, whether the cut really shows it, so no source has to describe the scene. Never for the sentence
  that holds the card's point, a number, a rating, a record, the making of the film (improvised, a cameo, a
  stunt, an injury, the script), a real person's life, or anything that happens off screen: those need a quote.
- **opinion**: our take, the description, or the title's hook words ("FAMOUS", "on the SPOT", "Bro..."),
  whenever they state no new fact beyond the card.
- **unsupported**: a fact a source does not clearly say, or one you doubt.

The fact card must be proven by a quote from a source: at least one of its statements is supported. When one
sentence mixes a fact with what the clip shows ("It is rated PG-13 for one f-word, and it lands as the family
stares at the dinosaur"), quote the fact and leave the on-screen part to the clip: it is supported. If a fact is
unsupported, the verdict is fail and the reason says which statement and why. Never fail a video because no
source describes the scene on screen, do not guess, and do not fail a video over wording.

When the verdict is fail, also say whether it can be fixed. A failure is **fixable** (the default)
when the video's main fact is true and only a detail, a word or a source is wrong: then write in
`fix_hint` what the sources do support, so the writer can correct it. Set `"fixable": false` only
when the main fact itself is contradicted by the sources.

## Statements
{rows}

## Sources
{srcs}

## Your answer
Write only JSON to `{folder / 'answer.json'}`, in this shape:

```json
{json.dumps(example, indent=2)}
```
"""


# ---------------------------------------------------------------- verify

def find_quote(quote, source_norm):
    """True if the quote (pieces split by '...') appears in order in the normalized source text."""
    pieces = [p.strip(" .,;:") for p in re.split(r"\.\.\.|…", norm(quote))]
    pieces = [p for p in pieces if p]
    if not pieces or len(" ".join(pieces)) < MIN_QUOTE or (len(pieces) > 1 and min(map(len, pieces)) < MIN_PIECE):
        return False
    at = 0
    for p in pieces:
        i = source_norm.find(p, at)
        if i < 0:
            return False
        at = i + len(p)
    return True


def numbers_in(text):
    return set(re.findall(r"\d+(?:\.\d+)?", re.sub(r"\((?:19|20)\d{2}\)", "", text or "")))


# Words that make a sentence about the making of the film or the real world, which no clip can show (review: a
# false cameo or "his real daughter" must not pass as "shown"). In-story words ("a real dinosaur") stay allowed.
MAKING_OF = re.compile(r"\b(in real life|real[- ]life|real (name|daughter|son|wife|husband|father|mother|brother|"
                       r"sister|person|people|footage|blood|injury)|improvi\w*|ad[- ]?lib\w*|unscripted|cameo\w*|"
                       r"injur\w*|stunt\w*|cgi|practical effects?|rated|rating|casting|cast as|deleted scene|script\w*|"
                       r"director|directed|behind the scenes|on set|budget|box office|award\w*|oscars?|true story|"
                       r"based on|record[- ]breaking|world record|for real|actually|himself|herself|themselves)\b",
                       re.I)


def real_names(text, movie=""):
    """Real people a sentence names (two capitalised words that are not the film's title): a "shown" sentence
    cannot say who someone really is ("the bus driver is Stan Lee"): the clip shows a face, not a name."""
    import audio_check
    return sorted(audio_check.names_on_card({"fact": text, "movie": re.sub(r"\(\d{4}\)", "", movie)}))


def unbacked_names(text, movie, texts):
    """The real names of a sentence that no source mentions at all. A character or place the plot names is in the
    source ("Jack Torrance", "the Danbury Hotel"); an invented identity ("Stan Lee" as the bus driver) is not."""
    return [n for n in real_names(text, movie) if not any(re.search(rf"\b{re.escape(n.lower())}\b", t)
                                                          for t in texts.values() if t)]


def point_of(report):
    """The card statement that holds its point: the one with the highlight's words, else the first."""
    card = [s for s in report["statements"] if s["part"] == "card"]
    words = norm(report.get("highlight", ""))
    return next((s for s in card if words and words in norm(s["text"])), card[0] if card else None)


def verify(report, answer, folder):
    problems, warnings = list(report.get("problems", [])), []
    texts = {}
    for s in report["sources"]:
        p = folder / s["file"]
        texts[s["n"]] = norm(p.read_text(encoding="utf-8")) if p.exists() else ""
    if not isinstance(answer, dict) or not isinstance(answer.get("statements"), list):
        return {"verdict": "fail", "problems": ["the answer is not JSON with a statements list"], "warnings": [],
                "statements": []}
    given = {a.get("id"): a for a in answer["statements"] if isinstance(a, dict)}
    point = point_of(report)
    unknown = sorted(set(given) - {s["id"] for s in report["statements"]}, key=str)
    if unknown:
        problems.append(f"answer has statements that don't exist: {', '.join(map(str, unknown))}")
    checked, card_sources = [], set()
    for s in report["statements"]:
        a = given.get(s["id"])
        if not a:
            problems.append(f"{s['id']} was not answered")
            continue
        verdict = a.get("verdict")
        quotes = []
        for q in a.get("quotes") or []:
            n = q.get("source") if isinstance(q, dict) else None
            text = q.get("text", "") if isinstance(q, dict) else ""
            found = n in texts and bool(texts[n]) and find_quote(text, texts[n])
            quotes.append({"source": n, "text": text, "found": found})
            if found and s["part"] == "card":
                card_sources.add(n)
        proven = any(q["found"] for q in quotes)
        for q in quotes:                                # a sloppy extra quote never fails a proven statement
            if not q["found"]:
                (warnings if proven else problems).append(
                    f"{s['id']}: quote not found in source {q['source']}: \"{q['text'][:90]}\"")
        if verdict not in VERDICTS:
            problems.append(f"{s['id']}: verdict must be one of {', '.join(VERDICTS)}")
        elif verdict == "unsupported":
            problems.append(f"{s['id']} is unsupported: {a.get('note') or s['text']}")
        elif verdict == "opinion" and s["must_prove"]:
            problems.append(f"{s['id']} is part of the {s['part']}; it must be proven, not called opinion")
        elif verdict == "shown" and numbers_in(s["text"]):
            problems.append(f"{s['id']}: a number is never just shown on screen; it needs a quote")
        elif verdict == "shown" and MAKING_OF.search(s["text"]):
            problems.append(f"{s['id']} is about the making of the film or the real world "
                            f"(\"{MAKING_OF.search(s['text']).group(0)}\"), not just what the clip shows: it needs a quote")
        elif verdict == "shown" and point and s["id"] == point["id"]:
            problems.append(f"{s['id']} holds the card's point: it must be proven by a quote, not left to the clip")
        elif verdict == "shown" and unbacked_names(s["text"], report.get("movie", ""), texts):
            problems.append(f"{s['id']} names {', '.join(unbacked_names(s['text'], report.get('movie', ''), texts))}, "
                            "who no source mentions: who someone is needs a quote, a clip shows only a face")
        elif verdict == "supported" and s["must_prove"] and not proven:
            problems.append(f"{s['id']} is marked supported but has no quote found in a source")
        if verdict == "supported" and s["part"] == "card":
            quoted = " ".join(norm(q["text"]) for q in quotes if q["found"])
            missing = [x for x in numbers_in(s["text"]) if x not in quoted]
            if missing:                                 # a wrong number is the classic false claim
                problems.append(f"{s['id']}: the number(s) {', '.join(missing)} don't appear in its quotes")
        if s["part"] == "title":                        # a hook may say it louder, never with a new number
            proven = " ".join(norm(x["text"]) for c in checked for x in c["quotes"] if x["found"])
            card_text = " ".join(norm(c["text"]) for c in report["statements"] if c["part"] == "card")
            new = [x for x in numbers_in(s["text"]) if x not in card_text and x not in proven]
            if new:
                problems.append(f"{s['id']}: the title's number(s) {', '.join(new)} are not in the card or a quote")
        checked.append({**s, "verdict": verdict, "quotes": quotes, "note": a.get("note", "")})
    if report["statements"] and any(s["part"] == "card" for s in report["statements"]) and not card_sources:
        problems.append("the fact card is not proven by a quote from any source")
    if answer.get("verdict") != "pass":
        problems.append(f"the Checker's verdict is {answer.get('verdict')!r}: {answer.get('reason') or 'no reason given'}")
    return {"verdict": "fail" if problems else "pass", "problems": problems, "warnings": warnings,
            "statements": checked, "fixable": answer.get("fixable") is not False,
            "fix_hint": str(answer.get("fix_hint") or "")}


def load_report(cid):
    folder = FACTS / cid
    path = folder / "report.json"
    if not path.exists():
        raise pl.CardError(f"no fact report for {cid}; run: py fact_report.py build {cid}")
    return json.loads(path.read_text(encoding="utf-8")), folder


def check(cid, answer_path=None):
    report, folder = load_report(cid)
    card = pl.load(cid)
    if text_hash(statements_of(card)) != report["text_hash"]:
        raise pl.CardError(f"{cid}'s text changed since the report was built; build it again")
    if not sources_current(card, report):
        raise pl.CardError(f"{cid}'s sources changed since the report was built; build it again")
    path = Path(answer_path) if answer_path else folder / "answer.json"
    if not path.exists():
        raise pl.CardError(f"no answer at {path}")
    try:
        answer = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        answer = None
        result = {"verdict": "fail", "problems": [f"the answer is not valid JSON: {e}"], "warnings": [], "statements": []}
    if answer is not None:
        result = verify(report, answer, folder)
    return card, report, result


def apply(cid, answer_path=None, by="checker"):
    """Record the verdict. Pass: the card moves on. Fail: the pick is kept and goes back to the Maker
    with the Checker's fix hint (more rounds for hot picks); it is rejected only when the main fact
    is false or the fix rounds are used up."""
    card, report, result = check(cid, answer_path)
    if card["status"] != "drafted":
        raise pl.CardError(f"{cid} is {card['status']}; a fact check is applied to a drafted card")
    result.setdefault("fixable", True)          # an unreadable answer is the Checker's fault, not the pick's
    result.setdefault("fix_hint", "")
    pl.record(card, "facts", {"verdict": result["verdict"], "method": "quote proof",
                              "problems": result["problems"], "warnings": result["warnings"],
                              "statements": result["statements"], "fixable": result["fixable"],
                              "fix_hint": result["fix_hint"],
                              "sources": [{k: s.get(k) for k in ("n", "url", "site", "sha256", "fetched_at")}
                                          for s in report["sources"]]}, by)
    if result["verdict"] == "pass":
        pl.advance(card, "fact_checked", by, "every statement proven by a quote found in its source")
        result["outcome"] = "passed"
    else:
        result["outcome"] = pl.fix_or_reject(card, by, "fact check", "drafted", result["problems"],
                                             result["fix_hint"], result["fixable"])
    pl.save(card)
    return card, result


def print_result(cid, result):
    print(f"{cid}: {result['verdict'].upper()}")
    for s in result["statements"]:
        marks = " ".join(f"[{q['source']}:{'ok' if q['found'] else 'NOT FOUND'}]" for q in s["quotes"])
        print(f"  {s['id']} {s['part']:<11} {s['verdict'] or '-':<11} {marks}  {s['text'][:70]}")
    for p in result["problems"]:
        print(f"  problem: {p}")
    for w in result["warnings"]:
        print(f"  warning: {w}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build")
    p.add_argument("ref")
    p.add_argument("--refresh", action="store_true")
    for name in ("check", "apply"):
        p = sub.add_parser(name)
        p.add_argument("ref")
        p.add_argument("answer", nargs="?")
        if name == "apply":
            p.add_argument("--by", default="checker", help="checker, or t3 when the answer was written by hand")
    args = ap.parse_args(argv)
    try:
        cid = pl.resolve(args.ref)
        if args.cmd == "build":
            report = build(cid, args.refresh)
            for s in report["sources"]:
                print(f"  source {s['n']}: {s.get('chars', 0):,} chars from {s['site'] or '-'}  {s.get('title', '')[:60]}")
            for s in report["statements"]:
                print(f"  {s['id']} {s['part']:<11} {s['text']}")
            for p in report["problems"]:
                print(f"  problem: {p}")
            print(f"Checker's task: {FACTS / cid / 'task.md'}")
            return 1 if report["problems"] else 0
        if args.cmd == "check":
            _, _, result = check(cid, args.answer)
            print_result(cid, result)
            return 0 if result["verdict"] == "pass" else 1
        card, result = apply(cid, args.answer, args.by)
        print_result(cid, result)
        rescue = card.get("rescue") or {}
        if result["outcome"] == "fix":
            print(f"{cid} goes back to the Maker for a fix (round {rescue['rounds']} of {rescue['max']})"
                  + (f": {result['fix_hint']}" if result["fix_hint"] else ""))
        else:
            print(f"{cid} is now {card['status']}")
        return 0 if result["verdict"] == "pass" else 1
    except pl.CardError as e:
        print(f"refused: {e}")
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
