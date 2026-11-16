# Sourcing + Clip Transform Plan

This was the manual plan for finding clips online, downloading the best available version and
transforming it. Since 2026-11-16 the daily pipeline does it (`lead_pool.py` picks the ideas,
`clip_finder.py` finds and cuts the clip, the Maker picks the moment); the content mix (section 6) and
the source rules here still apply. The 121-source database (`SOURCES.md`, `sources.csv`) and
`source_picker.py` are archived (see README).

Source hierarchy:
- **Tier 1** = official/studio/Movieclips/public-domain archives. Use for final clips.
- **Tier 2** = Reddit/Instagram/TikTok/X/Facebook. Use for discovery.
- **Tier 3** = clip finders and UGC platforms. Use to find the exact scene, then take the
  best available source.
- **Tier 4** = IMDb/Wikipedia/trade press. Use to verify.
- **Tier 5** = trends/charts. Use to choose topics.

## 1. The actual workflow

1. Find a proven movie moment/fact on YouTube, TikTok, Instagram, Reddit, Facebook, or X
   (the miners and `lead_pool.py` do this every morning).

2. Download the **highest-quality** version of the clip you can get.
3. Transform it into a 960x640, 30fps layer:
   - mirror
   - 3:2 crop
   - color grade
   - sharpen
   - vignette
   - speed/punch-in
   - crop out the watermark
4. Verify the fact with two independent sources.
5. Write the fact, highlight, title, comment, and hook.
6. Render with the persona and layout.
7. Approve and upload.

The point is to reuse the moment, not to recreate it. Transform enough that it is a new
edit, not a raw re-upload.

## 2. Where to find clips + facts

**Reddit**
- https://www.reddit.com/r/MovieDetails/
- https://www.reddit.com/r/shittymoviedetails/
- https://www.reddit.com/r/Moviesinthemaking/
- https://www.reddit.com/r/boxoffice/
- https://www.reddit.com/r/movies/

**Instagram**
- https://www.instagram.com/filmoviment
- https://www.instagram.com/didyouknowmovies
- https://www.instagram.com/whenactorsfail
- https://www.instagram.com/comicbeez
- https://www.instagram.com/marvelmovies
- https://www.instagram.com/yansaldanaa

**TikTok**
- Search: `movie facts`, `movie details`, `behind the scenes`, `did you know movie`,
  `film trivia`, `actor interview`, `practical effect`.
- TikTok Creative Center: https://ads.tiktok.com/business/creativecenter/
  (US top ads, creators, hashtags, rising formats).

**YouTube**
- Memelogyz, Movie Mirror, Spoody, Zynema, Film Hub, Film Details, DWorld.
- Use them for proven clips, hooks, and formats. Transform the clip before use.

**Clip finders — find the exact scene by quote**
- https://www.clip.cafe/
- https://yarn.co/
- https://getyarn.io/
- https://playphrase.me/
- https://www.quodb.com/
- https://subzin.com/

**Other**
- Facebook movie pages, X/Twitter trailer accounts, Telegram movie clip channels.
- Google Trends, YouTube Trending, streaming Top 10, box office, release calendar.
- The 121-source database is (archived 2026-11-16, see README).

**Verification**
- IMDb trivia, Wikipedia (check its citation), Blu-ray commentary, director/actor
  interviews, studio press notes, official trailers/featurettes.
- Two independent sources per fact. No source trail, no upload.

## 2b. Automated lead pipeline (added 2026-11-13)

Leads come from places where viewers have not already seen the moment on YouTube Shorts.
The fact itself always comes from two independent sources (section 9), never from the post.

| Source | How it is read | Gives |
|---|---|---|
| r/MovieDetails, r/Moviesinthemaking, r/movies | `py reddit_miner.py` (public feeds, no login; top of week / month / year / all time) | Ranked leads with film, year, suggested series and slot type in `research/reddit_leads.md` |
| r/shittymoviedetails | same script, marked **satire** | Angles and humour ideas only, never facts |
| Competitor Shorts (Memelogyz, Movie Mirror, JustSpoody, ...) | `py hit_miner.py` | What already went viral (proven slot) |
| Wikipedia US page views (Wikimedia, official, about 1 minute) | `py trend_miner.py` | Films Americans are looking up now, with spike vs usual (trend slot) |
| Wikidata release dates | `py trend_miner.py` | Famous US films with an anniversary this week, round numbers first |
| Instagram (filmoviment, didyouknowmovies, whenactorsfail, comicbeez, marvelmovies, yansaldanaa), TikTok | vidIQ's Instagram/TikTok tools once credits refill (Nov 30); until then the Scout opens them by hand | Rising reels and formats |

All of it is merged by `py lead_pool.py` into `research/lead_pool.md`: one ranked pool and a
suggested slate of 6 + 2 spares. Slots: competitor hits and Reddit top of the year/all time =
**proven**; films spiking now and anniversaries = **trend**; other Reddit details = **experiment**.
Score = the lead's own demand x the source's weight (`lead_sources` in config, tuned every Friday
from what actually performed) + a bonus when several independent sources point at the same film,
halved if we covered that film in the last 14 days. Slow sources (Reddit throttles to about one
list a minute) run in the background before the planner, so they never hold the day up; if one
fails or is stale, the pool is built from the rest.

A lead for a film we already covered sinks, but is not dropped.
Reddit posts usually point at one exact frame, which is exactly what the callout ring is for.

## 2c. Lessons from JeremyB's "I copied a channel making $250k/mo" (JustSpoody)

That video is the story of JustSpoody, one of our tracked competitors, so it is first-hand data
on this exact format.

- **Long text, short clip.** Their clips are about 6-7 s but the text takes 15-20 s to read, so
  average view duration was about 300% of the length (17 s on a 6 s Short, 80% stayed to watch).
  Ours: about 30 words (about 9 s to read) on 5-7 s clips. **Experiment for the first weeks:**
  45-55-word facts on some videos vs 30 on others; keep what wins on average view duration.
- **About 1 in 10 videos goes viral, and the viral ones bring about 95% of the revenue.** Volume
  matters, which supports the ramp to 6 a day; the quality gates still decide what goes out.
- **Find moments off YouTube** (Reddit, Instagram, TikTok, Facebook), because everyone else rips
  clips from each other's Shorts. This matches preflight's warning on YouTube re-uploads.
- **What we do not copy:**
  - screen-recording Netflix: it breaks Netflix's terms, protected streams record as black, and
    it adds no safety; studios' own uploads and trailers in full quality are the clean route;
  - an AI prompt that rewrites the original post: we write our own text from verified sources;
  - filming yourself as the webcam: he says the webcam is there "to safely monetize the
    content"; our presenter plus the callouts already fill that role.

## 3. Downloading quality

Use `yt-dlp` for public links:

```powershell
yt-dlp --no-playlist -f "bv*[height<=1080]+ba/b[height<=1080]" --merge-output-format mp4 -o "clips/%(id)s.%(ext)s" "URL"
```

- Prefer 1080p. 4K if available. 720p is the floor. Do not use 360p.
- For Instagram/TikTok, pass cookies if needed:

```powershell
yt-dlp --cookies-from-browser chrome ...
```

- If the source is vertical, keep the full frame until the transform; the 3:2 crop is
  applied after download.
- If a clip has a visible watermark:
  - use a different source if possible;
  - crop the bottom/top with `--trim-bottom-pct`;
  - mirror + punch-in + crop so the watermark is outside the 3:2 frame;
  - never leave a competitor's username/logo in the final frame.

## 4. Transform tool

`clip_transform.py` downloads + trims + transforms a clip into the 960x640 layer:

```powershell
py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\clip_transform.py `
  --input "URL or local path" `
  --out "clips\movie_scene.mp4" `
  --start 00:00:12 `
  --duration 6 `
  --look cinematic `
  --trim-bottom-pct 0.06
```

Options:
- `--look clean|cinematic|punch|none`
- `--mirror` (default: no mirror; skip mirroring clips with burned-in text/watermarks)
- `--auto-crop` detects and removes baked-in black bars
- `--crop-box 165,560,750,500` cuts a 3:2 movie area in a 1080x1920 Short
- `--crop-y-pct 0.42` moves the automatic 3:2 crop up/down
- `--trim-bottom-pct 0.06` removes bottom watermark bands
- `--trim-final-bottom-pct 0.05` removes a watermark inside the final 3:2 frame
- Audio is kept by default; `--mute` removes it
- `--cookies-from-browser chrome`
- Output is always **960x640, 30fps, H.264**, ready for `content.csv`.

For a finished Short with a text card and comment strip, use a crop box that starts below
the top card and ends above the comment strip. Example for a 1080x1920 Short where the
movie is between `y=600` and `y=1060`:

```powershell
--crop-box 165,560,750,500 --trim-final-bottom-pct 0.05
```

That removes burned-in top text and the bottom watermark.

For a 2.39:1 movie letterboxed inside 1920x1080, the black bars are baked into the file.
`--auto-crop` helps, but the reliable crop is:

```powershell
--crop-box 360,140,1200,800
```

That is a 3:2 crop of the actual image area, with no black bars. Check the first frame
after every transform; if you see bars, crop them, do not ship them.

If a clip needs more:
- punch-in: add a slight zoom in FFmpeg;
- speed: `setpts=0.95*PTS` or `setpts=1.05*PTS`;
- extra grade: `eq`, `curves`, `colorbalance`;
- watermark blur: overlay a blurred patch;
- text: do it in the overlay, not baked into the clip.

Put transformed clips in `clips/`. In `content.csv`, set `clip_path` to that file and
`clip_crop=none` (the renderer accepts a pre-sized 960x640 layer).

## 5. Transform presets

| Look | What it does | Use |
|---|---|---|
| `clean` | light contrast/saturation + sharpen | bright trailers |
| `cinematic` | stronger contrast, saturation, sharpen, vignette | default |
| `punch` | contrast/saturation + heavy sharpen | dark/soft clips |
| `none` | no color grade, just crop/scale | already-graded clips |

Every clip should get at least **3:2 crop + scale + sharpen**. Add **mirror** only when the clip has no burned-in text/watermarks. Rotate looks so
the channel does not look like the same filter on every video.

## 6. Content mix

Every day's videos follow one mix, set in `content_mix` in `config.json` and tagged per
row in the `slot_type` column of `content.csv`. At 6 a day:

- **3 proven:** built from what already popped on the competitors. Run `py hit_miner.py`
  (weekly): it pulls the latest 300 Shorts of each movie-facts competitor and writes
  `research/hits_report.md`: their hits (3x their median or more), which kinds of moment
  over-perform, and what is rising this week. Take a hit, work out why it popped, then
  make our own: a **different moment from the same film or actor, or the same kind of
  moment in another film**. Put the hit's link in `inspired_by`. Preflight blocks a title
  that is nearly the same as a competitor's, because copying a layout and story 1:1 is
  what keeps copycat channels at about 5% of the original's views (CheerfulAura).
- **2 experiments:** a kind of moment, film era or genre the hits do not cover yet, so
  we find our own winners. The weekly scorecard promotes an experiment that wins twice
  to proven, and drops one that misses three times.
- **1 trend:** what is rising now (the "Rising now" list in the report), new releases,
  trailers, anniversaries and streaming Top 10, while people are searching for it.

At fewer videos a day, keep the same proportions across the week.

What the hits had in common (2026-11-13, 870 competitor Shorts, 225 hits):
- **The payoff is visible in the clip.** An actor genuinely not ready, breaking character,
  an ad-lib, a prop failing, a hit landing too hard. Viewers watch to see it and replay
  it, which pushes average view duration past 100%.
- **Famous faces in mainstream films:** Jim Carrey, Ryan Reynolds, Melissa McCarthy, Marvel.
- **Funny beats sad.** Funny, epic and shocking titles over-perform; sad (lift 0.3), injury
  (0.3) and "hidden detail" (0.6) under-perform.
- **A curiosity gap without the spoiler:** "was NOT ready for", "but did this", one
  capitalised word for emphasis.
- **Short:** 8-10 s median.
- **Marvel/Avengers is rising right now** (Doomsday and Secret Wars buzz).

The video should carry 170-210 characters of text so the viewer spends 10-15 seconds
reading. That is the format's watch-time edge: short runtime, long read.

## 7. Weekly cadence

Target is 6 a day once the channel has proven itself (Memelogyz, the biggest channel in
this format, posts about 6 a day). Ramp: 2 a day for weeks 1-2, then 3-4, then 6 from
week 5 if stayed-to-watch holds and there is no reach drop or policy notice. Six uploads
use 9,600 of the API's 10,000 daily units, so apply for a quota increase before week 5.
Keep at least a week of verified, rendered videos in the buffer; never fill a slot with a
weak video to keep the count.

| Day | Work | Output |
|---|---|---|
| Monday | `py hit_miner.py`; pick the week's topics in the 3/2/1 mix | `sourcing_queue.csv` |
| Tuesday | Verify facts from 2 sources + write | `content.csv` rows |
| Wednesday | Download + transform clips | `clips/` |
| Thursday | Render buffer + QA contact sheet | `out/` |
| Daily | Upload the day's videos; reply to comments | published |
| Friday | Scorecard: which kinds of moment won; promote or drop experiments | `analytics_weekly.csv` |

## 8. Fact → script format

- `fact`: `In [Movie] ([Year]), [fact]` — 170-210 characters.
- `highlight`: one key word/phrase to bold; must appear in the title.
- `title`: short, catchy, <=100 characters.
- `comment`: 60-100 characters; reaction/takeaway, not a repeat.
- `hook`: ~30 characters for a future voiceover/on-screen hook.
- No em dashes; no question-only titles; no fake facts.
- Verify with 2 independent sources. If unverified, mark `REJECT`.

The Maker's writing rules are in `ops\roles\maker.md`.

## 9. Source gate

`source_ok=yes` only when:
- fact verified by 2 sources;
- clip is 720p+ (prefer 1080p/4K);
- clip is transformed, 4-7s, 960x640, 30fps;
- no visible competitor watermark/username;
- no gore, animal distress, or off-putting footage.

Otherwise `source_ok=no`. The uploader blocks it.

**Content ID:** transformation reduces matching but does not eliminate claims. Expect
claims on some clips; monitor the channel and replace the worst offenders if they block
or monetize away the revenue.

## 10. Weekly scorecard

Track in `analytics_weekly.csv`:

`week,id,date,movie,franchise,emotion,background,title_frame,source_platform,views,engaged_views,avg_view_duration,avg_view_percentage,subs,likes,comments,shares,rpm,top_quartile,notes`

Decision rules:
- median <5K after 10 videos in a format: change hook or clip type;
- median <10K for 2 weeks: pivot sub-niche;
- 100K+ outlier: 3-5 adjacent variants within 48h;
- top 20%: repeat movie/emotion/background/title frame;
- bottom 20%: kill the pattern, not just the video.

## 11. “Never miss” checklist

- 35 scripts ready by Wednesday.
- 10-15 rendered buffer.
- 5 scheduled every day at US peak times.
- Every row has `source_url`, `fact_source_url`, `clip_source`, and `source_ok`.
- Friday review changes next week's plan.
