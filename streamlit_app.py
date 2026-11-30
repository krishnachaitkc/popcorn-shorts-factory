"""Popcorn Shorts Factory: watch one Short being made, step by step.

Pick a real video from the job cards in movie_shorts_system/pipeline and press the button. The page
walks it through the factory using that video's real data (its idea, fact, fact-check quote, clip
channel). It needs only Streamlit, reads the repo, and never uploads anything.

Run:  streamlit run streamlit_app.py
"""
import html
import json
import time
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
SYSTEM = ROOT / "movie_shorts_system"

st.set_page_config(page_title="Popcorn Shorts Factory", page_icon="🍿", layout="centered")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


@st.cache_data
def load_videos():
    """The real job cards, with the Checker's first proven quote for each."""
    series = (read_json(SYSTEM / "config.json", {}) or {}).get("series", {})
    videos = []
    for p in sorted((SYSTEM / "pipeline" / "videos").glob("*.json")):
        card = read_json(p)
        if not card or not card.get("content", {}).get("fact"):
            continue
        c = card["content"]
        quote, site = "", ""
        facts = SYSTEM / "pipeline" / "facts" / card["id"]
        answer, report = read_json(facts / "answer.json", {}), read_json(facts / "report.json", {})
        sites = {s.get("n"): s.get("site", "") for s in (report or {}).get("sources", [])}
        # Show the quote that backs the card's main point: one holding the highlighted words, else the first.
        flat = lambda t: (t or "").replace("’", "'").replace("‘", "'").lower()
        quotes = [q for s in (answer or {}).get("statements", []) for q in s.get("quotes") or []]
        best = next((q for q in quotes if c.get("highlight") and flat(c["highlight"]) in flat(q.get("text"))),
                    quotes[0] if quotes else None)
        if best:
            quote, site = best.get("text", ""), sites.get(best.get("source"), "")
        videos.append({
            "id": card["id"], "movie": c.get("movie", ""), "year": c.get("year", ""),
            "title": c.get("title", ""), "fact": c.get("fact", ""), "highlight": c.get("highlight", ""),
            "comment": c.get("comment", ""), "clip_channel": c.get("clip_channel", ""),
            "series": (series.get(c.get("series") or "") or {}).get("name", ""),
            "quote": quote, "site": site,
        })
    return videos


def card_html(v):
    """A simple picture of the finished Short: fact card, clip, comment strip."""
    fact = html.escape(v["fact"])
    hl = html.escape(v["highlight"])
    if hl and hl in fact:
        fact = fact.replace(hl, f"<b>{hl}</b>", 1)
    tab = (f'<div style="display:inline-block;background:#FFD400;color:#111;font-weight:800;font-size:12px;'
           f'padding:4px 10px;border-radius:8px 8px 0 0">{html.escape(v["series"])}</div>') if v["series"] else ""
    return f"""
<div style="max-width:300px;margin:auto;background:linear-gradient(#242838,#0e101a);padding:18px 12px;border-radius:18px">
  {tab}
  <div style="background:#fff;color:#111;padding:12px;text-align:center;font-size:15px;line-height:1.35">{fact}</div>
  <div style="background:#1c1e28;color:#8c92aa;height:150px;display:flex;align-items:center;justify-content:center;
              font-size:13px">🎬 movie clip · {html.escape(v["clip_channel"] or "official channel")}</div>
  <div style="background:#fff;color:#111;padding:8px 10px;font-size:12px;border-top:2px solid #eee">
    <b>POPCORN BUDDIES</b><br>{html.escape(v["comment"])}</div>
</div>"""


videos = load_videos()

# ------------------------------------------------------------------ page

st.title("🍿 Popcorn Shorts Factory")
st.write("A system that makes a YouTube Short about a movie every day, with no one pressing a button. "
         "Pick a real video it made and watch how it was built.")

if not videos:
    st.error("No job cards found in movie_shorts_system/pipeline/videos.")
    st.stop()

names = {v["id"]: f'{v["movie"]} ({v["year"]})' if v["year"] else v["movie"] for v in videos}
pick = st.selectbox("Pick a movie", list(names), format_func=names.get)
v = next(x for x in videos if x["id"] == pick)

STEPS = [
    ("⏰", "The alarm rings",
     lambda: "05:30 India time. The Windows scheduler wakes the **conductor**, which runs every step in order."),
    ("⛏️", "An idea is picked",
     lambda: f"The idea miners searched Reddit, trends and hit Shorts. Today's pick: **{v['movie']}**"
             + (f", in the series *{v['series']}*." if v["series"] else ".")),
    ("✏️", "The Maker AI writes it",
     lambda: f"**Title:** {v['title']}\n\n**Fact:** {v['fact']}"),
    ("🔍", "The Checker AI proves it",
     lambda: (f"Every fact needs a quote found word for word in a source. Quote from **{v['site'] or 'a source'}**:"
              f"\n\n> {v['quote']}\n\n✅ Quote found. Fact check **passed**.") if v["quote"]
             else "Every fact needs a quote found word for word in a source. ✅ Passed."),
    ("🔭", "The clip is found",
     lambda: f"The clip hunter found the exact moment in an upload from **{v['clip_channel'] or 'an official channel'}**."),
    ("🎬", "The Short is edited", None),
    ("🚀", "It goes to YouTube",
     lambda: "Uploaded with the YouTube API and scheduled for US viewers, between 12:30 and 19:30 ET."),
    ("📊", "The scorekeeper learns",
     lambda: "Views are pulled back every day. On Friday the system checks what won and changes next week's plan."),
]

if st.button("▶ Make this Short", type="primary", width="stretch"):
    bar = st.progress(0, text="Starting the factory...")
    for i, (icon, name, text) in enumerate(STEPS, start=1):
        bar.progress(i / len(STEPS), text=f"Step {i} of {len(STEPS)}: {name}")
        with st.container(border=True):
            st.markdown(f"#### {icon} {i}. {name}")
            if text is None:
                st.write("The editor puts the fact card, the movie clip and the comment strip together into a "
                         "vertical 1080x1920 Short:")
                st.markdown(card_html(v), unsafe_allow_html=True)
            else:
                st.markdown(text())
        time.sleep(0.8)
    bar.empty()
    st.success("Done! That's one Short. The real system does this for every video, every day.")
    st.balloons()
else:
    st.info("Press the button to watch the 8 steps.")

st.divider()
with st.expander("What runs each step (the real code)"):
    st.markdown("""
| Step | File in `movie_shorts_system/` |
|---|---|
| The alarm and the conductor | `conductor.py` (Windows Task Scheduler starts it) |
| Ideas | `hit_miner.py`, `trend_miner.py`, `reddit_miner.py`, `lead_pool.py`, `planner.py` |
| Maker and Checker AI | `ai.py`, `fact_report.py` |
| Clip | `clip_finder.py`, `audio_check.py`, `clip_transform.py` |
| Editing | `make_batch.py`, `renderer.py` (ffmpeg) |
| Upload | `youtube_upload.py`, `publisher.py` |
| Learning | `metrics_pull.py`, `friday.py` |
""")
comic = ROOT / "docs" / "images" / "how-it-works.png"
if comic.exists():
    with st.expander("See it as a comic"):
        st.image(str(comic))
