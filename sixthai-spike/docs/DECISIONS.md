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

## (h) An optical-flow micro-motion spotter, judged as its own signal (2026-11-27)
(Asked for as entry (g); (g) was already taken by the no-sound-track entry.)

`sixthai/flowspot.py` measures brief motion of 8 face regions with DIS optical flow on a crop
stabilised against head motion, and reports movement events only: which region moved, which
way, when, how far. Negative-leaning only where the SPEC already treats the movement so: brow
down or inward, nose up, mouth corner down. It is OFF by default (`FLOW_SPOTTER=1` turns it on; see (i)) and,
when on, its events join the face channel. Details and every number: `docs/EVAL.md`, "Optical-flow spotter
(2026-11-27)".

- **Licence rule.** Written from scratch on standard OpenCV calls after the published ideas
  (main directional mean optical flow, feature difference). No code from any spotting
  repository was cloned, opened or copied; they carry no licence.
- **Frame-rate limit.** At least 2 frames: 0.08 s at 25 fps, 0.067 s at 30 fps. A 1-frame
  movement is never reported. The lab datasets these methods come from are 100 to 200 fps.
- **Tuned on WolfgangLanger, tested on speaker_180s.** The test clip was looked at after the
  freeze to explain why it made no flow event; two stabilisation changes were tried on it and
  neither was adopted, and no detector setting changed.
- **Before and after, false alarms.** speaker_180s: combined face channel 6% of 5 s windows
  before and 6% after (bar of 25% met), 0 flow events in 180 s. WolfgangLanger (native fps):
  75% before and after, 3.0 negative-leaning flow events per minute.
- **Before and after, injected brow shifts** (guard off, 2 frames or more, 1 to 3 px):
  blendshapes at chance on both clips (a warp does not move blendshapes, as expected);
  flow 42% against 11% chance on WolfgangLanger, 22 to 29% against 19 to 22% on speaker_180s,
  and 50 to 53% against 12 to 15% at 6 px. With the guard on, as deployed, flow found none on
  either clip: on a talking face the per-call threshold sits near 16 px of brow movement.
- **Speed.** Face plus flow 0.66x real time for 720p at 30 fps (flow 0.18x).
- **Unverified.** No real micro-expression, no ground truth, no call recording, two clips. The
  guard settings are borrowed from the blendshape detector. Head turns leak into the regions.
- **How to judge it.** As a separate signal, `face_flow`. `find_moments(use_flow=...)`, default
  True, and each moment's sealed record (`flow_on`, `flow_event_in_window`,
  `flagged_without_flow`, in `sealed/key.json` only) let the blind rating test compare the
  moments that exist only because of flow with controls. If they are rated useful no more
  often than controls, leave `FLOW_SPOTTER` off.

### (i) The optical-flow spotter ships OFF by default (2026-11-28)

Chosen by the orchestrator after reading the evidence in (h), not by Alex. As deployed (guards on) the
spotter found nothing on the talking clip; unguarded recall on injected 1 to 3 px movements was 22 to 53
percent against 11 to 22 percent for chance; on the expressive clip resampled to call-like frame rates
the share of diverging 5 s windows rose from 75 to 100 percent; it adds about 0.2x real time of
processing. A signal with that little evidence should not sit in every debrief by default, so
`FLOW_SPOTTER` defaults to off. Turn it on (`FLOW_SPOTTER=1`) only for the blind comparison in (h);
keep it only if moments that exist because of flow are rated useful more often than controls.
