# Fact check: The Goonies (1985) (15_goonies)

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
- **S1** (card, must be proven): In The Goonies (1985), the Hebrew prayer Chunk recites when he realizes he has flagged down Jake Fratelli was Jeff Cohen's own ad-lib.
- **S2** (title, must be proven): Chunk's Hebrew prayer in The Goonies was Jeff Cohen's ad-lib
- **S3** (take): Staring down a Fratelli, the kid skipped the screaming and went straight to praying.
- **S4** (take): Honestly, same.
- **S5** (description): The prayer wasn't Cohen's only trick as Chunk.
- **S6** (description): For the tearful confession to the Fratellis, he thought about his mom dying to make himself cry.

## Sources
- Source 1: https://www.cheatsheet.com/entertainment/the-goonies-jeff-cohen-thought-of-his-mom-dying-to-make-himself-cry-during-his-confession-scene-with-the-fratellis.html/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\15_goonies\source1.txt`
- Source 2: https://karliray.blog/2023/03/04/behind-the-scenes-saturday-the-goonies/comment-page-1/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\15_goonies\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\15_goonies\answer.json`, in this shape:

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
