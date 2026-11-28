# SixthAI beta: handover (2026-11-27)

Plain status for the owner and for the next session. Everything is on the branch
`claude/sixthai-spike`. Nothing is published: neither folder has an `index.html`.

## What works (run and checked)
- Engine (`../sixthai-spike`): transcript with word times, voice signals, moments to check, blind rating sheet. 169 tests.
- Backend (`api/`): accounts with invite codes, consent gate enforced on the server, chunked upload, worker, results, feedback, deletion, retention, admin. 117 tests, 96 percent coverage. Independent security review done and its findings fixed.
- Web (`web/`): every screen, English and German. 54 unit tests, 22 mock browser tests.
- Real run: the web app and the real backend ran together on audio calls with real transcription. A short call showed an empty state. A 77 s call produced 6 cards, then rating, reveal, German switch and delete with no files left.
- Beta evaluation mode: flagged moments are mixed with matched random moments. The server sends nothing that tells them apart until every moment is rated.

## What has NOT been run or verified
- Video, partly: the face and body analysis has now run on real clips (a 3 minute 720p speaker clip, a 20 s clip of a smiling person, short test clips). It found faces in 89 to 100 percent of frames and ran at about 2x real time on 4 CPUs (a 30 minute call needs roughly 15 minutes for the face stage). It has NOT run on a two-person conversation, a real call, or with speech and a face together, so mouth-to-voice speaker matching, body signals on real calls, clip cutting and Range streaming are still untested.
- Face detector calibration: on the first real clips the detector fired 30 to 82 negative-leaning events per minute on people who were just smiling or talking, which would make the face channel useless. After calibration (see sixthai-spike/docs/EVAL.md, 'Real clip calibration') the speaker clip dropped to 0.3 per minute, but the expressive smiling clip is still at 15 per minute, above the working bar of 25 percent of windows. The bar is a working target, not a validated one. The model's cheek-raise output is always zero on real faces, so that cue now uses eye narrowing as a stand-in (an untested proxy).
- The real Anthropic text layer: it runs in a labelled demo mode until `ANTHROPIC_API_KEY` is set.
- pyannote speaker labels: needs `HF_TOKEN`. Without it, speaker split is approximate (12 of 24 turns wrong-sided in one test).
- Docker images, Caddy, Postgres, Redis worker, backups, the 15 s delete wait, password change against the real API.
- Detection quality on real calls. Synthetic recall is 100 percent against a guessed noise model; expect worse.
- Whether flagged moments are useful. This is the question the beta exists to answer. Pass bar: flagged rated useful at least 60 percent, random at most 30 percent, over at least 10 calls and 30 rated moments per group.

## Known limits
- Micro-expressions under about 0.12 s are mostly missed at 25 fps.
- Faces under 80 px are ignored; gallery view recordings will often be limited.
- The text analysis in demo mode gives keyword-grade topics.
- The login rate limit is in memory (one api process).
- Legal pages are placeholders marked `[LEGAL REVIEW NEEDED]`. Research notes are from memory, figures marked "(to verify)".

## Human actions still needed (only the owner can do these)
1. Add `ANTHROPIC_API_KEY` as an environment variable (Console key; billed per use).
2. Create a Hugging Face token with the pyannote speaker-diarization terms accepted.
3. Provide a server, a hostname and fill `.env` (see README, numbered steps). Run `make deploy`.
4. Collect 3 to 10 consented call recordings (video preferred) for the first real test.
5. Get a lawyer to review consent, privacy, terms and the emotion-analysis position before outside testers.
6. Interview 3 to 5 target users about the decision this tool should change.

## Next steps for a session
1. Run the full pipeline on the first consented video; fix whatever breaks in face, body and clips.
2. Build and run the Docker images; run `make e2e` against the deployed URL.
3. Run the blind test on real calls and read `sixthai-spike/docs/EVAL.md` honestly.
4. If the pass bar is not met, stop and change the product rather than the thresholds.
