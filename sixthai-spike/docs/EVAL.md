# SixthAI synthetic eval

## Deviations from SPEC

Values the code uses that differ from docs/SPEC.md, or fill a gap in it. Each is a named constant
at the top of `sixthai/events.py`, `sixthai/fusion.py`, `sixthai/mapping.py` or
`sixthai/face.py`. Reasons are in the tables below.

1. Voice pitch low: z <= -2.0 (SPEC -1.5).
2. Voice rate low: z <= -2.0 (SPEC -1.5).
3. Voice latency: z >= 2 on log seconds, with replies under 0.05 s clamped to 0.05 s (SPEC: on seconds).
4. Voice spread floors on 1.4826*MAD: pitch max(5 Hz, 3% of the speaker's median), rate 0.3 words per second, log latency 0.3 (SPEC: no floor, plus 1e-6).
5. Voice baseline needs >= 10 utterances per speaker, else no z-based voice event (SPEC silent). Frame baselines need >= 20 frames.
6. AU scale floor: 1.4826*MAD floored at 0.005 blendshape units (SPEC: no floor).
7. Filled pauses: >= max(2, own median + 2) (SPEC >= 2); rate only on utterances of >= 3 words and >= 1 s.
8. Face micro event also needs a measured frame below z 1.5 within 0.3 s on both sides, no NaN gap, and not inside a held shift of the same AU; box_h >= 80 px applies to micro and macro.
9. Body events: lean back on a 1 s rolling mean of z; nod, nodding stop, freeze and self-touch numbers as in the table below; every body event needs shoulders seen in >= 50% of frames from 1 s before to 2 s after it.
10. Speaker to face mapping: one to one (Hungarian), correlation >= 0.2 and a margin >= 0.1 over every alternative, else the speaker is unmapped and treated as having no face (SPEC silent).
11. Merged moments show one utterance, the best scoring one, and take its confidence (SPEC: "merge", no detail).
12. Controls: only unflagged counterpart utterances with agreeing words, clear of flagged windows, matched on word count. If too few exist, fewer controls are returned (SPEC: "the same number at random").
13. Head pitch and roll are folded into -90..90 degrees.

## Changes after review

Run 2026-11-27, after an outside review. What changed and what it did to the numbers:

- **Voice spread floors and N >= 10.** Before, a speaker at 200.0 Hz on every reply and 200.4 Hz on one scored z of about 400000 on that reply, and 0.0 s vs 0.3 s latencies scored about 1.8 million. With the floors these score 0.07 and 6.0. On the synthetic calls the floors almost never bind (their noise is wider), so recall stays 100% and noise false positives move by at most 0.5 points (rate_down 2.6% to 2.1%). Nothing needed retuning.
- **Mapping.** Faces are assigned one to one; one face and two speakers maps at most one speaker. Weak or ambiguous speakers are left out of the map. Fusion reads a missing counterpart as "no face": audio rule, confidence capped at low. When `find_moments` gets no map but the faces carry jaw data, it runs the mapping itself instead of assuming a lone face is the counterpart.
- **Face tracks.** Tracks that never overlap in time and start within 0.08 (normalised image coordinates) of where an earlier track ended (box heights within 1.5x) are joined, so a look-away longer than the tracker's 1.2 s gap keeps one face id.
- **Variable frame rate.** Frame times come from the container timestamps (`CAP_PROP_POS_MSEC`); a 0 or backwards timestamp falls back to the previous time plus 1/fps. FaceSeries.fps is the mean delivered rate. MediaPipe gets strictly increasing integer milliseconds from the same times in face.py and body.py.
- **Controls.** Drawn only from agreeing, unflagged counterpart utterances, nearest neighbour on word count, same speaker first, without replacement, seeded. A shortfall logs a warning and returns fewer controls; it is never filled from non-agreeing replies. In the fusion scenario below the only agreeing unflagged replies are the constructed consistent positives, so the pool is small by design and 99 controls came back for 101 flagged on video (84 for 116 audio only). Real calls with more agreeing replies should rarely fall short, but the caller must count both kinds.
- **Merging.** A merged moment now carries one utterance's window, quote, channels and confidence. The other indices stay in `merged_utts_...`.
- **Body quality gate.** See deviation 9. `find_moments(..., bodies=...)` applies the same 50% rule per fusion window when the body series are passed.
- **Head pitch.** A frontal face in a y-down, z-forward camera frame used to read pitch 180. It now reads 0.
- **Counterpart label check.** `find_moments` raises ValueError when a counterpart label has no utterances.

Run 2026-11-27 with `python scripts/eval_synthetic.py --seeds 20` (about 25 s). Synthetic data
only. This shows the code does what the SPEC says. It does not show the SPEC is right, and it
says nothing about real calls.

Targets, set before tuning: recall >= 95% on injected events, false positive rate <= 5% per
detector on noise-only data, fusion flags a constructed mismatch with the right confidence and
leaves a consistent positive alone. **All met.** The tests in `tests/` assert the same targets on
fewer seeds.

## How the numbers are measured

- **Noise model.** Every signal is a per-person level plus AR(1) noise (phi 0.5), so neighbouring
  frames move together like tracker jitter. Face: 12 AUs, NaN dropouts about twice a minute,
  box 160 px. Voice: per-speaker pitch, rate, log-normal latency, Poisson(0.3) filled pauses.
- **Injected events** are sized in robust SDs of the signal's own noise. Face micro: 7 to 12 SD,
  0.12 to 0.45 s. Face macro: 3 to 5 SD held 3 to 8 s. Voice: 3.5 to 6 SD. Body: lean back 4 to
  7 SD, nod bouts of 3 to 5 nods, freeze to 10% of usual motion, wrist to 0.3 shoulder widths.
- **Recall.** An injected event counts as found when an event of the same kind and speaker
  overlaps it within 0.25 s.
- **False positive rate.** Face and body: share of 6 s windows (about one utterance window) that
  hold an event of that kind. Voice: share of utterances.

## Thresholds used

SPEC values unless listed here. Constants live at the top of `sixthai/events.py` and
`sixthai/fusion.py`.

| what | SPEC | used | why |
|---|---|---|---|
| voice pitch low | z <= -1.5 | z <= -2.0 | fires on 7.3% of noise utterances at -1.5 |
| voice rate low | z <= -1.5 | z <= -2.0 | fires on 5.8% at -1.5 |
| voice latency | z >= 2 on seconds | z >= 2 on log seconds | pauses are skewed; raw seconds fire on 6.5% |
| voice spread floor | none | pitch max(5 Hz, 3% of median), rate 0.3 wps, log latency 0.3 | a speaker whose values barely move turned a 0.4 Hz wobble into z 400000 |
| voice baseline size | not given | >= 10 utterances per speaker | 5 values give a median and MAD too unstable to trust |
| filled pauses | >= 2 | >= max(2, own median + 2) | the "own baseline" rule; a speaker who says "um" in every reply is not flagged every reply |
| rate | every utterance | only >= 3 words and >= 1 s | words per second on a one-word "yes" is noise |
| AU6 present | not given | mean AU6 z >= 2.0 over the AU12 event | a peak test let one jittery AU6 frame relabel a lone AU12 |
| micro event | rises and falls | also: measured below z 1.5 within 0.3 s on both sides, not inside a held shift of the same AU, not touching a NaN gap | a held raise produced dozens of "micro" fragments |
| box_h >= 80 px | micro only | micro and macro | a tiny face is too noisy for either |
| AU scale floor | none | 1.4826*MAD floored at 0.005 | an AU that never fires has MAD 0, and then any flicker scores z in the thousands |
| AU14 asym | listed | AU14 (already max of L/R) at weight 1; AU12_asym at weight 0.5 | interpretation, see below |
| lean back | z <= -2 | 1 s rolling mean of z <= -2 for >= 1 s | single frames cross -2 on noise |
| nod | not given | head pitch excursion >= 4 robust SD from a 2 s trend, either sign | trackers disagree on pitch sign |
| nodding stops | rate to 0 after >= 2 per 10 s | no nod for 3 s, and the head was tracked for >= 80% of those 3 s | a lost track is not a stop |
| freeze | far below baseline | 1 s rolling motion <= 30% of own median for >= 1 s | SPEC gives no number |
| self-touch | wrist near face >= 0.5 s | wrist within 0.6 shoulder widths of nose for >= 0.5 s | absolute, not baseline-relative, so a habitual toucher is caught every time |
| body quality | not given | shoulders seen in >= 50% of frames, 1 s before to 2 s after the event | without shoulders, freeze and nods read a face crop, not a body |

Baselines: median/MAD over the same person in the same call, skipping the first 60 s when the
call is longer than 8 min. Fewer than 20 frames or 10 utterances: no baseline, so no z-based
event (filled pauses and self-touch still work).

## What this does not show

1. **Real data.** The noise model is a guess. Real blendshapes are bursty, sit at 0 for long
   stretches and jump with head turns. Body noise here is too clean (0.1% false positives); real
   posture drifts. Expect real false positive rates well above these.
2. **Channel-level chance hits.** Each face detector is under 2%, but the face channel as a whole
   (7 negative cues) is 8.5% of windows, and the voice channel 13.8% of utterances. On video, two
   channels must agree, so chance flags stay near 1%. **Audio only needs one channel, so 16% of
   consistent positive replies got flagged.** Audio-only results will be noisy unless the rule
   changes (for example two voice cues, or voice z beyond 3).
3. **Very brief events.** At 25 fps with the SPEC's ">= 2 frames", anything under about 0.12 s is
   mostly missed (table below). The SPEC's 0.04 s lower bound cannot be met at 25 fps. If sub-0.1 s
   events matter, the video needs 50 fps or more.
4. **Sizes.** The 95% recall holds for the injected sizes above. A 4 SD, 0.24 s raise is found 76%
   of the time. Whether real cues are that large is unknown.
5. **Interpretations.** "AU14 asym" and "AU12 without AU6" are read as the one-sided mouth
   patterns. AU1, AU2 and AU7 are reported but never count as divergence.
6. **Control pool.** The synthetic scenario has few agreeing replies that are not flagged, so it
   shows the shortfall path, not how well word-count matching balances real controls.

## Results

### Recall on injected events

| channel | event kind | detected | recall |
|---|---|---|---|
| face | AU12_micro | 36/36 | 100.0% |
| face | AU12_no_AU6_micro | 31/31 | 100.0% |
| face | AU12_no_AU6_shift | 8/8 | 100.0% |
| face | AU12_shift | 14/14 | 100.0% |
| face | AU14_micro | 60/60 | 100.0% |
| face | AU14_shift | 20/20 | 100.0% |
| face | AU15_micro | 41/41 | 100.0% |
| face | AU15_shift | 26/26 | 100.0% |
| face | AU23_24_micro | 60/60 | 100.0% |
| face | AU23_24_shift | 22/22 | 100.0% |
| face | AU4_micro | 49/49 | 100.0% |
| face | AU4_shift | 31/31 | 100.0% |
| face | AU9_micro | 52/52 | 100.0% |
| face | AU9_shift | 32/32 | 100.0% |
| face | gaze_away_micro | 57/57 | 100.0% |
| face | gaze_away_shift | 21/21 | 100.0% |
| face | **all** | 560/560 | **100.0%** |
| body | freeze | 50/50 | 100.0% |
| body | lean_back | 51/51 | 100.0% |
| body | nodding_stop | 59/59 | 100.0% |
| body | self_touch | 60/60 | 100.0% |
| body | **all** | 220/220 | **100.0%** |
| voice | filled_pauses | 37/37 | 100.0% |
| voice | latency_up | 40/40 | 100.0% |
| voice | pitch_down | 38/38 | 100.0% |
| voice | pitch_up | 37/37 | 100.0% |
| voice | rate_down | 48/48 | 100.0% |
| voice | **all** | 200/200 | **100.0%** |

### Sensitivity: micro event recall by size (AU4, 25 fps)

Not a target. Shows where the detector stops seeing a brief raise.

| amplitude (noise SD) | 0.08 s | 0.12 s | 0.24 s | 0.40 s |
|---|---|---|---|---|
| 3 | 4.0% | 14.2% | 32.6% | 47.8% |
| 4 | 9.0% | 39.6% | 75.6% | 87.6% |
| 5 | 19.2% | 65.8% | 95.2% | 99.0% |
| 6 | 30.6% | 85.8% | 99.8% | 99.6% |
| 8 | 45.2% | 98.2% | 100.0% | 99.8% |

### False positives on noise-only data

Face and body: share of 6 s windows holding at least one event of that kind (20 series x 600 s, 25 fps). Voice: share of utterances (20 calls x 120 utterances, two speakers).

| channel | detector | rate | target |
|---|---|---|---|
| face | AU12_asym_micro | 1.1% | <= 5% |
| face | AU12_no_AU6_micro | 1.1% | <= 5% |
| face | AU14_micro | 0.8% | <= 5% |
| face | AU15_micro | 0.7% | <= 5% |
| face | AU1_micro | 1.1% | <= 5% |
| face | AU23_24_micro | 0.8% | <= 5% |
| face | AU2_micro | 1.1% | <= 5% |
| face | AU4_micro | 1.1% | <= 5% |
| face | AU7_micro | 1.4% | <= 5% |
| face | AU9_micro | 1.6% | <= 5% |
| face | gaze_away_micro | 1.8% | <= 5% |
| face | *any negative-leaning (channel)* | 8.5% | not a per-detector target |
| body | nodding_stop | 0.1% | <= 5% |
| body | *any negative-leaning (channel)* | 0.1% | not a per-detector target |
| voice | pitch_down | 2.9% (SPEC cut-off: 7.3%) | <= 5% |
| voice | pitch_up | 3.5% (SPEC cut-off: 3.5%) | <= 5% |
| voice | rate_down | 2.1% (SPEC cut-off: 5.8%) | <= 5% |
| voice | latency_up | 2.5% (SPEC cut-off: 2.5%) | <= 5% |
| voice | filled_pauses | 3.5% (SPEC cut-off: 3.5%) | <= 5% |
| voice | *any (channel)* | 13.8% (SPEC: 21.0%) | not a per-detector target |
| voice | latency_up on raw seconds, z >= 2 (not used) | 6.5% | <= 5% |

### Fusion, end to end

Two-person call, 120 utterances. Every 6th counterpart utterance is either a constructed mismatch (agreement phrase, brief brow lowering inside the utterance, long pause before it) or a consistent positive (agreement phrase, lip corners up with cheek raise, nothing else). Detectors run on the noisy series; fusion sees only their events.

| input | mismatches flagged | confidence of those | consistent positives flagged | other utterances flagged | controls drawn / flagged |
|---|---|---|---|---|---|
| video | 100/100 (100.0%) | medium 100 | 1/100 (1.0%) | 0 | 99/101 |
| audio only | 100/100 (100.0%) | low 100 | 16/100 (16.0%) | 0 | 84/116 |

### Result

All targets met.
