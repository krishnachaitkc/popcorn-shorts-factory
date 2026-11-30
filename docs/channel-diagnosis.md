# Channel Diagnosis: Popcorn Buddies (`@popcornbuddiesofficial`)

- **Date:** November 22, 2026
- **Channel:** Popcorn Buddies (`@popcornbuddiesofficial`)
- **Reference Benchmark:** *Multi-Channel AI YouTube Strategy*
- **Verdict:** **Not "shadowbanned."** The channel tripped **three of the four diagnostic gates simultaneously** within its first 72 hours, while running a **Shorts-only business model that breaks on February 1, 2027**.

---

## Executive Summary

| Diagnostic Gate | Status | Primary Evidence |
| --- | --- | --- |
| **Gate 2 — Oct 1, 2026 Originality Throttle** | **Tripped (Primary Cause)** | Day 1 hit 1.5K–5.9K views on 4 of 6 Shorts; every Short on Nov 18–19 stalled at 0–55 views. 100% silent text cards over borrowed clips; 10 of 19 (53%) sourced from unofficial re-upload channels. |
| **Gate 1 — Upload-Burst & Technical Hygiene** | **Tripped** | 6 public Shorts in <6 hours on Nov 17, 5 more on Nov 18, 19 uploaded in 48 hours; `notifySubscribers=True` on every upload; cadence 5×–14× above optimum; takedown + repost pattern; active upload pipeline failure. |
| **Gate 3 — Seed-Audience Swipe-Away & Fatigue** | **Tripped** | 62%–70% swipe-away (`engaged_views / views` = 30.4%–43.0%); 0 subscribers, 0 comments, 0 shares across ~12,759 Day-1 public views; identical opening frame; 10+ cards shipped with presenter face under phone UI. |
| **Structural Risk — Feb 1, 2027 YPP Cliff** | **Critical (72 Days Away)** | 0 long-form videos. Shorts-only YPP doubles to 20M engaged views / 90 days (~222,222/day) with a permanent 10M / 90-day (~111,111/day) payout floor. |

---

## 1. Root Causes (Mapped to the 4-Gate Diagnostic)

### Gate 2 — October 1, 2026 Originality Throttle *(Primary Cause of the Day-2 Cliff)*

The strategy guide's Gate 2 symptom (*"Sudden drop from thousands to <200 views in late 2026"*) matches the channel's exact curve: Day 1 hit **1.5K–5.9K views** on 4 of 6 Shorts, then **every single Short on Nov 18–19 stalled at 0–55 views**.

Under the October 1, 2026 originality update (Rene Ritchie), three things explicitly **do not count as original on their own**:

1. **No substantive commentary / voice** — Popcorn Buddies is **100% silent text cards** over borrowed movie clips.
2. **Minor technical edits** — `clip_transform.py` (3:2 crop, grade, sharpen, mirror) is the exact kind of light transform the update discounts.
3. **Bulk template formatting stamped across borrowed clips** — Inspecting `out/23_skyfall.jpg`, `out/30_iron.jpg`, and `out/18_tenet.jpg`, every Short uses the same white top card + 3:2 borrowed clip + fake-tweet strip + silent Veo presenter cutout. Rotating wall/shirt colors falls under YouTube's July 2025/2026 **"superficial differences"** rule.

> **Smoking gun in the pipeline:** **10 of 19 (53%)** uploaded/scheduled cards triggered the preflight warning for **unofficial re-upload clip sources** (`FilmClips`, `4K Clips HDR`, `Samination`, `dominooo385`, `Warner Bros. Rewind`, `Superhero Lover`, `Steve Saragossi`, `Movie clips channel`, `Binge - Box Office`, `Robert Bowersock`). Even on Day 1, the only two flops (`18_tenet`: 138 views, `24_dr`: 121 views) used unofficial clip channels, while the top performers (`23_skyfall`: 5,900, `22_casino`: 3,100, `25_bond`: 2,000) used official sources.

---

### Gate 1 — Upload-Burst & Technical Hygiene Violations

- **Broke the 3-public-videos / 24h cap on Day 1 and Day 2:** Published **6 public Shorts in under 6 hours** on Nov 17 (`18:33` to `00:10` UTC) and **5 more** on Nov 18, while uploading **19 videos in 48 hours** (`uploads_log.csv`). `youtube_upload.py` (line 321) also sends `notifySubscribers=True` on every upload — triggering the exact 24-hour notification freeze / spam sensitivity the strategy warns against.
- **Cadence is 5×–14× above the Metricool optimum:** The strategy recommends **2–4 Shorts/week** for a new Shorts channel (scaling to 1/day *only after* 5+ Shorts beat baseline). Even the "reduced test week" in `config.json` (lines 770–782) is **3/day (21/week)** and is still scheduled to auto-ramp back to **6/day on Nov 26** and **8/day on Dec 9** (`max_per_day: 8`).
- **Takedown + repost pattern:** Two already-uploaded scheduled videos (`06_shining` `FxYCi-dH36I`, `10_in` `ubJI8JwYwlk`) were privated on Nov 18 and `06_shining` was immediately replaced with a re-cut of the same film/fact (`35_shining`).
- **Active pipeline failure + 0-view check:** `ops/openbot/digest.json` shows today's upload stage failed 3× (`No upload-ready rows`), and `09_role` (`coG-K86h7GQ`) is showing **0 views** after ~24h — verify in **YouTube Studio → Content** that it has no Content ID block or visibility restriction.

---

### Gate 3 — Seed-Audience Swipe-Away & Template Fatigue

- **62%–70% swiped away on Day 1:** Analytics `engaged_views / views` sits at **30.4%–43.0%** (well under the ~70%–75% informal guide). Do not be misled by the **128%–193% Average % Viewed** — on 5–10s silent text-card Shorts, the minority who stop have to loop the clip 1.5–2× just to finish reading 25–35 words.
- **Zero conversion:** Across ~12,759 Day-1 public views (4,226 engaged), the channel earned **0 subscribers, 0 comments, and 0 shares**, with a **0.17%–0.88%** like rate.
- **Visual/UX drag:** Every Short opens on an identical static wall-of-text frame (template fatigue), and preflight warned on **10+ uploaded cards** that *"the presenter's face sits under YouTube's bottom text on a phone"* — yet they still shipped.
- **Note on `full_look` test:** The Nov 20 `full_look` test (`config.json`, lines 1011–1015) breaks the visual template on Slot 6, which helps Gate 3, **but still fails Gate 2** without original voice commentary.

---

## 2. The Structural Problem: February 1, 2027 Monetization Cliff (72 Days Away)

Popcorn Buddies currently has **no Videos tab (0 long-form videos)**. Under the February 1, 2027 YPP math:

| Monetization Track | Entry Threshold | Daily Run-Rate Required | Ongoing Payout Floor |
| --- | --- | --- | --- |
| **Shorts-Only (Current Model)** | **20M qualified Engaged Views / 90 days** *(passive starts/loops excluded)* | **~222,222 engaged views/day** | **10M engaged views / 90 days (~111,111/day)** — Creator Pool payouts pause automatically any month below floor |
| **Long-Form Core (Recommended)** | **8,000 watch hours / 365 days** | **~164–329 views/day** *(8–15 min videos, 4–8 min AVD)* | **No ongoing monthly floor** |

Even if Popcorn Buddies matched established competitors like `Memelogyz` (~103K public views/Short), at a 35%–45% engaged ratio that remains an unsustainable treadmill compared to Long-Form Core.

---

## 3. What You Already Got Right (Keep These)

- **Single clear niche & Tier-1 targeting:** English (US) metadata, Hollywood/US pop-culture focus, truthful India country (no VPN), W-8BEN + PAN (15% DTAA) already documented in `assets/brand/channel_kit/CHANNEL_SETUP.md`.
- **Synthetic media compliance:** `containsSyntheticMedia=True` is properly set in `youtube_upload.py` (line 310), and `uploads_log.csv` preserves provenance/sources for appeals.
- **2-source fact verification & AI-assisted production:** The mechanical pipeline is already built; the missing ingredient is the **human 30% (voice, hook variety, editorial story arc)**.
- **Related-channel hygiene:** Do **not** spin up additional AI channels right now, and do **not** link an unverified/experimental clip channel to a primary AdSense account until originality is proven.

---

## 4. Keep-vs.-Reset Verdict & Immediate Action Plan

Because Popcorn Buddies is only **3 days old with 0 subscribers**, there is almost no sunk audience equity — **do not keep feeding the current template into a suspected Gate 2 throttle.**

### Phase 1 — Today (Days 1–3: Stop the Bleeding & Audit Studio)

1. **Pause autopilot uploads immediately:** Run:
   ```bash
   py publisher.py pause --reason "Oct 2026 originality & cadence reset"
   ```
   This prevents the Nov 21–22 queue and the Nov 26 ramp back to 6/day from firing.
2. **Check YouTube Studio directly:**
   - **Content tab:** Check visibility/restrictions on `09_role` (`coG-K86h7GQ`) and all Nov 18–19 uploads; confirm **phone verification** is complete.
   - **Analytics → Advanced Mode:** Verify exact **Viewed vs. Swiped Away** and **Engaged Views** on the Nov 18–19 batch (and do **not** delete-and-repost low-view Shorts).
3. **Hard-block unofficial clip sources in `preflight.py`:** Promote the unofficial-channel warning to a **blocking error**, and fix the phone-UI face overlap warning (`right_big` vs `safe` layout).

### Phase 2 — Days 4–10 (Rebuild the Format Around the Durable Model)

4. **Resolve the #1 open decision in `POSITIONING.md` — add YOUR voice:** Record a tight human voiceover (or clone *your own* voice, which YouTube exempts from synthetic-media disclosure). Drop the silent Veo presenter + white-card wrapper; build voiced visual storytelling using short 2–4s fair-use clips + original B-roll, stills, diagrams, and pacing cuts.
5. **Lock cadence to the Hybrid Core:**
   - **1–2 Long-Form videos/week (8–15 min):** e.g., themed deep-dives (*"15 Movie Scenes Actors Actually Improvised — And Why Directors Kept Them"*, *"How 10 Famous Practical Effects Fooled Everyone"*), building toward the **8,000 watch-hour** YPP moat.
   - **2–3 voiced, original Shorts/week** (never >3 public videos/24h; cancel the 6/day and 8/day ramp in `config.json`), each linked to a long-form video via YouTube's **Related Video** link.

### Phase 3 — Days 11–40 (Controlled 3-Hook Test & Keep-vs.-Reset Gate)

6. **Run the 3-Hook Test** on your strongest proven movie topic (e.g., *Skyfall* / *The Shining* / *Batman* BTS) with **3 voiced original Shorts spaced 2–3 days apart**, varying *only* the first 2 seconds:
   - **Hook A:** Immediate visual payoff + spoken punchline in second 0.
   - **Hook B:** Sharp curiosity question.
   - **Hook C:** Contrarian/insider claim.
7. **Decision gate at Week 3–4:**
   - **KEEP** Popcorn Buddies as Channel #1 of your 2-channel Phase 1 stack if voiced original Shorts recover past the seed test (lifting Viewed % above your 30%–43% baseline and breaking out of <50 views) and long-form watch hours build.
   - **RETIRE CLEANLY** if voiced original Shorts *still* get 0–50 views after 3–4 weeks despite clean Studio restrictions — leave it paused (do not delete/re-upload the same files) and launch fresh on a clean Brand Account with the voiced hybrid format from Video #1.
