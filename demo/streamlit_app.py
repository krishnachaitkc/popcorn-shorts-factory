"""Popcorn Shorts Factory: the demo.

A read-only showcase of the real system in ../movie_shorts_system. It runs real parts of that code
(the quote-proof fact check and the card renderer) on the real job cards kept in the repo.
It never downloads clips, calls an AI or uploads anything, and it needs no logins.

Run locally:  streamlit run demo/streamlit_app.py
"""
import csv
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SYSTEM = REPO / "movie_shorts_system"
FONTS = HERE / "fonts"
sys.path.insert(0, str(SYSTEM))

import fact_report  # noqa: E402  (the real Checker's quote proof)
import make_batch  # noqa: E402  (the real card renderer)

# The renderer was written for Windows fonts. Point it at the bundled DejaVu fonts so it draws the
# same card on any machine. Emoji need a Windows font, so on Linux they are simply left out.
make_batch.F_REG = str(FONTS / "DejaVuSans.ttf")
make_batch.F_BOLD = str(FONTS / "DejaVuSans-Bold.ttf")

STAGES = ["idea", "drafted", "fact_checked", "clip_ready", "rendered", "qc_passed",
          "scheduled", "published", "measured"]
STEPS = [
    ("The Alarm", "Windows Task Scheduler",
     "Starts the run at 05:30 India time, then retries hourly until 16:00. It is the only clock, so nothing uploads twice."),
    ("The Conductor", "conductor.py",
     "Runs every step in the same order, every day. If anything stops, it resumes from that exact step."),
    ("The Idea Miners", "hit · trend · reddit miners → lead_pool.py",
     "Dig through Reddit, trends and hit Shorts. Every idea gets a score; the planner picks the day's lineup."),
    ("The Maker", "Maker AI",
     "Writes the fact card, title, series and take for each video."),
    ("The Checker", "Checker AI + fact_report.py",
     "Must quote the exact source sentence for every fact, and code confirms the quote is real. No quote, no pass."),
    ("The Clip Hunter", "clip_finder.py · audio_check.py",
     "Finds the exact movie moment in a clean upload, and listens to it to confirm."),
    ("The Editor", "make_batch.py · renderer.py · ffmpeg",
     "Builds the 1080x1920 Short: clip, fact card, presenter, emoji pin and subscribe button."),
    ("The Launch", "youtube_upload.py · YouTube Data API",
     "Uploads and schedules for US viewers, 12:30 to 19:30 ET."),
    ("The Scorekeeper", "metrics_pull.py · friday.py",
     "Pulls views onto every job card. The Friday review changes next week's mix."),
]

st.set_page_config(page_title="Popcorn Shorts Factory", page_icon="🍿", layout="wide")


# ------------------------------------------------------------------ data

@st.cache_data
def load_cards():
    cards = []
    for p in sorted((SYSTEM / "pipeline" / "videos").glob("*.json")):
        try:
            cards.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return cards


@st.cache_data
def load_rows():
    path = SYSTEM / "content.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


@st.cache_data
def code_stats():
    mods = list(SYSTEM.glob("*.py")) + list((SYSTEM / "ops").glob("*.py"))
    tests = list((SYSTEM / "tests").glob("test_*.py"))
    lines = lambda files: sum(len(p.read_text(encoding="utf-8", errors="replace").splitlines()) for p in files)
    n_tests = sum(p.read_text(encoding="utf-8", errors="replace").count("\ndef test_") for p in tests)
    return len(mods), lines(mods), n_tests, lines(tests)


def proof_folder(cid):
    return SYSTEM / "pipeline" / "facts" / cid


def recheck(cid):
    """Run the real quote proof again on the saved Checker answer and sources."""
    folder = proof_folder(cid)
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    answer = json.loads((folder / "answer.json").read_text(encoding="utf-8"))
    return report, fact_report.verify(report, answer, folder)


def render_card(row):
    """Draw the real fact card and comment strip, on a plain wall with a box where the clip goes."""
    W, H = make_batch.W, make_batch.H
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "overlay.png"
        make_batch.make_overlay(row, out)
        overlay = Image.open(out).convert("RGBA")
        overlay.load()
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    top, bottom = (36, 40, 58), (14, 16, 26)
    d = ImageDraw.Draw(canvas)
    for y in range(H):
        t = y / H
        d.line((0, y, W, y), fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    x, y, w, h = make_batch.CFG["layout"]["clip"]
    d.rectangle((x, y, x + w, y + h), fill=(28, 30, 40, 255))
    f = ImageFont.truetype(make_batch.F_BOLD, 40)
    label = "movie clip plays here"
    d.text((x + (w - d.textlength(label, font=f)) / 2, y + h / 2 - 24), label, font=f, fill=(140, 146, 170, 255))
    canvas.alpha_composite(overlay)
    return canvas.convert("RGB")


cards = load_cards()
rows = load_rows()

# ------------------------------------------------------------------ header

st.title("🍿 Popcorn Shorts Factory")
st.markdown(
    "An automated pipeline that researches, writes, fact-checks, edits and uploads YouTube Shorts about "
    "movies every day, for the channel **Popcorn Buddies**. This page is a **read-only demo**: it runs real "
    "parts of the system's code on the real job cards in the repo. The full system runs on a Windows PC, "
    "and this demo never uploads anything.  \n"
    "Code: [github.com/krishnachaitkc/popcorn-shorts-factory](https://github.com/krishnachaitkc/popcorn-shorts-factory)"
)

n_mods, n_lines, n_tests, n_test_lines = code_stats()
status_count = Counter(c.get("status", "?") for c in cards)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Python modules", n_mods)
c2.metric("Lines of code", f"{n_lines:,}")
c3.metric("Automated tests", n_tests)
c4.metric("Job cards in the repo", len(cards))

tab_how, tab_journey, tab_check, tab_card, tab_review = st.tabs(
    ["How it works", "A video's journey", "Try the fact checker", "Try the card maker", "Channel review"])

# ------------------------------------------------------------------ how it works

with tab_how:
    st.subheader("The kitchen line: nine steps, no one pressing a button")
    for i in range(0, len(STEPS), 3):
        cols = st.columns(3)
        for col, (n, (name, tool, text)) in zip(cols, enumerate(STEPS[i:i + 3], start=i + 1)):
            with col.container(border=True):
                st.markdown(f"**{n}. {name}**")
                st.caption(tool)
                st.write(text)
        if i == 3:
            st.info("**Checker says no?** The video goes back to the Maker for a fix, up to 2 rounds. "
                    "Only a false main fact sends it to the bin.")

    st.subheader("Every video carries a ticket")
    st.write("Each video is one job card (a JSON file) that moves stop by stop, and only moves on when "
             "that stop's work is done.")
    st.markdown(" → ".join(f"`{s}`" for s in STAGES))
    counts = {s: status_count.get(s, 0) for s in STAGES + ["rejected"] if status_count.get(s)}
    if counts:
        st.caption("Where the job cards in this repo stand right now")
        st.bar_chart(pd.DataFrame({"videos": counts}), horizontal=True, sort=False)

    pic = REPO / "docs" / "images" / "how-it-works.png"
    if pic.exists():
        with st.expander("See the comic-strip version"):
            st.image(str(pic), width="stretch")

# ------------------------------------------------------------------ a video's journey

with tab_journey:
    with_proof = [c for c in cards if (proof_folder(c["id"]) / "answer.json").exists()]
    if not with_proof:
        st.warning("No job cards with a saved fact proof were found.")
    else:
        names = {c["id"]: f'{c["id"]}  ·  {c.get("content", {}).get("movie", "")}' for c in with_proof}
        cid = st.selectbox("Pick a real video", list(names), format_func=names.get)
        card = next(c for c in with_proof if c["id"] == cid)
        content = card.get("content", {})

        left, right = st.columns([3, 2])
        with left:
            st.markdown(f"### {content.get('title', cid)}")
            st.write(content.get("fact", ""))
            st.caption(f"Status: **{card.get('status')}**  ·  series: {content.get('series') or '—'}")
            reached = STAGES.index(card["status"]) if card.get("status") in STAGES else -1
            st.markdown(" → ".join(f"**`{s}`** ✅" if i <= reached else f"`{s}`" for i, s in enumerate(STAGES)))
        with right:
            row = rows.get(cid)
            if row:
                try:
                    st.image(render_card(row), caption="The fact card, drawn now by the real renderer",
                             width="stretch")
                except Exception as e:  # a card that doesn't fit is the renderer's own refusal
                    st.caption(f"Card preview unavailable: {e}")

        st.markdown("#### The fact proof")
        report, result = recheck(cid)
        if result["verdict"] == "pass":
            st.success("Re-checked just now with the real `fact_report.verify`: **PASS**. "
                       "Every quote below was found word for word in its source.")
        else:
            st.error("Re-checked just now: **FAIL**  \n" + "\n".join(f"- {p}" for p in result["problems"]))
        src = {s["n"]: s for s in report["sources"]}
        for s in result["statements"]:
            with st.container(border=True):
                st.markdown(f"**{s['id']} · {s['part']}** · verdict: `{s['verdict']}`")
                st.write(s["text"])
                for q in s["quotes"]:
                    mark = "✅ found" if q["found"] else "❌ not found"
                    site = src.get(q["source"], {}).get("site", f"source {q['source']}")
                    st.markdown(f"> {q['text']}  \n{mark} in **{site}**")
                if s.get("note"):
                    st.caption(s["note"])
        with st.expander("Sources"):
            for s in report["sources"]:
                st.markdown(f"{s['n']}. [{s.get('title') or s['url']}]({s['url']}) · {s.get('chars', 0):,} characters")

# ------------------------------------------------------------------ fact checker

with tab_check:
    st.subheader("Try the fact checker")
    st.write("This is the rule the Checker AI must pass. A claim is proven only by a quote that appears "
             "**word for word** in the source (quotes may skip parts with `...`), and every number in the "
             "claim must appear in its quotes. Try it: change one word in the quote, or change *60 takes* "
             "to *90 takes* in the claim, and watch it fail.")
    ex_source = ("Stanley Kubrick's The Shining was released in 1980. During the bathroom door scene, "
                 "Jack Nicholson improvised the line \"Here's Johnny!\", borrowing Ed McMahon's introduction "
                 "from The Tonight Show. Kubrick shot the scene over three days and used about 60 takes. "
                 "The line was not in the script, and Kubrick kept it in the final cut.")
    claim = st.text_input("The claim on the card",
                          "In The Shining (1980), the door scene took about 60 takes, and Here's Johnny! was improvised.")
    source = st.text_area("The source text", ex_source, height=150)
    quote = st.text_input("The Checker's quote from the source (skip words with ...)",
                          "Jack Nicholson improvised the line \"Here's Johnny!\" ... used about 60 takes")
    if st.button("Check it", type="primary"):
        quotes = [{"source": 1, "text": quote}] if quote.strip() else []
        report = {"movie": "", "highlight": "", "problems": [], "sources": [{"n": 1, "file": "source1.txt"}],
                  "statements": [{"id": "S1", "part": "card", "text": claim, "must_prove": True}]}
        answer = {"verdict": "pass", "statements": [{"id": "S1", "verdict": "supported", "quotes": quotes}]}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "source1.txt").write_text(source, encoding="utf-8")
            result = fact_report.verify(report, answer, Path(tmp))
        if result["verdict"] == "pass":
            st.success("PASS: the claim is proven by quotes found in the source.")
        else:
            st.error("FAIL")
            for p in result["problems"]:
                st.markdown(f"- {p}")
        for w in result["warnings"]:
            st.warning(w)

# ------------------------------------------------------------------ card maker

with tab_card:
    st.subheader("Try the card maker")
    st.write("Type a movie fact. The real renderer picks the biggest type that fills the card without a "
             "lonely one-word last line, and bolds the highlighted phrase.")
    left, right = st.columns([3, 2])
    with left:
        fact = st.text_area("Fact", "In Jurassic Park (1993), the rippling cup of water was not a computer effect. "
                            "A guitar string in the car was plucked to make the cup ripple.", height=110)
        highlight = st.text_input("Phrase to highlight (must be in the fact)", "guitar string")
        comment = st.text_input("Our take (the comment strip)", "Best special effect in the movie cost one string")
        series_keys = [k for k in make_batch.CFG.get("series", {}) if not k.startswith("_")]
        series = st.selectbox("Series tab", [""] + series_keys,
                              format_func=lambda k: make_batch.CFG["series"][k]["name"] if k else "none")
    with right:
        try:
            st.image(render_card({"id": "demo", "fact": fact, "highlight": highlight, "comment": comment,
                                  "series": series, "title": fact}),
                     width="stretch")
        except ValueError as e:
            st.error(f"The renderer refused it: {e}")

# ------------------------------------------------------------------ channel review

with tab_review:
    review = REPO / "docs" / "channel-diagnosis.md"
    if review.exists():
        st.markdown(review.read_text(encoding="utf-8"))
    else:
        st.write("The channel review is not in this copy of the repo.")

st.divider()
st.caption("Demo only: no clips are downloaded, no AI is called, nothing is uploaded. "
           "Fonts: DejaVu Sans (see demo/fonts/DejaVu-LICENSE.txt).")
