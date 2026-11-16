# Fact check: Raiders of the Lost Ark (1981) (07_raiders)

You check facts for a movie Short before it is made. You see only the statements and the two sources.
Read both source files in full. For every statement decide:

- **supported**: copy one or more sentences from a source that prove it, word for word. Copy exactly;
  do not fix spelling or paraphrase. To skip words inside a sentence use "..." . Each quote names its
  source (1 or 2). A statement with several facts needs quotes that prove every one of them.
- **opinion**: only for our take or the description, and only when it states no fact at all.
- **unsupported**: anything a source does not clearly say, or anything you doubt.

The fact card must be proven by both sources (quotes from source 1 and source 2). If anything is
unsupported, the verdict is fail and the reason says which statement and why. Do not guess.

When the verdict is fail, also say whether it can be fixed. A failure is **fixable** (the default)
when the video's main fact is true and only a detail, a word or a source is wrong: then write in
`fix_hint` what the sources do support, so the writer can correct it. Set `"fixable": false` only
when the main fact itself is contradicted by the sources.

## Statements
- **S1** (card, must be proven): In Raiders of the Lost Ark (1981), Indy shoots the swordsman because Harrison Ford had dysentery and could not film the scripted three-page whip fight.
- **S2** (card, must be proven): The replacement was filmed in a matter of minutes.
- **S3** (title, must be proven): The Raiders sword fight Harrison Ford was too sick to film
- **S4** (take): Ford was too sick to film the fight, so he improvised the most Indiana Jones moment in the franchise.
- **S5** (take): Sometimes the cheap answer is the best one.
- **S6** (description): Harrison Ford was too sick to shoot the scripted whip fight, so he asked Spielberg to let Indy just shoot the swordsman.
- **S7** (description): The rest took minutes.

## Sources
- Source 1: https://nofilmschool.com/raiders-of-the-lost-ark-swordfight-accident -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\07_raiders\source1.txt`
- Source 2: https://3dvf.com/en/harrison-ford-had-dysentery-so-he-shot-the-swordsman-instead-of-fighting-him/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\07_raiders\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\07_raiders\answer.json`, in this shape:

```json
{
  "verdict": "pass",
  "reason": "",
  "fixable": true,
  "fix_hint": "",
  "statements": [
    {
      "id": "S1",
      "verdict": "supported",
      "quotes": [
        {
          "source": 1,
          "text": "exact sentence copied from source 1"
        },
        {
          "source": 2,
          "text": "exact sentence copied from source 2"
        }
      ]
    },
    {
      "id": "S5",
      "verdict": "opinion",
      "note": "our reaction, states no fact"
    }
  ]
}
```
