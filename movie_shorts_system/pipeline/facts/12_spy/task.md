# Fact check: Spy (2015) (12_spy)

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
- **S1** (card, must be proven): In Spy (2015), Paul Feig wrote the rival spy part especially for Jason Statham.
- **S2** (card, must be proven): His direction: don't try to be funny, just play it dead straight.
- **S3** (title, must be proven): Statham was told not to be funny in Spy
- **S4** (take): Telling Jason Statham not to be funny is how you end up with the funniest guy in the movie.
- **S5** (take): That straight face is doing all the heavy lifting.
- **S6** (description): Feig says it was the first Crank movie that convinced him Statham was funny.
- **S7** (description): Statham was a little nervous before shooting, so Feig promised he wouldn't make him look silly.

## Sources
- Source 1: https://gulfnews.com/amp/story/entertainment%2Fjason-statham-a-comedian-all-along-1.1532390 -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\12_spy\source1.txt`
- Source 2: https://www.denofgeek.com/movies/paul-feig-interview-spy-statham-spider-man-the-future/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\12_spy\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\12_spy\answer.json`, in this shape:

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
