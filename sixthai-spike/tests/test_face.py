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
