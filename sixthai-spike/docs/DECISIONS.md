# Decisions

Dated 2026-11-27 unless a heading says otherwise.

## (a) Controls are matched to flagged moments
Controls are drawn on the same speaker, with agreeing wording and similar length. An unmatched
control lets a rater tell flagged from control by the wording alone, which would make the blind
rating meaningless.

## (b) "Unsure" is reported both ways
Counted as not useful, and excluded. Either choice can move the rates, so the result is only
accepted if the bar holds under both.

## (c) The pass bar is assessable only at >= 10 calls and >= 30 rated moments per arm
Below that the scorer returns "not assessable" (`bar_met: None`) instead of pass or fail. With
fewer, a pass or fail would mostly be noise, so the spike must not claim either.

## (d) Deviations from the spec thresholds
The full numbered list is the heading "Deviations from SPEC" at the top of `docs/EVAL.md`. In short: voice pitch-low and rate-low at -2.0 (SPEC -1.5), latency on log seconds, spread floors, at least 10 utterances per speaker for voice events, one-to-one speaker-to-face mapping, merged moments shown as one utterance, and matched controls.

## (e) Real recordings never enter the public repo
The repo is public. Recordings, transcripts and outputs of real calls stay in `fixtures/private/`
and `out/` (both gitignored), are deleted after the test, and only calls with consent from every
participant to recording and to AI analysis are used. The output folder is refused if it is inside
the repo but outside `out/`.

## (f) Real clip calibration (2026-11-27)
Synthetic results (100% recall) came from noise that was too clean. On real clips the face
channel diverged in 75% to 100% of 5 s windows, so in fusion (2 of 3 channels) it carried almost
no information. Decided, before measuring the fix:

- **Working bar, not a validated one:** on real clips with nothing to detect, the face channel
  diverges in at most 25% of 5 s windows, while synthetic recall stays >= 90% and false
  positives <= 5% per detector on a heavier tailed, autocorrelated noise model. If both cannot be
  met, false positives win unless recall can be justified.
- **AU6 = max(cheekSquint, eyeSquint).** cheekSquint was exactly 0 on every real frame. AU6 and
  AU7 now share eyeSquint. Untested proxy.
- **gaze_away relative to the person's own median gaze and pose**, 0..1, 5 degree deadband,
  no vertical eye term during blinks.
- **Per-AU guard:** micro threshold max(3.0, 1.092 x own 99.7th percentile of z) when the call is
  long enough to estimate it (about 2.2 min), refractory 1 s, at most 3 events per AU per minute.
  An AU that fires more than about once a minute is read as a habit; that loses real repeated
  movements (71% recall at 2 per minute) and is accepted to bound the rate.
- **Speech guard:** mouth AUs make no events while the person's jaw is moving or they are
  speaking. Mouth shapes during speech are articulation. Mouth cues are then read only while the
  mouth is still.

Outcome, details in `docs/EVAL.md` "Real clip calibration (2026-11-27)": the 180 s speaker clip
went from 100% to 6% of windows (met). WolfgangLanger stayed at 75% (not met), but it is not a
clip with nothing to detect: its first 10 s show drawn brows and a hand over the face, by eye.
Synthetic heavy noise at 25 fps: 94.3% recall, worst detector 4.7% (met, thin margin, the
percentile was picked on a grid). At 30 fps the worst detector is 7.2% (not met). Limits: one
silent expressive clip, one talking clip, short test clips, no multi-person footage, no calls,
no ground truth about what anyone felt.

## (g) A file without sound stops with a plain message
`sixthai.audio.extract_audio` raises `NoAudioTrackError` (a ValueError): "This file has no sound
track. SixthAI needs the audio of the call." `python -m sixthai.run` prints it without a
traceback and exits 2. `probe` reports `has_audio`.
