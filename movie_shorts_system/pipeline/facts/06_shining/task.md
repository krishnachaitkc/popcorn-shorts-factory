# Fact check: The Shining (1980) (06_shining)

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
- **S1** (card, must be proven): In The Shining (1980), Jack Nicholson ad-libbed the line Here's Johnny! while breaking down the bathroom door.
- **S2** (card, must be proven): It was not in the script, and Kubrick kept it in the final cut.
- **S3** (title, must be proven): Jack Nicholson Ad-Libbed 'Here's Johnny!' in The Shining
- **S4** (take): Kubrick had lived in England for years and never caught the Johnny Carson reference.
- **S5** (take): One of horror's most iconic lines made the cut because the director missed the joke, and we're so glad he did.
- **S6** (description): Ed McMahon had opened The Tonight Show with "Heeere's Johnny!" since 1962.
- **S7** (description): Having lived in England for years, Kubrick hadn't watched the show and didn't know it was a catchphrase.

## Sources
- Source 1: https://nofilmschool.com/jack-nicholson-iconic-shining-line -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\06_shining\source1.txt`
- Source 2: https://screenrant.com/the-shining-kubrick-cut-heres-johnny-improvised-nicholson/ -> `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\06_shining\source2.txt`

## Your answer
Write only JSON to `D:\Projects\youtubeTextShortsSystem\movie_shorts_system\pipeline\facts\06_shining\answer.json`, in this shape:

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
