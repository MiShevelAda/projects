"""Optical-flow micro-motion spotter: where and when a small face region moved, briefly.

Movement only. An event says "the left brow region moved down for 0.12 s", never what that
means. Written from scratch on standard OpenCV calls, after the published idea of measuring
small local motion with dense optical flow on face regions and looking for short peaks (the
"main directional mean optical flow" family and the feature-difference approach to spotting).
No code from any spotting repository was used.

Two steps:

1. `analyse_flow` (needs the video and the FaceSeries with landmarks from sixthai.face): for
   every pair of consecutive frames, dense optical flow (DIS, see FLOW_METHOD) on a crop around
   the face, scaled so the eyes are about FLOW_IOD_PX apart. Head motion is removed by fitting
   a similarity transform (shift, scale, in-plane rotation) to the flow on rigid patches
   (between the eyes, upper forehead, sides of the face), with one round of outlier
   rejection, and subtracting what it predicts at each region. What is left is the region's
   own motion, in units of the distance between the eyes (IOD), turned into the face's own
   frame (x along the eye line towards the person's left, y down the face).
2. `detect_flow_events`: per person and per region, the motion is summed into a displacement
   and a rolling median over DETREND_S is taken away. A held change of position then cancels
   out and only a movement that goes and comes back within about half that window remains.
   Its size is z-scored against the person's own call (median and MAD with a spread floor, as
   in sixthai.baseline) and the micro event rules of sixthai.events apply: z at or above the
   threshold for at least 2 frames and at most 0.5 s, settling before and after, then the same
   per-call guard (tail-scaled threshold, 1 s refractory, at most 3 per region per minute).
   Mouth and chin regions make no event while the person talks or the jaw moves.

Frame-rate limit: an event needs at least MIN_FRAMES (2) frames above threshold, so the
shortest movement it can report is 2 frames: 0.08 s at 25 fps, 0.067 s at 30 fps. In practice
(docs/EVAL.md "Optical-flow spotter") recall below 0.12 s is low at either rate. Lab datasets
for micro-expressions are filmed at 100 to 200 fps; video calls give 25 to 30 at best.

The engine setting FLOW_SPOTTER (environment variable, default OFF; "1", "true", "on" or
"yes" turn it on) decides whether sixthai.run computes flow at all.
"""
from __future__ import annotations

import math
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from sixthai import events as ev_mod
from sixthai.baseline import robust_z
from sixthai.face import FLOW_LANDMARKS
from sixthai.types import Event, FaceSeries, Utterance

# ---------------------------------------------------------------- measurement
FLOW_METHOD = "dis"        # "dis" (default) or "farneback"; see docs/EVAL.md for the choice
FLOW_IOD_PX = 64.0         # crops are scaled down (never up) so the eyes are this far apart
CROP_MARGIN_IOD = 0.35     # crop = landmark box widened by this many IOD on each side
PATCH_HALF_IOD = 0.08      # half size of a rigid patch
MIN_IOD_PX = 30.0          # a face with eyes closer than this in the video is not read
RIGID_RESID_K = 2.5        # a rigid patch further than K x the median residual is dropped
RIGID_RESID_MIN = 0.003    # IOD per frame; never drop a patch for less than this
# Head motion model on the rigid patches. "affine" (6 numbers) also absorbs the uneven shift a
# turning head (yaw, pitch) gives the left and right or upper and lower face; "similarity"
# (shift, scale, in-plane rotation) does not. See docs/EVAL.md.
RIGID_MODEL = "similarity"

_IDX = {mid: k for k, mid in enumerate(FLOW_LANDMARKS)}

# Region of interest: mesh points, padding (IOD) and minimum half size (IOD) of its box.
ROI_POINTS: dict[str, tuple[tuple[int, ...], float, float]] = {
    "brow_r": ((70, 63, 105, 66, 107), 0.06, 0.10),
    "brow_l": ((300, 293, 334, 296, 336), 0.06, 0.10),
    "eyelid_r": ((33, 160, 159, 158, 133), 0.03, 0.06),
    "eyelid_l": ((263, 387, 386, 385, 362), 0.03, 0.06),
    "nose": ((195, 5, 4, 129, 358, 48, 278), 0.02, 0.10),
    "mouth_r": ((61,), 0.0, 0.13),
    "mouth_l": ((291,), 0.0, 0.13),
    "chin": ((18, 200, 199, 175), 0.04, 0.12),
}
ROIS = tuple(ROI_POINTS)
RIGID_POINTS = (168, 10, 109, 338, 127, 356, 234, 454)
EYE_R = (33, 133)
EYE_L = (263, 362)

# ---------------------------------------------------------------- spotting
DETREND_S = 1.2            # rolling median window; movements up to about half this survive
FLOW_Z = 3.5               # tuned on WolfgangLanger only (docs/EVAL.md); blendshapes use 3.0
FLOW_SCALE_FLOOR = 0.002   # IOD; spread floor on 1.4826*MAD of the detrended displacement
MIN_AMP_IOD = 0.004        # an event's peak displacement must reach this (about 0.25 px at 64)
HEAD_SPEED_MAX = 1.0       # IOD per second of head shift; faster frames make no events
HEAD_SMOOTH_S = 0.2
BLINK_PAD_S = 0.1          # brow and eyelid regions make no event this close to a blink
MOUTH_ROIS = ("mouth_l", "mouth_r", "chin")
BLINK_ROIS = ("brow_l", "brow_r", "eyelid_l", "eyelid_r")

GROUP = {"brow_l": "brow", "brow_r": "brow", "eyelid_l": "eyelid", "eyelid_r": "eyelid",
         "nose": "nose", "mouth_l": "mouth_corner", "mouth_r": "mouth_corner", "chin": "chin"}
SIDE = {"brow_l": 1, "eyelid_l": 1, "mouth_l": 1, "brow_r": -1, "eyelid_r": -1, "mouth_r": -1}

# Movements the SPEC already treats as negative-leaning (docs/SPEC.md): brows lowered or drawn
# together (AU4), nose wrinkled (AU9, the nose region moves up), lip corners pulled down
# (AU15). Every other direction, and every eyelid and chin movement, is recorded with
# negative_leaning False. Lip press (AU23_24) is not read by flow: it moves the lips towards
# each other, which the corner regions do not measure.
NEGATIVE_DIRECTIONS: dict[str, tuple[str, ...]] = {
    "brow": ("down", "inward"), "nose": ("up",), "mouth_corner": ("down",),
}


def flow_enabled() -> bool:
    """The FLOW_SPOTTER engine setting. Default OFF until the blind rating test shows it helps
    (docs/DECISIONS.md (h) and (i))."""
    v = os.environ.get("FLOW_SPOTTER", "0").strip().lower()
    return v in ("1", "true", "on", "yes")


def is_flow_event(e: Event) -> bool:
    return e.kind.startswith("flow_")


@dataclass
class FlowSeries:
    face_id: int
    t: np.ndarray                # (n,) frame times, as on the FaceSeries
    fps: float
    roi: dict[str, np.ndarray]   # ROIS -> (n, 2) own motion from the previous frame, IOD,
                                 # face frame (x towards the person's left, y down), NaN if unread
    head: np.ndarray             # (n,) head shift from the previous frame, IOD
    fit_resid: np.ndarray        # (n,) median residual of the rigid fit, IOD
    iod_px: np.ndarray           # (n,) distance between the eyes in the video, px


# ================================================================ measurement
def _pts(lm: np.ndarray, ids: Iterable[int]) -> np.ndarray:
    return lm[[_IDX[i] for i in ids]].astype(np.float64)


def iod_and_roll(lm: np.ndarray) -> tuple[float, float]:
    """Distance between the eye centres (px) and the angle of the eye line (radians)."""
    er = _pts(lm, EYE_R).mean(0)
    el = _pts(lm, EYE_L).mean(0)
    d = el - er
    return float(math.hypot(d[0], d[1])), float(math.atan2(d[1], d[0]))


def roi_boxes(lm: np.ndarray, iod: float) -> dict[str, tuple[float, float, float, float]]:
    """Region boxes (x0, y0, x1, y1) in the same pixel space as `lm`."""
    out = {}
    for name, (ids, pad, half) in ROI_POINTS.items():
        p = _pts(lm, ids)
        c = (p.min(0) + p.max(0)) / 2.0
        hx = max((p[:, 0].max() - p[:, 0].min()) / 2.0 + pad * iod, half * iod)
        hy = max((p[:, 1].max() - p[:, 1].min()) / 2.0 + pad * iod, half * iod)
        out[name] = (c[0] - hx, c[1] - hy, c[0] + hx, c[1] + hy)
    return out


def fit_similarity(xy: np.ndarray, uv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least squares u = a x - b y + tx, v = b x + a y + ty. Returns (params, residuals),
    params = (a, b, tx, ty). Needs at least 2 points."""
    n = xy.shape[0]
    A = np.zeros((2 * n, 4))
    A[0::2, 0], A[0::2, 1], A[0::2, 2] = xy[:, 0], -xy[:, 1], 1.0
    A[1::2, 0], A[1::2, 1], A[1::2, 3] = xy[:, 1], xy[:, 0], 1.0
    rhs = uv.reshape(-1)
    params, *_ = np.linalg.lstsq(A, rhs, rcond=None)
    res = np.hypot(*(A @ params - rhs).reshape(-1, 2).T)
    return params, res


def predict_similarity(params: np.ndarray, xy: np.ndarray) -> np.ndarray:
    a, b, tx, ty = params
    return np.stack([a * xy[:, 0] - b * xy[:, 1] + tx, b * xy[:, 0] + a * xy[:, 1] + ty], 1)


def fit_affine(xy: np.ndarray, uv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Least squares (u, v) = M[:, :2] @ (x, y) + M[:, 2]. Returns (M (2, 3), residuals).
    Needs at least 3 points not on one line."""
    A = np.column_stack([xy, np.ones(xy.shape[0])])
    sol, *_ = np.linalg.lstsq(A, uv, rcond=None)
    m = sol.T
    res = np.hypot(*(A @ sol - uv).T)
    return m, res


def _similarity_matrix(params: np.ndarray) -> np.ndarray:
    a, b, tx, ty = params
    return np.array([[a, -b, tx], [b, a, ty]])


def _fit(xy: np.ndarray, uv: np.ndarray, model: str) -> tuple[np.ndarray, np.ndarray]:
    if model == "affine" and xy.shape[0] >= 4:
        return fit_affine(xy, uv)
    params, res = fit_similarity(xy, uv)
    return _similarity_matrix(params), res


def robust_rigid_fit(xy: np.ndarray, uv: np.ndarray, unit: float, model: str | None = None
                     ) -> tuple[np.ndarray, float]:
    """Fit of the head motion on the rigid patches (RIGID_MODEL: "affine", or "similarity")
    with one round of outlier rejection. `unit` is one IOD in the same pixels. Returns (M
    (2, 3), so that motion at (x, y) is M[:, :2] @ (x, y) + M[:, 2], and the median residual
    in IOD)."""
    model = model or RIGID_MODEL
    m, res = _fit(xy, uv, model)
    lim = max(RIGID_RESID_K * float(np.median(res)), RIGID_RESID_MIN * unit)
    keep = res <= lim
    if keep.sum() >= 4 and not keep.all():
        m, res = _fit(xy[keep], uv[keep], model)
    return m, float(np.median(res)) / unit


def _flow_engine(method: str):
    if method == "dis":
        dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
        return lambda a, b: dis.calc(a, b, None)
    if method == "farneback":
        return lambda a, b: cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    raise ValueError(f"unknown flow method {method!r}")


def pair_motion(
    f0: np.ndarray, f1: np.ndarray, lm0: np.ndarray, lm1: np.ndarray, calc
) -> tuple[dict[str, np.ndarray], float, float, float] | None:
    """Own motion of each region between two frames (BGR or gray), head motion removed.

    Returns ({roi: (dx, dy) in IOD, face frame}, head shift in IOD, fit residual in IOD,
    IOD in px), or None when the face is too small or the crop is empty."""
    iod, roll = iod_and_roll(lm0)
    if not np.isfinite(iod) or iod < MIN_IOD_PX:
        return None
    both = np.concatenate([lm0, lm1]).astype(np.float64)
    h, w = f0.shape[:2]
    m = CROP_MARGIN_IOD * iod
    x0 = max(0, math.floor(both[:, 0].min() - m))
    y0 = max(0, math.floor(both[:, 1].min() - m))
    x1 = min(w, math.ceil(both[:, 0].max() + m))
    y1 = min(h, math.ceil(both[:, 1].max() + m))
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    s = min(1.0, FLOW_IOD_PX / iod)
    crops = []
    for f in (f0, f1):
        c = f[y0:y1, x0:x1]
        if c.ndim == 3:
            c = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
        if s < 1.0:
            c = cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        crops.append(np.ascontiguousarray(c))
    flow = calc(crops[0], crops[1])
    fh, fw = flow.shape[:2]
    unit = iod * s                                   # one IOD in crop pixels
    lm = (lm0.astype(np.float64) - (x0, y0)) * s     # landmarks in crop pixels
    centre = np.array([fw / 2.0, fh / 2.0])

    def region_mean(bx0: float, by0: float, bx1: float, by1: float, med: bool) -> np.ndarray:
        a0, b0 = max(0, round(bx0)), max(0, round(by0))
        a1, b1 = min(fw, round(bx1) + 1), min(fh, round(by1) + 1)
        if a1 - a0 < 2 or b1 - b0 < 2:
            return np.array([np.nan, np.nan])
        v = flow[b0:b1, a0:a1].reshape(-1, 2)
        return np.median(v, 0) if med else v.mean(0)

    ph = PATCH_HALF_IOD * unit
    rig = _pts(lm, RIGID_POINTS)
    uv = np.array([region_mean(p[0] - ph, p[1] - ph, p[0] + ph, p[1] + ph, True) for p in rig])
    ok = np.isfinite(uv).all(1)
    if ok.sum() < 3:
        return None
    mat, resid = robust_rigid_fit(rig[ok] - centre, uv[ok], unit)
    head = float(math.hypot(mat[0, 2], mat[1, 2])) / unit
    c, sn = math.cos(-roll), math.sin(-roll)
    out: dict[str, np.ndarray] = {}
    for name, (bx0, by0, bx1, by1) in roi_boxes(lm, unit).items():
        own = region_mean(bx0, by0, bx1, by1, False)
        rc = np.array([[(bx0 + bx1) / 2.0, (by0 + by1) / 2.0]]) - centre
        own = own - (mat[:, :2] @ rc[0] + mat[:, 2])
        out[name] = np.array([c * own[0] - sn * own[1], sn * own[0] + c * own[1]]) / unit
    return out, head, resid, iod


def _empty(fs: FaceSeries) -> FlowSeries:
    n = fs.t.size
    return FlowSeries(fs.face_id, np.asarray(fs.t, float), fs.fps,
                      {r: np.full((n, 2), np.nan) for r in ROIS}, np.full(n, np.nan),
                      np.full(n, np.nan), np.full(n, np.nan))


def flow_from_frames(frames: Iterable[np.ndarray], faces: Sequence[FaceSeries],
                     method: str = FLOW_METHOD) -> list[FlowSeries]:
    """Flow series for every face that carries landmarks, from decoded frames in order."""
    use = [f for f in faces if getattr(f, "landmarks", None) is not None]
    out = [_empty(f) for f in use]
    if not use:
        return out
    calc = _flow_engine(method)
    prev = None
    for i, frame in enumerate(frames):
        if prev is not None:
            for fs, fl in zip(use, out, strict=True):
                lm = fs.landmarks
                if i >= lm.shape[0]:
                    continue
                lm0, lm1 = lm[i - 1], lm[i]
                if not (np.isfinite(lm0).all() and np.isfinite(lm1).all()):
                    continue
                r = pair_motion(prev, frame, lm0, lm1, calc)
                if r is None:
                    continue
                rois, fl.head[i], fl.fit_resid[i], fl.iod_px[i] = r
                for name, v in rois.items():
                    fl.roi[name][i] = v
        prev = frame
    return out


def _video_frames(video_path: str) -> Iterable[np.ndarray]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError(f"cannot open video: {video_path}")
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield frame
    finally:
        cap.release()


def analyse_flow(video_path: str, faces: Sequence[FaceSeries],
                 method: str = FLOW_METHOD) -> list[FlowSeries]:
    """Decode the video again and measure region motion for every face with landmarks.
    Frames are read in the same order as sixthai.face.analyse_faces, so index i is frame i."""
    if not any(getattr(f, "landmarks", None) is not None for f in faces):
        return []
    return flow_from_frames(_video_frames(video_path), faces, method)


# ================================================================ spotting
def _segments(ok: np.ndarray) -> list[tuple[int, int]]:
    return ev_mod._runs(ok)


def detrended_displacement(v: np.ndarray, ok: np.ndarray, fps: float) -> np.ndarray:
    """Sum the per-frame motion into a displacement within each unbroken stretch of readable
    frames and subtract a rolling median of DETREND_S. (n, 2), NaN outside the stretches."""
    from scipy.ndimage import median_filter

    n = v.shape[0]
    out = np.full((n, 2), np.nan)
    size = max(3, round(DETREND_S * (fps if fps > 0 else 25.0)) | 1)
    for i0, i1 in _segments(ok):
        seg = np.cumsum(v[i0 : i1 + 1], axis=0)
        if seg.shape[0] < 3:
            continue
        for k in range(2):
            out[i0 : i1 + 1, k] = seg[:, k] - median_filter(seg[:, k], size=size, mode="nearest")
    return out


def direction_of(roi: str, dx: float, dy: float) -> str:
    """down / up when the movement is mostly along the face, else inward / outward (towards or
    away from the middle of the face) for side regions and sideways for the middle ones."""
    if abs(dy) >= abs(dx):
        return "down" if dy > 0 else "up"
    side = SIDE.get(roi)
    if side is None:
        return "sideways"
    return "inward" if dx * side < 0 else "outward"


def _blink_mask(fs: FaceSeries) -> np.ndarray:
    """Frames near a blink: face seen (eye_h finite) but no vertical eye reading (eye_v NaN,
    which sixthai.face sets while eyeBlink > 0.5)."""
    t = np.asarray(fs.t, float)
    eh, evv = fs.au.get("eye_h"), fs.au.get("eye_v")
    if eh is None or evv is None or eh.size != t.size:
        return np.zeros(t.size, dtype=bool)
    blink = np.isfinite(eh) & ~np.isfinite(evv)
    out = blink.copy()
    for i0, i1 in ev_mod._runs(blink):
        out |= (t >= t[i0] - BLINK_PAD_S) & (t <= t[i1] + BLINK_PAD_S)
    return out


def _head_mask(fl: FlowSeries) -> np.ndarray:
    dt = ev_mod._frame_dt(fl.t, fl.fps)
    speed = ev_mod.rolling_mean_time(fl.t, fl.head / dt, HEAD_SMOOTH_S, 0.5, fl.fps)
    return np.isfinite(speed) & (speed > HEAD_SPEED_MAX)


def roi_z(fl: FlowSeries, fs: FaceSeries | None, roi: str, call_duration: float | None
          ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Robust z of the detrended displacement, one column per direction (x across the face,
    y along it), each against its own spread in this call, so sideways head residue does not
    hide an up or down movement. Returns (max |z| per frame, signed z (n, 2), displacement
    (n, 2) in IOD)."""
    v = fl.roi[roi]
    ok = np.isfinite(v).all(1)
    if fs is not None:
        box = np.asarray(fs.box_h, float)
        if box.size == ok.size:
            ok &= np.isfinite(box) & (box >= ev_mod.MIN_BOX_H)
    d = detrended_displacement(v, ok, fl.fps)
    zs = np.stack([robust_z(d[:, k], fl.t, call_duration, scale_floor=FLOW_SCALE_FLOOR)
                   for k in range(2)], 1)
    return np.fmax(np.abs(zs[:, 0]), np.abs(zs[:, 1])), zs, d


def detect_flow_events(
    flows: Iterable[FlowSeries],
    faces: Sequence[FaceSeries],
    speaker_face_map: Mapping[str, int],
    call_duration: float | None = None,
    utterances: Sequence[Utterance] | None = None,
    guard: bool = True,
    speech_guard: bool = True,
    rois: Sequence[str] = ROIS,
) -> list[Event]:
    """Brief movements per region per face, as face channel events "flow_<group>_micro".

    `guard=False` turns off the tail-scaled threshold, refractory period and per-minute cap
    (the head speed, blink and speech guards stay unless `speech_guard=False`). For evaluation.
    """
    inv = ev_mod._face_to_speaker(speaker_face_map)
    by_id = {f.face_id: f for f in faces}
    out: list[Event] = []
    for fl in flows:
        t = np.asarray(fl.t, float)
        if t.size < 3:
            continue
        fs = by_id.get(fl.face_id)
        dt = ev_mod._frame_dt(t, fl.fps)
        spk = ev_mod._label(fl.face_id, inv)
        readable = np.isfinite(fl.head)
        minutes = float(readable.sum()) * dt / 60.0
        head_busy = _head_mask(fl)
        blink = _blink_mask(fs) if fs is not None else np.zeros(t.size, dtype=bool)
        talk = np.zeros(t.size, dtype=bool)
        if speech_guard and fs is not None:
            spans = [(u.start, u.end) for u in (utterances or ()) if u.speaker == spk]
            talk = ev_mod.speaking_mask(fs, spans)
        iod_med = float(np.nanmedian(fl.iod_px)) if np.isfinite(fl.iod_px).any() else math.nan
        for roi in rois:
            z, zs, d = roi_z(fl, fs, roi, call_duration)
            mask = head_busy.copy()
            if roi in BLINK_ROIS:
                mask |= blink
            if roi in MOUTH_ROIS:
                mask |= talk
            z = np.where(mask, np.nan, z)
            if not np.any(np.isfinite(z)):
                continue
            thr = ev_mod.micro_threshold(z) if guard else FLOW_Z
            thr = max(thr, FLOW_Z)
            cands = []
            for i0, i1 in ev_mod._micro_runs(z, t, dt, thr):
                seg = d[i0 : i1 + 1]
                mag = np.hypot(seg[:, 0], seg[:, 1])
                amp = float(np.nanmax(mag))
                if amp < MIN_AMP_IOD:
                    continue
                dx, dy = (float(x) for x in np.nanmean(seg, 0))
                zx, zy = (float(x) for x in np.nanmean(zs[i0 : i1 + 1], 0))
                cands.append(_flow_event(roi, dx, dy, zx, zy, amp, iod_med, z, t, dt, i0, i1,
                                         spk, fl.face_id))
            out += ev_mod._guard(cands, minutes) if guard else cands
    out.sort(key=lambda e: (e.start, e.kind))
    return out


def _flow_event(roi: str, dx: float, dy: float, zx: float, zy: float, amp: float,
                iod_px: float, z: np.ndarray, t: np.ndarray, dt: float, i0: int, i1: int,
                spk: str, face_id: int) -> Event:
    """The direction is that of the component with the larger mean z over the event."""
    group = GROUP[roi]
    direction = direction_of(roi, zx, zy)
    neg = direction in NEGATIVE_DIRECTIONS.get(group, ())
    return Event(
        channel="face", kind=f"flow_{group}_micro", start=float(t[i0]),
        end=float(t[i1] + dt), peak_z=float(np.nanmax(z[i0 : i1 + 1])), speaker=spk,
        negative_leaning=neg, weight=1.0,
        details={"source": "flow", "roi": roi, "direction": direction, "face_id": face_id,
                 "frames": int(i1 - i0 + 1), "dx_iod": round(dx, 5), "dy_iod": round(dy, 5),
                 "amp_iod": round(amp, 5),
                 "amp_px": round(amp * iod_px, 3) if np.isfinite(iod_px) else None},
    )
