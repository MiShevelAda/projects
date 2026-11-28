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
over at least 10 calls. The bar is only assessable with at least 10 calls and at least 30 rated
moments per arm. Below that the scorer says `bar_met: None` ("not assessable"), never pass or
fail. "Unsure" is reported both ways (counted as not useful, and left out) and the bar must hold
under both. The scorer also gives a Wilson 95 percent interval per arm and a one sided Fisher
exact p value for flagged against control.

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

The console shows only the path of the rating sheet. Everything that would reveal which moments
are flagged (key, moments, debrief) is written to `out/<name>/sealed/` and is not printed.
Rate first, then:

```bash
python -m sixthai.run reveal out/call1 --ratings ratings.csv   # refuses without an existing CSV
```

To score finished ratings, one call or several pooled:

```python
from sixthai.report import score_many
print(score_many([("ratings1.csv", "out/call1/sealed/key.json"),
                  ("ratings2.csv", "out/call2/sealed/key.json")]))
```

Each rating sheet uses a fresh random shuffle seed, stored in its sealed key. A rerun reuses the
existing sheet and key so ratings you already gave stay valid. Duplicate moment ids in a ratings
file are rejected, and unanswered moments are counted, not dropped.

Caches: `out/<name>/manifest.json` holds the input file hash, counterpart, language, model size,
seed and a code version. If any of them change, every cached result is dropped. Caches are written
atomically. If the counterpart label has no utterances, the run stops and lists the speaker labels
found. `--out` must be under `out/` or outside the repo unless `--allow-unsafe-out` is given.

## Consent and legal rule

- Only use calls where every participant has consented to the recording AND to AI analysis of
  their face, voice and words. Recording consent alone is not enough.
- The counterpart's words go to the Anthropic API as text. Audio, images and video never do.
- Keep recordings out of this public repo. Delete `fixtures/private/` and `out/` after the test.

## Limits

Movements are not feelings. A cue such as "brows lowered" says only that the movement was seen.
Results are for attention only: a prompt for you to ask, never a conclusion about a person.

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
4. The run prints only where the sheet is. You open `out/<name>/rating_sheet.html` in a browser. For each moment, press yes, no or
   unsure: was it useful to be pointed at this moment? You cannot tell which are which.
5. Press the download button. You get `ratings.csv`. Run `python -m sixthai.run reveal` with it to
   see the short debrief ("point to check") and the counts. The scorer reports "unsure" both as
   not useful and left out.
6. After 10 calls and at least 30 rated moments per arm: if flagged is at least 60% and control at
   most 30% (under both ways of counting "unsure"), the idea works. If not, it does not, and we
   stop. Fewer calls than that prove nothing, and the scorer says so.

Do not open the `sealed/` folder before you finish rating.

## Layout

`sixthai/llm.py` text layer and debrief. `sixthai/report.py` blind sheet and scorer.
`sixthai/run.py` the command. Other modules (speech, voice, face, flowspot, body, mapping,
events, fusion) are separate. Rules and thresholds are in `docs/SPEC.md`.
`scripts/eval_synthetic.py` checks the detectors on synthetic data; `scripts/real_clip_rates.py`
prints face event rates on the private clips in `fixtures/private/real/` (numbers only);
`scripts/flow_inject_eval.py` moves a face region by a known amount in a private clip and
measures what each detector finds. Where the code departs from the SPEC, and why, is in
`docs/EVAL.md`.

`sixthai/flowspot.py` is the optical-flow spotter: it measures where and when a small face
region (a brow, an eyelid, the nose, a mouth corner, the chin) moved briefly, as face channel
events named `flow_..._micro`. It never says what a movement means. It is OFF by default (the
evidence is weak, see `docs/DECISIONS.md` (i)); set `FLOW_SPOTTER=1` to turn it on for an
experiment (this drops the cached results of that recording). At 25 to 30
frames per second it cannot see a movement shorter than 2 frames (0.08 s at 25 fps), and it
misses most under 0.12 s. Its numbers and limits are in `docs/EVAL.md`, "Optical-flow spotter".

A video without a sound track stops with "This file has no sound track. SixthAI needs the audio
of the call."
