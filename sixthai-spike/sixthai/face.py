"""Face analysis: MediaPipe Face Landmarker over every frame, stable face ids, AU proxies.

Movement only. Nothing here names an emotion. Extra keys in FaceSeries.au beyond AU_KEYS: `jaw_open` (mouth
movement, used by mapping.py) and `box_cx`, `box_cy` (normalised box centre 0..1, used by body.py).
"""
from __future__ import annotations

import math
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from sixthai.types import AU_KEYS, FaceSeries

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"

EXTRA_KEYS = ["jaw_open", "box_cx", "box_cy"]

Box = tuple[float, float, float, float]  # x0, y0, x1, y1 in px


def ensure_model(path: Path = MODEL_PATH, url: str = MODEL_URL) -> Path:
    """Download the model file once. The models folder is gitignored."""
    if not path.exists() or path.stat().st_size == 0:
        path.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, path)
    return path


def _mean(s: dict[str, float], *names: str) -> float:
    return float(np.mean([s.get(n, 0.0) for n in names]))


def blendshapes_to_au(scores: dict[str, float]) -> dict[str, float]:
    """Map MediaPipe blendshape scores to AU proxies (see docs/SPEC.md).

    `gaze_away` here is the eye-only part (horizontal eye direction); head yaw and pitch
    are added in analyse_faces. `jaw_open` is an extra key used for speaker mapping.
    """
    left = scores.get("mouthSmileLeft", 0.0)
    right = scores.get("mouthSmileRight", 0.0)
    # Eyes looking to the same side: (outL + inR) vs (outR + inL), absolute difference.
    side = (scores.get("eyeLookOutLeft", 0.0) + scores.get("eyeLookInRight", 0.0)) - (
        scores.get("eyeLookOutRight", 0.0) + scores.get("eyeLookInLeft", 0.0)
    )
    vertical = (
        scores.get("eyeLookUpLeft", 0.0) + scores.get("eyeLookUpRight", 0.0)
        - scores.get("eyeLookDownLeft", 0.0) - scores.get("eyeLookDownRight", 0.0)
    )
    return {
        "AU1": float(scores.get("browInnerUp", 0.0)),
        "AU2": _mean(scores, "browOuterUpLeft", "browOuterUpRight"),
        "AU4": _mean(scores, "browDownLeft", "browDownRight"),
        "AU6": _mean(scores, "cheekSquintLeft", "cheekSquintRight"),
        "AU7": _mean(scores, "eyeSquintLeft", "eyeSquintRight"),
        "AU9": _mean(scores, "noseSneerLeft", "noseSneerRight"),
        "AU12": (left + right) / 2.0,
        "AU12_asym": abs(left - right),
        "AU14": max(scores.get("mouthDimpleLeft", 0.0), scores.get("mouthDimpleRight", 0.0)),
        "AU15": _mean(scores, "mouthFrownLeft", "mouthFrownRight"),
        "AU23_24": _mean(scores, "mouthPressLeft", "mouthPressRight")
        + scores.get("mouthRollLower", 0.0) / 2.0,
        "gaze_away": float(math.hypot(side / 2.0, vertical / 2.0)),
        "jaw_open": float(scores.get("jawOpen", 0.0)),
    }


def head_pose_from_matrix(m: np.ndarray) -> tuple[float, float, float]:
    """Yaw, pitch, roll in degrees from a 4x4 facial transformation matrix."""
    r = np.asarray(m, dtype=float)[:3, :3]
    norms = np.linalg.norm(r, axis=0)
    norms[norms == 0] = 1.0
    r = r / norms
    sy = math.hypot(r[0, 0], r[1, 0])
    pitch = math.degrees(math.atan2(r[2, 1], r[2, 2]))
    yaw = math.degrees(math.atan2(-r[2, 0], sy))
    roll = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    return yaw, pitch, roll


def iou(a: Box, b: Box) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _centroid_dist(a: Box, b: Box) -> float:
    ca = ((a[0] + a[2]) / 2, (a[1] + a[3]) / 2)
    cb = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    scale = max(a[3] - a[1], b[3] - b[1], 1e-6)
    return math.hypot(ca[0] - cb[0], ca[1] - cb[1]) / scale


class FaceTracker:
    """Greedy frame-to-frame tracker using box IoU and centroid distance (in box heights).

    A track survives `max_gap` frames without a match, so a brief dropout keeps its id.
    """

    def __init__(self, max_gap: int = 30, min_iou: float = 0.1, max_dist: float = 1.0):
        self.max_gap = max_gap
        self.min_iou = min_iou
        self.max_dist = max_dist
        self._tracks: dict[int, tuple[Box, int]] = {}  # id -> (last box, frame last seen)
        self._next_id = 0
        self._frame = -1

    def update(self, boxes: list[Box]) -> list[int]:
        """Return one face id per input box, in input order."""
        self._frame += 1
        cands = []
        for ti, (tb, _) in self._tracks.items():
            for bi, b in enumerate(boxes):
                o = iou(tb, b)
                d = _centroid_dist(tb, b)
                if o >= self.min_iou or d <= self.max_dist:
                    cands.append((o - 0.25 * d, ti, bi))
        cands.sort(reverse=True)
        ids: list[int | None] = [None] * len(boxes)
        used: set[int] = set()
        for _, ti, bi in cands:
            if ids[bi] is None and ti not in used:
                ids[bi] = ti
                used.add(ti)
        out: list[int] = []
        for bi, b in enumerate(boxes):
            tid = ids[bi]
            if tid is None:
                tid = self._next_id
                self._next_id += 1
            self._tracks[tid] = (b, self._frame)
            out.append(tid)
        for tid in [k for k, (_, f) in self._tracks.items() if self._frame - f > self.max_gap]:
            del self._tracks[tid]
        return out


def analyse_faces(video_path: str, max_faces: int = 4) -> list[FaceSeries]:
    """Process every frame at native fps. NaN where a face is absent."""
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    model = ensure_model()
    options = vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model)),
        running_mode=vision.RunningMode.VIDEO,
        num_faces=max_faces,
        output_face_blendshapes=True,
        output_facial_transformation_matrixes=True,
    )
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"cannot open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or math.isnan(fps):
        fps = 25.0
    tracker = FaceTracker()
    rows: list[dict[int, dict]] = []  # per frame: face_id -> values
    last_ms = -1
    with vision.FaceLandmarker.create_from_options(options) as lm:
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            ts = max(round(idx * 1000.0 / fps), last_ms + 1)
            last_ms = ts
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
            boxes: list[Box] = []
            for face in res.face_landmarks:
                xs = np.array([p.x for p in face]) * w
                ys = np.array([p.y for p in face]) * h
                boxes.append((float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())))
            ids = tracker.update(boxes)
            row: dict[int, dict] = {}
            for k, fid in enumerate(ids):
                scores = {c.category_name: c.score for c in res.face_blendshapes[k]}
                au = blendshapes_to_au(scores)
                yaw, pitch, roll = (math.nan,) * 3
                if res.facial_transformation_matrixes:
                    yaw, pitch, roll = head_pose_from_matrix(res.facial_transformation_matrixes[k])
                    au["gaze_away"] += (abs(yaw) + abs(pitch)) / 30.0
                au["box_cx"] = (boxes[k][0] + boxes[k][2]) / 2.0 / w
                au["box_cy"] = (boxes[k][1] + boxes[k][3]) / 2.0 / h
                row[fid] = {"au": au, "box_h": boxes[k][3] - boxes[k][1], "pose": (yaw, pitch, roll)}
            rows.append(row)
            idx += 1
    cap.release()
    return build_series(rows, fps)


def build_series(rows: list[dict[int, dict]], fps: float, min_frames: int = 5) -> list[FaceSeries]:
    n = len(rows)
    t = np.arange(n) / fps
    ids = sorted({fid for r in rows for fid in r})
    out: list[FaceSeries] = []
    for fid in ids:
        if sum(fid in r for r in rows) < min_frames:
            continue
        au = {k: np.full(n, np.nan) for k in [*AU_KEYS, *EXTRA_KEYS]}
        box_h = np.full(n, np.nan)
        conf = np.zeros(n)
        yaw, pitch, roll = (np.full(n, np.nan) for _ in range(3))
        for i, r in enumerate(rows):
            d = r.get(fid)
            if d is None:
                continue
            for k, v in d["au"].items():
                au[k][i] = v
            box_h[i] = d["box_h"]
            conf[i] = 1.0  # the landmarker gives no per-face score; 1.0 means detected
            yaw[i], pitch[i], roll[i] = d["pose"]
        out.append(FaceSeries(len(out), t, fps, au, box_h, conf, yaw, pitch, roll))
    return out
