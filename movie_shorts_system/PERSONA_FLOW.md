# Presenter Emote Pack v2: engaging reactions (Google Flow / Veo)

Everything needed to generate the presenter's reactions in Google Flow and drop them into
the movie-shorts system. v1 gave calm, slow clips ("subtle breathing, one slow nod") that
reacted too late and too small. v2 is built for engagement.

---

## 1. What makes a reaction engaging (every prompt below follows these)

1. **React fast.** The reaction starts in the first second and peaks by about 1.5s. Our
   Shorts are 5-7s; a slow build lands after the punchline.
2. **Big enough to read on a phone.** His face is about a fifth of the screen, so
   eyebrows, eyes, mouth, head and shoulders all move. Micro-expressions disappear.
3. **Eye contact.** At the peak he looks straight into the lens, like sharing the moment
   with a friend. This is what makes viewers feel included rather than watching an avatar.
4. **Gestures between chest and head, close to his body.** The layout shows him from the
   top of his head to his elbows. Hands at the waist are off-screen, hands above his head go
   behind the movie clip, and hands far to the side go behind the comment card.
5. **Real-time human timing.** No slow motion, no frozen holds, natural blinks.
6. **Silent.** The Short has no voice, so no talking or mouthed words. Laughs and gasps
   are fine.
7. **End warm.** He settles back into his start pose with a friendly smile at the camera,
   so every video leaves a good feeling (the "family" vibe), and replays line up.
8. **Same start frame for every clip.** This keeps the face, framing, light and backdrop
   identical, which the cutout and placement rely on.

---

## Status (2026-11-13): final set

In `videos_emote` (1080x1920, v2): laughing (3 takes), surprise, mind_blown, impressed (2 takes),
nervous_laugh, shocked, shocked_2 (horror recoil), cringe, facepalm, frustration, heart,
victory, chills, skeptical, secret, thinking, thumbs_up, sadness, aha, smiling. `_names.csv`
maps each file to its original Flow name.

aha, smiling, shocked_2 and chills came from Flow at 720p and were upscaled here (lanczos plus a
light sharpen). In a Short his face is drawn about 225 px wide, about the same as in a 720p
clip, so the upscale loses nothing on screen.

`neutral` stays the old slow 720p v1 clip. Every new neutral take talked to the camera, even
with the no-talking prompt, so the user stopped there. It is only used for rows with no clear
mood and as the second choice for sad scenes.

Notes:
- `sadness` breaks into a grin at about 4.6s, so `emote_play_until` in config.json stops it
  at 4.5s, and it plays back and forth inside the sad part. Re-roll later with "ends with a
  soft, sympathetic look, no smile".
- `shocked_2` starts mouthing words at about 6.5s, so `emote_play_until` stops it at 6.4s.
- Outfit colours do not need new clips: the sweatshirt is recoloured in the cutout
  (README, Outfits).

---

## Remaining clips: ready-to-paste prompts (2026-11-13)

Settings and negative prompt as in sections 2 and 3. Each prompt is complete; paste it as is.

Results:
- aha, smiling and shocked_2 worked on the first try.
- chills and neutral came back talking, so their prompts below are the "no talking" versions,
  with their own negative prompt.
- chills then worked: his mouth holds an "ooh" of awe, not words.
- neutral kept talking, so the old one stays.

**Why Veo makes him talk:** Veo makes the sound together with the picture, and a man looking
into the camera is, to Veo, usually someone about to speak. Calm stretches and social cues
("as if a friend is telling him a story", "sharing the moment with a friend") make this worse.
The fixes:
- Put the silence first, and describe the sound: room tone only.
- Keep his lips closed for the whole clip, breathing through his nose.
- Keep him busy with silent actions from start to end.
- Use no conversation words.
- If a take talks only in its last second or two, keep it: `emote_play_until` can stop the
  clip before the talking starts.

Negative prompt for chills and neutral:

```text
text, logos, graphics on the sweatshirt, extra or missing fingers, deformed hands, changing face, changing clothes, changing background, changing lighting, camera movement, zoom, cuts, slow motion, talking, speaking, dialogue, voice, words, narration, conversation, lip-sync, mouth moving, lip movement, open mouth, subtitles, props, other people, hands above the head, arms stretched out to the sides, laughing, big grin, toothy smile
```

For neutral, also add `, smiling` at the end.

Changes from the section 4 lines:
- `aha`: the pointing hand stays below the top of his head; above it, the hand goes behind the movie clip.
- `neutral`: never smiles. It stands in for sad and scary scenes, and the shared "warm smile"
  ending is probably why `sadness` grins.
- `smiling`: a touched "aww", not a laugh.
- `shocked_2`: ends rattled, not smiling.

For neutral, smiling and shocked_2, add to the negative prompt: `laughing, big grin, toothy smile`.

### aha.mp4

```text
Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same plain warm-gray studio background, same soft light from the upper left. Static locked-off camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not slow motion. He stays silent: no talking and no mouthed words. His expressions are big and clear enough to read on a small phone screen. Every gesture happens between his chest and his head, close to his body; his hands never go above the top of his head and never stretch out to the sides. Within the first second he reacts: his face lights up with sudden realization, his eyebrows shoot up, he raises one index finger next to his face in an "aha" gesture with a knowing smile, tilts the finger up at an angle beside his head as if pointing at something just above him (the hand stays below the top of his head), then looks back at the camera nodding. At the peak he looks straight into the camera lens as if sharing the moment with a friend. In the last two seconds he settles back into the starting pose with a warm, friendly smile at the camera.
```

### chills.mp4 (no-talking version)

```text
Silent reaction shot with no dialogue: he never speaks, and his lips stay closed for the entire clip while he breathes through his nose. Audio: only quiet room tone, no voice and no words. Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same plain warm-gray studio background, same soft light from the upper left. Static locked-off camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not slow motion. His expressions are big and clear enough to read on a small phone screen, shown with his eyes, eyebrows, head and shoulders while his mouth stays closed. Every gesture happens between his chest and his head, close to his body; his hands never go above the top of his head and never stretch out to the sides. Within the first second, as if a legendary movie moment just gave him goosebumps: a visible shiver runs through his shoulders, his eyes widen and his eyebrows lift, he crosses his arms over his chest and rubs his upper arms with both hands, glances down at his arm in amazement, points at his upper arm with one finger, then looks straight into the camera lens with an awed, closed-mouth smile and a slow nod. In the last two seconds he lowers his hands and settles back into the starting pose with a warm, closed-mouth smile at the camera.
```

### neutral.mp4 (no-talking version)

```text
Silent reaction shot with no dialogue: he never speaks, and his lips stay gently closed for the entire clip while he breathes calmly through his nose. Audio: only quiet room tone, no voice and no words. Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same plain warm-gray studio background, same soft light from the upper left. Static locked-off camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not slow motion. His hands stay loosely clasped in front of him the whole time, as in the start frame. He is watching a gripping movie scene that plays right where the camera is: calm but clearly alive and engaged, never frozen like a still photo. His eyebrows lift slightly with interest, he leans in a little, tilts his head slightly, gives two small slow nods and blinks naturally, with his eyes on the camera lens the whole time. His face stays neutral throughout: no smile, no grin and no laugh, just a calm, attentive look that would also suit a tense or sad moment. In the last two seconds he settles back into the starting pose with the same calm, attentive look at the camera.
```

### smiling.mp4

```text
Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same plain warm-gray studio background, same soft light from the upper left. Static locked-off camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not slow motion. He stays silent: no talking and no mouthed words. His expression is clear enough to read on a small phone screen. Every gesture happens between his chest and his head, close to his body; his hands never go above the top of his head and never stretch out to the sides. Within the first second he reacts as if he just saw something truly heartwarming: his face softens into a heartfelt, closed-mouth smile, the inner corners of his eyebrows lift, he places one hand flat over his heart and tilts his head, eyes a little glossy, looking warmly at the camera. It is a touched "aww" moment, not a laugh and not a big grin. At the peak he looks straight into the camera lens as if sharing the moment with a friend. In the last two seconds he lowers his hand and settles back into the starting pose with a warm, gentle smile at the camera.
```

### shocked_2.mp4 (optional: horror recoil)

```text
Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same plain warm-gray studio background, same soft light from the upper left. Static locked-off camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not slow motion. He stays silent: no talking and no mouthed words. His expressions are big and clear enough to read on a small phone screen. Every gesture happens between his chest and his head, close to his body; his hands never go above the top of his head and never stretch out to the sides. Within the first half second he is startled as if something just jumped out at him: his whole upper body jerks backward, his eyes go wide, he gasps sharply, and both hands snap up in front of his chest with palms out. He holds the scared, wide-eyed look for a moment, breathing hard, then looks straight into the camera lens with a stunned "nope" expression and slowly shakes his head. In the last two seconds he lowers his hands and settles back into the starting pose, still a little rattled, with a shaky exhale and no smile.
```

---

## 2. Flow settings

| Setting | Value |
|---|---|
| Mode | **Frames to Video** |
| Start frame | `D:\Projects\youtubeTextShortsSystem\videos_emote\_flow_start_frame.png` |
| End frame | the same image, if Flow offers an end frame (he returns to the exact start pose) |
| Model | Veo 3.1 or newer |
| Aspect | 9:16 vertical |
| Length | 8 seconds |
| Quality | 1080p if offered (sharper than 720p; the cutout handles either) |
| Outputs | 2-4 per prompt; keep the best |
| Audio | ignored by the pipeline |

**Takes:** if two outputs are both good, keep both: `laughing.mp4` and `laughing_2.mp4`.
The renderer alternates takes, so the same reaction never looks identical twice in a row.
More takes means less "template" feel. Take 2 is most worth it for laughing, surprise and
mind_blown, which get used most.

---

## 3. The prompt: shared block + one action

Paste this, replacing `[ACTION]` with the emote's action line from section 4:

> Continue from the start frame: the same man, same plain charcoal crewneck sweatshirt, same
> plain warm-gray studio background, same soft light from the upper left. Static locked-off
> camera, no zoom, no cuts; the framing never changes. Real-time natural human speed, not
> slow motion. He stays silent: no talking and no mouthed words. His expressions are big and
> clear enough to read on a small phone screen. Every gesture happens between his chest and
> his head, close to his body; his hands never go above the top of his head and never
> stretch out to the sides. Within the first second he reacts: [ACTION]. At the peak he
> looks straight into the camera lens as if sharing the moment with a friend. In the last
> two seconds he settles back into the starting pose with a warm, friendly smile at the camera.

**Negative prompt** (paste into Flow's negative field, or append as "Avoid: ..."):

> text, logos, graphics on the sweatshirt, extra or missing fingers, deformed hands, changing
> face, changing clothes, changing background, changing lighting, camera movement, zoom, cuts,
> slow motion, talking, lip-sync, subtitles, props, other people, hands above the head, arms
> stretched out to the sides

---

## 4. The library: 20 emotes

Priority 1 covers most movie facts; generate these first. File names must match exactly.

### Priority 1

| File | Use it for |
|---|---|
| `laughing.mp4` | bloopers, gags, ad-libs, funny BTS, actors breaking character |
| `surprise.mp4` | "wait, that was real?", shocking facts, unexpected reveals |
| `mind_blown.mp4` | facts that change how you see the whole movie, jaw-dropping craft |
| `impressed.mp4` | stunts, practical effects, one-takes, an actor's dedication |
| `nervous_laugh.mp4` | creepy-but-funny, close calls, unhinged moments, "yikes" trivia |
| `shocked.mp4` | horror, violence, jump scares, dangerous sets |
| `aha.mp4` | hidden details, easter eggs, "here's the secret" explanations |

- **laughing**: he bursts into a genuine belly laugh; his eyes squeeze shut, his head tips
  back and his shoulders shake, one hand covers his mouth and then pats his chest, then he
  looks at the camera still laughing and shakes his head in disbelief
- **surprise**: his eyes go wide and his jaw drops open, eyebrows shoot up, he leans back a
  little and brings both hands up to his cheeks, then looks at the camera with an
  open-mouthed "no way" expression
- **mind_blown**: his eyes widen, he raises both hands to his temples and spreads them
  outward in a "mind blown" explosion gesture, mouth open in amazement, then slowly shakes
  his head at the camera
- **impressed**: his eyebrows rise, he pushes his lips out in an impressed "not bad" face
  and nods slowly, then claps his hands slowly three times in front of his chest while
  looking at the camera
- **nervous_laugh**: he gives an awkward nervous laugh through clenched teeth, eyes darting
  to the side, tugs the collar of his sweatshirt with one finger, then looks at the camera
  with a guilty "yikes" grin
- **shocked**: he flinches backward, eyes wide, mouth pulled into a tight grimace, both hands
  come up near his face with palms out as if something jumped out at him, then he exhales
  and looks at the camera with a "did you see that?" face
- **aha**: his face lights up with realization, he raises one index finger next to his face
  in an "aha" gesture with a knowing smile, points the finger up at an angle as if at
  something above him, then looks back at the camera nodding

### Priority 2

| File | Use it for |
|---|---|
| `cringe.mp4` | injuries, painful stunts, awkward fails |
| `facepalm.mp4` | goofs, continuity errors, plot holes, bad decisions |
| `frustration.mp4` | studio interference, ruined scenes, cut content, recasts |
| `heart.mp4` | wholesome moments, kindness on set, fan love |
| `victory.mp4` | triumphs, Oscar wins, records, epic hero moments |
| `chills.mp4` | iconic scenes, legendary music moments, goosebump trivia |
| `skeptical.mp4` | myths, dubious claims, theories, "supposedly" facts |
| `secret.mp4` | little-known facts, "nobody knows this" |

- **cringe**: he winces hard; his eyes squeeze, his teeth clench in a grimace, he sucks air
  through his teeth and pulls his head back with one hand at the side of his face, then
  peeks at the camera with an "ouch" face
- **facepalm**: he slowly covers his face with one hand in a facepalm, shakes his head,
  drags the hand down his face and looks at the camera with a deadpan "seriously?" expression
- **frustration**: he throws both hands up beside his head in exasperation, eyebrows pulled
  down, jaw tense, shakes his head with a silent sigh, then folds his arms in front of his
  chest and looks at the camera unimpressed
- **heart**: his face melts into a warm smile, he tilts his head and makes a heart shape with
  both hands in front of his chest, holds it toward the camera, then lowers his hands smiling
- **victory**: he lights up with excitement, pumps one fist beside his face and then both
  fists in front of his chest in celebration with a big open-mouthed grin, nodding at the camera
- **chills**: a shiver runs through him, his eyes widen, he rubs his upper arms with both
  hands as if he just got goosebumps, then points at his arm and looks at the camera with an
  awed smile
- **skeptical**: he raises one eyebrow high, narrows his eyes and gives the camera a slow,
  suspicious side-eye with pursed lips, tilts his head and rubs his chin doubtfully
- **secret**: he leans in a little toward the camera with a sly smile, glances left and
  right as if checking nobody is listening, raises one finger to his lips in a "shh"
  gesture and winks

### Re-shoot the existing five with the v2 rules (optional, makes them livelier)

| File | Use it for |
|---|---|
| `thinking.mp4` | theories, puzzles, "how did they do that?" |
| `thumbs_up.mp4` | good calls, smart solutions, happy outcomes |
| `smiling.mp4` | touching, heartfelt, tributes (this one is "aww", not a laugh) |
| `sadness.mp4` | deaths, tragedies, final roles |
| `neutral.mp4` | the safe fallback: calm, attentive listening |

- **thinking**: he narrows his eyes thoughtfully and taps his chin with one finger, glances
  up as if working it out, then his eyebrows rise as he gets it and he gives the camera a
  small knowing nod
- **thumbs_up**: he gives a big confident grin and raises a clear thumbs up beside his face,
  nods approvingly at the camera, then winks
- **smiling**: his face softens into a heartfelt smile, he places one hand over his heart and
  tilts his head, eyes a little glossy, looking warmly at the camera
- **sadness**: his smile fades, his eyebrows draw together, he presses his lips and slowly
  lowers his gaze with a small sad head shake, then looks back at the camera with a soft,
  sympathetic expression
- **neutral**: he listens attentively with a pleasant, open expression, gives two small
  interested nods, blinks naturally and keeps light eye contact with the camera

---

## 5. How the system picks one

Each video's `emotion` (content.csv) names the scene, and `emotion_map` in config.json
turns it into a preference list. The first emote that exists is used, so a missing clip
falls back to a reaction that cannot clash: a scary scene falls back to neutral, never a
smile. `auto` reads the mood from the row's text and emojis (`py mood.py`).

| `emotion` | Reaction (first choice, then stand-ins) |
|---|---|
| funny / amused | laughing, thumbs_up, neutral |
| awkward | nervous_laugh, shocked, neutral |
| amazed | surprise, mind_blown, thinking |
| mindblown | mind_blown, surprise, thinking |
| impressed | impressed, thumbs_up, neutral |
| reveal | aha, thinking |
| secret | secret, aha, thinking |
| curious | thinking |
| skeptical | skeptical, thinking |
| epic | chills, impressed, thumbs_up |
| shocked | shocked, surprise, neutral |
| painful | cringe, shocked, neutral |
| goof | facepalm, skeptical, neutral |
| angry | frustration, facepalm, neutral |
| wholesome | heart, smiling |
| touched | smiling, heart |
| win | victory, thumbs_up |
| sad | sadness, neutral |
| neutral | neutral |

---

## 6. QC before you keep a clip

- Same face, beard, hair, sweatshirt, background and light as the start frame.
- The reaction is clearly visible by about 1.5s and readable at phone size.
- He looks into the lens at the peak.
- Hands stay between chest and head, close to the body; 5 normal fingers, no melting.
- No talking mouth movements, no text, no camera move or zoom.
- He ends back in the start pose with a friendly smile.

---

## 7. After a clip is in `videos_emote`

1. Cut it out (new or changed clips only, about 6 minutes each on CPU):
   ```powershell
   py D:\Projects\youtubeTextShortsSystem\movie_shorts_system\persona_cutout.py
   ```
2. Check `D:\Projects\youtubeTextShortsSystem\persona_cutout\_preview\<emote>.jpg` for a gray
   outline or missing hair.
3. See it in a real Short: `py emote_check.py --id 06_shining` renders the same Short with
   every emote, side by side.
4. Nothing else to configure: rows that wanted this emote stop using their stand-in.
5. `disclosure=yes` stays on for every row: the presenter is AI-generated.
