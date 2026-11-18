# Movie Shorts System

A CSV-driven Shorts factory for a movie-details channel with a human presenter.

What it does:
- keeps one job card per video in `pipeline\videos\<id>.json` (`pipeline.py`, section 2.0) and
  writes `content.csv` from them
- reads `content.csv`
- builds a white-card movie-detail video in the updated Memelogyz-style layout
- picks the matching presenter emote, cut out from the studio clips in
  `D:\Projects\youtubeTextShortsSystem\videos_emote`, and places him on the video's own background
- renders 1080x1920, 7s, 30fps MP4s
- writes a review frame and an `upload_queue.csv`
- uploads/schedules approved rows to YouTube via the Data API

The first 3 verified publish renders are `06_shining`, `07_raiders`, and `08_jurassic` in
`D:\Projects\youtubeTextShortsSystem\movie_shorts_system\out`. Each has two fact sources, a
transformed watermark-free clip, a unique description, and a staggered publish time. Their job
cards are at `clip_ready`: they need a fresh render (the files in `out\` predate the emoji pin),
then the final look, before the queue marks them approved. The 5 older `test_*` clips are retired
internal layout tests: since 2026-11-16 their cards and renders are in the archive (below).

Read `SOURCING.md` for the content mix and source rules. Read `PERSONA_SPEC.md` before regenerating
the presenter clips.

**Archive (2026-11-16):** retired files were moved, not deleted, to
`D:\Projects\youtubeTextShortsSystem\_archive\2026-11-16\` (the old Darth Vader test project, the old
hoodie presenter and its matting script, test rows 01-05, the 121-source database and its search-link
script, the early sourcing queue and rewrite prompt, the old report, the switched-off sound bed and the
design-tool outputs). `MOVED.txt` there lists every original path; move a file back to restore it. After
a few clean weeks the folder can be deleted.

---

## Folder map

```
D:\Projects\youtubeTextShortsSystem\
  videos_emote\                 presenter clips (Flow MP4s, canonical names) + legacy shots
  persona_cutout\               presenter cut out of each clip: <emote>.mkv (RGBA), <emote>.json
                                (face box), _preview\<emote>.jpg; made by persona_cutout.py
  movie_shorts_system\
    config.json                 channel name, layout, backgrounds, schedule
    pipeline.py                 job cards: status rules, owners, the one merge into content.csv
    publisher.py                the upload run, the kill switch and the control room's buttons
    planner.py                  the day's picks from the lead pool into job cards
    dashboard.py                the control room: live view + Veto/Pause/Resume at http://127.0.0.1:8765
    channel_scout.py            weekly free search for new competitor channels
    vidiq_sweep.py              vidIQ breakouts + similar channels, paced by credits
    library_miner.py            the knowledge library: watch list, policy pages, rules, playbook
    conductor.py                the autopilot: the daily and Friday runs, resume, reslot, cleanup, Windows tasks
    health.py                   green / amber / red checks; a pop-up only when something is red
    renderer.py                 one clip_ready card: render, preflight, record, move to rendered
    ai.py                       the AI roles: Maker, Checker, Commentator on Claude Code, Codex or OpenCode
    ops\roles\                   each role's instructions (<role>.md), settings.json, qualified.json
    ops\openbot\                 the OpenBot Commentator: its instructions, setup, the digest it reads
    ops\feed\                    the Commentator's notes (<date>.jsonl) and the Ask box answers (asks\)
    tests\traps\                 the trap test: planted wrong facts, fake-quote bait, broken videos
    ops\state\runs\              each day's run, stage by stage; ops\logs\<date>\ has every stage's output
    knowledge\                  sources.json, rules.csv, playbook.md, changelog.md, inbox\, pages\
    ops\alerts.jsonl            red and yellow alerts (red ones pop up from step 11)
    metrics_pull.py             the numbers puller: YouTube status + Analytics onto every job card
    friday.py                   the weekly review: experiments, series, lead sources, strategy.md
    start_dashboard.cmd         double-click to open it (also runs at Windows login)
    rising_now.py               competitor Shorts breaking out right now
    fact_report.py              fact report + quote proof for the Checker
    clip_finder.py              official clip search, moment finder, frame sheets, cut
    audio_check.py              hearing: what is said or sung in a clip, and when; refuses narrated or chopped cuts;
                                finds a proven Short's own lines (its exact moment) inside each candidate upload
    logo_check.py               a channel logo burned into an upload's picture (it sinks that upload)
    qc_sheet.py                 the final look: phone-view sheet, the Checker's 8 questions
    pipeline\facts\<id>\       sources' text, statements, the Checker's task and answer
    pipeline\videos\<id>.json   one job card per video (the source of truth)
    pipeline\backups\           the last 10 content.csv files a merge replaced
    ops\state\paused.json       the kill switch: while it says paused, publish does nothing
    ops\commands\               the control room's pending commands; done\ keeps each with its result
    content.csv                 daily content rows, written by pipeline.py merge (never by hand)
    persona_cutout.py           cut the presenter out of videos_emote clips (run after adding one)
    make_batch.py               render 5 videos
    clip_transform.py           download + mirror/crop/grade a clip to 960x640
    youtube_upload.py           OAuth + upload/schedule
    requirements.txt
    assets\avatar.png           circular presenter avatar for the comment strip
    SOURCING.md                 source stack, weekly cadence, experiment loop
    PERSONA_SPEC.md             how to regenerate the presenter correctly
    analytics_weekly.csv        weekly scorecard template
    research\friday\            the Friday reports: <date>.md (readable) and <date>.json (machine form)
    strategy.md                 this week's mix, series and lead sources (written by friday.py)
    analysis\                   Memelogyz channel + single-Short screenshots
    clips\                      approved source clips go here
    out\                        rendered videos, frames, queue, contact sheet
```

---

## Current layout

The Memelogyz-style layout was tightened after a direct screenshot comparison:

- 1080x1920, 30fps, natural clip length capped at 7s (no forced extension).
- Top card: `60,100 -> 1020,600`; centered text, auto-fit 42-72px Arial (largest size
  that fills the card without a 1-2 word orphan last line), one bold `highlight` phrase,
  emoji at the end, 5-7 lines.
- Movie clip: `60,600`, `960x640` (3:2), no gap under the card.
- Comment strip: `60,1240 -> 1020,1490`; 76px avatar, bold 34px name, gray 24px
  `@handle`, auto-fit 22-34px takeaway up to 3 lines with a matching inline emoji.
- Persona: the presenter is cut out of his studio clip and drawn on the same background
  as the rest of the video, so he always matches it, whatever the wall. He is placed by
  his detected face box, so every emote lands at the same size. The layout is picked by
  `layout.persona.preset` from `persona_presets` in `config.json`:
  - `close`: big face, top of head under the comment strip (Memelogyz)
  - `bust`: head and shoulders centred under the strip (Movie Mirror)
  - `peek`: head peeking up from the bottom edge (Spoody)
  - `right`: elbow-level shot on the right, animated Subscribe on the left
  - `right_big`: bigger elbow-level shot beside a shorter comment strip, Subscribe on the left
  Preset keys: `face_w` (zoom), `center_x`, `face_bottom` or `crown_top` (height),
  optional `comment` (strip box) and `subscribe` (show the button). A soft shadow
  (`layout.persona.shadow`) sits on the wall behind him.
  Default since 2026-11-12: `right_big`.
- Presenter motion: the Flow clip plays exactly as generated, from its first frame at its
  natural speed, every frame a real frame. If a video is longer than the clip (8s), it
  plays on backwards from its last frame instead of cutting. Never blend frames: on
  2026-11-12 cross-fades (to hide loops) showed as a ghosted double face, and a 1.45x
  speed-up looked unnatural, so both were removed. `persona_motion.speed` stays at 1.0.
- Outfits (`outfits` in `config.json`): the charcoal sweatshirt is repainted in the cutout,
  keeping its folds and texture (skin, beard and hair are left alone), so every emote works in
  every colour without new Flow clips. One outfit per publish day, rotating through the
  wardrobe (charcoal, navy, burgundy, forest, rust, camel, heather gray, dusty blue), like a
  creator who films a day's videos in one set of clothes. If the day's colour would vanish
  into a video's background (colour distance under `outfit_min_contrast`, 28), that video
  takes the next outfit. Set one by hand in the `outfit` column of `content.csv`. Add a colour
  as `{"color": [r, g, b], "contrast": 0.85}`; lower contrast for light colours. The deepest
  folds and the dark edges beside his hands are repainted too; until 2026-11-13 they stayed
  charcoal and showed as dark blotches on light colours such as rust and camel
  (`out\outfit_test\recolor_fix_before_after.jpg`). The beard is protected by a zone around
  the chin.
- Walls (`backgrounds` in `config.json`): 12 colours in 3 mood families
  (`background_families`): bright (warm sand, honey, sage, blush) for feel-good scenes,
  calm (cool slate, sky, lilac, mint) for twists and reveals, moody (deep teal, midnight,
  plum, wine) for tense, painful or sad ones (sad scenes never get the red wall). The scene's
  emotion picks the family (`emotion_background`), then each video gets a wall from it that
  neither of the two previous videos used, including the end of the previous day (read from
  `out\upload_queue.csv`, which records each render's emote, wall, outfit and layout). A soft
  light sits on the wall right behind his head (`spot`: 0.07 on light walls, 0.9 on dark
  ones, so his dark hair separates from the wall). Leave the `background` column empty or
  `auto`; a wall name (`plum`) or family name (`moody`) there overrides it. Add a wall as
  `{"top": [r, g, b], "bottom": [r, g, b], "spot": 0.07, "label": "..."}` and list it in a
  family, then check it: `py background_check.py` renders every wall in a real Short into
  `out\background_check\walls.jpg`. The outfit guard picks a different outfit when the day's
  colour would vanish into the wall.
- Presenter clarity: the Flow clips are soft 720p, so the scaled presenter gets a light
  luma sharpen (`layout.persona.sharpen`, 0.6; 1.0 starts to look crunchy, 0 turns it off).
  Generating the clips at 1080p in Flow would be sharper still.
- Encode (`encode` in `config.json`): x264 CRF 16, preset slow, about 4-5 Mbps. YouTube
  re-encodes every upload, so a clean master matters; the old CRF 20 gave 2-3 Mbps.
- Subscribe button (`subscribe_cta` in `config.json`, built by `subscribe_cta.py`): caption
  chip + red SUBSCRIBE pill + bell. A hand taps it, it turns gray "SUBSCRIBED" with a bell
  ring and sparkles, then resets before the video ends (replay stays seamless). Different
  in every video: the caption comes from the `captions` pool (never the same as the
  previous video), the emoji from `caption_emojis`, and the tap time varies. Write your own
  line for a video in the `cta_caption` / `cta_emoji` columns of `content.csv`; it wins over
  the pool. Clips are cached in `assets\cta\`.
- Try layouts without touching the real renders or the upload queue:
  `py layout_options.py --id 06_shining` renders every preset into `out\layout_options\`
  plus `compare_<id>.jpg` and `compare_<id>_phone.jpg` (with an approximate YouTube app
  overlay). One preset only: `py make_batch.py --id 06_shining --preset right --preview out\layout_options`.
- Check every presenter reaction: `py emote_check.py --id 06_shining` renders the same
  Short once per emote into `out\emote_check\` (normal layout + subscribe CTA, no queue
  changes) and builds `compare_emotes.jpg` from the frame where each reaction peaks.
  Add `--emotes neutral,thumbs_up` to limit it. Use it after adding a new Flow clip.
- Reference screenshots: `analysis\memelogyz_shorts_full.png` and
  `analysis\memelogyz_one.png`.

---

## 1. One-time setup

### 1.1 Create the new channel on the old email

1. Sign in to YouTube with the old email.
2. Click the profile icon -> **Switch account** -> **View all channels**.
3. Choose **Create a channel**.
4. Use a new channel name (the placeholder in this system is `FRAME FACTS`).
5. Set the channel language to **English (United States)**.
6. Set the country to your **actual country** (India). Do not fake the country for tax or monetization. RPM is based on where the **viewers** are, not where the channel is registered.
7. Upload a logo and banner.
8. Verify a phone number for uploads longer than 15 minutes and enable 2FA.

A brand-new channel is fine. You do not need an aged channel.

### 1.2 Install Python dependencies

Use `py`, not `python` (the `python` alias is the Microsoft Store stub):

```powershell
py -m pip install -r D:\Projects\youtubeTextShortsSystem\movie_shorts_system\requirements.txt
```

Persona matting dependencies are already installed, but if needed:

```powershell
py -m pip install -r D:\Projects\youtubeTextShortsSystem\movie_shorts_system\requirements-matte.txt
```

### 1.3 Persona clips

The presenter clips live in `D:\Projects\youtubeTextShortsSystem\videos_emote` with exact
filenames. Currently available (generated in Google Flow, 8s 720x1280):

```
neutral.mp4    thinking.mp4    smiling.mp4    sadness.mp4    thumbs_up.mp4
```

After adding or replacing a clip, cut it out once (about 6 minutes per clip on CPU):

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\persona_cutout.py
```

It only processes new or changed clips, writes `persona_cutout\<emote>.mkv` + `.json`, and
saves `persona_cutout\_preview\<emote>.jpg` showing him on one wall per family. Check
that preview for a gray outline or missing hair before rendering.

Rules:
- One file per emotion, named exactly as the `canonical_emotes` list in `config.json`.
- Same face, wardrobe, framing, and plain gray studio backdrop in every clip (the cutout
  relies on a static camera and a plain backdrop).
- Still missing: `laughing`, `surprise`, `victory`, `frustration`, `heart`. Until they exist,
  `emote_fallback` in `config.json` uses the closest clip: laughing/heart -> smiling,
  victory -> thumbs_up, surprise -> thinking, frustration -> sadness. The render log
  prints a NOTE when a stand-in is used.

### 1.4 Google Cloud / YouTube API

Do all of this signed in with the Gmail that owns Popcorn Buddies.

1. Go to `https://console.cloud.google.com`.
2. Create a project (any name, e.g. `popcorn-uploader`).
3. **APIs & Services > Library**: enable **YouTube Data API v3** and **YouTube Analytics API**.
4. Set up the OAuth consent screen (in the newer console it's called **Google Auth Platform**):
   - App name: anything, e.g. `Popcorn Uploader`. Support and contact email: the channel's Gmail.
   - Audience / user type: **External**
   - Then **Publish app**, so the status reads **In production**. In Testing, Google expires
     the login every 7 days, which would stop the automatic uploads. No Google verification
     is needed for your own use.
5. Create credentials (**Clients > Create client**, or **Credentials > OAuth client ID**):
   - Application type: **Desktop app**
6. Download the JSON and save it as:

```
D:\Projects\youtubeTextShortsSystem\movie_shorts_system\client_secret.json
```

7. Authorize and verify the new channel:

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\youtube_upload.py --auth
```

A browser opens. Sign in with the channel's Gmail. Google warns "Google hasn't verified this app": press **Advanced > Go to Popcorn Uploader** (it is your own app). When asked to choose an account or channel, pick **Popcorn Buddies**, not the personal channel. The script prints the channel title and ID and locks uploads to that channel. If it shows another channel, delete `token.json` and run `--auth` again.

---

## 2. Daily workflow

### 2.0 Job cards (since 2026-11-15)

Every video is one file, `pipeline\videos\<id>.json`, that moves one step at a time:

`idea -> drafted -> fact_checked -> clip_ready -> rendered -> qc_passed -> scheduled -> published -> measured`

or to `rejected`, always with a reason. Each step has one owner (planner, maker, checker, renderer,
uploader, numbers; `t3` may do any step by hand and is named in the history). A card moves on only
when that step's fields are filled in. Changing a checked fact or title sends it back to `drafted`;
changing the clip, pin or look after the render sends it back to `clip_ready`. Once uploaded, a card is locked.

`content.csv` and the approvals in `out\upload_queue.csv` are written only by `merge`: a row is in
`content.csv` once its card is `clip_ready` with a day and slot, and approved in the queue exactly
while its card is `qc_passed`. Merge refuses to overwrite a `content.csv` that was edited by hand.

```powershell
py pipeline.py list                                  # every card and its status
py pipeline.py show 07                               # one card: checks, next step, what it still needs
py pipeline.py set 07 title="..." --by maker         # change content (then merge)
py pipeline.py advance 07 rendered --by renderer     # move one step
py pipeline.py reject 07 --reason "..." --by checker
py pipeline.py merge                                 # cards -> content.csv + queue approvals
py pipeline.py sync                                  # uploads in the queue -> cards become scheduled
py pipeline.py check                                 # every rule over every card
py pipeline.py summary                               # by day, spares, rejections, problems
py -m pytest tests -q                                # the rules' tests
```

The upload run and the control room's three buttons:

```powershell
py publisher.py status                              # paused? pending commands? takedowns needed?
py publisher.py veto 07 --reason "..."              # reject the card; its queue row stops being approved
py publisher.py pause --reason "..."                # the kill switch: publish does nothing
py publisher.py resume
py publisher.py apply                               # run the command files waiting in ops\commands
py publisher.py publish                             # dry run: youtube_upload.py --dry-run --all
py publisher.py publish --live                      # real uploads; also needs upload.live_enabled true
py publisher.py kill --reason "views collapsed"     # pause, and list the scheduled videos still going out
py publisher.py takedown                            # dry run: what would be made private
py publisher.py takedown --live                     # make rejected uploads private
```

The numbers come back from YouTube onto the cards, and the Friday review turns them into next week:

```powershell
py metrics_pull.py pull --dry-run                   # what would be read and recorded; no writes, no API
py metrics_pull.py pull                             # statuses, then Analytics onto every uploaded card
py metrics_pull.py show                             # views, avg % viewed, subs per 1,000, US share
py friday.py                                        # the weekly report + strategy.md; config unchanged
py friday.py --apply                                # also write the proposed lead_sources weights
```

New competitors and breakouts:

```powershell
py channel_scout.py                  # free weekly scout: judge new channels, change nothing
py channel_scout.py --apply          # add the best qualifying channels (2 a week) to the watch list
py vidiq_sweep.py plan               # what the credits allow today, and why
py vidiq_sweep.py balance            # read the vidIQ balance (free)
py vidiq_sweep.py run [--dry-run]    # breakout sweep and/or similar-channels pass, when due
```

The knowledge library (what the team knows about YouTube):

```powershell
py library_miner.py weekly           # Friday: new videos from the watch list, policy pages, rules, changelog
py library_miner.py pages            # policy pages only; a changed page is a red alert the same day
py library_miner.py inbox            # new transcripts waiting for the weekly review
py library_miner.py confirm R012 --source "vidIQ study, 2026-12"   # re-dates a rule (can raise its tier)
py library_miner.py add --area growth --applies shorts --tier creator --source "..." --rule "..."
py library_miner.py retire R055 --why "YouTube said otherwise on ..."
```

Every rule in `knowledge\rules.csv` carries its evidence: our numbers or YouTube itself (rules we
follow), data studies or several creators (advice to test), one creator (watch only). A rule not
confirmed for 120 days goes stale. `playbook.md` is rebuilt from the rules for the Maker and the
Checker; you read `changelog.md`. A channel seen for the first time is only remembered, so old
uploads never flood the inbox; Shorts under 90 seconds are skipped.

The autopilot (the conductor) and the health monitor:

```powershell
py conductor.py daily --dry-run                       # what would run right now
py conductor.py daily --dry-run --at 2026-11-20T15:50 # ... or at any India time
py conductor.py daily                                 # run what is due (safe to repeat)
py conductor.py status                                # today's runs, stage by stage
py conductor.py cleanup                               # what self-cleaning would remove (--apply does it)
py conductor.py tasks                                 # are the Windows scheduled tasks installed?
py conductor.py install                               # Daily 05:30 + hourly to 16:00, Weekly Fri 16:00, Health hourly
py conductor.py uninstall                             # remove them again
py health.py                                          # the checks now; --test-popup shows a sample pop-up
```

A stage that worked never runs twice in a day; a failed one is retried on the next hourly run (3 tries)
and never stops the stages after it. Per-video stages run once per job card and again only when the
card changes. Uploads stay off until `upload.live_enabled` is true.

The AI roles (the conductor calls these; you can too):

```powershell
py ai.py settings                       # each role's engine, model and effort
py ai.py maker.write                    # new picks -> card, title, take, series, two sources
py ai.py checker.facts                  # prove every statement by a quote the script finds
py ai.py maker.fix                      # fix what a gate sent back
py ai.py maker.clip                     # the moment and the emoji pin from the frame sheets
py ai.py checker.qc                     # the final look, like a viewer on a phone
py ai.py commentator.brief              # also midday, wrap, digest, alert
py ai.py ask "any updates?"             # the Ask box
py ai.py qualify checker --model claude-sonnet-5-5 --effort high   # the trap test for a model
py ai.py set checker --model claude-sonnet-5-5 --effort high       # only after it passed
```

The AI never writes a job card: it answers in a fixed format, and `ai.py` checks the answer and applies it
through `pipeline.py`. A video a model cannot handle twice in a row is left for T3 with a yellow alert.
The control room has the model picker (Use / Trap test), the Commentator's notes with pictures and the
Ask box. Credentials (`token.json`, `client_secret*.json`) are never readable by any model.

The Commentator can live inside OpenBot as the agent **Popcorn Commentator**.
- **Setup:** once, about 2 minutes, in `ops\openbot\SETUP.md`. Then run
  `py ai.py set commentator --engine openbot --model claude-opus-5-5 --effort medium`.
- **Where the notes appear:** the agent posts them in its OpenBot chat, and you can ask it anything
  there. The control room shows the same notes.
- **If OpenBot is closed:** Claude Code writes the note instead.
- **What the agent reads:** `ops\openbot\commentator.md` (its instructions) and
  `ops\openbot\digest.json` (the facts, refreshed with `py ai.py digest`).

`pull` keeps `metrics.d2`/`d7`/`d28` (taken once, never overwritten) plus `metrics.latest`; a scheduled
video that went public becomes `published`, and the first d7 turns the card `measured`. A removed or
blocked video, or a privacy change, is an ALERT and pulls the kill switch. The reach-collapse switch
(`config.json` `numbers`) pauses uploads when the last 3 videos' median d2 views fall below 0.2x the
14 before them. The Friday report compares experiments, series and lead sources and writes
`research\friday\<date>.md` and `.json`; it never changes `config.json` unless you pass `--apply`.

The planner starts each day's cards from the idea pool:

```powershell
py rising_now.py                                     # competitor Shorts breaking out now (twice a day)
py lead_pool.py                                      # one ranked pool from every source
py planner.py plan --date 2026-12-01 --dry-run       # what it would pick, and why
py planner.py plan --date 2026-12-01                 # start the cards (plan.per_day + 2 spares)
py planner.py promote --date 2026-12-01              # a spare takes a rejected video's slot
py planner.py day --date 2026-12-01                  # the day at a glance
```

Every fact is proven by a quote the script finds in the source:

```powershell
py fact_report.py build 07          # fetch both sources, list the statements, write the Checker's task
py fact_report.py check 07          # verify pipeline\facts\07_raiders\answer.json, change nothing
py fact_report.py apply 07          # verify, record, then fact_checked or rejected (drafted cards)
```

The clip comes from an official channel, at the exact moment:

```powershell
py clip_finder.py find 07                                              # search, rank, subtitles, frame sheets
py clip_finder.py close 07 --video vdnA-ESWcPs --start 120 --end 134   # half-second sheet of any stretch
py clip_finder.py cut 07 --video vdnA-ESWcPs --start 124 --duration 8 --preview   # try a cut, card unchanged
py clip_finder.py cut 07 --video vdnA-ESWcPs --start 124 --duration 8  # the real cut, written onto the card
```

The final look sees what a viewer sees:

```powershell
py qc_sheet.py build 07             # key frames with YouTube's phone buttons on top, length, loudness
py qc_sheet.py check 07             # verify pipeline\qc\07_raiders\answer.json, change nothing
py qc_sheet.py apply 07             # pass -> qc_passed; fail -> back for a fix (rendered cards)
```

### 2.1 The content columns

One card's `content` = one `content.csv` row = one Short. Columns:

| Column | Meaning |
|---|---|
| `id` | unique file id, e.g. `2026-11-03_01` |
| `date` | US publish date, `YYYY-MM-DD` |
| `slot` | 1-6; a US Eastern time in `schedule_us` (follows US daylight saving). `slot_plan` says which slots to use for N videos a day |
| `movie` | movie title |
| `year` | release year |
| `fact` | on-screen text, 170-210 characters, 5-7 lines |
| `highlight` | one key word/phrase from `fact`; rendered bold and must appear in `title` |
| `title` | YouTube title, unique, <=100 characters; include the highlight. The upload queue adds one mood emoji before ` | ` (config `title_emoji`) |
| `comment` | 120-160 character reaction/takeaway, up to 3 lines |
| `top_emoji` / `comment_emoji` | single emoji at the end of the top card / comment |
| `duration` | optional max length; default 7, exceptions up to 10 |
| `emotion` | the presenter's reaction; must match what happens **on screen** and the take. `auto` reads the mood from the row's text and emojis (`py mood.py` shows it). Words: `funny`/`amused` (laugh), `awkward` (nervous laugh), `amazed`, `mindblown`, `impressed`, `reveal` (aha), `secret` (shh), `curious` (thinking), `skeptical`, `epic` (chills), `shocked` (scary scenes), `painful` (cringe), `goof` (facepalm), `angry`, `wholesome` (heart), `touched` (hand on heart), `win` (victory), `sad`, `neutral`. Each maps to a preference list in `emotion_map`, so a missing clip falls back to one that cannot clash. Full table: `PERSONA_FLOW.md` section 5. Preflight blocks contradictions such as a laugh on a death. Set it by hand when the clip's mood differs from the text (a horror scene told as fun trivia). |
| `background` | empty or `auto` (the scene's mood picks a family, the rotation a wall); or a wall from `backgrounds` (`warm`, `honey`, `sage`, `blush`, `cool`, `sky`, `lilac`, `mint`, `deep`, `midnight`, `plum`, `wine`); or a family (`bright`, `calm`, `moody`) |
| `clip_path` | absolute path to the transformed clip in `clips\` |
| `clip_crop` | `none` for a pre-sized 960x640 layer, or an FFmpeg crop/scale chain |
| `status` | `pending`, `done` (written by merge: `done` once the card is uploaded) |
| `source_ok` | written by merge: `yes` once the card's fact check passed |
| `disclosure` | `yes` if the presenter is synthetic |
| `notes` | internal notes |
| `slot_type` | `proven`, `experiment` or `trend`; the daily mix is 3/2/1 per 6 videos (`content_mix`, SOURCING.md section 6) |
| `inspired_by` | for proven rows, the competitor Short it was built from (from `research/hits_report.md`); preflight blocks a title that is nearly the same as a competitor's |

Rules:
- 170-210 characters on screen. The renderer auto-fits the largest type from 72px down
  to 42px, max 7 lines, avoiding 1-2 word orphan last lines. Longer text fails.
- One idea per video. Pay off the title in the first two lines.
- The highlight is bold in the top card; the title should contain the same phrase.
- The comment should be a reaction or takeaway, not a repeat of the fact.
- Rotate movies/franchises. Do not post two Marvel videos back to back if you can avoid it.
- `source_ok=no` blocks upload in `youtube_upload.py`.
- Use `SOURCING.md` for the content mix; the Maker's writing rules are in `ops\roles\maker.md`.

### 2.1a Transform the clip

Download and transform an online clip into the 960x640 layer:

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\clip_transform.py `
  --input "URL or local path" `
  --out "clips\movie_scene.mp4" `
  --start 00:00:12 `
  --duration 6 `
  --look cinematic `
  --trim-bottom-pct 0.06
```

This crops to 3:2, color grades, sharpens, and removes the bottom watermark band. Set
`clip_crop=none` for that clip. **Audio is kept by default** and mixed at 0.7 in the final video; add `--mute` if the clip audio is unusable. `--mirror` flips the clip; skip
it when the clip has burned-in text or a watermark, otherwise the text reverses.
`--look clean|punch|none` changes the grade; `--cookies-from-browser chrome` handles
Instagram/TikTok.

For a finished Short with a text card and comment strip, cut the exact movie area:

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\clip_transform.py `
  --input "URL or local path" `
  --out "clips\movie_scene.mp4" `
  --start 1 --duration 6 `
  --crop-box 165,560,750,500 `
  --trim-final-bottom-pct 0.05 `
  --look cinematic
```

For a 2.39:1 movie letterboxed inside 1920x1080, use a clean 3:2 crop of the image area:
`--crop-box 360,140,1200,800`. Check the first frame for black bars before rendering.

### 2.2 Render

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\make_batch.py --limit 5
```

Outputs:
- `out\<id>.mp4` - 1080x1920, natural 5-7s (max 7; exception up to 10)
- `out\<id>.jpg` - review frame
- `out\contact_sheet.jpg` - 5-frame review sheet
- `out\upload_queue.csv` - metadata queue

### 2.3 Review

Open `out\contact_sheet.jpg` and the MP4s.

Check:
- fact is correct (2 sources)
- text fits and is readable
- clip is the right moment and not too dark
- emote matches the emotion
- no gore, animal distress, or off-putting imagery
- title is unique
- background does not clash with the hoodie

### 2.4 Approve and upload

Approval comes from the card: once a card passes the final look (`qc_passed`), `py pipeline.py merge`
marks its queue row `status=approved`, and a rejected card's row `rejected`. Don't edit the queue's
status by hand; the next merge puts it back.

Uploads go through the publisher, which runs merge first and then the uploader:

```powershell
py publisher.py publish            # dry run: no Google call, nothing leaves this PC
py publisher.py publish --live     # real uploads; also needs config upload.live_enabled true
```

A real upload has three locks in front of it, and any one of them stops it before it asks Google for
a service:

1. `--live` on the command line (the plain run is a dry run),
2. `upload.live_enabled` in `config.json`, which ships `false`,
3. `ops\state\paused.json` not paused (the control room's Pause button / `py publisher.py kill`).

`py youtube_upload.py --dry-run` still works on its own to inspect the queue; a run without
`--dry-run` refuses unless it is given `--live`, `upload.live_enabled` is `true` and uploads are not
paused. The uploader also re-reads the queue before every row, so a veto or a pause pressed while it
is running lands before the next upload, and it writes back only the row it just uploaded.

Uploads are private with `publishAt` set, so YouTube publishes them at the scheduled time.

---

## 3. Schedule and quota

Default schedule (UTC):

```
13:00, 16:00, 19:00, 22:00, 01:00, 04:00
```

That is roughly 8am, 11am, 2pm, 5pm, 8pm, and 11pm US Eastern, depending on daylight saving.

- Uploads have their own API quota bucket: 1 unit per upload, **100 uploads a day** (YouTube's
  2026 quota change). 6 a day needs no quota increase and no audit form.
- Other API calls (channel check, analytics) use the normal 10,000 units a day and need very little.
- Since 2026-11-02, uploads from unverified (personal) API projects are no longer forced to private.
- Monitor demonetization and Content ID weekly.

New-channel ramp (`upload.max_per_day` in `config.json`, enforced by `preflight.py`):
- Weeks 1-2: 2/day.
- Weeks 3-4: 3-4/day.
- Week 5 onward: 6/day, if stayed-to-watch holds and there is no reach drop or policy notice.
- Rotate movie, emotion, background, title format, and video length.

---

## 4. US audience vs channel country

You live in India but want US RPM. The important distinction:

- **Channel country** = your legal/business location. Keep it accurate (India) for tax and monetization.
- **Audience country** = where viewers are. This is what drives RPM. You influence it with content, language, topics, and posting times.

To target US viewers:
- English only, US spelling, Hollywood/Marvel/DC/comedy TV.
- US pop-culture references and release dates.
- Avoid India-specific topics (Bollywood, cricket, Indian TV) if the goal is US RPM.
- Post at US peak times (the schedule above).
- Set channel language to English (US).
- Check YouTube Analytics -> Audience -> Geography weekly.
- If India is over 40-50% after 2-3 weeks, change topics/titles/thumbnails and posting times. Do not fake your location.

RPM reality:
- US viewers can be worth roughly 10x India viewers in RPM.
- But you cannot force geography. The first viewers often come from your network/region. It takes weeks of English/US-centric content to shift.
- The playlist's RPM video says the same: 70% India can be ~2 cents; 70% US can be ~25 cents.

---

## 5. Monetization guardrails

The playlist's monetization videos are clear: YouTube demonetizes **generic/repetitive**, **off-putting**, and **AI persona** content. AI is allowed when there is human creativity, an original script, a unique voice, unique thumbnails, and a takeaway.

About the AI presenter (checked 2026-11-12, from coverage of YouTube's help pages):
- The presenter is generated in Google Flow (Veo), which embeds SynthID; since May 2026
  YouTube labels undisclosed realistic AI content itself. Hiding it is not possible and
  would only add risk, so `disclosure=yes` stays on every row.
- YouTube says the altered/synthetic label does not limit reach or eligibility to earn.
  The real risk is the inauthentic-content rule: mass-produced, near-identical videos
  with little original input, judged across the whole channel.
- So what protects the channel is real variety and visible human input: a verified fact,
  your own take in the comment strip, the emote picked for the content, a fresh subscribe
  line, and the review before upload.

This system is designed around that:
- **Persona**: one consistent presenter (a recognisable host, not a generic AI voice),
  disclosed as synthetic.
- **Original scripts**: every fact is written/edited, not copied from another channel.
- **Unique titles**: do not reuse the same formula every time.
- **Scene-matched emotes**: a 20-reaction library (`PERSONA_FLOW.md`), chosen by the scene, with multiple takes per reaction rotating so repeats never look identical.
- **12 mood walls**: bright for feel-good, calm for twists, moody for serious, rotating inside each family so no two neighbouring videos share a wall. Intentional variation, not random chaos.
- **Takeaway/reaction**: the comment strip is an opinion or lesson, not a repeat.
- **Human review**: 1 hour/week to approve facts, clips, titles.

Do not:
- upload a raw, untransformed re-upload or leave a competitor watermark
- use long movie scenes (keep the clip 4-7s)
- use gore/animal distress/off-putting footage
- fake the verified badge
- claim facts you cannot source
- upload 5 identical videos with only the text changed
- set a false country for tax/monetization

Copyright notes:
- Online clips are reused and transformed: mirror, 3:2 crop, color grade, sharpen,
  punch-in, watermark crop. That is the intended workflow.
- Keep clips 4-7s, add commentary/persona, avoid film music where possible, credit the movie.
- Expect Content ID claims. Transformation reduces matching but does not eliminate claims.
  Monitor and replace clips that repeatedly block or divert revenue.
- If the presenter is synthetic, set `disclosure=yes`. That only ticks YouTube's "altered or synthetic content" box on upload; nothing about AI is written into titles, descriptions or the video. If it is a real person, keep `disclosure=no`.

No system can guarantee monetization. The 90-day target is 450 videos, 1K subs, and 10M Shorts views; most channels will not hit that. The point of the system is to make the test cheap, consistent, and reviewable.

---

## 6. What to do next

1. Create the new channel and set language to English (US).
2. Regenerate the persona using `PERSONA_SPEC.md`; replace the clip in `videos_emote` and re-render.
3. The first 3 verified rows are in `content.csv`; add the next 7 topics.
4. Transform their clips with `clip_transform.py` and set `source_ok=yes` after the two-source check.
5. Render 10 videos and review the contact sheet.
7. Approve 3/day for week 1.
8. Set up OAuth and upload.
9. Check analytics at 24h/7d: views, viewed %, AVD, subs, geography.
10. Double down on the best movie/emotion/title combination; kill the rest.

---

## 7. Troubleshooting

- `python` opens the Microsoft Store: use `py`.
- `ffmpeg` not found: ensure FFmpeg is on PATH.
- `No persona cutouts found`: add `<emote>.mp4` to `videos_emote`, then run `persona_cutout.py`.
- Gray outline or missing hair on the presenter: check `persona_cutout\_preview\<emote>.jpg`;
  re-generate the clip on a plainer backdrop, then `persona_cutout.py --only <emote> --force`.
- `client_secret.json` missing: create the OAuth Desktop client.
- OAuth `access_denied`: publish the consent screen (In production), or add the channel's Gmail as a test user.
- Wrong channel after auth: delete `token.json`, run `--auth` again, choose Popcorn Buddies.
- `quotaExceeded` or `uploadLimitExceeded`: the day's limit is used up; the rest waits until the next day
  (API quota resets at midnight Pacific time).
- Text overflows: shorten the fact to <=9 lines / 170-210 characters.
- Clip too dark: choose a brighter moment or add a brightness filter to `clip_crop`.
- Presenter too close or too far: change `face_w` in the active preset under
  `persona_presets` in `config.json` (smaller = further away); `face_bottom` / `crown_top`
  move him up or down.
