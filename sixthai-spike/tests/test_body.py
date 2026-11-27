from pathlib import Path

import numpy as np
import pytest

from sixthai.body import match_poses_to_faces, pose_features, smooth_nan


def _lms(vis_shoulders=1.0):
    lms = [(0.5, 0.5, 0.0)] * 33
    lms = list(lms)
    lms[0] = (0.5, 0.3, 1.0)
    lms[11] = (0.7, 0.7, vis_shoulders)
    lms[12] = (0.3, 0.7, vis_shoulders)
    lms[15] = (0.5, 0.4, 1.0)
    lms[16] = (0.9, 0.9, 0.2)
    return lms


def test_smooth_nan_ignores_nan():
    x = np.array([1.0, np.nan, 3.0, np.nan, np.nan, np.nan, np.nan])
    y = smooth_nan(x, 3)
    assert y[1] == pytest.approx(2.0)
    assert np.isnan(y[5]) and np.isnan(y[6])


def test_match_nearest_and_threshold():
    m = match_poses_to_faces([(0.2, 0.3), (0.8, 0.3)], {5: (0.78, 0.35), 9: (0.22, 0.3)})
    assert m == {5: 1, 9: 0}
    assert match_poses_to_faces([(0.9, 0.9)], {1: (0.1, 0.1)}) == {}


def test_pose_features_visible():
    f = pose_features(_lms(), 1000, 1000)
    assert f["torso"] == pytest.approx(0.4)
    assert f["wrist"] == pytest.approx(100 / 400)  # wrist 100 px below nose, shoulders 400 px apart


def test_pose_features_shoulders_hidden_gives_nan():
    f = pose_features(_lms(vis_shoulders=0.1), 1000, 1000)
    assert np.isnan(f["torso"]) and np.isnan(f["wrist"])


SAMPLE = Path(__file__).resolve().parent.parent / "fixtures" / "private" / "sample_commons.webm"


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample video absent")
def test_smoke_real_video():
    from sixthai.body import analyse_body
    from sixthai.face import analyse_faces

    faces = analyse_faces(str(SAMPLE))
    bodies = analyse_body(str(SAMPLE), faces)
    assert len(bodies) == len(faces)
    assert len(bodies[0].t) == len(faces[0].t)
