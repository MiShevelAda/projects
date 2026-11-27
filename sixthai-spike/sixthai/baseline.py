"""Robust per-person baselines.

Every signal is compared to the same person's own values in the same call:
z = (x - median) / (1.4826 * MAD + 1e-6).
When the call is longer than 8 minutes, the first 60 s are left out of the baseline
(people settle in), but z is still reported for those samples.
All functions are NaN-safe: NaN in, NaN out, and NaN never enters the median or MAD.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

MAD_SCALE = 1.4826
EPS = 1e-6
LONG_CALL_S = 8 * 60.0
SKIP_HEAD_S = 60.0
MIN_BASELINE_N = 20   # frames; below this a frame-level baseline is not trusted
MIN_BASELINE_N_UTT = 10  # utterances; below this an utterance-level baseline is not trusted


def baseline_mask(times: np.ndarray, call_duration: float | None = None) -> np.ndarray:
    """True for samples that may enter the baseline.

    `call_duration` defaults to the largest time seen. The 60 s skip applies only when the
    call is longer than 8 minutes.
    """
    times = np.asarray(times, dtype=float)
    if times.size == 0:
        return np.zeros(0, dtype=bool)
    if call_duration is None:
        finite = times[np.isfinite(times)]
        call_duration = float(finite.max()) if finite.size else 0.0
    if call_duration > LONG_CALL_S:
        return times >= SKIP_HEAD_S
    return np.ones(times.shape, dtype=bool)


def median_mad(values: np.ndarray) -> tuple[float, float]:
    """Median and raw MAD of the finite values. (nan, nan) if there are none."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return float("nan"), float("nan")
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med)))
    return med, mad


def robust_z(
    x: np.ndarray | Sequence[float | None],
    times: np.ndarray | Sequence[float] | None = None,
    call_duration: float | None = None,
    min_n: int = MIN_BASELINE_N,
    scale_floor: float = 0.0,
    rel_floor: float = 0.0,
) -> np.ndarray:
    """Robust z-scores of `x` against its own baseline.

    `times` (same length as x) enables the long-call head skip. If the skipped baseline has
    fewer than `min_n` finite values the whole series is used instead; if even that is too
    small, every z is NaN (no trustworthy baseline, so no events).

    `scale_floor` is a lower bound on 1.4826*MAD. It defaults to 0 (the SPEC formula). It exists
    for signals that sit at exactly zero most of the time (a blendshape that never fires has
    MAD = 0, and then any flicker would score z in the thousands). `rel_floor` is a second lower
    bound, as a share of the absolute median (3% of a speaker's median pitch, for example).
    """
    if isinstance(x, np.ndarray):
        arr = x.astype(float, copy=False)
    else:
        arr = np.array([np.nan if v is None else v for v in x], dtype=float)
    out = np.full(arr.shape, np.nan)
    if arr.size == 0:
        return out
    finite = np.isfinite(arr)
    if times is not None:
        tm = np.asarray(times, dtype=float)
        if tm.shape != arr.shape:
            raise ValueError("times and x must have the same shape")
        use = finite & baseline_mask(tm, call_duration)
        if use.sum() < min_n:
            use = finite
    else:
        use = finite
    if use.sum() < min_n:
        return out
    med, mad = median_mad(arr[use])
    scale = max(MAD_SCALE * mad, scale_floor, rel_floor * abs(med))
    out[finite] = (arr[finite] - med) / (scale + EPS)
    return out
