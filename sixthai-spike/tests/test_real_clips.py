"""Checks on real clips in fixtures/private/real/ (gitignored, see SOURCES.txt there).

Each test skips when its clip is absent, so the public repo runs without them. Frame ranges
were read off the frames by eye on 2026-11-27. The speaker clip takes a few minutes.
Movement signals only: nothing here says what anyone felt.
"""
from functools import cache
from pathlib import Path

import numpy as np
import pytest

from sixthai.events import detect_face_events, face_divergence_fraction

REAL = Path(__file__).resolve().parent.parent / "fixtures" / "private" / "real"
TARGET = 0.25   # DECISIONS.md 2026-11-27, a working bar, not a validated one


def clip(name: str) -> Path:
    p = REAL / name
    if not p.exists():
        pytest.skip(f"{name} absent")
    return p


@cache
def faces_of(name: str):
    from sixthai.face import analyse_faces

    return analyse_faces(str(clip(name)))


def main_face(faces):
    return max(faces, key=lambda f: int(np.isfinite(f.box_h).sum()))


def seen_frames(name: str) -> np.ndarray:
    faces = faces_of(name)
    assert len(faces) == 1, [f.face_id for f in faces]
    return np.flatnonzero(np.isfinite(faces[0].box_h))


def test_no_face_clip_gives_no_face_and_no_crash():
    faces = faces_of("no_face.mp4")
    assert faces == []
    assert detect_face_events(faces, {"S2": 0}) == []


def test_face_then_no_face():
    """Face on screen in frames 0 to 71, then black and a title card. The landmarker also
    finds a 'face' for one frame (164) in blurred title text; it must not survive."""
    seen = seen_frames("face_noface.mov")
    assert seen.min() >= 0 and seen.max() <= 71
    assert seen.size >= 0.9 * 72


def test_no_face_then_face():
    """Title card until frame 95, face in frames 96 to 167, black frame 168. A one frame
    'face' in the title text at frame 90 must not join the real track."""
    seen = seen_frames("noface_face.mov")
    assert seen.min() >= 96 and seen.max() <= 167
    assert seen.size >= 0.9 * 72


def test_wolfgang_au6_moves_with_smiles_and_rate_is_bounded():
    """One person, 19.7 s, no speech. 0 to about 9.5 s: eyes closed, brows drawn together, a
    hand over the face or mouth. From 10 s: smiling and laughing. The first half has visible
    movement, so the 25% target is NOT asserted on the whole clip (docs/EVAL.md)."""
    faces = faces_of("WolfgangLanger_Pexels.mp4")
    f = main_face(faces)
    smile = f.au["AU12"] > 0.5
    assert smile.sum() > 100
    assert np.nanmedian(f.au["AU6"][smile]) > 0.2          # was exactly 0 before fix A
    assert np.nanmedian(f.au["gaze_away"]) < 0.5            # was 1.06 before fix B
    ev = detect_face_events(faces, {"S2": f.face_id})
    neg = [e for e in ev if e.negative_leaning]
    assert len(neg) / (f.t[-1] / 60) <= 20                  # was 30.5 per minute
    assert not [e for e in ev if e.kind.startswith("AU12_no_AU6")]
    assert len([e for e in neg if e.start >= 10.0]) <= 1    # the smiling half


def test_speaker_clip_face_channel_meets_target():
    """180 s, one person talking, no audio track. Before: 81.6 negative-leaning events per
    minute and a diverging face channel in 89% of 5 s windows."""
    faces = faces_of("speaker_180s_720p_noaudio.mp4")
    f = main_face(faces)
    assert np.nanmedian(f.au["AU6"]) > 0.1                  # cheekSquint is 0 here too
    ev = detect_face_events(faces, {"S2": f.face_id})
    duration = float(f.t[-1])
    frac = face_divergence_fraction(ev, "S2", duration, face=f)
    assert frac is not None and frac <= TARGET
    assert face_divergence_fraction(ev, "S2", duration) <= TARGET


# ---------------------------------------------------------------- optical-flow spotter
@cache
def flows_of(name: str):
    from sixthai.flowspot import analyse_flow

    return analyse_flow(str(clip(name)), faces_of(name))


def test_speaker_clip_combined_face_channel_meets_target():
    """The face channel as the engine builds it (blendshape plus flow events) must stay at or
    under the working bar on the talking clip, which was the held-out clip for the flow
    settings (docs/EVAL.md, "Optical-flow spotter")."""
    from sixthai.flowspot import detect_flow_events

    faces = faces_of("speaker_180s_720p_noaudio.mp4")
    f = main_face(faces)
    assert f.landmarks is not None
    smap = {"S2": f.face_id}
    ev = detect_face_events(faces, smap) + detect_flow_events(
        flows_of("speaker_180s_720p_noaudio.mp4"), faces, smap)
    duration = float(f.t[-1])
    frac = face_divergence_fraction(ev, "S2", duration, face=f)
    assert frac is not None and frac <= TARGET


def test_wolfgang_injected_brow_shift_is_found_in_the_still_half():
    """A known 6 px, 0.2 s downward shift of the left brow region, put into the decoded frames
    of the smiling half (no re-encoding), is found as a downward brow event. This checks the
    measurement on real skin texture; it says nothing about real expressions."""
    import cv2

    from sixthai import flowspot as F
    from sixthai.synth import shift_region

    name = "WolfgangLanger_Pexels.mp4"
    faces = faces_of(name)
    f = main_face(faces)
    cap = cv2.VideoCapture(str(clip(name)))
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    nf = round(0.2 * f.fps)
    starts = [round(s * f.fps) for s in (11.0, 13.0, 15.0, 17.0)]
    for s in starts:
        for i in range(s, s + nf):
            lm = f.landmarks[i]
            iod, roll = F.iod_and_roll(lm)
            c = F._pts(lm, F.ROI_POINTS["brow_l"][0]).mean(0)
            frames[i] = shift_region(frames[i], (float(c[0]), float(c[1])), 0.35 * iod,
                                     -np.sin(roll) * 6.0, np.cos(roll) * 6.0)
    flows = F.flow_from_frames(frames, faces)
    ev = [e for e in F.detect_flow_events(flows, faces, {"S2": f.face_id}, guard=False)
          if e.details["roi"] == "brow_l"]
    found = [s for s in starts if any(e.start <= f.t[s + nf] + 0.1 and e.end >= f.t[s] - 0.1
                                      and e.details["direction"] == "down" for e in ev)]
    assert len(found) >= 3, len(found)
