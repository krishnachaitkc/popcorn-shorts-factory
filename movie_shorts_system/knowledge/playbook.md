# Playbook (2026-11-16)

Built by `library_miner.py` from `rules.csv`; do not edit by hand.
19 rules we follow, 32 pieces of advice to test, 15 claims we watch, 0 to re-check.

## Rules we follow

From YouTube itself or from our own numbers. Breaking one is a failed gate.

**Policy**
- Reused content: footage that is already online needs significant original commentary, modification or educational value; a bare clip is not monetizable. (R001, YouTube's own statement) *The fact, our take and the presenter are the added value; the clip never is.*
- Inauthentic content (renamed from repetitious, July 2025): mass-produced or repetitive videos with little variation from video to video are not monetizable. (R002, YouTube's own statement) *Why the layout, wall, emote, celebration and wording rotate.*
- The Shorts recommender favours original Shorts; captions, minor edits, voice-over describing the screen and template bulk changes do not count as transformation. (R003, YouTube's own statement)
- Realistic altered or synthetic content must be disclosed with YouTube's checkbox. (R004, YouTube's own statement) *Our presenter is generated: tick the box; no other AI wording anywhere.*
- Never present fabricated quotes or behind-the-scenes events about real people as fact. (R005, YouTube's own statement) *Enforced by the fact proof: quotes word for word in the saved source text.*
- The title and card must deliver what they promise; misleading metadata is spam. (R006, YouTube's own statement) *QC question: does the clip show what the card claims?*
- AI personas are allowed, but not for health, legal, financial or political advice. (R007, YouTube's own statement)

**Monetization**
- YPP Shorts path today: 1,000 subscribers and 10M qualified Shorts views in the last 90 days; private, unlisted and deleted Shorts do not count. (R008, YouTube's own statement)
- From 2027-02-01 new YPP applicants need 20M Shorts views in 90 days (or 8,000 watch hours); the updated terms must be accepted in Studio by 2027-01-31. (R009, YouTube's own statement) *Reaching the old bar before 2027-02-01 avoids the doubled one.*
- From 2027-02-01 the Shorts pool pays a month only if the channel had 10M qualified Shorts views in the previous 90 days. (R010, YouTube's own statement)
- Shorts ad revenue is pooled per viewer country and split by engaged views; creators get 45%; US viewers pay the most. (R011, YouTube's own statement) *The creator's own country does not change the rate.*

**Algorithm**
- There is no verdict in the first hour or the first 1,000 viewers; videos can pick up weeks later. (R016, YouTube's own statement) *Why kill switches wait for d7 and d28, not hour one.*
- Ranking is per viewer at the moment they open the app; audience segments are learned separately. (R017, YouTube's own statement)
- The target is viewer satisfaction; padded or unpaid-off watch time is discounted even with good retention. (R018, YouTube's own statement)
- A new channel is matched by topic and by YouTube's own analysis of the video; keep topic and format consistent. (R019, YouTube's own statement) *Movie and TV facts only; one lane.*
- In the Shorts feed the first frame is the whole pitch; there is no title or thumbnail click. (R020, YouTube's own statement)
- Tags matter little (YouTube's head of discovery: not meaningful). (R021, YouTube's own statement) *vidIQ says they may help small channels; cheap, low value.*
- A Shorts view counts from the first frame; engaged views are the real measure of consumption. (R022, YouTube's own statement)

**Audience**
- Keep the real channel country; no VPN, US SIM or fake US address. (R045, YouTube's own statement) *The creator who recommends it sells VPNs.*

## Advice to test

From data studies or several creators agreeing. Use it; an experiment slot can prove or drop it.

**Monetization**
- Reviewers sample the channel's main theme, most-viewed, newest and most-watched videos, plus the About text, titles and descriptions. (R012, several creators) *Keep those videos the cleanest; write a real About text.*
- A rejected YPP application means a 90-day wait before reapplying; clean out weak or risky uploads before applying. (R013, several creators)
- Appeal once, within 21 days, with a short unlisted video that names the policy and shows the workflow. (R014, several creators) *Our job cards, fact reports and QC sheets are that evidence.*

**Algorithm**
- Upload consistency matters to the audience more than to the recommender; missing a slot breaks nothing. (R023, several creators)
- Leaving remixing on gives extra discovery through other people's Shorts. (R026, several creators)

**Packaging**
- Name the movie and actor on the card; assume a stranger is watching. (R027, several creators)
- Show the hook text and a recognizable face or scene in the first second; no logo or intro. (R028, several creators)
- Do not spoil the payoff on the card: it sets the fact up and the clip delivers it. (R029, several creators)
- Title, card and comment each carry different information; never repeat the same text. (R032, several creators)
- Rotate 3-5 proven openers; promote a pattern after 3 wins and retire it after 3 misses. (R034, several creators) *friday.py: 2 beats promote, 3 misses drop.*
- Lead with well-known films and widely loved scenes while the channel is new. (R035, several creators)

**Format**
- Vary clip length, total length, card wording, title format, description and upload time from video to video. (R036, several creators) *Guards against the inauthentic-content rule.*
- The presenter's reaction must change with the clip; one repeated reaction is the weakest part of the format. (R037, several creators)
- The top movie-fact channels' usual Short is 8-9 seconds long (Memelogyz, JustSpoody, Movie Mirror). (R039, data study) *Two newer competitors run 32-36 s.*
- No layer stays static for the whole video: slow push-in, card entrance, emote change. (R041, several creators)
- Master every video to one loudness target and measure it (we use -16 LUFS). (R042, several creators) *make_batch level_audio second pass.*
- One modern sans font plus one accent font, one accent colour, fixed margins, nothing in the platform's button zones. (R043, several creators)

**Audience**
- English everywhere and US subject matter are the biggest levers for a US audience. (R044, several creators)
- Skew adult (25+) in film choice and tone; teen-heavy audiences pay less. (R046, several creators)

**Growth**
- About 3 subscribers per 1,000 Shorts views is normal. (R049, data study) *Our benchmark for the Subscribe button.*
- Named recurring series with their own playlists give viewers a reason to subscribe. (R050, several creators) *8 series; every video has one.*
- Stay in one lane; off-topic uploads hurt with viewers who binged the main kind. (R051, several creators)
- When a Short pops, make 3-5 close variants quickly (repeat, stronger version, twist). (R052, several creators)
- Act like a person: reply to comments and pin a comment with a question. (R053, several creators)

**Analytics**
- Rank videos by engaged views and viewed-vs-swiped, not raw views or subscribers. (R057, several creators)
- Track subscribers per 1,000 views per video; the most-viewed video is often not the best converter. (R058, data study)
- Check audience geography per video and double down on topics that index US. (R059, several creators)

**Rights**
- No clip length is safe from Content ID; rely on transformation and expect some claims. (R061, several creators)
- Log each clip's source and channel so videos can be pulled by rights holder fast. (R062, several creators) *Cards carry clip_source and clip_channel.*

**Workflow**
- The fact check is a hard gate: a cheap draft can carry a wrong claim. (R064, several creators) *Two sources on different sites; quotes word for word.*
- Check a storyboard or contact sheet before trusting a render; never trust the agent's own 'looks good'. (R065, several creators) *qc_sheet.py and the clip finder's frame sheets.*
- Secure the account with 2FA; a hijack pause can freeze uploads for about 24 hours, so keep a buffer of banked days. (R066, several creators)

## Watching

One creator's claim. Do not change how we work because of it.

**Monetization**
- Do not delete demonetized videos if you intend to appeal. (R015, one creator)

**Algorithm**
- Aim for 'stayed to watch' above 75-80% (the Shorts version of click-through). (R024, one creator)
- Average view duration above 100% of the length (loops) is a strong sign. (R025, one creator)

**Packaging**
- Bold statements beat questions on the card. (R030, one creator)
- A number needs a comparison ('127 takes; the usual is under 10'). (R031, one creator)
- Sentence-case titles with at most one capitalized word. (R033, one creator) *Competitors use caps on one word plus an emoji.*

**Format**
- Cut each Short to the shortest length that lands the fact. (R038, one creator)
- Shorts over 30 seconds triple the RPM. (R040, one creator) *Shown only with a music deal (2025); conflicts with the 8-9 s finding. Test, don't adopt.*

**Audience**
- Expect a 30-40% RPM drop in January and a Q4 peak. (R047, one creator)
- Wordless clips travel globally and lower RPM; on-screen English text helps. (R048, one creator)

**Growth**
- An honest subscribe ask works below the 1,000-subscriber mark. (R054, one creator)
- Never post more than one video a day; 3-5 a week is safe. (R055, one creator) *Long-form advice; vidIQ and others say more uploads mean more learning. We ramp 2 to 8 a day and watch reach.*
- Vary upload times in the first month, then align them to when viewers are active. (R056, one creator)

**Analytics**
- Keep flops in the dataset with their attributes; one word can change a result. (R060, one creator)

**Rights**
- Disputing a claim exposes personal details; default to not disputing. (R063, one creator)
