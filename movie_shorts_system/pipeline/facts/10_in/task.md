# Fact check: In Harm's Way (1965) (10_in)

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
- **S1** (card, must be proven): John Wayne shot In Harm's Way (1965) with undiagnosed lung cancer.
- **S2** (card, must be proven): Doctors found it in September 1964, right after filming wrapped.
- **S3** (title, must be proven): John Wayne shot In Harm's Way with undiagnosed lung cancer
- **S4** (take): The Duke was fighting a war nobody on set could see.
- **S5** (take): Tough doesn't even begin to cover it.
- **S6** (description): Otto Preminger's Pearl Harbor epic was filmed with Navy help at Pearl Harbor and aboard real warships.
- **S7** (description): Wayne's cancer surgery came soon after the shoot ended.

## Sources
- Source 1: https://en.wikipedia.org/wiki/In_Harm's_Way -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\10_in\source1.txt`
- Source 2: https://themagnificent60s.com/tag/cancer/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\10_in\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\10_in\answer.json`, in this shape:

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
