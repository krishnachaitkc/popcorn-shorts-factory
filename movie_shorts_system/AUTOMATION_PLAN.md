# Autonomous operation blueprint

Written 2026-11-13. Lean design 2026-11-15, then **Plan B** the same day (your call): no agent app
runs the work, and no Telegram. On 2026-11-16 the Commentator also became an agent inside OpenBot,
as you first asked. Channel: **Popcorn Buddies** (`@popcornbuddiesofficial`). Goal: ideas, writing,
fact-checking, clips, rendering, checks, uploads, numbers and the weekly review run every day
without you. You watch, get told and ask in one place: the **control room** on your PC, where the
**Commentator** explains what is happening.

---

## 1. Verdict

It can run on its own day to day, with three conditions:

1. **Scripts do the work, AI makes the calls.** Rendering, cutouts, uploads and data pulls are
   Python scripts. Three AI roles choose, write, check and explain. The AI never edits pixels,
   never builds an upload, and never writes a job card: it answers a fixed question in a fixed
   format, and a script checks the answer before anything moves.
2. **Gates replace your approval.** Every video passes an independent fact proof, preflight and a
   final look like a viewer's. If fewer pass than the day's target, fewer go out. Quality never
   drops to hit a count. YouTube's "inauthentic content" rule targets exactly the mass-produced
   pattern an unattended system can drift into.
3. **A few things stay human:** one approval for the Windows scheduled tasks, new Flow presenter
   takes about once a month, and an optional look at the control room with a veto button.

---

## 2. What the tools can do (checked on this PC)

**Claude Code** (installed, version 2.1.325) runs Opus 5.5 from a script without a chat window:
`claude -p "<task>" --model claude-opus-5-5 --effort high --json-schema <answer format>`. Every call
starts fresh (no memory between calls), the answer comes back in the format we fix, and
`--allowedTools` limits what it may touch (the Commentator gets read-only tools). It runs on your
Claude plan.

**T3** (this app): the workshop. It builds and fixes the code, runs the Sunday health review as a
T3 scheduled task, and is where you ask for
changes.

**Codex** (0.169.0) and **OpenCode** (2.3.0) are installed too. These are the same engines OpenBot
runs on (your OpenBot chat on OpenCode / GLM-5.3), so `ai.py` can drive any of them directly and
each role can use any model OpenBot offers, without the OpenBot app.

**vidIQ** is reachable from Claude Code on this PC (`claude mcp list`: claude.ai vidIQ connected),
so the system can run vidIQ by itself, not only through T3.

**OpenBot** is home to the Commentator (2026-11-16): the agent **Popcorn Commentator** posts the
notes in its OpenBot chat and you ask it questions there. `ai.py` sends it its tasks through
OpenBot's own command line (`openbot-cli`, Local scripts on). OpenBot never runs the work itself:
the Maker and the Checker stay on Claude Code, because only that engine can enforce their answer
formats. Setup: `ops/openbot/SETUP.md`.

**Rule: one clock.** Windows Task Scheduler starts the daily run. Nothing else starts production
work, so nothing can upload twice. T3 schedules only engineering work.

---

## 3. Design

| Part | Where | What |
|---|---|---|
| Clock | Windows Task Scheduler | Starts the conductor at 05:30 India time, then hourly until 16:00 to resume anything that stopped (a lock file stops two runs at once); Fridays 16:00 the weekly run |
| Conductor + scripts | `movie_shorts_system\` | No AI. Runs every step in the same order every day and resumes where it stopped: idea finders, planner, fact report, clip finder, emoji pin, render, preflight, QC sheet, upload, numbers, channel scout, library miner |
| AI roles | `ai.py` → Claude Code, Codex, OpenCode or OpenBot (Commentator only) | Maker, Checker, Commentator, all Opus 5.5 to start. Model and effort per role, picked in the control room like OpenBot's model picker. Each call is fresh, with a fixed answer format |
| Health monitor | `health.py` (script) | Green / amber / red checks on every run and every hour. Code decides when something is wrong; the AI only explains it |
| Control room | `dashboard.py`, http://127.0.0.1:8765 on this PC | The whole pipeline live: job cards by status, days ahead, fact proofs with their quotes, ideas and rising Shorts, activity, health, the Commentator's feed and Ask box, build progress. Three buttons only: veto a video, pause, resume. Opens at Windows login; built 2026-11-15 |
| Alerts | Windows pop-up | Only when something is red and needs you. Everything else waits in the control room |
| Workshop | T3 | Builds and fixes; Sunday health review |

**Job cards (built 2026-11-15, `pipeline.py`).** Each video is one file, `pipeline\videos\<id>.json`:

`idea → drafted → fact_checked → clip_ready → rendered → qc_passed → scheduled → published → measured`

or `rejected`, always with the reason. Each step has exactly one owner, and a card moves on only
when that step's fields are filled in. Changing a checked fact or title sends the card back to
`drafted`; changing the clip, pin or look after the render sends it back to `clip_ready`, so a
pass never covers content its gate did not see. Uploaded cards are locked. Only `pipeline.py
merge` writes `content.csv` and the upload approvals, and it refuses a file edited by hand.

**Smooth-running rules** (your ask: "buttery smooth and clean"; checked at go-live):
- **Silent:** everything runs in the background. No command windows, no tabs opening on their
  own; the control room opens once at login or when you double-click it.
- **Safe to repeat:** every step picks up where it stopped and can run again without doing
  anything twice. One clock and a lock file mean nothing ever uploads twice.
- **One failure never stops the day:** every outside call (YouTube, sources, the AI, vidIQ) has a
  time limit and retries; a video that still fails is set aside with its reason and a spare steps in.
- **Self-cleaning:** old renders, frame sheets, downloaded sources and logs are tidied on a
  schedule, keeping what the history needs, so the disk never fills.
- **Tested before it runs:** every change goes through the test suite in T3 first.
- **Quiet until it matters:** green stays quiet; only red interrupts you.

---

## 4. The team: three AI roles, one model

All three are **Claude Opus 5.5**, called directly by the conductor: the Maker and the Checker at
high effort, the Commentator at medium (it reads records and explains them).

| Role | Job |
|---|---|
| **Maker** | Morning pick review (swaps a weak pick for a better lead from the pool and says why); writes each video: fact card, title, our take, series, two sources; picks the clip moment, the emoji, its spot and the 1-3 word label from the clip finder's frame sheets; rewrites a video the Checker rejected, when a fix is possible; Friday weekly review (what won with US viewers, next week's mix and series, the knowledge library) |
| **Checker** | Fact proof: quotes the exact source sentence for every claim; any doubt rejects. Final look: judges each finished video's QC sheet like a viewer on a phone; anything below the bar rejects |
| **Commentator** | Your window into the system, in plain words. Writes the morning brief (today's picks and why), the midday note (what passed, what failed and why), the 15:00 day wrap (what is scheduled, days banked) and the Friday digest (new competitors and rising Shorts found, new knowledge, mix and series changes, best and worst videos). On every red alert: what happened, what the system already did, and what you need to do, if anything. Answers your questions in the control room's Ask box ("any updates?", "did the system find anything new?", "why was 07 rejected?", "how healthy is the system?") |

**The Commentator inside OpenBot.** The Commentator is the OpenBot agent **Popcorn Commentator**.
- **Notes:** at each note time, `ai.py` refreshes `ops/openbot/digest.json` and sends the agent a
  one-line task ("Morning brief, please."). The agent reads its instructions
  (`ops/openbot/commentator.md`) and the digest, then posts the note in its chat with a
  notification. The same note goes to the control room's feed.
- **Questions:** ask it anything in that chat.
- **If OpenBot is closed:** the note is written by Claude Code directly, so none is missed.
- **Retries:** an hourly retry reuses the same message key, so a note is never posted twice.

**Choosing models (like OpenBot's picker).** The control room has a model and effort picker for
each role, offering everything the installed engines can run: Claude (Opus 5.5 and the rest),
Codex, and OpenCode (GLM-5.3 and others). The Commentator switches at once: it only explains,
and health is decided by code. The Maker and the Checker switch only after the new model passes
that role's qualification test (section 11); until then the old one keeps working.

**The Commentator shows, not only tells.** Every update comes with pictures drawn by code from
the real records, so they can't be made up; the Commentator picks which pictures fit and writes
the captions:
- Morning brief: the day's lineup on a US-time timeline (film, series colour, where the pick came from).
- Midday note: the day's funnel (picked, written, facts proven, clips, rendered, passed) and every rejection with its reason.
- Day wrap: the days-banked meter and the next 3 days' schedule.
- Friday digest: views per video, winners and losers, US share over time, series compared, new competitors with their breakout numbers, mix changes.
- Alerts: what turned red, when, and what it touched.
- Answers in the Ask box add a chart when the question is about numbers ("how did this week go?").
The Friday digest is also saved as a page you can open any time later.

**How the Commentator stays truthful:** a script first writes a short digest of the facts (job
cards, health checks, logs, research files, numbers), and the Commentator writes from that digest.
For questions it may read the project's records but has read-only tools: it can't change a file,
run a command or upload. Whether something is wrong is decided by the health monitor's code, never
by the Commentator, so a calm sentence can't hide a red check: the Health panel always shows the
raw checks.

**Keeping the Checker independent on the same model:**
- **Fresh start:** every check is a new call. It sees only the statements and the two sources'
  text, never the Maker's notes or reasoning.
- **Proof by quote (built):** for every claim it must quote the sentence in the source that
  supports it, and the script confirms that sentence is really in the source.
- **Trap test before launch:** 5 planted wrong facts, 3 broken videos and fake quotes. If it misses
  even one, a second model joins as an extra checker.

Each role's instructions live in `ops/roles/<role>.md`. The answer formats are in `ai.py`, next to the
code that checks them. Both are tested like code.

**Health monitor checks** (green / amber / red): the last run finished and every stage ran on
time; job-card rules (`pipeline.py check`); days banked (amber under 3, red at 0); the YouTube
login and upload errors; idea sources fresh (lead pool, rising-now); Claude Code reachable; disk
space; the dashboard running; the weekly test run (Sundays).

---

## 5. Daily and weekly clock (India time; uploads go out on US time)

Videos are made one day ahead and scheduled on YouTube, so the PC only needs to be on from about
05:30 to 16:00, not at publish time.

| IST | Who | What |
|---|---|---|
| 05:30 | conductor | Opens the control room; yesterday's numbers (YouTube Analytics API); idea finders (`trend_miner.py`, `reddit_miner.py`, rising-now check on every watched channel; Mondays the full `hit_miner.py`); `lead_pool.py` |
| 06:00 | planner | The day's picks + 2 spares as job cards, in the 4 proven / 2 experiment / 2 trend mix, each with its backing |
| 06:15 | Maker | Morning pick review |
| 06:30 | Maker, then Commentator | Writing, per video; the morning brief |
| 08:30 | fact report → Checker | The script gathers both sources and the statements; the Checker proves each one. Reject: the Maker fixes it if it can, otherwise a spare steps in |
| 11:00 | clip finder → Maker | Official clips and frame sheets; the Maker picks the moment, the emoji and its spot, and the label |
| 12:00 | renderer | Render + preflight (variety, copy guard, mix, series, emoji pin, safe zones) |
| 13:00 | QC sheet → Checker | Final look. Reject: a spare steps in. Second rising-now check (hot lane) |
| 13:30 | Commentator | Midday note |
| 14:30 | uploader | Every passed video, scheduled for tomorrow's US slots (`schedule_us`, US Eastern: 08:00, 10:00, 12:30, 15:00, 17:30, 19:30, 21:30, 23:00; `slot_plan` picks which for 1 to 8 a day) |
| 15:00 | Commentator | The day wrap ("8 scheduled, 5 days ready"), or an alert |
| until publish | you (optional) | The Veto button on a video in the control room; it is pulled before it goes live |
| every hour | health monitor | Checks; a red one makes a Windows pop-up and the Commentator explains it |
| Fri 16:00 | conductor → Maker → Commentator | Weekly run: free channel scout, library miner, the Maker's weekly review, then the Friday digest |
| Sun 10:00 | T3 | Health review: `pipeline.py check`, tests, disk space, anything the runs flagged |
| 05:00 daily on Boost (weekly on Free) | conductor + vidIQ | Breakout sweep across all of YouTube (Shorts in the movie-facts niche, not only the channels we watch), before the planner, so the day's picks include yesterday's breakouts; paced by the credit balance so it never runs dry |
| Fridays on Boost (1st of month on Free) | conductor + vidIQ | Similar-channels pass: new competitors to watch |
| 1st of month | conductor → Commentator | Which presenter reactions are overused and which new Flow takes to make |
| First Friday | Maker | YouTube's policy pages compared with last month, inside the weekly review |

Buffer: keep 3-7 days of passed videos. A bad day then never breaks the posting schedule.

---

## 6. Gates (these replace your approval)

| Gate | Rule | Owner |
|---|---|---|
| Backing | Every pick links its evidence: a competitor hit (3x+ median), a rising trend, or a written experiment hypothesis | planner, Maker |
| Facts | Two independent sources; every claim proven by a quote the script finds in a source; any doubt rejects | fact report, Checker |
| Clip | Official source only; 8-10 s (up to 14 s to finish a line); the whole picture, like Memelogyz; the clip visibly shows what the card claims; a proven pick is held to the proven Short's own moment (located by its dialogue); an upload with a burned-in logo sinks | clip finder, Maker, Checker |
| Pin | The emoji pin sits at that moment when one fits; a wrong pin is dropped and the video ships without it (a pin never costs a video a round) | Maker, Checker |
| Sound | What is HEARD is the film's own sound and matches the card: never a narrator, reviewer or interview over the picture; a card about singing or a line has it heard in the clip, whole, never cut off mid-word (`audio_check.py`, a local speech model: refused with no AI call when wrong beyond doubt) | clip finder, Maker, Checker |
| Originality (no voice) | Two sources in the description. Every video carries one series tab (ON SET when nothing else fits) and one emoji pin: a small emoji at the spot plus a 1-3 word label that pops in separately in a calm corner, both kept off faces; preflight blocks a video missing either. These never block a pick: a viral fact still goes out. The film clip's own sound is the soundtrack, levelled to -16 LUFS; no added music, bed or whoosh | preflight, Checker |
| Render | Preflight (variety, copy guard, mix, cadence), cutout audit, text fit, nothing under YouTube's buttons | scripts |
| Final look | QC sheet of key frames + the phone overlay; "would a movie fan send this to a friend?" below the bar = reject | Checker |
| Policy | Movie topics only; no gore or shock; AI checkbox on; no AI wording anywhere | preflight, Checker |
| Kill switch | Views collapse, a video removed or blocked (seen through the API), or you press Pause → uploads pause, a pop-up tells you, the Commentator explains | conductor, health monitor |

**Fix, don't discard (built 2026-11-15).** A gate that fails a video doesn't throw the pick away:
the video goes back to the step that can fix it, with the gate's notes and a fix hint (for facts:
what the sources do say). Most failures are a detail or a word, and the viral core is true: 07
Raiders failed only on "one take", and "Ford was too sick, so Indy just shot him" is fully proven.
- Fix rounds: 2 for a normal pick, 3 for a hot one (breaking out now, a trend, or a hit at 10x+).
- Rejected only when the main fact is false, or the fix rounds run out. A popping film whose first
  angle is false goes back to the pool for a different, provable angle on the same moment.
- Time: a spare fills today's slot while the fix runs; a fixed hot pick takes the next free slot
  (tomorrow's best) while its trend is still alive. The conductor (step 11) does the moving.
- The truth bar never moves: nothing unproven goes out to save a pick.

---

## 7. Adapting every week

- **Data:** each job card keeps its slot type, series, kind of moment, film, emotion, wall, outfit,
  reaction, pin emoji and label, length, title pattern and backing. The numbers puller adds views,
  engaged views, average % viewed, subscribers per 1,000 views and US share.
- **Friday rules:** an experiment that beats the median twice becomes proven; one that misses
  three times is dropped. Kinds of moment and films that win get more slots next week. Title
  patterns and emotions that lose get fewer.
- **US first:** every number is also split by country. Films, kinds of moment and lead sources whose
  videos pull a higher US share than the channel average gain weight; the ones that pull mostly
  other countries lose it, even when their raw views look good.
- **Series** (8 since 2026-11-14, `config.json` `series`): How They Did It, Unscripted, Hidden Detail,
  Almost Cast, Movie Logic, Real Reaction, They Kept It, and On Set as the catch-all. Pick first,
  label second: the planner ranks leads without looking at series, then the Maker gives each pick
  the series that fits, so a series never stops a viral pick. At most 2 of one series a day.
  Fridays compare series: one that keeps losing is retired; if On Set passes 1 in 5 videos, a new
  series is split out of it.
- **Mix flex:** proven stays 4 of 8. Experiment + trend share the other 4: normally 2 + 2, 1 + 3 on
  a day with three strong rising trends, 4 + 0 when there is no real trend. Never pad a weak trend in.
- **Hot lane:** a breakout found by a rising-now check (a competitor Short far above its channel's
  median within days, or a film spiking on US Wikipedia) can replace tomorrow's weakest experiment,
  at most 2 a day, and only if it passes every gate in time.
- **The output** is `strategy.md`, which the planner and the Maker read every morning.
- **Competitors:** every Monday, `hit_miner.py` re-reads every watched channel (Memelogyz,
  JustSpoody and Movie Mirror today); rising-now checks run twice a day.
- **Channel scout, weekly:** every Friday a free script (YouTube Data API search + yt-dlp) looks
  for new movie-fact Shorts channels; one joins the watch list when its usual views are high enough
  to learn from. vidIQ adds what the free scripts can't see: breakouts on channels we don't watch
  yet (a sweep daily on Boost, about weekly on Free) and similar channels (weekly on Boost,
  monthly on Free). The Friday digest tells you which channels were added and why.

## 7b. Knowledge library (what the team knows about YouTube)

Lives in `knowledge/`. The 41 videos of your playlist, already transcribed and boiled down in
`research/playlist_notes/` (A-F), are its first version.

- **Watch list** (`knowledge/sources.json`): YouTube's own people (Creator Insider, YouTube
  Creators, the YouTube Liaison, the Help Center policy pages, the API change log), vidIQ's channel
  and data studies, strategy channels and podcasts with YouTube staff, and your playlist. Add a video
  to that playlist and it is read the next Friday.
- **Rules** (`knowledge/rules.csv`): one line per claim, with where it applies (Shorts or long
  form), its sources and dates, and how strong the evidence is: our own numbers > YouTube's own
  statements > data studies > several creators agreeing > one creator. A one-creator claim is only
  "watch" until something else confirms it.
- **Fresh by design:** `library_miner.py` fetches new uploads and transcripts every Friday; the
  Maker judges them in the weekly review. A rule not confirmed for 120 days goes stale and is
  re-checked; a newer first-party statement that contradicts it retires it. Policy pages are
  compared with their last snapshot every day (a cheap check), and a change makes a pop-up the same day.
- **Used by the team:** `knowledge/playbook.md`, rebuilt from the active rules, is what the Maker
  and the Checker read. A rule changes how we work only when it is first-party or our own numbers
  agree. You read only `knowledge/changelog.md` (also in the Friday digest): what changed this week.

---

## 8. What stays with you

One time:
1. **Done 2026-11-14:** Pick the name; create the channel on your Gmail with your real country; 2FA; phone and video verification.
2. **Done 2026-11-14** (project `popcorn-uploader`, uploads locked to the channel, privacy site at popcorn-uploader.web.app): Google Cloud project with the YouTube Data API + YouTube Analytics API, OAuth consent
   screen **In production** (in Testing mode Google expires the login every 7 days). No quota form:
   uploads have their own quota bucket (100 a day).
3. In Windows: allow the scheduled tasks I create (one approval) and keep the PC awake 05:30-16:00.
   Claude Code stays logged in on this PC (it already is).
4. **Done 2026-11-14:** Approve the profile pack (avatar, banner, About).
5. Create the playlists for the 7 series that don't have one yet, one a day (a new channel can
   only create a few playlists a day). I add each ID to `config.json`.

Monthly (about an hour): new Flow takes for the reactions the Commentator says are overused.

Optional daily (two minutes): glance at the control room; press Veto on anything you dislike;
answer a pop-up if one appears.

---

## 9. Build order (T3 builds, one step at a time)

0. **Done 2026-11-13: no-voice originality layer** (`callouts.py`, series tabs in `make_batch.py`, two sources in descriptions, loudness levelling; the sound bed was removed 2026-11-16: the film's own sound is the soundtrack). On 2026-11-14 the ring, arrow and zoom were replaced by the emoji pin.
   **Done 2026-11-14: 8 series and 8 a day.** Every video must carry a series (preflight), 8 US
   slots and the 4/2/2 mix in `config.json`, slate of 8 + 2 spares in `lead_pool.py`.
   **Done 2026-11-14: emoji pin.** A small emoji (72 px) pops in at the spot; the 1-3 word label
   pops in on its own in the calmest corner (`callouts.place`), never over a face. Look book:
   `ops/look_book.html`.
   **Done 2026-11-15: control room** (`dashboard.py`), live and read-only; each step adds its part.
1. **Done 2026-11-15: job cards.** `pipeline.py` (status rules, one owner per step, send-back on
   changed content, reject with reason, veto flag, the one merge into `content.csv` and the queue
   approvals, sync of uploads, `check`, `summary`), 22 tests in `tests/test_pipeline.py`. The 8
   existing rows are cards: 06-08 at `clip_ready` (need a fresh render), 01-05 rejected as internal
   tests. `content.csv` came back field for field identical; preflight unchanged.
2. **Done 2026-11-15: planner and rising-now check.** `planner.py plan` starts the day's job cards
   from the lead pool (the 4/2/2 mix scaled to `plan.per_day`, 2 spares, one film a day, no film
   again within 14 days, no competitor Short used twice, best pick in the best US slot), each with
   its backing; `planner.py promote` gives a rejected video's slot to the best spare. Backing is a
   preflight rule (a proven pick stands on a 3x+ hit or a crowd-proven lead, a trend on a trend or
   a Short breaking out now, an experiment on a written hypothesis; hand picks only warn).
   `rising_now.py` finds competitor Shorts up to 7 days old already at 2x+ their channel median and
   tracks how fast they still gain; `lead_pool.py` ranks them as trends. The mid-day hot-lane swap
   is part of the conductor (step 11). Movies only: every pick's title is checked on Wikipedia
   (cached), and a TV show never gets a slot. 11 more tests (33 in all). Dry run on the real pool,
   2026-11-15: 8 + 2 confirmed films, The Boys left out as a TV show.
3. **Done 2026-11-15: fact report + quote proof** (`fact_report.py`). `build` saves both sources'
   readable text and splits everything the viewer reads into statements (card and title must be
   proven; take and description may also hold opinion) and writes the Checker's task; `apply`
   verifies the Checker's answer and passes or rejects the card. A video passes only when every
   quote is found word for word in the source it names, the card is backed by both sources (on
   different sites), nothing is unsupported, and the Checker says pass. 8 more tests (41 in all).
   First real run: all three queued videos failed honestly (07's "shot in one take", its title,
   is in neither source; 06's "kept it because it sounded unhinged" and 08's "plastic cup" are
   overclaims), and a planted fake quote was caught. 06-08 went back to `drafted`. Then the fix loop
   (section 6): a failed check sends the pick back to the Maker with the Checker's fix hint instead
   of rejecting it; 06-08 are in fix round 1 of 2 with their hints. 3 more tests (44 in all).
4. **Done 2026-11-15: clip finder** (`clip_finder.py`). `find` searches YouTube with the film and the
   fact's words (yt-dlp, no API quota), ranks official studio and licensed channels first
   (`official_clip_channels`; a name counts only with the verified badge, so copycats with millions
   of views sink) and pushes reactions, reviews, edits, full films and Short re-uploads down. For
   the best 3 it reads the subtitles to find where the fact's words are said and makes frame sheets
   (the whole clip, plus half-second close sheets), each frame stamped with its time; `close` makes a
   close sheet for any stretch (scenes without dialogue). `cut` makes the 960x640 clip from the
   Maker's pick and writes clip_path, clip_source, clip_channel and duration onto the card; a
   channel's logo in the letterbox bar is removed by measuring the top bar and trimming both edges
   evenly. Preflight now only warns about clips from channels that aren't official. The Maker can
   also describe the scene as seen on screen (`--scene`), because a "how they did it" fact uses words
   the scene's title never has; a title with another release year (a sequel) and making-of or
   recreation videos sink. Real runs on all three: 07 Raiders, the official Movieclips "Sword vs. Gun"
   first, moment at 2:04-2:12, clean preview clip; 06 Shining, the official Movieclips scene first,
   the subtitles put "Here's Johnny!" at 2:00.6; 08 Jurassic Park, the official Jurassic World
   "T. rex Escapes the Paddock" first once the scene was described. Still to add (step 12, with the Maker): choosing the horizontal framing, because a
   centred 3:2 crop of a very wide film can cut a character at the edge. 6 more tests (50 in all).
5. **Done 2026-11-15: QC sheet + final look** (`qc_sheet.py`). `build` takes the rendered video, picks
   the frames that decide a scroll (first frame, each emoji pin popping, middle, end), draws the Shorts
   player on each one (top bar, button column, channel, title and sound line; `phone_overlay` in
   config) with the covered zones outlined, and measures length, size, frame rate and loudness. The
   Checker answers 8 yes/no questions (first frame hooks, text readable, right moment, nothing hidden,
   pin right, reaction fits, no glitches, worth sharing); the script passes it only if every answer is
   yes, and a fail goes back for a fix (visual: clip_ready; words: drafted) like the fact check. The
   control room shows the sheet on each card. 7 more tests (57 in all). First sheets, on the current
   previews of 06-08, found two real problems for step 6: our Subscribe button sits under YouTube's
   own channel name and Subscribe pill, and the one-pass loudness levelling misses on short clips
   (-13.7 and -14.8 LUFS instead of -16; 06 hit -16.1).
6. **Done 2026-11-15: safe zones, louder-proof sound, Subscribe celebration.** `safe_zones.py` checks
   the clip, card, comment and every emoji pin against YouTube's own buttons and text (`phone_overlay`);
   preflight blocks a collision, and the pin placement never puts an emoji or label under the button
   column. A second loudness pass corrects every finished video to -16 LUFS (Raiders -13.7 -> -16.1,
   Jurassic -14.8 -> -16.0). The tighter "safe" layout was tried and not chosen: you kept the classic
   layout (stored as variant `safe` for reference), with the name and the @handle below it. The caption
   line above Subscribe is gone, so the button sits right under the comment and isn't safe-zone checked
   (your call). Instead, each tap sets off a small emoji celebration around the button, using the
   video's own emojis (pin, comment) plus popcorn, in one of 6 styles that rotate per video and never
   repeat back to back: rain, burst, sprinkle, float, orbit, leaf (`subscribe_cta.celebrate`). The
   comment take now uses the full width of its white box. 5 more tests (62 in all).
7. **Done 2026-11-15: upload extras** (`publisher.py`). `publish` runs the approved cards through
   `youtube_upload.py --all`: a dry run by default, and a real upload only with `--live` **and**
   `upload.live_enabled` true in `config.json` (shipped false, so nothing can reach YouTube by
   accident). The control room now has exactly three controls: Pause / Resume in the header (a red
   pill names the reason while paused) and Veto in a card's drawer. A button writes one command file
   to `ops\commands\`; `apply_commands` runs them oldest first under `pipeline.lock` (the
   `pipeline\.lock` file, stale after 10 minutes, always removed), so a click and a background run
   never edit the same card at once. A veto rejects the card as you, merges, and the queue row stops
   being approved; a vetoed scheduled video is flagged `needs_takedown`. `ops\state\paused.json` is
   the kill switch: while it says paused, `publish` does nothing at all, and `publisher.py kill
   --reason "..."` also names the scheduled videos that still go public unless taken down. A live
   `takedown` makes a rejected video private through the API (which clears its publishAt); a dry run
   only prints it. `first_comment` gives the comment to copy and pin by hand, because YouTube's API
   cannot pin one. The page's POST carries a token made at start and is checked against
   `127.0.0.1`/`localhost` origins and limited to veto/pause/resume. Also at your request the
   presenter moved left in the default `right_big` preset (`center_x` 852 -> 820, same size and
   height), which clears `safe_zones.py`'s right-button warning (one bottom-text warning remains,
   no error). 11 more tests (73 in all).
8. **Done 2026-11-15: numbers puller + Friday report** (`metrics_pull.py`, `friday.py`). `pull` reads
   every uploaded card's Data API status (`videos.list`, 50 ids a call): a video that was removed,
   blocked or rejected, or whose privacy changed, is an ALERT and pulls the kill switch through
   `publisher.kill`; a scheduled video that has gone public becomes `published` with
   `snippet.publishedAt`. For live videos the Analytics API gives views, engaged views, watch time,
   average % viewed, subscribers gained, likes, shares and comments, plus the country split for the
   US share. Snapshots land in the card's `metrics` as `d2`/`d7`/`d28` the first time a video is that
   old (never overwritten) and `latest` every run; the first `d7` turns the card `measured`.
   Analytics lags 2-3 days, so empty rows are "not yet", never zero. The reach-collapse kill switch
   (`config.json` `numbers`: 10 videos, 0.2) compares the last 3 videos' median d2 views with the 14
   before them and pauses uploads below it. The API clients are parameters, so every rule runs
   offline; a token without `yt-analytics.readonly` stops with "re-run `py youtube_upload.py
   --auth`". `friday.py` scores each video by d7 views and compares experiments (series + lead
   source family: 2 beats promote, 3 misses drop), series (retire? under 0.6x the channel median
   over 5+ videos) and On Set (over 1 in 5 -> split), then US-weights each lead source to propose
   weights that move at most 10% a week inside 0.5-1.5. It writes `research/friday/<date>.md` and
   `.json` plus `strategy.md`; `--apply` writes only the `lead_sources` numbers into `config.json`.
   Under 5 measured videos it writes "not enough data yet" and changes nothing. The control room
   shows the snapshots in a card's drawer and a Numbers KPI row. 29 more tests (132 in all).
9. **Done 2026-11-15: channel scout + vidIQ sweep** (`channel_scout.py`, `vidiq_sweep.py`). The free weekly
   scout searches YouTube (yt-dlp, no quota) with niche phrases and the titles of our competitors' top hits,
   keeps only Shorts, and judges each new channel on its usual views (20,000+), the share of its titles that
   are our kinds of moment (30%+; our 3 known competitors score 33-53%, general channels 5-17%) and 30+
   Shorts; studio, trailer and official clip channels never qualify (they are clip sources). Best first
   (usual views x niche share), at most 2 join a week, the rest wait in line. `vidiq_sweep.py` reaches
   vidIQ through headless Claude Code (only vidIQ's tools, fixed answer format, ~$0.2-0.7 Claude usage a
   call): breakout sweeps (outliers + fastest-now) into research/vidiq_leads.csv, which lead_pool ranks as
   "vidiq_outlier" (a competitor-hit backing), and a monthly similar-channels pass whose finds the scout
   judges for free. Credits are paced to the renewal (about weekly on Free, daily on Boost). First real
   run: vidIQ's similar channels gave 39 candidates, 12 qualified, and @zaynshortsfilms and @farryishere
   joined the watch list (now 5 channels); 15 of the 20 bonus credits used. 6 more tests (164 in all).
10. **Done 2026-11-15: knowledge library** (section 7b, `library_miner.py`, `knowledge/`). The watch list
    holds YouTube's own channels (Creator Insider, YouTube Creators; the Liaison has no channel of his own and
    appears on both), vidIQ (data), Paddy Galloway, Colin and Samir, Nick Nimmin, your playlist, and 8 policy
    pages (monetization policies, YPP eligibility, Shorts monetization, synthetic-content disclosure, spam,
    advertiser-friendly, both API change logs). `weekly` lists each channel with yt-dlp (no quota); a channel
    seen for the first time is only remembered, so the inbox never floods; Shorts under 90 s are skipped; at
    most 3 new videos a source a week go into `knowledge/inbox/` as transcripts for the Maker's Friday review.
    `pages` is cheap and can run daily: each page's text is compared with its last snapshot, and a change saves a
    new one in `knowledge/pages/<page>/` and raises a red alert in `ops/alerts.jsonl` (the pop-up comes with
    step 11). `rules.csv` was seeded with 66 claims from the playlist notes: 19 rules we follow (YouTube's own
    word, 6 re-checked on its pages today), 32 pieces of advice to test, 15 one-creator claims we only watch.
    The Maker adds, confirms (which can raise a tier) or retires rules; `playbook.md` is rebuilt each time;
    `changelog.md` says what changed, newest first. The control room has a Knowledge panel and an Alerts box.
    First real run: 6 channels watched, 8 pages saved, 1 new playlist video in the inbox (the other had no
    captions). 8 more tests (172 in all).
11. **Done 2026-11-16: conductor + health monitor** (`conductor.py`, `health.py`, `renderer.py`). The
    conductor runs 26 daily stages and 5 Friday stages in the section 5 order, each with its India start
    time, a time limit and 3 tries. A stage that worked never runs twice in a day; one that failed is
    retried on the next hourly run and never stops the stages after it. The per-video stages (fact report,
    clip finder, render, QC sheet) run once per job card in their status and again only when the card has
    changed. A card waiting for the Maker's fix is left alone, and one that keeps failing is set aside.
    An AI stage may run 1 hour (2026-11-16: DeepSeek at max took up to 15 minutes a call, and the old
    15-minute limit cut calls off half-way, so the videos behind them never got their turn). `ai.py
    --budget` starts no call that could outlast the stage; the rest wait for the next run with their tries
    intact. One video's bad answer no longer fails the whole stage (that video has its own 2 tries).
    `renderer.py` is the new render step: merge, render, preflight, record both on the card; a preflight
    error sends it back for a fix. At 14:20 `reslot` lets a ready spare cover a slot whose video is not
    ready; a stuck hot pick moves to the next day's best slot, any other becomes a spare. Uploads run only
    once `upload.live_enabled` is true. The AI stages show "waiting" until step 12 builds `ai.py`.
    Smooth running: no windows (pythonw + no-console children); its own lock so two runs never overlap;
    the PC kept awake while a run works; every stage's output in `ops/logs/<date>/`; self-cleaning daily
    (downloaded sources after 14 days, previews after 7, logs after 30, renders of videos measured at 28
    days; job cards, fact reports and QC sheets are kept as appeal evidence). `health.py` runs after every
    run and hourly: scheduler, today's run, uploads and days banked, YouTube problems, job-card rules,
    Google login, Claude Code, disk, knowledge library, alerts. A check is "off" when it only matters
    after launch. A red alert or a check that has just turned red pops up a window, once per problem.
    `py conductor.py install` adds the Windows tasks: Daily 05:30 and then hourly until 16:00, Weekly on
    Fridays at 16:00, Health hourly. All three wake the PC and catch up after a missed start. Checked on this
    PC: Windows accepted all three (test copies, deleted again), and a pop-up fired from a real scheduled task
    stayed on screen after the task ended. The control room has Health and Today's run panels. 12 more tests
    (184 in all).
12. **Done 2026-11-16: AI roles** (`ai.py`, `ops/roles/`, `ops/openbot/`, `tests/traps/`).
    - **Engines:** one connector for Claude Code, Codex, OpenCode and OpenBot (the Commentator only),
      with a model and effort per role. The model picker is in the control room (Use / Trap test).
    - **Answers:** every task answers in a fixed format that `ai.py` checks, then applies through
      `pipeline.py`. The AI never writes a job card.
    - **Safety:** credential files are blocked for every model. A video a model fails twice is left
      for T3 with a yellow alert. Every call is logged with its cost.
    - **Commentator:** the morning brief, midday note, day wrap, Friday digest and red-alert notes,
      each with pictures drawn by code. Answers come from the Ask box or its OpenBot chat.
    - **Trap test, Opus 5.5:** the Checker caught all 5 planted wrong facts, proved the true ones and
      failed all 3 broken videos. The Maker passed too.
    - **Real run:**
      - The Maker fixed 06, 07 and 08 and wrote the four videos for 2026-11-17.
      - The fact check passed 06, 08, 09, 10 and 11. It sent 12 Spy back because a name was not
        in its sources.
      - The pick review for 2026-11-18 kept all four picks.
      - 07 Raiders went through clip, pin, render and the final look. The final look caught a
        leftover MOVIECLIPS logo, which exposed a clip-finder bug: YouTube search stopped returning
        channel names. The finder now looks each channel up itself.
      - Re-rendered, 07 passed the final look with no problems (qc_passed): the first video through the whole chain.
    - **Tests:** 12 more (196 in all).
    - **The Windows tasks were installed on 2026-11-16.**

Go-live (visual: `ops/system_map.html`):
- **Each part alone:** every script and AI role tested on its own in T3.
- **Trap test:** plant 5 wrong facts, 3 broken videos and fake quotes; the Checker must catch all.
  If one slips through, fix, add a second checking model if needed, and repeat.
- **Practice week:** everything runs on the real clock; uploads go out as private only; T3 audits
  every video. Pass = 7 days, 0 wrong facts, 0 glitches, 0 missed steps.
- **Weeks 1-2:** live at 2 a day; the veto window stays.
- **Weeks 3-4:** 4 a day.
- **Weeks 5-6:** 6 a day.
- **Week 7 on:** 8 a day, the target (set 2026-11-14). Each step only if the numbers hold.
  8 is a ceiling, not a quota: if 6 pass the gates, 6 go out.

**Practice-day refinements (2026-11-16):**
- **Models:** the Maker and Checker run DeepSeek V4.1 Flash at high. Max was 2-15 minutes a call with no
  measured gain. Command Code has no "xhigh", so the control room offers each engine only the efforts it
  takes.
- **AI stages:**
  - An AI stage gets an hour with `--budget`, so no call is cut off half-way.
  - A cut-off stage stops its whole process tree.
  - A run that dies while starting is retried once.
  - A refused answer's reason goes into the retry.
  - A video that used its 2 tries gets a fresh pair the next day.
- **Card text:** long on purpose (it takes longer to read than the 6-10 s clip, so the video loops while the
  viewer finishes), but crisp and easy on the first read: about 28-40 words, the story told in order,
  plain words (`ops/roles/maker.md`; the script refuses over 260 characters).
- **Card layout:**
  - The series tab no longer sits under the phone's clock: the card starts lower.
  - Quote marks stay attached to the bold phrase.
  - The final-look task tells the Checker which marks are drawn for the check and which are ours on purpose.
- **Finish in one go (the owner's hard rule):** after the final look, the daily run repeats the production
  steps round after round until every video is finished or a round moves nothing; it never leaves work
  for the next hour or tomorrow. The hourly triggers run until 23:30, only as a safety net.
- **Clips:** the Maker always takes the closest clip, from any channel (re-uploads included; the owner's
  call on reuse risk). A per-call time limit now really stops a hung engine (the whole process tree).
- **Live control room and a smarter Commentator:** a stage shows "running" as soon as it starts, a
  "Working now" pill names the AI step at work, and the Commentator runs DeepSeek V4 Pro with a digest
  that explains why each video is where it is and how long the steps take.
- **Cleanup:** retired files moved to `..\_archive\2026-11-16\` (see README). The switched-off sound bed was
  removed. The control room reloads changed scripts by itself.

---

## 9b. Cost and models (checked 2026-11-15)

Most of the work is scripts, which cost nothing: data pulls, rendering, cutouts, uploads and
numbers. **Since 2026-11-16** (to spare the Claude plan):
- The Maker and Checker run **DeepSeek V4.1 Flash at high** through Command Code (GOAT plan, about $10 a
  month).
- The Commentator runs the free `opencode/glm-5.3-flash-free` in OpenBot.
- Claude Opus 5.5 stays the default and fallback, and does the T3 workshop.

The original plan (below) assumed Opus for all three roles.

Estimate at 8 videos + 2 spares a day: about 40-50 AI calls a day plus a few questions. At API
prices that is roughly $150-300 a month, most of it the model's thinking (billed as output). Run
through your Claude plan in Claude Code, the plan's usage limits apply instead of a bill. Guards:
the conductor counts AI calls per day; at a limit it finishes the day with fewer videos (spares
first) and the health monitor shows it. Publish fewer before spending more.

vidIQ: on the **Free plan** (150 credits a month, about 30 lookups at 5 credits each; renews on the
30th). Every research tool we use works on Free; the limit is the credits. Nothing in the daily run
depends on it. A breakout sweep costs about 20 credits (three niche searches and one trending
check at 5 each) and the monthly similar-channels pass about 30, so Free covers a weekly sweep
plus the monthly pass with a little to spare; every 4 days would use the whole plan. Option at
launch: Boost ($19 a month, or $199 a year) gives 2,000 credits: a daily sweep (about 600 a month),
a weekly similar-channels pass (about 130) and, later, Instagram/TikTok outlier checks, with room to
spare. **Recommended at launch, if money is no limit: Boost with a daily sweep.** Shorts break out
within 1-3 days and we make videos a day ahead, so daily catches a trend while it is still rising.
Twice a day adds little: the free rising-now check already watches our competitors twice a day.
The system paces itself to whichever plan you have. MAX's extra credits go to video tools we don't use.

## 10. Risks and safeguards

| Risk | Safeguard |
|---|---|
| PC asleep or off during production | Power plan: no sleep 05:30-16:00; the hourly resume picks up where the run stopped; 3-7 day buffer |
| Claude Code logged out or unreachable | Health check turns red and a pop-up tells you; the scripts' work is kept; the banked days keep posting |
| Google login expires | OAuth app in production; any auth error pauses uploads and makes a pop-up |
| API quota | Uploads have their own bucket (100 a day), far above 8; the uploader stops at any quota or upload-limit error and carries over |
| vidIQ credits run out | The free scripts cover the daily and weekly work; vidIQ only adds reach |
| Same model writes and checks | Fresh call per check, sources only, proof by quote verified by the script, trap test; a second model if the trap test shows a gap |
| The Commentator says something wrong | It writes from a script-made digest; health is decided by code and shown raw beside it; it has read-only tools |
| Sameness at 8 a day | 8 series, an emoji pin chosen per scene, rotating walls, outfits and reactions; preflight variety rules; publish fewer rather than worse |
| Opus 5.5 down or the plan limit hit | Scripts never depend on a model; the day goes out with fewer videos; the health monitor shows it |
| AI loops or invents things | Fixed questions and answer formats; the script checks every answer; claims need found quotes; turn limits |
| Two writers on one record | One owner per step; the AI never writes cards; one merge script (built) |
| YouTube "inauthentic content" | Gates, variety rules, copy guard, publish fewer rather than worse, human-made presenter takes |
| Clips taken from other YouTube uploads | The clip finder searches official studio channels first; preflight warns on every other source (all 3 queued videos today) |
| Content ID claims | Logged per video; films whose claims block videos are dropped |
| Costs creep | The conductor counts AI calls per day; a weekly spend line in the Friday digest |

---

## 11. After the build: running it, copying it, other models

**Step 13, after launch: long-form compilations (your idea, 2026-11-16).**
- **Why:** they add long-form watch hours. Those count toward the YouTube Partner Program route of
  1,000 subscribers and 4,000 hours, which Shorts views don't count toward. They also bring search
  traffic and TV viewers, and long videos pay more per view.
- **What:**
  - Weekly: "Best of the Week", the top 10 Shorts by views.
  - Monthly: one per series once it has about 10-15 Shorts, for example "Every Hidden Detail from
    November".
- **How it's made:** each vertical Short sits on a themed widescreen background. Every compilation
  adds a ranking or countdown, an intro, chapters and short presenter bits, so it is new content
  and not just stitched Shorts.
- **Who does what:** scripts do the assembly. The Maker picks the order, the title and the chapter
  names; the Checker gives it a final look.
- **Gate before it becomes routine:** upload one compilation privately and read its Content ID
  claims. Many film clips in one long video are claimed far more often than a Short.
- **Playlists still matter:** they group the Shorts; the compilations are separate videos.

**Running it.** Nothing to operate day to day: the scheduler starts it, the control room shows it,
pop-ups ask for you only when needed, T3 fixes and improves. Every change goes through T3 with tests.

**Version history (recommended now).** Put the project in git, in a private GitHub repository:
every change recorded, one-step rollback if a change misbehaves, and the base for copying the
system. Credentials (`client_secret*.json`, `token.json`) stay out of it (already in `.gitignore`).

**Engine and channel apart** (done as a cleanup after launch). The code is the engine and stays
the same for any channel. Everything that makes Popcorn Buddies *Popcorn Buddies* moves into one
channel profile: niche and competitors, series and look, schedule and mix, presenter takes, the
YouTube login, the role instructions and the models. A second channel is a second profile folder
running on the same engine, with its own job cards and numbers.

**Other models.** `ai.py` is the only place that talks to a model. Each role names its model in the
profile, and adapters cover Claude Code (default), the Anthropic API, OpenAI's Codex or API,
OpenRouter and local models. Safety doesn't depend on the model: every answer has a fixed format
and is checked by code (quote proof, preflight, the final-look rules), so a weaker model causes
more rejections, not wrong videos. **Model qualification test:** before a model may take a role,
it runs the trap test for that role (planted wrong facts, fake quotes, broken videos, a bad pick);
the system refuses a model that hasn't passed it.

**As a skill.** The running system itself is scripts and a scheduler, not a skill. The skill is the
operator's manual for Claude: a Claude Code skill ("shorts-factory") that teaches any session how
to set up a new channel profile, run the qualification test, read the health checks, explain a day
and fix the common failures. Engine repository + skill + a setup guide is the package someone else
needs.

**One caution on copying.** Copy the engine to new niches freely. Don't run near-identical copies of
the same channel: YouTube treats many channels with the same look and format as repetitive or
inauthentic content, which can cost monetization on all of them. Each channel needs its own look,
presenter and voice.
