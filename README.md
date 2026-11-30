# Popcorn Shorts Factory

An automated pipeline that researches, writes, fact-checks, edits and uploads YouTube Shorts about
movies every day, with no one pressing a button. It runs the YouTube channel **Popcorn Buddies**
(launched 17 November 2026).

![How the factory works: a comic strip of the nine steps](docs/images/how-it-works.png)

> The comic above is also a web page: [`docs/how-it-works.html`](docs/how-it-works.html)
> (download it and open it in a browser).

## Web app

`streamlit_app.py` shows how the factory works: pick a real video it made, press **Make this Short**,
and watch it go through all 8 steps with that video's real idea, fact, fact-check quote and clip.

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Then open <http://localhost:8501> in your browser.

**Host it on Streamlit Community Cloud:** sign in at <https://share.streamlit.io> with GitHub, click
**Create app**, pick this repository and the `main` branch (main file: `streamlit_app.py`), and
deploy. It needs only Streamlit and no secrets: it reads the repo and never uploads.

---

## What it does, in one minute

Every morning a Windows scheduled task wakes the **conductor**. The conductor runs the same steps in
the same order, and if anything stops, it picks up from the exact step where it stopped.

```mermaid
flowchart LR
    A[⏰ Scheduler<br/>05:30 IST] --> B[🎛 Conductor]
    B --> C[⛏ Find ideas<br/>Reddit · trends · hit Shorts]
    C --> D[✏️ Maker AI<br/>writes facts + title]
    D --> E{🔍 Checker AI<br/>quote for every fact?}
    E -- no, fix it --> D
    E -- yes --> F[🔭 Find the exact clip]
    F --> G[🎬 Render the Short]
    G --> H[🚀 Upload + schedule<br/>YouTube Data API]
    H --> I[📊 Pull views<br/>Friday review]
    I -. next week's plan .-> C
```

Each video is one **job card** (a JSON file) that moves through fixed stages. A card only moves on
when that stage's work is done and checked:

`idea → drafted → fact_checked → clip_ready → rendered → qc_passed → scheduled → published → measured`

## Highlights

- **Fact-checking by quote.** The Checker AI never sees the Maker's reasoning. For every claim it
  must quote the exact sentence from a source, and code confirms that sentence really exists in the
  source text. No quote, no pass.
- **Fix, don't discard.** A rejected video goes back to the Maker for up to 2 fix rounds. Only a
  false main fact sends it to the bin.
- **Safe to repeat.** One clock and a lock file mean nothing ever uploads twice. Every step can be
  re-run and resumes where it stopped.
- **Quiet until it matters.** A health monitor checks everything hourly. Green stays silent; only
  red raises a Windows pop-up.
- **Live control room.** A local dashboard shows every job card, the fact proofs and the system's
  health, with three buttons: Veto, Pause, Resume.
- **A plain-words narrator.** The Commentator AI writes a morning brief, a midday note, a day wrap
  and a Friday digest, and answers questions. It can read every record and change none.
- **Learns weekly.** The Friday review compares what won with US viewers and changes next week's
  mix of series and sources.
- **Tested.** 376 automated tests cover the pipeline rules, the AI answer formats, the scheduler,
  the renderer and the uploader.

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.14 (about 19,000 lines across 38 modules, plus 6,300 lines of tests) |
| Video | ffmpeg, OpenCV, Pillow, NumPy, yt-dlp |
| Audio check | faster-whisper (hears what is said in a clip, on the CPU) |
| AI roles | Claude Code / Command Code CLIs driving the Maker and Checker; OpenBot for the Commentator |
| YouTube | YouTube Data API v3 (upload, schedule, playlists), YouTube Analytics API |
| Google Cloud | OAuth 2.0 app in production, privacy page hosted on Firebase |
| Research | vidIQ connector, Reddit and trend miners, competitor channel scout |
| Presenter | Reaction clips generated with Google Flow (Veo), cut out and placed per video |
| Scheduling | Windows Task Scheduler |
| Dashboard | Python standard-library HTTP server at `127.0.0.1:8765` |

## Repository map

```
.
├── README.md                  you are here
├── streamlit_app.py         the web app (Streamlit)
├── requirements.txt         the web app's packages (the pipeline's are in movie_shorts_system/)
├── docs/
│   ├── how-it-works.html      the comic strip explainer
│   ├── images/                pictures used by this README
│   └── channel-diagnosis.md   post-launch review of the channel's first week (+ PDF)
└── movie_shorts_system/       the system itself
    ├── conductor.py           the autopilot: daily and Friday runs, resume, Windows tasks
    ├── pipeline.py            job cards: stages, owners, rules
    ├── planner.py             picks the day's videos from the idea pool
    ├── lead_pool.py           merges and scores ideas from all miners
    ├── hit_miner.py · trend_miner.py · reddit_miner.py · rising_now.py   idea sources
    ├── ai.py                  the AI roles (Maker, Checker, Commentator) and their answer formats
    ├── fact_report.py         fact report and quote proof for the Checker
    ├── clip_finder.py         finds the right clip and the exact moment in it
    ├── audio_check.py         hears a clip to confirm the moment
    ├── clip_transform.py      downloads and prepares the clip
    ├── renderer.py            renders the finished 1080x1920 Short
    ├── callouts.py · subscribe_cta.py · safe_zones.py   on-screen extras and phone safe zones
    ├── qc_sheet.py · preflight.py   final checks before upload
    ├── youtube_upload.py      OAuth, upload and scheduling
    ├── publisher.py           the upload run and the kill switch
    ├── metrics_pull.py        views and analytics onto each job card
    ├── friday.py              the weekly review
    ├── health.py              green / amber / red health checks
    ├── dashboard.py           the control room
    ├── ops/roles/             each AI role's instructions
    ├── knowledge/             YouTube policy pages, rules and the playbook the AI reads
    ├── pipeline/              job cards and fact proofs for real videos
    ├── tests/                 the test suite
    ├── AUTOMATION_PLAN.md     the full design, step by step
    └── README.md              the detailed operator's manual
```

## Run it yourself

You need Windows, Python 3.14, ffmpeg on the PATH, and your own Google Cloud OAuth client for the
YouTube API. Secrets never live in this repository (see `.gitignore`).

```bash
cd movie_shorts_system
pip install -r requirements.txt

# run the tests
python -m pytest -q

# open the control room
python dashboard.py
```

To actually upload, create an OAuth client in Google Cloud, save it as `client_secret.json` in your
private folder (`%LOCALAPPDATA%\PopcornBuddies\secrets\`), and set your own channel in `config.json`. The detailed manual is
[`movie_shorts_system/README.md`](movie_shorts_system/README.md), and the full design with the
reasons behind each choice is [`movie_shorts_system/AUTOMATION_PLAN.md`](movie_shorts_system/AUTOMATION_PLAN.md).

## What I learned

The channel diagnosis in [`docs/channel-diagnosis.md`](docs/channel-diagnosis.md) is an honest
look at the first week: the first day reached thousands of views per Short, then reach dropped.
It traces the drop to posting too many videos too fast, clips from unofficial re-upload channels,
and a format that YouTube's late-2026 originality rules no longer reward.

## Note on content

Movie clips, rendered videos and presenter footage are not included. The code downloads clips at
run time for commentary-style Shorts. The fact sources under `movie_shorts_system/pipeline/facts/`
are short excerpts kept as evidence for the fact checks.

## License

The code is released under the [MIT License](LICENSE).
