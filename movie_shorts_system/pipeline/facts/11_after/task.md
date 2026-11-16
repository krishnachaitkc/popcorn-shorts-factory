# Fact check: After the Sunset (2004) (11_after)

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
- **S1** (card, must be proven): In After the Sunset (2004), the scene of Pierce Brosnan and Woody Harrelson sharing one bed was their first day of shooting.
- **S2** (card, must be proven): Salma Hayek wasn't working that day, but came to set to spy on them.
- **S3** (title, must be proven): After the Sunset's bed scene was Brosnan and Harrelson's first day
- **S4** (take): Nothing breaks the ice with a new co-star like waking up cuddling on day one.
- **S5** (take): Salma showing up on her day off just to watch is the most relatable move in the movie.
- **S6** (description): Brosnan called the sequence "pretty silly, but it's endearing," and Hayek said she walked in and found it "so funny." In the film, Max ends up in Stan's hotel bed after Lola kicks him out for the night.

## Sources
- Source 1: https://movieweb.com/salma-hayek-and-pierce-brosnan-talk-about-after-the-sunset/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\11_after\source1.txt`
- Source 2: https://www.pluggedin.com/movie-reviews/afterthesunset/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\11_after\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\11_after\answer.json`, in this shape:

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
