# Fact check: Kiss Kiss Bang Bang (2005) (13_kiss)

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
- **S1** (card, must be proven): In Kiss Kiss Bang Bang (2005), Val Kilmer came up with an insult on the spot.
- **S2** (card, must be proven): When Downey asked where to put out his cigarette, Kilmer deadpanned: "Throw it in that clump of dry bushes, you moron."
- **S3** (title, must be proven): Val Kilmer made up the dry bushes insult in Kiss Kiss Bang Bang
- **S4** (take): Downey was playing the dumb guy, so he couldn't say anything back.
- **S5** (take): Kilmer knew it and clearly loved every second.
- **S6** (description): Downey and Kilmer sometimes improvised while the cameras were rolling.
- **S7** (description): Downey called him "Val goddamn Kilmer" and said the stuff he came up with on the spot was great.

## Sources
- Source 1: https://ianwinterton.co.uk/interview-robert-downey-jnr-and-val-kilmer-on-kiss-kiss-bang-bang/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\13_kiss\source1.txt`
- Source 2: https://www.slashfilm.com/1124682/val-kilmers-favorite-part-of-kiss-kiss-bang-bang-was-improvising-insults-at-robert-downey-jr/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\13_kiss\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\13_kiss\answer.json`, in this shape:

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
