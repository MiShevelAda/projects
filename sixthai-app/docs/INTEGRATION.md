# Integration run: web app against the real api and engine

Date: 2026-11-27. First time the web app ran against the real backend (before, only the mock).

## How to run
1. Fixtures (not in git): `/tmp/sixthai-fixtures/short_dialogue.wav` (the 4 turn spike dialogue), `long_dialogue.wav` (24 turns, two piper voices, fillers, two 4 s pauses, 76.7 s) and `long_dialogue_44k.wav` (same audio, 44.1 kHz stereo, 13.5 MB so it uploads as two chunks).
2. `cd web && API_ORIGIN=http://127.0.0.1:8000 NEXT_DIST_DIR=.next-real NEXT_PUBLIC_POLL_MS=1000 npx next build`
3. `npx playwright test -c playwright.real.config.ts --trace off`. The config starts the real api itself (`e2e-real/start-api.sh`: SQLite, empty `REDIS_URL`, demo mode, `WHISPER_MODEL=tiny.en`, data in `/tmp/sixthai-e2e-data`) and `next start` on port 3020. The mock e2e (`playwright.config.ts`) is untouched.
No new setting was needed: `WHISPER_MODEL` already reached the engine.

## What the spec covers
Admin invite via api, signup, three consents, chunked upload of a real WAV (2 chunks), process, counterpart picker, rate every moment, reveal, German and back, delete, then a walk of `DATA_DIR` for the call id. Two calls: the short one (zero moments, empty state) and the long one (6 cards: 3 flagged, 3 random). Also asserts no kind, cues, channels, confidence, said or showed in debrief or timeline before reveal, no `moment_id` in the transcript before reveal, and no console or http errors.

## Bugs found and fixed
1. Summary, point to check and next questions showed the engine's raw citations, for example `No moments were flagged in this call [00:00].` With no flagged moment the stamp points at nothing. Fix in `api/app/worker.py` (`_plain_stamps`): stamps become `(0:02)`, and are dropped when no moment was flagged. `point_to_check.at_s` still comes from the raw stamp.
2. Cues repeated: `longer pause than usual before answering (at 2.3 s)` twice on one card. Fix: `_unique` in the worker keeps order and removes repeats.
3. `/favicon.ico` 404 in the browser console on every page. Fix: `web/app/icon.svg`.
4. Housekeeping: `.next-real` and `test-results-real` added to `.gitignore` and the eslint ignores (eslint otherwise read the build output and reported 484 errors).
No contract change was needed. The contract and the web agreed on everything the run touched.

## Measurements
- Processing, long dialogue (76.7 s audio, tiny.en, CPU): about 6.4 s to the counterpart picker, 1.4 s after picking, 8 s total. With `small` Whisper expect longer; not measured.
- Logs: the api log holds access lines (paths contain call ids), uvicorn lines and the engine line "ANTHROPIC_API_KEY is not set: MOCK MODE". Searching for transcript words, the test passwords, the JWT secret and invite codes found nothing.
- Pre-reveal responses: no leaks found (see spec). After reveal, `kind`, `channels`, `confidence`, `cues`, `said`, `showed` appear as documented.
- Console: only the expected `401 GET /api/auth/me` on a signed-out visit (the browser prints it as a console error).
- Deleting a call right after picking the counterpart: 204, then 404, and no files left under `DATA_DIR`. After a normal run the raw upload and work folder are gone as soon as the call is done; clips were not produced (audio only).

## Not fixed, worth knowing
- Speaker labelling without `HF_TOKEN` is the simple split. On the 24 turn dialogue it put 12 turns on S1 and 20 on S2 although the split is 12/12, and one quote was attributed to the wrong speaker. Expected in demo setup, but it shapes what the counterpart picker shows.
- Demo mode topics are keyword junk (`does price`, `general`).
- The login 401 console line could be avoided by a cookie check before probing `/api/auth/me`. Left as is.

## Not verified
Video input (face and body, clips, Range streaming), the real Anthropic text layer, pyannote, Postgres, Redis/RQ worker, Docker, `small` Whisper timing, phone viewport against the real api.
