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


MIN_CORR = 0.2     # below this a speaker is left unmapped
MIN_MARGIN = 0.1   # assigned correlation must beat every alternative by this much


def map_speakers_to_faces(
    faces: list[FaceSeries], utterances: list[Utterance],
    min_corr: float = MIN_CORR, min_margin: float = MIN_MARGIN,
) -> dict[str, tuple[int, float]]:
    """Return speaker label -> (face_id, confidence), one face per speaker at most.

    Each speaker's voice-activity series is correlated with each face's jaw movement
    (FaceSeries.au["jaw_open"], an extra key). Faces are assigned one to one by the Hungarian
    method on the correlation matrix. An assigned pair is kept only if its correlation is at
    least `min_corr` and it beats both the speaker's next best face and the face's next best
    speaker by `min_margin` (an alternative below 0 counts as 0). Confidence is that margin.
    A speaker that fails is UNMAPPED: absent from the result, so later steps treat them as
    having no face. Faces without a jaw_open series are ignored.
    """
    from scipy.optimize import linear_sum_assignment

    cands = [f for f in faces if "jaw_open" in f.au]
    speakers = sorted({u.speaker for u in utterances})
    if not cands or not speakers:
        return {}
    corr = np.zeros((len(speakers), len(cands)))
    for j, f in enumerate(cands):
        jaw = _jaw_activity(f.au["jaw_open"], f.fps)
        for i, sp in enumerate(speakers):
            corr[i, j] = correlate(jaw, voice_activity(utterances, sp, f.t))
    rows, cols = linear_sum_assignment(-corr)
    out: dict[str, tuple[int, float]] = {}
    for i, j in zip(rows.tolist(), cols.tolist(), strict=True):
        c = float(corr[i, j])
        other_faces = np.delete(corr[i], j)
        other_spk = np.delete(corr[:, j], i)
        alt = max([0.0, *other_faces.tolist(), *other_spk.tolist()])
        margin = c - alt
        if c >= min_corr and margin >= min_margin:
            out[speakers[i]] = (cands[j].face_id, round(margin, 4))
    return out
