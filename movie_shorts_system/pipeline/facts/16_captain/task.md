# Fact check: Captain America The Winter Soldier (2014) (16_captain)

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
- **S1** (card, must be proven): In Captain America: The Winter Soldier (2014), Frank Grillo refused a drop from a crane about 300 feet above the water.
- **S2** (card, must be proven): Then Scarlett Johansson said she was doing it anyway, so he had to do it too.
- **S3** (title, must be proven): Winter Soldier's ship drop: Johansson went, so Grillo had to
- **S4** (take): Nothing gets you off a crane faster than Black Widow going first.
- **S5** (take): Big respect to Frank for admitting he was terrified.
- **S6** (description): Grillo told Collider the boat deck sat about 150 feet above the water with a crane another 150 feet up, and it was pitch black at night.
- **S7** (description): He first asked to let his stunt double do it.

## Sources
- Source 1: https://screenrant.com/captain-america-2-scarlett-johansson-frank-grillo-stunt/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\16_captain\source1.txt`
- Source 2: https://www.cbr.com/captain-america-winter-soldier-frank-grillo-soiled-pants/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\16_captain\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\16_captain\answer.json`, in this shape:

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
