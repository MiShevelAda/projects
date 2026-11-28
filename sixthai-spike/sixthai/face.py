"""Face analysis: MediaPipe Face Landmarker over every frame, stable face ids, AU proxies.

Movement only. Nothing here names an emotion. Extra keys in FaceSeries.au beyond AU_KEYS: `jaw_open` (mouth
movement, used by mapping.py and by the speech guard in events.py), `box_cx`, `box_cy` (normalised
box centre 0..1, used by body.py) and `eye_h`, `eye_v` (signed eye direction, used for gaze_away).
None of the extra keys is an action unit, and events.py never makes events from them.
FaceSeries.landmarks keeps the pixel positions of the FLOW_LANDMARKS mesh points per frame, for
the optical-flow spotter (sixthai.flowspot).
"""
from __future__ import annotations

import math
import urllib.request
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np

from sixthai.types import AU_KEYS, FaceSeries

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"

EXTRA_KEYS = ["jaw_open", "box_cx", "box_cy", "eye_h", "eye_v"]

# MediaPipe face mesh indices kept per frame for the optical-flow spotter (FaceSeries.landmarks).
# Checked on a frontal frame: the *_l points sit on the person's left (image right).
FLOW_LANDMARKS: tuple[int, ...] = (
    70, 63, 105, 66, 107,            # right brow (person's right)
    300, 293, 334, 296, 336,         # left brow
    33, 160, 159, 158, 133,          # right upper eyelid, outer to inner corner
    263, 387, 386, 385, 362,         # left upper eyelid
    168, 6, 197, 195, 5, 4,          # nose bridge to tip
    129, 358, 48, 278,               # nose wings
    61, 291, 0, 17,                  # mouth corners (right, left), upper and lower lip
    18, 200, 199, 175, 152,          # chin
    10, 109, 338,                    # upper forehead
    127, 356, 234, 454,              # sides of the face at eye level and below
)

# gaze_away (real clip calibration 2026-11-27, docs/EVAL.md). On real clips eyeLookDown rises with
# every blink (both reach about 0.9 at the 95th percentile), so a frame with eyeBlink above
# BLINK_MAX gives no vertical eye reading. Head yaw and pitch count only beyond a deadband
# around the person's own median pose over the call, so a camera above or beside the face is
# not read as looking away.
BLINK_MAX = 0.5
HEAD_DEADBAND_DEG = 5.0
HEAD_FULL_DEG = 30.0      # a head turn this far beyond the deadband scores 1.0

# A detection of at most BLIP_MAX_FRAMES frames with at least BLIP_GAP_FRAMES undetected
# frames on both sides is dropped. On noface_face.mov the landmarker found a "face" for one
# frame in blurred title text, 5 frames before the real face appeared.
BLIP_MAX_FRAMES = 2
BLIP_GAP_FRAMES = 4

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

    AU6 is max(mean cheekSquint, mean eyeSquint). On every real clip tested (seven clips, five
    people) cheekSquintLeft/Right were exactly 0.000 on every frame, even in broad smiles, so the
    SPEC proxy was dead and every smile read as "AU12 without AU6". eyeSquint does move with
    smiles (median 0.37 on the smiling clip). This is an UNTESTED proxy: eyeSquint is also the
    AU7 proxy, so AU6 and AU7 now share one signal and cannot be told apart.

    `gaze_away` here is the eye-only part on an absolute scale; build_series replaces it with
    the call-relative version (relative_gaze). `eye_h` and `eye_v` are the signed eye
    directions it uses (eye_v is NaN while the eyes are closed). `jaw_open` is for speaker
    mapping and the speech guard.
    """
    left = scores.get("mouthSmileLeft", 0.0)
    right = scores.get("mouthSmileRight", 0.0)
    # Eyes looking to the same side: (outL + inR) vs (outR + inL).
    side = ((scores.get("eyeLookOutLeft", 0.0) + scores.get("eyeLookInRight", 0.0)) - (
        scores.get("eyeLookOutRight", 0.0) + scores.get("eyeLookInLeft", 0.0))) / 2.0
    blink = _mean(scores, "eyeBlinkLeft", "eyeBlinkRight")
    vertical = (
        scores.get("eyeLookUpLeft", 0.0) + scores.get("eyeLookUpRight", 0.0)
        - scores.get("eyeLookDownLeft", 0.0) - scores.get("eyeLookDownRight", 0.0)
    ) / 2.0
    if blink > BLINK_MAX:
        vertical = math.nan
    v = 0.0 if math.isnan(vertical) else vertical
    return {
        "AU1": float(scores.get("browInnerUp", 0.0)),
        "AU2": _mean(scores, "browOuterUpLeft", "browOuterUpRight"),
        "AU4": _mean(scores, "browDownLeft", "browDownRight"),
        "AU6": max(_mean(scores, "cheekSquintLeft", "cheekSquintRight"),
                   _mean(scores, "eyeSquintLeft", "eyeSquintRight")),
        "AU7": _mean(scores, "eyeSquintLeft", "eyeSquintRight"),
        "AU9": _mean(scores, "noseSneerLeft", "noseSneerRight"),
        "AU12": (left + right) / 2.0,
        "AU12_asym": abs(left - right),
        "AU14": max(scores.get("mouthDimpleLeft", 0.0), scores.get("mouthDimpleRight", 0.0)),
        "AU15": _mean(scores, "mouthFrownLeft", "mouthFrownRight"),
        "AU23_24": _mean(scores, "mouthPressLeft", "mouthPressRight")
        + scores.get("mouthRollLower", 0.0) / 2.0,
        "gaze_away": float(min(1.0, math.hypot(side, v))),
        "jaw_open": float(scores.get("jawOpen", 0.0)),
        "eye_h": float(side),
        "eye_v": float(vertical),
    }


def relative_gaze(
    eye_h: np.ndarray, eye_v: np.ndarray, yaw: np.ndarray, pitch: np.ndarray
) -> np.ndarray:
    """gaze_away on a 0..1 scale, relative to where this person usually looks in this call.

    Eye part: distance of (eye_h, eye_v) from the person's own median, capped at 1 (eye_v NaN,
    a blink, counts as no vertical change). Head part: yaw and pitch beyond HEAD_DEADBAND_DEG
    of the person's own median pose, scaled so HEAD_FULL_DEG beyond the deadband is 1. The
    result is the larger of the two. NaN where the face is absent. 0 means "where this person
    usually looks", not "at the camera": a person who looks away all call reads 0.
    """
    eh = np.asarray(eye_h, dtype=float)
    ev = np.asarray(eye_v, dtype=float)
    present = np.isfinite(eh)
    out = np.full(eh.shape, np.nan)
    if not present.any():
        return out

    def dev(x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        ok = np.isfinite(x)
        if not ok.any():
            return np.zeros(x.shape)
        return np.where(ok, x - float(np.median(x[ok])), 0.0)

    eye = np.minimum(1.0, np.hypot(dev(eh), dev(ev)))
    head_dev = [np.maximum(0.0, np.abs(dev(a)) - HEAD_DEADBAND_DEG) for a in (yaw, pitch)]
    head = np.minimum(1.0, np.hypot(*head_dev) / HEAD_FULL_DEG)
    out[present] = np.maximum(eye, head)[present]
    return out


def _fold90(deg: float) -> float:
    """Fold an angle into -90..90. A head cannot pitch or roll past 90 degrees, so a reading
    near +-180 means the camera frame is flipped (y down, z into the scene), not a turned head."""
    if deg > 90.0:
        return deg - 180.0
    if deg < -90.0:
        return deg + 180.0
    return deg


def head_pose_from_matrix(m: np.ndarray) -> tuple[float, float, float]:
    """Yaw, pitch, roll in degrees from a 4x4 facial transformation matrix.

    Pitch and roll are folded into -90..90 (see _fold90), so a frontal face reads near 0 in
    either camera convention. Yaw already lies in -90..90. The sign of pitch may differ between
    conventions; consumers use its size (gaze) or excursions either way (nods)."""
    r = np.asarray(m, dtype=float)[:3, :3]
    norms = np.linalg.norm(r, axis=0)
    norms[norms == 0] = 1.0
    r = r / norms
    sy = math.hypot(r[0, 0], r[1, 0])
    pitch = math.degrees(math.atan2(r[2, 1], r[2, 2]))
    yaw = math.degrees(math.atan2(-r[2, 0], sy))
    roll = math.degrees(math.atan2(r[1, 0], r[0, 0]))
    return yaw, _fold90(pitch), _fold90(roll)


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


MERGE_MAX_DIST = 0.08     # normalised image units between where a track ends and the next starts
MERGE_SIZE_RATIO = 1.5    # and box heights within this factor of each other
EDGE_FRAMES = 5           # frames averaged at each end of a track for its position


def next_frame_time(ms: float | None, i: int, prev: float, fps: float) -> float:
    """Time (s) of frame `i` from its container timestamp (cv2.CAP_PROP_POS_MSEC).

    A timestamp that is missing (0 after the first frame, NaN) or not later than the previous
    frame's time `prev` is replaced by prev + 1/fps, so a file without timestamps comes out as
    index / fps and a variable frame rate file keeps its real times.
    """
    step = 1.0 / fps if fps and fps > 0 else 0.04
    v = float(ms) / 1000.0 if ms is not None and np.isfinite(ms) else math.nan
    if np.isfinite(v) and (v > 0 or i == 0) and v > prev:
        return v
    return 0.0 if i == 0 else prev + step


def clean_frame_times(ms: Sequence[float], fps: float) -> np.ndarray:
    """next_frame_time over a whole clip."""
    out = np.zeros(len(ms))
    prev = -math.inf
    for i, m in enumerate(ms):
        prev = out[i] = next_frame_time(m, i, prev, fps)
    return out


def effective_fps(t: np.ndarray, nominal: float) -> float:
    """Mean frame rate over the clip, so a variable frame rate file reports what it delivers."""
    if t.size > 1 and t[-1] > t[0]:
        return float((t.size - 1) / (t[-1] - t[0]))
    return float(nominal)


def mp_timestamps_ms(t: np.ndarray) -> list[int]:
    """MediaPipe VIDEO mode needs strictly increasing integer milliseconds."""
    out: list[int] = []
    last = -1
    for v in np.asarray(t, dtype=float):
        ms = max(round(v * 1000.0), last + 1)
        out.append(ms)
        last = ms
    return out


def nominal_fps(cap: cv2.VideoCapture) -> float:
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or math.isnan(fps):
        return 25.0
    return float(fps)


def read_frame_times(video_path: str) -> tuple[np.ndarray, float]:
    """Per-frame times (s) and effective fps, without decoding the images."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"cannot open video: {video_path}")
    fps = nominal_fps(cap)
    ms: list[float] = []
    while cap.grab():
        ms.append(cap.get(cv2.CAP_PROP_POS_MSEC))
    cap.release()
    t = clean_frame_times(ms, fps)
    return t, effective_fps(t, fps)


def merge_tracks(rows: list[dict[int, dict]]) -> list[dict[int, dict]]:
    """Join tracks that never overlap in time and sit in the same place (same grid tile).

    The frame-to-frame tracker gives up after `max_gap` frames, so a look-away longer than
    that (1.2 s at 25 fps) comes back as a new id. A later track is joined to an earlier one
    when it starts after the earlier one (with everything already joined to it) ends, its
    first position is within MERGE_MAX_DIST of the earlier one's last position, and the box
    sizes match within MERGE_SIZE_RATIO. Tracks without box_cx / box_cy are left alone.
    """
    frames: dict[int, list[int]] = {}
    for i, r in enumerate(rows):
        for fid in r:
            frames.setdefault(fid, []).append(i)

    def pos(fid: int, idx: list[int]) -> tuple[float, float, float] | None:
        pts = [rows[i][fid] for i in idx]
        cx = [p["au"].get("box_cx", math.nan) for p in pts]
        cy = [p["au"].get("box_cy", math.nan) for p in pts]
        h = [p.get("box_h", math.nan) for p in pts]
        if not np.isfinite(cx).any() or not np.isfinite(cy).any():
            return None
        return float(np.nanmean(cx)), float(np.nanmean(cy)), float(np.nanmedian(h))

    groups: list[dict] = []   # {"root", "last", "end_pos"}
    relabel: dict[int, int] = {}
    for fid in sorted(frames, key=lambda k: frames[k][0]):
        idx = frames[fid]
        start = pos(fid, idx[:EDGE_FRAMES])
        best, best_d = None, math.inf
        if start is not None:
            for g in groups:
                if g["last"] >= idx[0] or g["end_pos"] is None:
                    continue
                gx, gy, gh = g["end_pos"]
                d = math.hypot(start[0] - gx, start[1] - gy)
                ratio = max(start[2], gh) / max(min(start[2], gh), 1e-6)
                if d <= MERGE_MAX_DIST and ratio <= MERGE_SIZE_RATIO and d < best_d:
                    best, best_d = g, d
        end = pos(fid, idx[-EDGE_FRAMES:])
        if best is None:
            groups.append({"root": fid, "last": idx[-1], "end_pos": end})
            relabel[fid] = fid
        else:
            best["last"], best["end_pos"] = idx[-1], end
            relabel[fid] = best["root"]
    return [{relabel[fid]: d for fid, d in r.items()} for r in rows]


def face_row(scores: dict[str, float], matrix: np.ndarray | None, box: Box, w: int, h: int
             ) -> dict:
    """One face in one frame: AU proxies, box height and head pose, as build_series expects."""
    au = blendshapes_to_au(scores)
    yaw, pitch, roll = (math.nan,) * 3
    if matrix is not None:
        yaw, pitch, roll = head_pose_from_matrix(np.asarray(matrix))
    au["box_cx"] = (box[0] + box[2]) / 2.0 / w
    au["box_cy"] = (box[1] + box[3]) / 2.0 / h
    return {"au": au, "box_h": box[3] - box[1], "pose": (yaw, pitch, roll)}


def drop_blips(rows: list[dict[int, dict]]) -> list[dict[int, dict]]:
    """Remove isolated detections of at most BLIP_MAX_FRAMES frames (see the constant)."""
    n = len(rows)
    frames: dict[int, list[int]] = {}
    for i, r in enumerate(rows):
        for fid in r:
            frames.setdefault(fid, []).append(i)
    drop: set[tuple[int, int]] = set()
    for fid, idx in frames.items():
        runs: list[list[int]] = []
        for i in idx:
            if runs and i == runs[-1][-1] + 1:
                runs[-1].append(i)
            else:
                runs.append([i])
        for k, run in enumerate(runs):
            if len(run) > BLIP_MAX_FRAMES:
                continue
            gap_before = run[0] - (runs[k - 1][-1] if k > 0 else -1) - 1
            gap_after = (runs[k + 1][0] if k + 1 < len(runs) else n) - run[-1] - 1
            if k == 0:
                gap_before = max(gap_before, BLIP_GAP_FRAMES)
            if k + 1 == len(runs):
                gap_after = max(gap_after, BLIP_GAP_FRAMES)
            if gap_before >= BLIP_GAP_FRAMES and gap_after >= BLIP_GAP_FRAMES:
                drop.update((fid, i) for i in run)
    if not drop:
        return rows
    return [{fid: d for fid, d in r.items() if (fid, i) not in drop} for i, r in enumerate(rows)]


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
    fps = nominal_fps(cap)
    tracker = FaceTracker()
    rows: list[dict[int, dict]] = []  # per frame: face_id -> values
    times: list[float] = []
    last_ms = -1
    with vision.FaceLandmarker.create_from_options(options) as lm:
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            h, w = frame.shape[:2]
            prev = times[-1] if times else -math.inf
            times.append(next_frame_time(cap.get(cv2.CAP_PROP_POS_MSEC), idx, prev, fps))
            # Real timestamps (variable frame rate safe), strictly increasing integer ms.
            ts = max(round(times[-1] * 1000.0), last_ms + 1)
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
                mats = res.facial_transformation_matrixes
                row[fid] = face_row(scores, mats[k] if mats else None, boxes[k], w, h)
                pts = res.face_landmarks[k]
                row[fid]["lm"] = np.array([(pts[j].x * w, pts[j].y * h) for j in FLOW_LANDMARKS],
                                          dtype=np.float32)
            rows.append(row)
            idx += 1
    cap.release()
    t = np.asarray(times, dtype=float)
    return build_series(rows, effective_fps(t, fps), times=t)


def build_series(
    rows: list[dict[int, dict]], fps: float, min_frames: int = 5,
    times: np.ndarray | None = None, merge: bool = True,
) -> list[FaceSeries]:
    """One FaceSeries per face. `times` are the real frame times (default index / fps).
    Isolated one or two frame detections are dropped first (drop_blips). With `merge`, tracks
    split by a long look-away are joined (merge_tracks). When the rows carry eye_h / eye_v,
    gaze_away is recomputed relative to the person's own median gaze and pose (relative_gaze)."""
    rows = drop_blips(rows)
    if merge:
        rows = merge_tracks(rows)
    n = len(rows)
    t = np.arange(n) / fps if times is None else np.asarray(times, dtype=float)
    if t.size != n:
        raise ValueError("times must have one entry per frame")
    ids = sorted({fid for r in rows for fid in r})
    out: list[FaceSeries] = []
    for fid in ids:
        if sum(fid in r for r in rows) < min_frames:
            continue
        au = {k: np.full(n, np.nan) for k in [*AU_KEYS, *EXTRA_KEYS]}
        box_h = np.full(n, np.nan)
        conf = np.zeros(n)
        yaw, pitch, roll = (np.full(n, np.nan) for _ in range(3))
        lms: np.ndarray | None = None
        if any("lm" in r[fid] for r in rows if fid in r):
            lms = np.full((n, len(FLOW_LANDMARKS), 2), np.nan, dtype=np.float32)
        for i, r in enumerate(rows):
            d = r.get(fid)
            if d is None:
                continue
            for k, v in d["au"].items():
                au[k][i] = v
            box_h[i] = d["box_h"]
            conf[i] = 1.0  # the landmarker gives no per-face score; 1.0 means detected
            yaw[i], pitch[i], roll[i] = d["pose"]
            if lms is not None and "lm" in d:
                lms[i] = d["lm"]
        if np.isfinite(au["eye_h"]).any():
            au["gaze_away"] = relative_gaze(au["eye_h"], au["eye_v"], yaw, pitch)
        out.append(FaceSeries(len(out), t, fps, au, box_h, conf, yaw, pitch, roll, lms))
    return out
