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


def test_variable_frame_rate_clip_runs_on_real_timestamps(tmp_path):
    """Pose runs on the face pass's real frame times. 20 ms and 100 ms frames in one clip must
    give MediaPipe strictly increasing timestamps and a series on the same time axis."""
    import shutil
    import subprocess

    import cv2

    from sixthai.body import MODEL_PATH, analyse_body
    from sixthai.face import read_frame_times
    from sixthai.types import AU_KEYS, FaceSeries

    if shutil.which("ffmpeg") is None or not MODEL_PATH.exists():
        pytest.skip("ffmpeg or pose model absent")
    cfr = tmp_path / "cfr.avi"
    w = cv2.VideoWriter(str(cfr), cv2.VideoWriter_fourcc(*"MJPG"), 25, (64, 64))
    for i in range(30):
        w.write(np.full((64, 64, 3), i * 8, np.uint8))
    w.release()
    expr = "if(lt(N,10),N*0.04,if(lt(N,20),0.4+(N-10)*0.1,1.4+(N-20)*0.02))/TB"
    vfr = tmp_path / "vfr.mkv"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(cfr), "-vf",
                    f"settb=1/1000,setpts='{expr}'", "-fps_mode", "passthrough",
                    "-enc_time_base", "1/1000", "-c:v", "libx264", "-bf", "0",
                    "-pix_fmt", "yuv420p", str(vfr)], check=True)
    t, fps = read_frame_times(str(vfr))
    n = len(t)
    nan = np.full(n, np.nan)
    au = {k: nan.copy() for k in [*AU_KEYS, "box_cx", "box_cy"]}
    face = FaceSeries(0, t, fps, au, nan.copy(), np.zeros(n), nan.copy(), nan.copy(), nan.copy())
    (body,) = analyse_body(str(vfr), [face])
    assert np.array_equal(body.t, t) and body.t[-1] == pytest.approx(1.58, abs=0.003)
    assert np.isnan(body.torso_size).all()        # blank frames: nothing guessed
