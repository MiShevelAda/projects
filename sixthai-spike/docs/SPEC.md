# SixthAI spike: what we build and what we are testing

Goal: given a recording of a call with an outside party, find moments where the counterpart's WORDS
are positive or agreeing but at least two of face / voice / body lean negative. Output "moments to
check", never emotions, never "lying". The spike answers one question: are flagged moments rated
useful more often than randomly chosen control moments from the same call (blind rating)?
Pass bar, set before building: flagged rated useful >= 60%, control <= 30%, over >= 10 calls.
The bar is assessable only with >= 10 calls and >= 30 rated moments per arm (otherwise "not
assessable"), and must hold with "unsure" counted as not useful AND with "unsure" excluded.
Report Wilson 95% intervals and a Fisher exact p value (flagged vs control).

## Consent and legal rule
- Only use calls where every participant has consented to recording AND to AI analysis of their face, voice and words.
- The counterpart's words go to the Anthropic API as text. Nothing else does.
- Keep recordings out of the public repo. Delete `fixtures/private/` and `out/` after the test.

## Limits
- Movements are not feelings. Results are for attention only, never a conclusion about a person.
- Blinding: the console prints no moments, timestamps, quotes or counts. Key, moments and debrief live in `out/<name>/sealed/` and the debrief (`point_to_check`) is shown only by `python -m sixthai.run reveal` with an existing ratings CSV.

## Rules
- Measure movements, not emotions. No words like angry, afraid, lying, nervous in any output.
- Compare each person to their own baseline in the same call. z = (x - median) / (1.4826*MAD + 1e-6).
  Skip the first 60 s for the baseline when the call is longer than 8 min.
- Micro-expressions are 0.04 to 0.5 s: analyse EVERY frame, never subsample below 25 fps.
- Audio-only input: no face/body; need >= 1 diverging channel, confidence capped at low.
- No em-dashes in any text, code comment or output. Short plain sentences.
- Public repo: never write real recordings, transcripts or outputs outside `out/` and `fixtures/private/` (both gitignored).
- Only text and numbers may ever be sent to the Anthropic API, never audio, images or video.

## AU proxies from MediaPipe blendshapes (movement only)
AU1 browInnerUp; AU2 mean(browOuterUpL/R); AU4 mean(browDownL/R); AU6 mean(cheekSquintL/R);
AU7 mean(eyeSquintL/R); AU9 mean(noseSneerL/R); AU12 mean(mouthSmileL/R); AU12_asym abs(L-R);
AU14 max(mouthDimpleL/R); AU15 mean(mouthFrownL/R); AU23_24 mean(mouthPressL/R)+mouthRollLower/2;
gaze_away from yaw/pitch plus eyeLookOut/In.

## Events
- Face micro event: AU z >= 3.0, rises and falls within <= 0.5 s, >= 2 consecutive frames, box_h >= 80 px.
- Face macro shift: rolling 3 s mean z >= 2.0 for >= 1.5 s.
- Body: lean back (torso_size z <= -2), arms crossed (skip in spike), nodding stops (rate drops to 0 after >= 2 nods per 10 s), freeze (motion far below baseline), self-touch (wrist near face >= 0.5 s).
- Voice: pitch z <= -1.5 or >= 2, rate z <= -1.5, latency z >= 2, filled pauses >= 2 in one utterance.
- Negative-leaning face: AU4, AU9, AU14 asym, AU15, AU23_24, gaze_away. AU12 without AU6 = weak (weight 0.5).

## Fusion
Window per counterpart utterance: start - 1.0 s to end + 2.0 s. A channel diverges if it has a negative-leaning event in the window.
Mismatch if (text_sentiment >= 0.3 or is_agreement_phrase) and >= 2 channels diverge.
Confidence: high = 3 channels and good quality; medium = 2; low = 1 or limited quality. Quality limited (down one level) if face visible in < 70% of window frames, box_h < 120 px or fps < 20.
Merge flagged moments closer than 5 s. Also draw the same number of CONTROL moments at random from counterpart utterances that were NOT flagged, same call, fixed seed.
