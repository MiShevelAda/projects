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
20. Optical-flow events (`sixthai/flowspot.py`, 2026-11-27) count in the face channel (SPEC silent: it names only blendshape AU proxies). Negative-leaning only for brow down or inward (AU4), nose up (AU9) and mouth corner down (AU15). Base threshold z 3.5 on the detrended displacement (blendshape micro events use 3.0), then the same per-call guard as deviation 16 and the speech guard of deviation 17 on the mouth corner and chin regions. See "Optical-flow spotter (2026-11-27)".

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

## Optical-flow spotter (2026-11-27)

`sixthai/flowspot.py`, run 2026-11-27 and 2026-11-28. It reports where and when a small face
region moved briefly. It never says what a movement means, and nothing below says what anyone
felt.

**Licence rule.** Written from scratch on standard OpenCV calls (DIS optical flow,
`cv2.calcOpticalFlowFarneback` for the comparison, `cv2.remap` for injection). The ideas come
from published spotting methods, cited by name only: the "main directional mean optical flow"
family and the feature-difference approach to spotting. No code from SoftNet-SpotME,
AUW-GCN, the MEGC baselines, Micron-BERT or any other spotting repository was cloned, opened
or copied.

### How it works

1. sixthai.face now keeps 44 mesh points per frame (`FaceSeries.landmarks`, default None, so
   old caches and the API still load; the engine cache tag went from "1" to "2").
2. A second decoding pass. For each pair of frames, DIS flow on a crop around the face, scaled
   down so the eyes are 64 px apart. Head motion is a similarity fit (shift, scale, in-plane
   rotation) on 8 rigid patches (between the eyes, upper forehead, sides of the face) with one
   round of outlier rejection. Its prediction is taken away from the mean flow in 8 regions:
   left and right brow, left and right upper eyelid, nose, left and right mouth corner, chin.
   Motion is in units of the eye distance (IOD), in the face's own frame.
3. Per region, the motion is summed into a displacement and a 1.2 s rolling median is taken
   away. A held change cancels out, so only a movement that goes and comes back remains.
   Robust z per direction (x across, y along the face), each against its own spread in the
   call (floor 0.002 IOD). A micro event is z >= 3.5 for at least 2 frames and at most 0.5 s,
   settling on both sides (the same rule as the blendshape micro events), and at least 0.004
   IOD. Then the blendshape guard: the threshold rises to 1.092 x the region's own 99.7th
   percentile when the call is long enough, a 1 s refractory period, and at most 3 per region
   per minute. Mouth corner and chin regions are silent while the jaw moves or the person
   speaks. Brow and eyelid regions are silent within 0.1 s of a blink. Every region is silent
   while the head shifts faster than 1 IOD per second.
4. Direction is down, up, inward or outward (towards or away from the middle of the face).
   `negative_leaning` is True only for brow down or inward (AU4), nose up (AU9) and mouth
   corner down (AU15). Everything else, every eyelid movement and every chin movement is
   recorded with `negative_leaning` False. Lip press is not read by flow.
5. Events are channel "face", kind `flow_brow_micro`, `flow_eyelid_micro`, `flow_nose_micro`,
   `flow_mouth_corner_micro` or `flow_chin_micro`, with region, direction and size in
   `details`. They are wired into `sixthai.run` phase 2 (cached in `flow.pkl`), so the API
   worker gets them with no change. Engine setting `FLOW_SPOTTER` (environment, default OFF, see DECISIONS (i));
   it is part of the manifest, so switching it drops that recording's caches.

### Frame-rate limit

An event needs at least 2 frames. **The shortest movement it can report is 0.08 s at 25 fps
and 0.067 s at 30 fps, and a 1-frame movement is never reported.** The SPEC's lower bound of
0.04 s cannot be met at video call rates. The lab datasets these methods were validated on are
filmed at 100 to 200 fps (CASME II, SAMM); CAS(ME)^2 is 30 fps. A video call gives 25 to 30 at
best, so the measurements below are the most this can do, not a match for lab numbers.

### Choice of flow method, and speed

Measured on WolfgangLanger (472 frames, 640x360), before any tuning:

| method | ms per frame | brow, median detrended displacement (IOD) | p99 |
|---|---|---|---|
| DIS, medium preset | 5.9 | 0.0028 to 0.0036 | 0.028 |
| Farneback | 10.1 | 0.0070 to 0.0077 | 0.060 to 0.063 |

DIS was chosen: faster and half the noise on the brows. On generated frames both remove head
shift, rotation and scale to under 0.1 px.

Speed on this 4-CPU machine (`python scripts/real_clip_rates.py --cache DIR` on an empty
cache), speaker_180s (1280x720, 29.97 fps, 180.2 s): face stage 85.7 s (0.48x), flow stage
33.1 s (0.18x), **face plus flow 0.66x real time** (target at most 1.0x). WolfgangLanger: 0.47x.

### Tune clip and test clip

**Tuned on WolfgangLanger, tested on speaker_180s.** WolfgangLanger is the expressive clip:
eyes closed, brows drawn together and a hand over the face for the first 9.5 s, then smiling
and laughing. It is a poor clip for tuning and the only one besides the test clip that is
longer than 7 s. The grid (z 3.0 / 3.5 / 4.0, amplitude floor 0.004 / 0.006 / 0.008 IOD,
detrend 0.8 / 1.2 s, head speed 0.5 / 1.0 IOD/s) was scored on its injected brow recall and on
the combined face channel of the clean clip. Only z >= 3.5 with detrend 1.2 s and head speed
1.0 kept the combined channel at the blendshape level (75%) with no flow event in the smiling
half; z 3.5 was chosen over 4.0 for recall. Settings were frozen before the test clip was
scored.

After the freeze, the test clip made **no flow event at all**. To find out why, the test clip
was looked at, so for what follows it is no longer a clean held-out clip: the per-call guard
raised every region's threshold to z 8 to 19, because a talking face moves its brows and turns
its head (frames with brow z above 8 had a median yaw speed of 13 degrees per second, against 5
elsewhere). Two fixes were tried on it and **neither was adopted**: an affine head fit (the
tails were equal or heavier) and a mask on pose rotation speed (it seemed to work, but only
because masking a third of the frames left too few for the tail estimate, so the threshold fell
back to its base). The 6 px amplitude was added to the test clip's injections after this, to
show where detection starts. No detector setting was changed on the test clip.

### Injected motion on real footage

`python scripts/flow_inject_eval.py CLIP --fps F --mode dense|sparse --seed S --store DIR`,
then `--report`. The clip is resampled by nearest frame (WolfgangLanger is 23.98 fps, so both
25 and 30 repeat frames; speaker_180s is native at 30 and resampled to 25). A brow (radius 0.35
IOD) or mouth corner (0.15 IOD) region is moved down by a known number of px, full shift inside
the radius, smooth falloff to 1.5 x radius, for a known number of frames, placed from the
clip's own landmarks. The video is written with libx264 crf 18 to /tmp and deleted after.
A detector "finds" an injection when an event of that region (flow) or of a brow AU (AU1, AU2,
AU4) or mouth AU (AU12, AU12_asym, AU14, AU15, AU23_24) (blendshape) overlaps it within 0.1 s.
"Chance" is the same windows on the same resampled clip without injection: an event lands
there anyway.

**Dense** mode puts an injection every second (each region every 4 s), far above what the
per-call guard lets through, so detectors run with that guard off (like the sensitivity table
in "Results"). Flow keeps its speech, blink and head guards. WolfgangLanger 10 seeds per rate
(170 injections), speaker_180s 2 seeds per rate (320). Cells hold 14 to 31 injections each,
so single cells move by 10 points or more between seeds.

Brow region, flow recall / chance / blendshape recall, 1 to 3 px pooled:

| frames (s) at 25 fps | WolfgangLanger (tune) | speaker_180s (test) |
|---|---|---|
| 1 (0.04) | 11% / 11% / 17% | 21% / 31% / 48% |
| 2 (0.08) | 37% / 5% / 63% | 13% / 13% / 47% |
| 3 (0.12) | 41% / 12% / 47% | 21% / 8% / 33% |
| 5 (0.20) | 53% / 24% / 29% | 25% / 29% / 50% |
| 10 (0.40) | 37% / 5% / 37% | 27% / 23% / 62% |
| 2 or more | **42% / 11%** | **22% / 19%** |

| frames (s) at 30 fps | WolfgangLanger (tune) | speaker_180s (test) |
|---|---|---|
| 1 (0.033) | 17% / 11% / 17% | 34% / 31% / 48% |
| 2 (0.067) | 37% / 5% / 63% | 13% / 7% / 47% |
| 4 (0.133) | 41% / 12% / 47% | 29% / 25% / 29% |
| 6 (0.20) | 59% / 24% / 29% | 38% / 33% / 46% |
| 12 (0.40) | 32% / 5% / 37% | 31% / 19% / 62% |
| 2 or more | **42% / 11%** | **29% / 22%** |

speaker_180s brow at 6 px (8 or 9 per cell): 25 fps 2f 62% (chance 12%), 3f 50% (0%), 5f 56%
(11%), 10f 44% (22%), all 2 or more 53% against 12%; 30 fps 50% against 15%. Direction read
"down" on 93% of found brow injections on WolfgangLanger and 94 to 100% at 6 px on
speaker_180s; at 1 to 3 px on speaker_180s only 40 to 46%, which is what chance hits look like.

**The blendshape detector's recall equals its own chance line in every cell (within 5 points
on 15 or more injections).** A local warp barely changes the blendshape scores, so this is
expected, and it is not evidence that flow is better at catching real expressions. The two
detectors measure different things and only flow was tested on a movement it can see.

Mouth corners: on WolfgangLanger flow recall equals chance (57% / 55% at 25 fps, 49% / 52% at
30): the mouth moves all the time while she laughs. On speaker_180s flow finds **none** (0 of
160 at each rate), because the speech guard silences the mouth while the jaw moves (88% of frames); with
the speech guard off it finds 7 to 31% against 7 to 21% chance.

**Sparse** mode, the detectors as deployed (one injection per region every 30 s): flow found
0 of 8 brow injections on WolfgangLanger and 0 of 11 on speaker_180s at each rate, 6 px
included. On speaker_180s the per-call threshold sits at z 8 to 19, which is about 16 px on the
brows, so no 1 to 6 px movement can pass. On WolfgangLanger (19.7 s) the budget is 1 event per
region and it goes to the clip's own larger movements.

### False alarms without injection

"Div" is the share of 5 s windows with a negative-leaning face event, counting windows with a
face in at least half the frames. Before: blendshape events only. After: blendshape and flow.

| clip | fps | neg/min before | flow neg/min | div before | div after |
|---|---|---|---|---|---|
| speaker_180s (test) | 29.97 native | 0.3 | 0.0 (0 flow events) | 6% | **6% (bar met)** |
| speaker_180s | 25 resampled | 0.3 | 0.0 | 6% | 6% |
| WolfgangLanger (tune) | 23.98 native | 15.2 | 3.0 (1 mouth corner down) | 75% | 75% |
| WolfgangLanger | 25 resampled | 15.2 | 9.1 | 75% | 100% |
| WolfgangLanger | 30 resampled | 15.3 | 6.1 | 75% | 100% |

The short clips (under 7 s) make flow events but none negative-leaning. The resampled
WolfgangLanger copies are re-encoded and repeat frames; both push its combined channel to 100%
(4 windows), which is a reminder that the bar has been checked on one talking clip only.

### What it can and cannot catch

- Cannot: anything of 1 frame (0.04 s at 25 fps, 0.033 s at 30), at any size.
- Cannot, as deployed on a talking face: any brow movement under about 16 px. The per-call
  guard reads the person's own brow and head movement as the noise floor.
- Can, with the guard off: a 6 px brow shift of 2 to 12 frames about half the time on a talking
  face, and a 1 to 3 px shift about 40% of the time on a face that is not talking; 1 to 3 px
  on a talking face is close to chance.
- Mouth corner and chin: silent while the person talks, and at chance on a laughing face.

### Still unverified

- No real micro-expression was tested. Injected warps are a known movement of pixels; real
  skin folds, stretches and changes shading, which flow may read differently.
- No ground truth about what any movement meant, and no call recording. Two clips, one tune and
  one test, and the test clip was looked at after the freeze.
- The guard settings come from the blendshape detector; whether they suit flow is unknown.
  With them, flow is almost silent on long talking clips.
- Out-of-plane head turns leak into the regions; no stabilisation tried here removes them.
- Whether flow events help the blind rating test at all. See below.

### How to judge it

Treat flow as a separate signal, `face_flow`, that the blind rating test compares with and
without. `find_moments(..., use_flow=True)` is the default; `use_flow=False` drops every flow
event. Every moment carries `flow = {"flow_on", "flow_event_in_window",
"flagged_without_flow"}`, written to `sealed/key.json` and the sealed moments only, never to
the rating sheet or the console. After rating, split the flagged moments by
`flagged_without_flow`: if the moments that exist only because of flow are rated useful no more
often than controls, leave `FLOW_SPOTTER` off.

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
