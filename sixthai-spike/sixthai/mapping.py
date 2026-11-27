"""Map speaker labels to face ids by correlating jaw movement with voice activity."""
from __future__ import annotations

import numpy as np

from sixthai.types import FaceSeries, Utterance


def voice_activity(utterances: list[Utterance], speaker: str, t: np.ndarray) -> np.ndarray:
    """1.0 at frame times inside any utterance of this speaker, else 0.0."""
    va = np.zeros(len(t))
    for u in utterances:
        if u.speaker == speaker:
            va[(t >= u.start) & (t <= u.end)] = 1.0
    return va


def _jaw_activity(jaw: np.ndarray, fps: float) -> np.ndarray:
    """Absolute frame-to-frame jaw change, smoothed over 0.25 s. NaN stays NaN."""
    d = np.abs(np.diff(jaw, prepend=np.nan))
    k = max(round(0.25 * fps), 1)
    out = np.full(len(d), np.nan)
    for i in range(len(d)):
        seg = d[max(0, i - k): i + 1]
        seg = seg[np.isfinite(seg)]
        if seg.size:
            out[i] = seg.mean()
    return out


def correlate(a: np.ndarray, b: np.ndarray, min_samples: int = 10) -> float:
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < min_samples:
        return 0.0
    x, y = a[ok], b[ok]
    if x.std() < 1e-9 or y.std() < 1e-9:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def map_speakers_to_faces(
    faces: list[FaceSeries], utterances: list[Utterance]
) -> dict[str, tuple[int, float]]:
    """Return speaker label -> (face_id, confidence).

    Each speaker's voice-activity series is correlated with each face's jaw movement
    (FaceSeries.au["jaw_open"], an extra key). The best face wins. Confidence is the margin
    between the best and second best correlation (best correlation when only one face).
    Faces without a jaw_open series are ignored.
    """
    cands = [f for f in faces if "jaw_open" in f.au]
    if not cands:
        return {}
    out: dict[str, tuple[int, float]] = {}
    for sp in sorted({u.speaker for u in utterances}):
        scores = []
        for f in cands:
            va = voice_activity(utterances, sp, f.t)
            scores.append((correlate(_jaw_activity(f.au["jaw_open"], f.fps), va), f.face_id))
        scores.sort(reverse=True)
        best, fid = scores[0]
        margin = best - scores[1][0] if len(scores) > 1 else best
        out[sp] = (fid, float(max(margin, 0.0)))
    return out
