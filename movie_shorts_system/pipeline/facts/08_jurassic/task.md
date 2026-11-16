# Fact check: Jurassic Park (1993) (08_jurassic)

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
- **S1** (card, must be proven): In Jurassic Park (1993), the rippling cup of water was not a computer effect.
- **S2** (card, must be proven): Special-effects supervisor Michael Lantieri rigged a guitar string in the car and plucked it to make the cup ripple.
- **S3** (title, must be proven): Jurassic Park's Rippling Water Was Made With a Guitar String
- **S4** (take): A guitar string, a cup of water, and one very patient effects supervisor.
- **S5** (take): No CGI needed for the moment that made the T. rex feel close.
- **S6** (description): The famous rippling cup was practical.
- **S7** (description): A plucked guitar string rigged in the car did the work, not CGI.
- **S8** (description): Michael Lantieri found the trick by putting a glass on a guitar.

## Sources
- Source 1: https://www.koimoi.com/hollywood-news/did-you-know-the-iconic-water-ripple-scene-in-jurassic-park-was-created-with-a-guitar-string-heres-how-they-did-it/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\08_jurassic\source1.txt`
- Source 2: https://screenrant.com/jurassic-park-rippling-water-effect-t-rex-difficult-filmed/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\08_jurassic\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\08_jurassic\answer.json`, in this shape:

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
