# Persona Spec — 9 Emotes, Full-Frame Plate, 12 Seconds

## Delivery format

Generate a **full-frame 9:16 plate**, not a green-screen or transparent asset:

- 1080x1920, 30fps.
- H.264 MP4, no alpha.
- Plain warm-gray or cool-gray studio background.
- No checkerboard, no green screen, no transparency.
- No camera movement, no cuts, no zoom.
- 12 seconds per clip; start and end in the same neutral pose.
- Same face, hair, beard, wardrobe, lighting, and background in all 9 clips.

Why full-frame: the reference persona is a webcam-style plate that fills the width. A
transparent cutout leaves side gaps and a floating-sticker look. Full-frame fills the
bottom section and looks grounded.

If you must deliver alpha, use **ProRes 4444** or **WebM VP9 with alpha**. Do not deliver
H.264 MP4 with alpha; it does not support it.

## Framing

Use a **medium close-up from mid-chest up**, not full body and not an extreme headshot:

- Head top: 8-12% from the top.
- Shoulders fully inside the frame, 10-15% side margins.
- Hands visible at 45-55% of the frame.
- Person width: 65-80% of the frame.
- Chin around 35-40%; hands can come up near the face/chest.
- Keep the face above the bottom 22% so the comment strip does not cover it.

The renderer crops the plate from the head down and places it at the bottom; only ~430px
is visible in the 1920px Short. The head must be near the top of the plate or the face
will be hidden.

## Clothing

Use a plain, unbranded outfit:

- **Charcoal or black heavyweight crewneck** — best.
- Or a **plain beige/olive hoodie with no text, no graphic, no logo**.
- No Star Wars parody, no movie graphics, no brand logos, no costumes.
- Same outfit in every clip; one signature accessory maximum (plain watch/chain).
- Natural grooming; no beauty filter; keep real skin texture.

The current "I AM YOUR FATHER" hoodie is a Star Wars parody. It is a brand and copyright
risk. Replace it with a plain garment.

## The 9 clips

| # | Folder | Expression | Hands | Use |
|---|---|---|---|---|
| 1 | `neutral` | relaxed face, slight blink, lips closed | hands at sides or loosely clasped | default, serious, transitions |
| 2 | `thinking` | eyes slightly up, brow furrow, small nod | one hand on chin | curious/mystery facts |
| 3 | `laughing` | open laugh, eyes crinkled | hands near chest or one hand on chest | funny/wholesome |
| 4 | `surprise` | wide eyes, open mouth | hands near cheeks | twist/reveal |
| 5 | `frustration` | tense jaw, eyebrows down | hands near temples or fists near chest | plot holes/anger |
| 6 | `sadness` | soft frown, eyebrows down | one hand on chest or hands clasped | sad/tragic |
| 7 | `victory` | big smile, celebratory | fist near chest | win/hero moment |
| 8 | `thumbs_up` | confident smile | thumbs up near chest | approval/recommendation |
| 9 | `heart` | warm smile | both hands on chest | love/wholesome |

Do not generate full-body shots. The hands and face are the performance; full body makes
them too small at the bottom of the Short.

## AI generation prompt

Use this base prompt; change only the expression and hand position.

> Vertical 9:16, 1080x1920, 30fps, 12-second seamless loop. The same man from the
> reference image: dark hair, short beard, plain charcoal crewneck, no logos, no text.
> Medium close-up from mid-chest up, centered, head at 8-10% from the top, shoulders
> fully inside the frame, hands visible at 45-55%, 10% side margins. Plain warm-gray
> studio background, soft key light, natural skin texture, shallow depth of field.
> Subtle idle motion: breathing, one blink, small natural hand movement. Start and end
> in the same neutral pose so the loop is seamless. No camera movement, no cuts, no zoom,
> no text, no logos, no extra fingers, no changed face, no changed clothing. Expression:
> **[neutral / thinking / laughing / sadness / frustration / heart / thumbs up /
> victory / surprise]**. Hand position: **[hands at sides / hand on chin / hands near
> chest / one hand on chest / hands near temples / thumbs up near chest / fist near
> chest / hands near cheeks]**.

Generate a wider reference still first, then animate that still. Do not animate the
current tight image; the shoulders and hands will still be cropped.

## If filming a real person

- Phone at 4K, 30 or 60fps, tripod at eye level.
- Camera 1.5-2m back; 35-50mm equivalent; frame from mid-chest up.
- Plain wall; two soft lights (key + fill); no window behind.
- Record 30 seconds per emotion; keep the same framing and wardrobe.
- Loop a 12-second segment that starts and ends in the same pose.
- Check the loop 3 times: no hand jump, no blink jump, no shoulder pop.
- Do not use a 4-second ping-pong loop; it reads as fake.

## Layout integration

For the full-frame plate (preferred):

- Keep the 1080x1920 plate.
- Crop the top so the head starts at the top of the visible section.
- Place at `x=0, y=1490`, width 1080.
- Only the top ~430px is visible; the comment strip ends at 1490.
- The plate's background fills the full width; no side gaps.
- No alpha; no cutout.

For the current cutout pipeline:

- (Old hoodie presenter only: `matte_personas.py`, archived 2026-11-16.) The current presenter is cut out by `persona_cutout.py`.
- Crop the top 107px and render `720x1173` at `x=180, y=1490`.
- This is a fallback; the side margins remain.

## Acceptance checklist

- [ ] 9 clips: neutral, thinking, laughing, sadness, frustration, heart, thumbs up,
      victory, surprise.
- [ ] 12s each, 30fps, 1080x1920, H.264.
- [ ] Full-frame plate; plain background; no alpha/green screen.
- [ ] Head at 8-12%; hands at 45-55%; shoulders fully inside.
- [ ] No visible loop cut after 3 plays.
- [ ] Same face/wardrobe/lighting across all 9.
- [ ] Hands have 5 fingers; no extra/melted fingers.
- [ ] Plain charcoal/black crewneck or plain hoodie; no text/logos/Star Wars.
- [ ] Face is not covered by the comment strip.
- [ ] If AI-generated, set `disclosure=yes`.

## Current files

- Source clips: `D:\Projects\youtubeTextShortsSystem\videos_emote\<emote>.mp4`
- Cutout tool: `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\persona_cutout.py`
- Cutouts: `D:\Projects\youtubeTextShortsSystem\persona_cutout\<emote>.mkv` + `.json`
- Renderer: `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\make_batch.py`
- Layout config: `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\config.json`
- `persona_matted\` and `matte_personas.py` belonged to the old hoodie presenter; both are archived (2026-11-16).

## Cutout mode (current, replaces the gray plate, 2026-11-12)

The gray studio plate did not match the video background, so the presenter is now cut out
and drawn on the same background as the rest of the Short:

- `persona_cutout.py` mattes each clip once: a person mask per frame (rembg
  `isnet-general-use`), a clean plate of the empty backdrop built from the frames, alpha
  solved against that plate in a thin ring at the edge, and the backdrop gray subtracted
  from edge pixels. Result: soft hair, no gray outline on dark or light backgrounds.
  Output is lossless RGBA (FFV1 `.mkv`) plus the median face box from the first 2 seconds.
- `make_batch.py` scales each clip so the face box is `layout.persona.face_w` (420px) wide,
  centres it, and puts the bottom of the face box at `face_bottom` (1885). Placement uses
  each clip's own face box, so every emote lands at the same size and spot even if a
  Flow clip is framed slightly differently.
- The top of his head sits under the comment strip; eyebrows to chin are visible. A soft
  shadow (`layout.persona.shadow`) on the wall behind him adds depth.
- Gestures must happen beside the face (eyebrow to chin height) to be visible; see
  `PERSONA_FLOW.md` section 4.
- The clips are AI-generated; `disclosure=yes` stays on every row that uses them.

Available: `neutral`, `thinking`, `smiling`, `sadness`, `thumbs_up`.
Missing: `laughing`, `surprise`, `victory`, `frustration`, `heart`. Until they exist,
`emote_fallback` in `config.json` picks the closest available clip.
