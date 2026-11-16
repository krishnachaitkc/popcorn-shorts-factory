# Fact check: Role Models (2008) (09_role)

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
- **S1** (card, must be proven): In Role Models (2008), the Wings hit Martin keeps singing was never by Wings.
- **S2** (card, must be proven): A.D.
- **S3** (card, must be proven): Miles, who plays Martin, co-wrote it, and the credits list Not Wings as the band.
- **S4** (title, must be proven): The Role Models "Wings hit" was written by the guy singing it
- **S5** (take): "Not Wings" is the most honest band name ever printed in a credit roll.
- **S6** (take): Martin would still swear it charted in the '70s.
- **S7** (description): The song is "Love Take Me Down (to the Streets)," written by A.D.
- **S8** (description): Miles with Charles Gansa.
- **S9** (description): The end-credits version is sung by Joey Curatolo, a performer in a Beatles tribute band.

## Sources
- Source 1: https://en.wikipedia.org/wiki/Role_Models -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\09_role\source1.txt`
- Source 2: https://screenrant.com/role-models-9-behind-the-scenes-facts-about-the-paul-rudd-movie/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\09_role\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\09_role\answer.json`, in this shape:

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
