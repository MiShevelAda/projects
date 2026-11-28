from pathlib import Path

import numpy as np
import pytest

from sixthai.face import (
    FaceTracker,
    blendshapes_to_au,
    build_series,
    head_pose_from_matrix,
    iou,
)
from sixthai.types import AU_KEYS


def test_au_formulas():
    s = {
        "browInnerUp": 0.4, "browOuterUpLeft": 0.2, "browOuterUpRight": 0.4,
        "browDownLeft": 0.1, "browDownRight": 0.3, "cheekSquintLeft": 0.5,
        "cheekSquintRight": 0.1, "mouthSmileLeft": 0.8, "mouthSmileRight": 0.2,
        "mouthDimpleLeft": 0.1, "mouthDimpleRight": 0.6, "mouthPressLeft": 0.2,
        "mouthPressRight": 0.4, "mouthRollLower": 0.2, "jawOpen": 0.7,
    }
    au = blendshapes_to_au(s)
    assert au["AU1"] == pytest.approx(0.4)
    assert au["AU2"] == pytest.approx(0.3)
    assert au["AU4"] == pytest.approx(0.2)
    assert au["AU6"] == pytest.approx(0.3)
    assert au["AU12"] == pytest.approx(0.5)
    assert au["AU12_asym"] == pytest.approx(0.6)
    assert au["AU14"] == pytest.approx(0.6)
    assert au["AU23_24"] == pytest.approx(0.4)
    assert au["jaw_open"] == pytest.approx(0.7)
    assert all(k in au for k in AU_KEYS)


def test_au_missing_keys_default_zero():
    au = blendshapes_to_au({})
    assert all(v == 0.0 for v in au.values())


def test_gaze_eye_part():
    looking_side = {"eyeLookOutLeft": 0.8, "eyeLookInRight": 0.8}
    assert blendshapes_to_au(looking_side)["gaze_away"] > 0.5
    assert blendshapes_to_au({})["gaze_away"] == 0.0


def test_head_pose_identity_and_yaw():
    assert head_pose_from_matrix(np.eye(4)) == pytest.approx((0, 0, 0))
    a = np.radians(30)
    ry = np.eye(4)
    ry[0, 0], ry[0, 2], ry[2, 0], ry[2, 2] = np.cos(a), np.sin(a), -np.sin(a), np.cos(a)
    yaw, pitch, _roll = head_pose_from_matrix(ry)
    assert yaw == pytest.approx(30, abs=1e-6)
    assert pitch == pytest.approx(0, abs=1e-6)


def test_iou():
    assert iou((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert iou((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0


def test_tracker_two_faces_stable_ids():
    tr = FaceTracker()
    seen = []
    for f in range(30):
        a = (100 + f, 100, 200 + f, 220)
        b = (500 - f, 110, 600 - f, 230)
        # input order swaps every frame, ids must follow the boxes
        boxes = [a, b] if f % 2 == 0 else [b, a]
        ids = tr.update(boxes)
        seen.append(dict(zip(["a", "b"] if f % 2 == 0 else ["b", "a"], ids)))
    assert all(s == seen[0] for s in seen)
    assert seen[0]["a"] != seen[0]["b"]


def test_tracker_gap_keeps_id_and_new_face_new_id():
    tr = FaceTracker()
    first = tr.update([(100, 100, 200, 220)])[0]
    for _ in range(5):
        assert tr.update([]) == []
    assert tr.update([(102, 100, 202, 220)])[0] == first
    assert tr.update([(102, 100, 202, 220), (600, 100, 700, 220)])[1] != first


def test_build_series_nan_when_absent():
    au = {k: 0.1 for k in [*AU_KEYS, "jaw_open"]}
    rows = [{0: {"au": au, "box_h": 100.0, "pose": (1.0, 2.0, 3.0)}} if i % 2 == 0 else {}
            for i in range(20)]
    (fs,) = build_series(rows, 25.0)
    assert len(fs.t) == 20
    assert np.isnan(fs.au["AU4"][1]) and fs.au["AU4"][0] == pytest.approx(0.1)
    assert np.isnan(fs.box_h[1]) and fs.conf[1] == 0
    assert "jaw_open" in fs.au


SAMPLE = Path(__file__).resolve().parent.parent / "fixtures" / "private" / "sample_commons.webm"


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample video absent")
def test_smoke_real_video():
    from sixthai.face import analyse_faces

    faces = analyse_faces(str(SAMPLE))
    assert faces
    main = max(faces, key=lambda f: np.isfinite(f.box_h).sum())
    assert np.isfinite(main.box_h).mean() > 0.5


def _rx(deg):
    a = np.radians(deg)
    m = np.eye(4)
    m[1, 1], m[1, 2], m[2, 1], m[2, 2] = np.cos(a), -np.sin(a), np.sin(a), np.cos(a)
    return m


def test_head_pitch_frontal_has_no_180_wrap():
    """A frontal face in a camera frame with y down and z into the scene is diag(1, -1, -1).
    Its pitch must read near 0, not +-180, and a small nod around it must stay small."""
    flip = np.diag([1.0, -1.0, -1.0, 1.0])
    _, pitch, roll = head_pose_from_matrix(flip)
    assert abs(pitch) < 1e-6 and abs(roll) < 1e-6
    for deg in (-10, 10, 25):
        _, p, _ = head_pose_from_matrix(flip @ _rx(deg))
        assert abs(abs(p) - abs(deg)) < 1e-6 and abs(p) <= 90
        _, p, _ = head_pose_from_matrix(_rx(deg))
        assert p == pytest.approx(deg, abs=1e-6)


# ---------------------------------------------------------------- tracks across a look-away
def _row(cx, cy, h=120.0):
    au = {k: 0.1 for k in [*AU_KEYS, "jaw_open"]}
    au["box_cx"], au["box_cy"] = cx, cy
    return {"au": au, "box_h": h, "pose": (0.0, 0.0, 0.0)}


def test_look_away_longer_than_tracker_gap_keeps_one_face():
    """Face A looks away for 2 s (50 frames at 25 fps, past the tracker's 30 frame gap) and
    comes back in the same tile under a new tracker id. Face B is on screen throughout."""
    tr = FaceTracker()
    a, b = (100, 100, 220, 220), (500, 100, 620, 220)
    rows = []
    for f in range(200):
        boxes = [b] if 50 <= f < 100 else [a, b]
        ids = tr.update(boxes)
        row = {}
        for box, fid in zip(boxes, ids, strict=True):
            row[fid] = _row((box[0] + box[2]) / 2 / 800, (box[1] + box[3]) / 2 / 450)
        rows.append(row)
    assert len({fid for r in rows for fid in r}) == 3        # the tracker alone splits A
    series = build_series(rows, 25.0)
    assert len(series) == 2
    left = min(series, key=lambda s: np.nanmean(s.au["box_cx"]))
    seen = np.isfinite(left.box_h)
    assert seen[:50].all() and not seen[50:100].any() and seen[100:].all()


def test_tracks_in_different_tiles_or_overlapping_are_not_merged():
    rows = [{0: _row(0.25, 0.3)} for _ in range(40)]
    rows += [{1: _row(0.75, 0.3)} for _ in range(40)]           # other tile, after a gap
    rows += [{1: _row(0.75, 0.3), 2: _row(0.26, 0.3)} for _ in range(10)]
    rows += [{2: _row(0.26, 0.3), 3: _row(0.25, 0.31)} for _ in range(10)]   # overlap in time
    assert len(build_series(rows, 25.0)) == 3


# ---------------------------------------------------------------- variable frame rate
def test_clean_frame_times_falls_back_on_zero_or_backwards():
    from sixthai.face import clean_frame_times, mp_timestamps_ms

    assert clean_frame_times([0, 0, 0, 0], 25.0) == pytest.approx([0, 0.04, 0.08, 0.12])
    assert clean_frame_times([0, 40, 30, 80, 200], 25.0) == pytest.approx(
        [0, 0.04, 0.08, 0.12, 0.2])
    ms = mp_timestamps_ms(np.array([0.0, 0.0004, 0.0009, 0.04, 0.0405]))
    assert ms == [0, 1, 2, 40, 41]


def test_variable_frame_rate_clip_uses_real_timestamps(tmp_path):
    import shutil
    import subprocess

    import cv2

    from sixthai.face import read_frame_times

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg absent")
    cfr = tmp_path / "cfr.avi"
    w = cv2.VideoWriter(str(cfr), cv2.VideoWriter_fourcc(*"MJPG"), 25, (64, 64))
    for i in range(30):
        w.write(np.full((64, 64, 3), i * 8, np.uint8))
    w.release()
    # 10 frames at 40 ms, 10 at 100 ms, 10 at 20 ms.
    expr = "if(lt(N,10),N*0.04,if(lt(N,20),0.4+(N-10)*0.1,1.4+(N-20)*0.02))/TB"
    vfr = tmp_path / "vfr.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(cfr), "-vf",
                    f"settb=1/1000,setpts='{expr}'", "-fps_mode", "passthrough",
                    "-enc_time_base", "1/1000", "-c:v", "libx264", "-bf", "0",
                    "-pix_fmt", "yuv420p", str(vfr)], check=True)
    t, fps = read_frame_times(str(vfr))
    want = np.r_[np.arange(10) * 0.04, 0.4 + np.arange(10) * 0.1, 1.4 + np.arange(10) * 0.02]
    assert len(t) == 30
    assert np.abs(t - want).max() < 0.003
    assert np.all(np.diff(t) > 0)
    assert fps == pytest.approx(29 / want[-1], rel=0.02)


# ---------------------------------------------------------------- real clip calibration 2026-11-27
def test_au6_falls_back_to_eye_squint_when_cheek_squint_is_dead():
    """On every real clip cheekSquint was exactly 0. AU6 = max(cheekSquint, eyeSquint) means."""
    smile = {"mouthSmileLeft": 0.8, "mouthSmileRight": 0.8, "eyeSquintLeft": 0.4,
             "eyeSquintRight": 0.3, "cheekSquintLeft": 0.0, "cheekSquintRight": 0.0}
    au = blendshapes_to_au(smile)
    assert au["AU6"] == pytest.approx(0.35) and au["AU7"] == pytest.approx(0.35)
    assert blendshapes_to_au({"cheekSquintLeft": 0.6, "cheekSquintRight": 0.6,
                              "eyeSquintLeft": 0.1, "eyeSquintRight": 0.1})["AU6"] == 0.6


def test_blink_drops_the_vertical_gaze_term():
    blink = {"eyeBlinkLeft": 0.9, "eyeBlinkRight": 0.9, "eyeLookDownLeft": 0.9,
             "eyeLookDownRight": 0.9}
    au = blendshapes_to_au(blink)
    assert np.isnan(au["eye_v"]) and au["gaze_away"] == 0.0
    open_eyes = {**blink, "eyeBlinkLeft": 0.1, "eyeBlinkRight": 0.1}
    assert blendshapes_to_au(open_eyes)["eye_v"] == pytest.approx(-0.9)


def test_relative_gaze_ignores_a_constant_pose_offset():
    from sixthai.face import HEAD_DEADBAND_DEG, HEAD_FULL_DEG, relative_gaze

    n = 100
    zeros = np.zeros(n)
    yaw = np.full(n, -14.0)          # camera beside the face: constant offset
    pitch = np.full(n, 15.0)
    g = relative_gaze(zeros, zeros, yaw, pitch)
    assert np.allclose(g, 0.0)
    yaw[50:60] += HEAD_DEADBAND_DEG + HEAD_FULL_DEG / 2   # a real turn away
    g = relative_gaze(zeros, zeros, yaw, pitch)
    assert g[55] == pytest.approx(0.5) and g[10] == 0.0
    yaw[50:60] += 100
    assert relative_gaze(zeros, zeros, yaw, pitch).max() == 1.0   # 0..1 scale
    small = yaw.copy()
    small[50:60] = -14.0 + HEAD_DEADBAND_DEG - 1                   # inside the deadband
    assert relative_gaze(zeros, zeros, small, pitch).max() == 0.0


def test_relative_gaze_nan_where_face_absent_and_eye_part_relative():
    from sixthai.face import relative_gaze

    eh = np.full(50, 0.2)
    eh[:5] = np.nan
    eh[20] = 0.7
    g = relative_gaze(eh, np.full(50, np.nan), np.full(50, np.nan), np.full(50, np.nan))
    assert np.isnan(g[:5]).all() and g[10] == 0.0 and g[20] == pytest.approx(0.5)


def test_build_series_recomputes_gaze_relative_to_own_pose():
    rows = []
    for i in range(60):
        au = blendshapes_to_au({})
        au["box_cx"], au["box_cy"] = 0.5, 0.5
        yaw = 40.0 if 30 <= i < 35 else 10.0     # usual pose is 10 degrees off camera
        rows.append({0: {"au": au, "box_h": 200.0, "pose": (yaw, 15.0, 0.0)}})
    (fs,) = build_series(rows, 25.0)
    assert fs.au["gaze_away"][0] == 0.0 and fs.au["gaze_away"][32] > 0.8


def test_isolated_one_frame_detection_is_dropped():
    """noface_face.mov: one frame 'face' in blurred title text, 5 frames before the real face."""
    rows = [{} for _ in range(90)] + [{0: _row(0.5, 0.4)}] + [{} for _ in range(5)]
    rows += [{0: _row(0.5, 0.4)} for _ in range(72)]
    (fs,) = build_series(rows, 25.0)
    seen = np.flatnonzero(np.isfinite(fs.box_h))
    assert seen.min() == 96 and seen.max() == 167
