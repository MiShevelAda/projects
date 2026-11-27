# SixthAI spike

A small experiment. Given a recording of a call with an outside party, it points at moments
where the other person's words sound positive or agreeing, but at least two of face, voice and
body movement lean the other way. It outputs "moments to check". It never names feelings and
never says anyone is lying. It measures movements and compares each person to their own
baseline in the same call.

## The one question it answers

Are flagged moments rated "useful" more often than randomly chosen control moments from the
same call, when the rater does not know which is which?

**Pass bar, set before building:** flagged rated useful at least 60%, control at most 30%,
over at least 10 calls.

## How to run

```bash
. .venv/bin/activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...      # optional; without it a keyword mock is used and logged
export ANTHROPIC_MODEL=claude-sonnet-5-5   # optional, this is the default
export HF_TOKEN=...               # optional, for speaker separation
python -m sixthai.run fixtures/private/call1.mp4 --counterpart S2 --lang en
```

Use `--lang de` for German. Audio-only files work too (no face or body channels, confidence
capped at low). Each step saves its result in `out/<name>/`, so a rerun skips finished steps.
Delete a file in that folder to redo that step.

To score a finished rating:

```python
from sixthai.report import score_ratings
print(score_ratings("ratings.csv", "out/call1/key.json"))
```

## Privacy rules

- This repo is public. Never commit a recording, transcript or output of a real call.
- Real files go in `fixtures/private/`. Results go in `out/`. Both are gitignored.
- Only text and numbers are sent to the Anthropic API. Never audio, images or video.
- No `ANTHROPIC_API_KEY` in the repo. Use the environment.

## In plain English (for the owner)

1. You put a call recording in `fixtures/private/`. It never leaves your machine, except the
   typed-out words, which go to the model for a short summary.
2. You run one command. It listens, reads the words, watches the face and body, and picks
   moments worth a second look.
3. It also picks the same number of ordinary moments at random, and mixes them in.
4. You open `out/<name>/rating_sheet.html` in a browser. For each moment, press yes, no or
   unsure: was it useful to be pointed at this moment? You cannot tell which are which.
5. Press the download button. "Unsure" counts as not useful in the score. You get `ratings.csv`. Run the scorer with `key.json` to see the
   two percentages.
6. After 10 calls: if flagged is at least 60% and control at most 30%, the idea works. If not,
   it does not, and we stop. A single call proves nothing.

Do not open `key.json` before you finish rating.

## Layout

`sixthai/llm.py` text layer and debrief. `sixthai/report.py` blind sheet and scorer.
`sixthai/run.py` the command. Other modules (speech, voice, face, body, mapping, events,
fusion) are separate. Rules and thresholds are in `docs/SPEC.md`.
