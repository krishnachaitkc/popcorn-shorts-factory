# Fact check: Superman (2025) (14_superman)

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
- **S1** (card, must be proven): Nicholas Hoult auditioned to play Superman in Superman (2025) before he was cast as the villain.
- **S2** (card, must be proven): James Gunn later called and asked how he would feel about playing Lex Luthor.
- **S3** (title, must be proven): Superman's Lex Luthor first auditioned to play Superman
- **S4** (take): Missing out on the cape and landing the villain might be the best consolation prize in Hollywood.
- **S5** (take): He plays jealous of Superman like he means it.
- **S6** (description): Hoult even screen-tested in costume as Clark Kent opposite Rachel Brosnahan, who went on to play Lois Lane.
- **S7** (description): David Corenswet got the cape.

## Sources
- Source 1: https://en.wikipedia.org/wiki/Superman_(2025_film) -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\14_superman\source1.txt`
- Source 2: https://www.slashfilm.com/2031325/nicholas-hoult-superman-audition-james-gunn-dms -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\14_superman\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\14_superman\answer.json`, in this shape:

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
