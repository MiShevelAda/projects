"""Body analysis: MediaPipe Pose Landmarker, matched to faces by nose position.

Movement only. Where shoulders are not visible (head-and-shoulders webcam crops), the shoulder
based values are NaN rather than guessed.
"""
from __future__ import annotations

import math
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from sixthai.types import BodySeries, FaceSeries

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "pose_landmarker_lite.task"
NOSE, L_SH, R_SH, L_WR, R_WR = 0, 11, 12, 15, 16
MOTION_IDS = [0, 11, 12, 13, 14, 15, 16]
MIN_VIS = 0.5
MAX_MATCH_DIST = 0.3  # normalised image units


def ensure_model(path: Path = MODEL_PATH, url: str = MODEL_URL) -> Path:
    if not path.exists() or path.stat().st_size == 0:
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, path)
    return path


def smooth_nan(x: np.ndarray, window: int) -> np.ndarray:
    """Centred moving mean that ignores NaN. All-NaN windows stay NaN."""
    n = len(x)
    out = np.full(n, np.nan)
    half = max(window // 2, 0)
    for i in range(n):
        seg = x[max(0, i - half): i + half + 1]
        seg = seg[np.isfinite(seg)]
        if seg.size:
            out[i] = seg.mean()
    return out


def match_poses_to_faces(
    noses: list[tuple[float, float]], centres: dict[int, tuple[float, float]],
    max_dist: float = MAX_MATCH_DIST,
) -> dict[int, int]:
    """Greedy nearest match. Returns face_id -> pose index. Both in normalised coordinates."""
    pairs = sorted(
        (math.hypot(nx - fx, ny - fy), pi, fid)
        for pi, (nx, ny) in enumerate(noses)
        for fid, (fx, fy) in centres.items()
    )
    out: dict[int, int] = {}
    used: set[int] = set()
    for d, pi, fid in pairs:
        if d > max_dist:
            break
        if fid not in out and pi not in used:
            out[fid] = pi
            used.add(pi)
    return out


def pose_features(lms: list[tuple[float, float, float]], w: int, h: int) -> dict[str, float]:
    """lms: (x, y, visibility) normalised. Returns raw per-frame values, NaN when unseen."""

    def ok(i: int) -> bool:
        x, y, v = lms[i]
        return v >= MIN_VIS and 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0

    torso = wrist = math.nan
    if ok(L_SH) and ok(R_SH):
        sw_px = math.hypot((lms[L_SH][0] - lms[R_SH][0]) * w, (lms[L_SH][1] - lms[R_SH][1]) * h)
        torso = sw_px / w
        if ok(NOSE) and sw_px > 0:
            ds = [
                math.hypot((lms[i][0] - lms[NOSE][0]) * w, (lms[i][1] - lms[NOSE][1]) * h)
                for i in (L_WR, R_WR) if ok(i)
            ]
            if ds:
                wrist = min(ds) / sw_px
    return {"torso": torso, "wrist": wrist}


def _empty(face: FaceSeries) -> BodySeries:
    n = len(face.t)
    nan = np.full(n, np.nan)
    return BodySeries(face.face_id, face.t, face.fps, nan.copy(), face.pitch.copy(), nan.copy(),
                      nan.copy())


def analyse_body(video_path: str, faces: list[FaceSeries]) -> list[BodySeries]:
    if not faces:
        return []
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    from sixthai.face import mp_timestamps_ms

    fps = faces[0].fps
    n = len(faces[0].t)
    # The face pass already read the real per-frame times (variable frame rate safe); every
    # FaceSeries shares them, so pose results line up frame for frame.
    ts_ms = mp_timestamps_ms(faces[0].t)
    options = vision.PoseLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(ensure_model())),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=max(len(faces), 1),
    )
    torso = {f.face_id: np.full(n, np.nan) for f in faces}
    wrist = {f.face_id: np.full(n, np.nan) for f in faces}
    motion = {f.face_id: np.full(n, np.nan) for f in faces}
    prev: dict[int, np.ndarray] = {}
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"cannot open video: {video_path}")
    with vision.PoseLandmarker.create_from_options(options) as lm:
        for i in range(n):
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            ts = ts_ms[i]
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
            poses = [[(p.x, p.y, p.visibility or 0.0) for p in pose] for pose in res.pose_landmarks]
            centres = {
                f.face_id: (f.au["box_cx"][i], f.au["box_cy"][i])
                for f in faces if "box_cx" in f.au and np.isfinite(f.au["box_cx"][i])
            }
            match = match_poses_to_faces([(p[NOSE][0], p[NOSE][1]) for p in poses], centres)
            for fid in list(torso):
                pi = match.get(fid)
                if pi is None:
                    prev.pop(fid, None)
                    continue
                feat = pose_features(poses[pi], w, h)
                torso[fid][i], wrist[fid][i] = feat["torso"], feat["wrist"]
                pts = np.array([[poses[pi][j][0], poses[pi][j][1]] if poses[pi][j][2] >= MIN_VIS
                                else [np.nan, np.nan] for j in MOTION_IDS])
                if fid in prev:
                    d = np.linalg.norm(pts - prev[fid], axis=1)
                    if np.isfinite(d).any():
                        motion[fid][i] = float(np.nanmean(d))
                prev[fid] = pts
    cap.release()
    win = max(round(0.5 * fps), 1)
    out = []
    for f in faces:
        b = _empty(f)
        b.torso_size = smooth_nan(torso[f.face_id], win)
        b.wrist_face_dist = smooth_nan(wrist[f.face_id], win)
        b.motion_energy = smooth_nan(motion[f.face_id], win)
        out.append(b)
    return out
