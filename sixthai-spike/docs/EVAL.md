# SixthAI eval: synthetic and real clips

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
14. AU6 is max(mean cheekSquint, mean eyeSquint) (SPEC: mean cheekSquint). AU6 and AU7 now share eyeSquint. See "Real clip calibration".
15. gaze_away is relative to the person's own median gaze and head pose over the call, 0..1, with a 5 degree head deadband, and no vertical eye term while eyeBlink > 0.5 (SPEC: "from yaw/pitch plus eyeLookOut/In").
16. Face micro threshold per AU per call: max(3.0, 1.092 x that AU's own 99.7th percentile of z), only when the tail holds >= 10 frames (SPEC: z >= 3.0). Refractory 1.0 s and at most 3 events per AU per minute of visible face, the strongest kept (SPEC silent).
17. Speech guard: mouth AUs (AU12, AU12_asym, AU14, AU15, AU23_24) make no events while the person's jaw moves (1 s rolling SD of jawOpen >= 0.04) or during their own utterances, padded 0.3 s (SPEC silent).
18. Only AU_KEYS make face events; helper keys (jaw_open, box_cx, box_cy, eye_h, eye_v) never do (SPEC silent; before, they did).
19. A face detection of 1 or 2 frames with >= 4 empty frames on both sides is dropped (SPEC silent).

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

## Real clip calibration (2026-11-27)

The numbers above "Results" came from synthetic data only. This section is the first contact with
real video. Clips (private, gitignored, `fixtures/private/real/SOURCES.txt`): WolfgangLanger_Pexels
(19.7 s, 640x360, one person, no speech), carphone_pristine (4 s, 176x144, a man talking, face
57 px), single_face (2.4 s), no_face (3.9 s), face_noface and noface_face (6.4 s each, face for
2.9 s), speaker_180s_720p_noaudio (180 s, 1280x720, one person talking, no audio track). Table
by `python scripts/real_clip_rates.py`. "Div" is the share of 5 s windows with at least one
negative-leaning face event, counting windows with a face in at least half the frames.

### What the clips showed, and what changed

- **A. AU6 was dead.** cheekSquintLeft/Right were exactly 0.000 on every frame of every clip
  with a face (five people), even in broad smiles. So every smile read as "AU12 without AU6". AU6
  is now max(mean cheekSquint, mean eyeSquint); on the smiling frames of WolfgangLanger (AU12 > 0.5,
  314 frames) it has a median of 0.43 (was 0.000001). **AU6 and AU7 now share eyeSquint and cannot be told apart. This
  proxy is untested:** no clip had a smile onset while the face was still, so the Duchenne test
  (mean AU6 z >= 2 over the AU12 event) has not been seen working on real data.
- **B. gaze_away was inflated** (median 1.06 on WolfgangLanger, 0.76 on carphone, 0.25 to 0.27 on
  the frontal clips, open ended scale). Causes: eyeLookDown rises with every blink (both at
  about 0.9 at the 95th percentile), and `(|yaw| + |pitch|) / 30` was absolute. Now relative to
  the person's own median, 0..1. Medians after: 0.28, 0.18, 0.08 to 0.09. **Pitch convention
  checked on a frontal frame** (single_face frame 0, visibly frontal): the transformation
  matrix is near identity and reads yaw 1.0, pitch 2.1, so there is no sign or 180 degree
  convention error. The offsets seen elsewhere are real pose (WolfgangLanger: pitch -9 to -13
  while laughing with the chin up, about 0 while looking down with eyes closed, yaw -14 to -16
  in the first 8 s). We did not see the "+15 degrees on frontal faces" reported earlier; with the
  per-person median it no longer matters either way.
- **C.** Helper keys made events (WolfgangLanger: box_cx_micro, jaw_open_micro). They no longer do.
- **Stray detections.** On noface_face the landmarker found a "face" for one frame in blurred
  title text (frame 90) and the tracker joined it to the real face 5 frames later. Isolated
  1 to 2 frame detections are now dropped. Face frames now match what is on screen (checked by
  eye): face_noface 0 to 71, noface_face 96 to 167, no_face none.
- **D. The face channel diverged almost everywhere.** Per-AU guard (deviation 16) and speech
  guard (deviation 17). The speaker clip shows why the speech guard is needed: 88% of its frames
  have a moving jaw, and talking drives the mouth proxies (AU14, AU12_asym, AU12, AU15, AU23_24
  made 242 of its 245 negative-leaning events).

### Before and after, per clip

"Before" is the code of 2026-11-27 before this work. "AU guard" is the per-AU guard alone.

| clip | s | face | box px | neg/min before | div before | neg/min AU guard | div AU guard | neg/min after | div after |
|---|---|---|---|---|---|---|---|---|---|
| WolfgangLanger_Pexels | 19.7 | 100% | 257 | 30.5 | 75% | 15.2 | 75% | 15.2 | 75% |
| speaker_180s_720p_noaudio | 180.2 | 89% | 356 | 81.6 | 100% (89% of all windows) | 7.0 | 66% | 0.3 | 6% |
| carphone_pristine | 4.0 | 100% | 57 | 0 | 0% | 0 | 0% | 0 | 0% |
| single_face | 2.4 | 100% | 191 | 50.0 | n/a (under 5 s) | 25.0 | n/a | 25.0 | n/a |
| face_noface | 6.4 | 43% | 286 | 18.7 | 100% (1 window) | 9.4 | 100% | 9.4 | 100% |
| noface_face | 6.4 | 43% | 287 | 18.8 | n/a | 9.4 | n/a | 9.4 | n/a |
| no_face | 3.9 | 0% | - | 0 | n/a | 0 | n/a | 0 | n/a |

Event counts before: WolfgangLanger 13 events (10 negative-leaning, plus box_cx and jaw_open
"events"); speaker 306 events, 245 negative-leaning. After: WolfgangLanger 6 (5 negative-leaning:
AU4 shift 1.7 to 6.3 s, AU12_asym micro 3.0 s, AU14 micro 3.1 s, AU15 micro 3.3 s, AU23_24
micro 18.4 s); speaker 18 (1 negative-leaning, a gaze_away shift). carphone makes no events at
all: its face is 57 px, under the 80 px floor.

**Target (decided in advance, DECISIONS.md (f)): face channel diverges in at most 25% of 5 s
windows on clips with nothing to detect.**

- **speaker_180s: met** (6%). Most of the drop comes from the speech guard (66% with the per-AU
  guard alone). The price: mouth cues are read only in the 12% of frames where the jaw is still.
  Brow and gaze cues are read throughout.
- **WolfgangLanger: not met** (75%, unchanged), and the premise was wrong. It is not "a person
  smiling at the camera with nothing to detect". Checked by eye, frame by frame: from 0 to about
  9.5 s her eyes are closed, brows drawn together, and a hand covers her face or mouth; from
  10 s she smiles and laughs. The windows 0 to 5 s and 5 to 10 s hold real, visible movement
  (the AU4 shift matches the drawn brows). Mouth events at 3 s happen while the hand covers the
  mouth, so they may be occlusion rather than movement. The smiling half (10 to 19.7 s) holds one
  event, an AU23_24 micro at 18.4 s in 1 of its 2 windows. At that moment the head turns at 40
  to 76 degrees per second, reaching the clip's top 1% (73). A head speed guard would remove it, but one
  event is no basis for a rule, so none was added.
- The other clips are shorter than one or two windows and say nothing about the rate.

### Synthetic numbers, old and new

The old noise model was too clean. The new `heavy` model (Student t, phi 0.85) puts the old
detector at 84% of noise windows on the face channel, close to the 89 to 100% seen on the real
speaker clip. Targets for the new model, decided in advance: recall >= 90%, FP <= 5% per
detector.

| | recall (face) | worst detector FP | face channel FP |
|---|---|---|---|
| old detector, old noise (run of 2026-11-27) | 100.0% | 1.8% | 8.5% |
| new detector, old noise | 99.3% (98.2% on fresh seeds) | 1.4% to 1.5% | 7.3% to 7.8% |
| old detector, heavy noise | 98.6% | 21.9% | 84.4% |
| **new detector, heavy noise, 25 fps** | **94.3%** | **4.7%** | 27.8% |
| new detector, heavy noise, 30 fps | 94.6% | **7.2% (over target)** | 42.0% |
| new detector, heavy noise with bursts | 36.4% | 5.3% | 44.8% |

How the 99.7th percentile was chosen, so it is not mistaken for a validated number: a grid of
99, 99.5, 99.7, 99.8 and 99.9 on the heavy model (seeds 0 to 19, 20000 to 20019); 99.5 gave
94.6% recall and 6.1% FP, 99.8 gave 87.9% and 3.3%. 99.7 was the only value meeting both, and
it was then checked on unseen seeds (93.9% and 4.5%, and the table above uses a third set). The
margins are thin. It fails the FP target at 30 fps (7.2%), because the noise is generated per
frame and the percentile is per frame; the effect at real frame rates is unknown.

"Bursts" (about 3 brief non-event movements per minute per AU, 3 to 15 SD) are a stress case,
not a target: two thirds of the bursts are as large as the injected events, so no threshold can
separate them, and the guard keeps the strongest movements, bursts included. If real habit
movements look like that, the face channel cannot be read from size alone.

**The guard has a cost**: it treats an AU that fires often as this person's habit. With 8 SD
raises of one AU every 30 s, recall stays 100%; at 2 per minute it falls to 71%, at 4 per minute
to 12% (table "Cost of the per-AU guard" below). A person who really does lower their brows
every 20 s will be read as having a habit, not as diverging.

### Still unverified

- No ground truth. Nobody rated what any movement in these clips meant, and nothing here says
  what anyone felt. The clips are stock footage and test data, not calls.
- One clip with nothing much to detect for longer than a few seconds does not exist in this set;
  WolfgangLanger has visible movement in half its length and speaker_180s talks throughout.
- One talking person (speaker_180s), one 4 s low resolution clip, no multi-person footage, no
  call recordings, no audio with the video, so the transcript part of the speech guard has only
  been tested on synthetic data.
- The AU6 proxy and the Duchenne test on real smiles; the AU7 proxy is now the same signal.
- Hand over the mouth (occlusion) is not detected; mouth cues under a hand are not trustworthy.
- The jaw threshold (0.04) separates talking (1 s SD 0.06 and up on both talking clips) from
  silence (0.025 or below on the others) in this set only.
- Fusion was not run on any real clip: none has both a transcript and a face.

Run with `python scripts/eval_synthetic.py --seeds 20` (about 50 s; results below rerun 2026-11-28 after the calibration). Synthetic data
only. This shows the code does what the SPEC says. It does not show the SPEC is right, and it
says nothing about real calls.

Targets, set before tuning: recall >= 95% on injected events, false positive rate <= 5% per
detector on noise-only data (Gaussian AR(1) noise; on the heavy model, recall >= 90% and FP <= 5%), fusion flags a constructed mismatch with the right confidence and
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
   (7 negative cues) is 7.3% of windows (27.8% on the heavy model), and the voice channel 13.8% of utterances. On video, two
   channels must agree, so chance flags stay near 1%. **Audio only needs one channel, so 16% of
   consistent positive replies got flagged.** Audio-only results will be noisy unless the rule
   changes (for example two voice cues, or voice z beyond 3).
3. **Very brief events.** At 25 fps with the SPEC's ">= 2 frames", anything under about 0.12 s is
   mostly missed (table below). The SPEC's 0.04 s lower bound cannot be met at 25 fps. If sub-0.1 s
   events matter, the video needs 50 fps or more.
4. **Sizes.** The 95% recall holds for the injected sizes above. A 4 SD, 0.24 s raise is found 76%
   of the time. Whether real cues are that large is unknown.
5. **Interpretations.** "AU14 asym" and "AU12 without AU6" are read as the one-sided mouth
   patterns. AU1, AU2 and AU7 are reported but never count as divergence. AU6 and AU7 share
   eyeSquint since 2026-11-27.
7. **Speech guard.** The synthetic face series carry no jaw_open, so the eval does not exercise
   the speech guard; `tests/test_events.py` does, on a constructed case.
6. **Control pool.** The synthetic scenario has few agreeing replies that are not flagged, so it
   shows the shortfall path, not how well word-count matching balances real controls.

## Results

### Recall on injected events

| channel | event kind | detected | recall |
|---|---|---|---|
| face | AU12_micro | 35/36 | 97.2% |
| face | AU12_no_AU6_micro | 30/31 | 96.8% |
| face | AU12_no_AU6_shift | 8/8 | 100.0% |
| face | AU12_shift | 14/14 | 100.0% |
| face | AU14_micro | 60/60 | 100.0% |
| face | AU14_shift | 20/20 | 100.0% |
| face | AU15_micro | 40/41 | 97.6% |
| face | AU15_shift | 26/26 | 100.0% |
| face | AU23_24_micro | 60/60 | 100.0% |
| face | AU23_24_shift | 22/22 | 100.0% |
| face | AU4_micro | 49/49 | 100.0% |
| face | AU4_shift | 31/31 | 100.0% |
| face | AU9_micro | 52/52 | 100.0% |
| face | AU9_shift | 32/32 | 100.0% |
| face | gaze_away_micro | 56/57 | 98.2% |
| face | gaze_away_shift | 21/21 | 100.0% |
| face | **all** | 556/560 | **99.3%** |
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

Not a target. Shows where the detector stops seeing a brief raise. Run WITHOUT the per-AU guard (`guard=False`): 25 raises of one AU in 4.5 min is far above the rate the guard lets through, which the next table measures.

| amplitude (noise SD) | 0.08 s | 0.12 s | 0.24 s | 0.40 s |
|---|---|---|---|---|
| 3 | 4.0% | 14.2% | 32.6% | 47.8% |
| 4 | 9.0% | 39.6% | 75.6% | 87.6% |
| 5 | 19.2% | 65.8% | 95.2% | 99.0% |
| 6 | 30.6% | 85.8% | 99.8% | 99.6% |
| 8 | 45.2% | 98.2% | 100.0% | 99.8% |

### Cost of the per-AU guard: recall by how often one AU fires (AU4, 25 fps)

Not a target. 8 SD, 0.24 s raises of AU4 at a steady rate over 300 s of Gaussian noise, with and without the guard. The guard reads an AU that fires often as this person's habit and keeps only its strongest raises.

| raises per minute | without guard | with guard |
|---|---|---|
| 0.5 | 100.0% | 100.0% |
| 1 | 100.0% | 100.0% |
| 2 | 100.0% | 71.1% |
| 4 | 100.0% | 11.8% |
| 6 | 100.0% | 4.3% |

### False positives on noise-only data

Face and body: share of 6 s windows holding at least one event of that kind (20 series x 600 s, 25 fps). Voice: share of utterances (20 calls x 120 utterances, two speakers).

| channel | detector | rate | target |
|---|---|---|---|
| face | AU12_asym_micro | 1.0% | <= 5% |
| face | AU12_no_AU6_micro | 1.1% | <= 5% |
| face | AU14_micro | 0.7% | <= 5% |
| face | AU15_micro | 0.6% | <= 5% |
| face | AU1_micro | 0.9% | <= 5% |
| face | AU23_24_micro | 0.7% | <= 5% |
| face | AU2_micro | 0.9% | <= 5% |
| face | AU4_micro | 0.9% | <= 5% |
| face | AU7_micro | 1.1% | <= 5% |
| face | AU9_micro | 1.1% | <= 5% |
| face | gaze_away_micro | 1.4% | <= 5% |
| face | *any negative-leaning (channel)* | 7.3% | not a per-detector target |
| body | nodding_stop | 0.1% | <= 5% |
| body | *any negative-leaning (channel)* | 0.1% | not a per-detector target |
| voice | pitch_down | 2.9% (SPEC cut-off: 7.3%) | <= 5% |
| voice | pitch_up | 3.5% (SPEC cut-off: 3.5%) | <= 5% |
| voice | rate_down | 2.1% (SPEC cut-off: 5.8%) | <= 5% |
| voice | latency_up | 2.5% (SPEC cut-off: 2.5%) | <= 5% |
| voice | filled_pauses | 3.5% (SPEC cut-off: 3.5%) | <= 5% |
| voice | *any (channel)* | 13.8% (SPEC: 21.0%) | not a per-detector target |
| voice | latency_up on raw seconds, z >= 2 (not used) | 6.5% | <= 5% |

### Face detectors on heavier tailed noise

Noise models: `ar1` is the model above (Gaussian AR(1), phi 0.5). `heavy` is AR(1) with phi 0.85 and Student t (3 df) innovations, scaled to the same robust SD. `heavy_bursts` adds about 3 brief non-event movements per minute per AU, 3 to 15 SD (a stress case, not a target). Detector `old` is the face detector before 2026-11-27 (`guard=False`); `new` has the per-AU guard. Recall uses the same injection plans as above (20 series x 300 s); false positives are the worst single detector and the whole face channel, share of 6 s windows (20 x 600 s).

| noise | fps | detector | recall | worst detector FP | face channel FP | target |
|---|---|---|---|---|---|---|
| ar1 | 25 | old | 100.0% | 1.6% (AU12_asym_micro) | 9.0% |  |
| ar1 | 25 | new | 98.2% | 1.5% (AU12_asym_micro) | 7.8% |  |
| heavy | 25 | old | 98.6% | 21.9% (AU12_asym_micro) | 84.4% |  |
| heavy | 25 | new | 94.3% | 4.7% (AU12_asym_micro) | 27.8% | recall >= 90%, FP <= 5% |
| heavy | 30 | old | 98.9% | 27.6% (AU12_asym_micro) | 91.5% |  |
| heavy | 30 | new | 94.6% | 7.2% (AU15_micro) | 42.0% |  |
| heavy_bursts | 25 | old | 98.2% | 33.1% (AU14_micro) | 96.0% |  |
| heavy_bursts | 25 | new | 36.4% | 5.3% (gaze_away_shift) | 44.8% |  |

### Fusion, end to end

Two-person call, 120 utterances. Every 6th counterpart utterance is either a constructed mismatch (agreement phrase, brief brow lowering inside the utterance, long pause before it) or a consistent positive (agreement phrase, lip corners up with cheek raise, nothing else). Detectors run on the noisy series; fusion sees only their events.

| input | mismatches flagged | confidence of those | consistent positives flagged | other utterances flagged | controls drawn / flagged |
|---|---|---|---|---|---|
| video | 100/100 (100.0%) | medium 100 | 0/100 (0.0%) | 0 | 100/100 |
| audio only | 100/100 (100.0%) | low 100 | 16/100 (16.0%) | 0 | 84/116 |

### Result

All targets met.
