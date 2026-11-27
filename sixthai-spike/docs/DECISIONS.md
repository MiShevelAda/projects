# Decisions

Dated 2026-11-27.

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
