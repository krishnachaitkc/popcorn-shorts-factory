# FRAME FACTS: how we position the channel to win (review of the playlist, 2026-11-13)

Built from the playlist notes in `research/playlist_notes/` (A-F) and the competitor numbers in
`research/competitors/README.md`, checked against what the system actually does today.
Claims from the videos are the creators' claims; YouTube's own statements are marked.

---

## 1. The short version

1. **The real danger for our format is not AI. It is looking like a clip channel.**
   YouTube (quoted by vidIQ, Oct 2026) now "further prioritizes original Shorts" and reduces
   the reach of channels "primarily aggregating or re-uploading other creators' clips without
   significant changes". Captions describing the screen, minor edits and "template-based bulk
   changes" do not count. So every Short must carry something only we made: a researched fact
   with sources, our own take, and a reaction that fits the scene. The movie clip is the proof,
   never the product.
2. **AI is allowed; fake-looking AI and sameness are not.** YouTube says its policies are
   "independent of how the content is made", and AI personas are fine outside health, legal and
   finance. What gets channels demonetized is "generic and repetitive" (three videos in a row that
   look the same) and "unsatisfying" (glitchy, off-putting, promise not delivered). Every visible
   glitch in the presenter reads as slop, so the presenter has to be flawless.
3. **Growth is satisfaction, not volume.** Viewers who stay (stayed-to-watch above 75-80%), loop
   (average viewed above 100%) and come back. A new channel gets small tests first; consistent
   quality unlocks bigger ones.
4. **US money comes from US content, honestly.** English everywhere, Hollywood topics, US hours.
   Truthful channel country, no VPN.
5. **Copying a layout is not an edge.** CheerfulAura copies CheerfulVids exactly and gets about
   5% of its median views. A facecam alone does not carry a channel (PhysicsReacts: 15K median).
   Memelogyz, Movie Mirror and Spoody hold 58-103K medians through steady clip choice and real takes.

---

## 2. Scorecard: what the playlist says, what we do

Status: **done** = built and enforced; **partial** = exists but has a gap; **missing** = not built;
**you** = needs you (not code).

### A. Original value in every Short (reused-content and originality rules)

| The playlist says | What we do | Status |
|---|---|---|
| The fact itself must be the added value: specific, verifiable, more than the clip shows | Fact card with names/numbers/production details; preflight warns on vague facts; `source_ok` needs a fact source | done |
| Two independent sources; never invent facts about real people | `fact_source_url` required, `fact_source_2` warned; human approval before upload | done |
| Commentary/opinion, not a repeat of the fact | Comment strip is a take; preflight blocks a strip that repeats the fact | done |
| The reaction must respond to the specific clip, from a broad emote set | Mood detection picks from a 20-emote library with takes; clash check blocks a laugh on a death | done (aha, chills missing; neutral, smiling still the old slow clips) |
| Never a bare clip; keep clips short and transformed | 4-7 s clips, cropped/graded/scaled into a card layout | done |
| Source clips from official places, not other creators' re-uploads | 06-08 use Movieclips and the official Jurassic World channel; preflight warns on YouTube-sourced clips | done |
| Bring your own voice: English commentary is the strongest originality and US signal | No voice; text only | **open decision** (section 4) |
| Give the presenter a name and a point of view; "I think..." | Strip is written in the channel's voice; the presenter has no name | partial, **you** |
| Don't describe yourself as a clip channel | Hashtag `#movieclips` replaced by `#movietrivia` (2026-11-13) | done |

### B. Not generic or repetitive (the "three in a row" test)

| The playlist says | What we do | Status |
|---|---|---|
| Three videos in a row must not look almost identical | Preflight blocks a third video in a row with the same reaction type and wall, or the same title structure | done |
| Vary length, pacing, titles, descriptions, upload times | Preflight blocks when over half the recent videos share one length, warns when lengths barely vary or one title structure dominates; a unique description per video; publish times jittered by up to 25 min | done |
| Vary the look | 12 walls in 3 mood families, 8 outfits, 21 clips with takes, a fresh subscribe caption and tap timing per video. Around 550 distinct presenter looks | done |
| Cap how often one reaction appears | Warning when one reaction type is over 35% of the recent window | done |
| Spread movies | Warning when a movie appears more than twice in the window | done |
| Keep a recognisable format (Nick Nimmin) but don't let it become a template | The layout (`right_big`) stays fixed as the brand; everything inside it varies | done (deliberate) |
| Volume only if every video still stands on its own | Target 6/day, the rate of the biggest channel in this format; ramp from 2/day; `upload.max_per_day` enforces the current step | done (section 3) |

### C. Satisfying, not off-putting

| The playlist says | What we do | Status |
|---|---|---|
| The clip must show what the card and title promise | Human review of every video before approval | done (manual) |
| No shock, gore or manipulation formulas | Source gate excludes gore and animal distress | done |
| Glitches, ghosting and broken AI read as slop | Fixed: frame blending (ghosting), speed-up, outfit blotches, sleeve dropouts in 10 clips. Self-checks: cutout audit in `persona_cutout.py`, `emote_check.py`, `background_check.py` | done (2026-11-13) |
| Readable on a phone | Text auto-fit 42-72 px; phone preview overlay in `layout_options.py` | done |

### D. AI presenter rules

| The playlist says | What we do | Status |
|---|---|---|
| Disclose realistic synthetic people | YouTube's own checkbox (`containsSyntheticMedia`) is set on upload. Nothing about AI in our titles, descriptions or on screen (the description line was removed 2026-11-13) | done |
| AI personas are fine except on health, legal, finance (and politics) | Movie facts only | done |
| Same character every video (consistency builds trust and recognition) | Same start frame for every Flow clip, placement from the shared start pose | done |
| Don't look like kids' content | Realistic adult presenter, `madeForKids=false` | done |
| Never try to hide that it is AI | Disclosure stays on; SynthID is in every Flow clip anyway | done |

### E. Look like a real creator (account signals)

| The playlist says | What we do | Status |
|---|---|---|
| A human reviews; reviewers sample your main theme, most viewed, newest, most watch time, About, titles, descriptions | Human approval gate; unique titles and descriptions | done |
| A real About text: who makes this and the editorial angle | Channel not created yet | **you** |
| Pinned comment on every video (a question or extra fact) | Not built (the API can post a comment but cannot pin it) | missing |
| Reply to comments; post on the community tab | Not set up | **you** |
| Keep production evidence for an appeal | `uploads_log.csv` records sources, clip hash, emote, wall and outfit for every upload | done |
| Secure the account (2FA); verify for advanced features | Not created yet | **you** |

### F. Packaging and growth

| The playlist says | What we do | Status |
|---|---|---|
| The first frame is the hook: readable card and a recognisable scene | Card and clip visible from frame 0 | done |
| Titles: specific, sentence case, ~60 chars, don't end on a question; Story/Insider/Access frames work | Titles follow Story/Insider frames; preflight checks length and structure spread | done |
| Recurring named series and playlists give people a reason to subscribe | No series yet | missing |
| Lead with well-known films while new | 06-08: The Shining, Raiders, Jurassic Park | done |
| When one hits, make 3-5 close variants fast | Rule written (the old COMPLETE_REPORT, archived 2026-11-16); needs analytics | partial |

### G. Measure and adapt

| The playlist says | What we do | Status |
|---|---|---|
| Track stayed-to-watch, average % viewed, subs per 1,000 views, geography per video, returning viewers | `analytics_weekly.csv` is a header only; no Analytics API pull yet | missing |
| Don't judge a video on its first hours | Weekly review cadence | planned |
| Silent suppression shows as a video far below the median despite normal retention | Needs the analytics pull | missing |

### H. US audience and money

| The playlist says | What we do | Status |
|---|---|---|
| English on screen, in titles, descriptions and video language | `en-US` language; all text English | done |
| US-relevant topics drive US share (70% US gives ~$0.25 RPM vs ~$0.02 for 70% India) | Hollywood films only | done |
| Keep the channel country truthful; no VPN, no fake US identity | Country stays India; no VPN | done |
| Schedule for US hours | Slots from 13:00 to 01:00 UTC (8 am to 8 pm US Eastern), jittered; re-time from the channel's own audience data once it exists | done |
| YPP: 1,000 subs + 10M Shorts views in 90 days (vidIQ says 20M from 1 Feb 2027; verify on YouTube's page) | Not started | later |
| Before applying, clean the most-viewed and newest videos | Rule noted | later |

---

## 3. Decisions in place (and why)

- **Cadence: target 6/day, ramped.** Memelogyz, the biggest channel in this exact format
  (127K median views), posts about 6 a day; Spoody and Movie Mirror about 2-3. So 6 is a proven
  rate for the format, not a spam signal by itself; what gets punished is sameness. A new channel
  is tested on small audiences first, so: 2/day for weeks 1-2, 3-4/day for weeks 3-4, 6/day from
  week 5 if stayed-to-watch holds and there is no reach drop or policy notice. Before 6/day:
  a Data API quota increase (6 uploads use 9,600 of 10,000 daily units) and at least a week of
  verified videos in the buffer. Never fill a slot with a weak video to keep the count.
- **Sourcing mix (per 6 a day): 3 proven, 2 experiments, 1 trend** (`content_mix` in config,
  `slot_type` per row, checked by preflight). Proven rows start from competitor hits found by
  `py hit_miner.py`, retold as our own (a different moment from the same film or actor, or the
  same kind of moment elsewhere); preflight blocks a title that is nearly a competitor's. See
  SOURCING.md section 6 for what the hits have in common.
- **Fixed layout, varied details:** recognition matters (Nick Nimmin), so `right_big` stays.
  Variation lives in walls, outfits, reactions, takes, captions, lengths and titles.
- **No voice for now:** the presenter is silent by design (lip-sync would be another AI layer
  to get right). See the open decision below.
- **AI: only YouTube's checkbox, nowhere else.** No AI wording in titles, descriptions, About
  or on screen. The checkbox stays because the presenter is a photorealistic person who does not
  exist, which YouTube's rules say must be disclosed; repeated non-disclosure can mean removal
  from the Partner Program, and Flow clips carry Google's SynthID watermark, so YouTube can add
  the label itself. The label sits in the description panel, not on the video, for
  non-sensitive topics like ours.
- **Content ID:** studio clips will draw claims. Default: don't dispute (disputing exposes your
  personal details); log the claim per video and stop using a film whose claims block videos.

---

## 4. Open decision: a voice

The playlist names an English voice as the strongest single signal for originality and for a US
audience ("videos with no commentary travel globally", lower RPM). Options, best first:
1. **Your own voice, one line per video** (the hook or the take, 2-3 s, recorded on your phone).
   Most human, cheapest, no AI-voice risk. The presenter stays silent and reacts; the voice reads
   as the creator behind the channel.
2. A cloned own voice for the same line (AI-disclosed). Faster, but still needs your recording.
3. Stay text-only (what we do now). Simplest; the risk is that it reads as a template.
Suggested test: voice on 1 of every 3 videos for two weeks, then compare stayed-to-watch and
US share in the analytics.

---

## 5. To do, in order

Before the first upload:
1. **Flow clips (you):** aha, chills, and neutral + smiling re-made at 1080p (`PERSONA_FLOW.md`).
2. **Channel (you):** name and handle, About text (who makes it and the angle, e.g. "Real
   behind-the-scenes moments from the movies you love, researched and checked, presented by
   [name]"), avatar, banner, 2FA, video verification.
3. **Pinned comment per video (me):** a `pinned_comment` column; the uploader posts it, you pin it
   in the YouTube app (two taps).
4. **Start at 2/day** with the verified rows, then ramp to 6 (section 3). Run `py hit_miner.py`
   every Monday and fill each day in the 3 proven / 2 experiment / 1 trend mix.

First month:
5. **Weekly analytics report (me):** YouTube Analytics API pull into `analytics_weekly.csv`:
   stayed-to-watch, average % viewed, subs per 1,000 views, US share and returning viewers per
   video, flagged against the channel median.
6. **Three named series + playlists (me + you):** e.g. "Not in the script" (ad-libs, accidents),
   "Practical magic" (no-CGI effects), "Look closer" (hidden details).
7. **Humanize (you):** a presenter name; a first-person take ("I think...") in about one strip in
   three; reply to comments daily (10 minutes).
8. **Voice test** if you choose option 1 or 2 above.

Never:
- Post near-identical variants, or more than the cap.
- Let AI write a fact without a checked source.
- Fake the US location, use a VPN, or impersonate a real person.
- Copy a competitor 1:1.
- Put the presenter on health, legal, finance or politics.
