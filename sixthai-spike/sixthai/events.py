"""Event detectors for face, voice and body.

Each detector compares a person to their own baseline (sixthai.baseline) and returns plain
movement events. No detector names a feeling; an event is "AU4 rose", not what it means.

Thresholds come from docs/SPEC.md. Where a SPEC number could not meet the synthetic targets,
or the SPEC is silent, the value used here is named in a constant and explained in docs/EVAL.md.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from sixthai.baseline import MIN_BASELINE_N_UTT, baseline_mask, robust_z
from sixthai.types import AU_KEYS, BodySeries, Event, FaceSeries, Utterance, VoiceFeat

# ---------------------------------------------------------------- face (SPEC values)
MICRO_Z = 3.0            # SPEC: AU z >= 3.0
MICRO_MAX_S = 0.5        # SPEC: rises and falls within <= 0.5 s
MICRO_MIN_FRAMES = 2     # SPEC: >= 2 consecutive frames
MIN_BOX_H = 80.0         # SPEC: box_h >= 80 px (applied to micro and macro, see EVAL.md)
MACRO_WIN_S = 3.0        # SPEC: rolling 3 s mean
MACRO_Z = 2.0            # SPEC: mean z >= 2.0
MACRO_MIN_S = 1.5        # SPEC: for >= 1.5 s
MACRO_MIN_VALID = 0.5    # a 3 s window needs half its frames to have a face
AU6_PRESENT_Z = 2.0      # AU12 counts as "with AU6" if mean AU6 z over the event reaches this
MICRO_SETTLE_S = 0.3     # a micro event must be near baseline this close before and after
MICRO_SETTLE_Z = 1.5     # "near baseline" means some frame below this z
AU_SCALE_FLOOR = 0.005   # blendshape units; guards MAD = 0 on AUs that never fire

# Negative-leaning face cues (SPEC). AU14 is already max(L, R), so a one-sided dimple scores.
# AU12_asym is the same one-sided pattern on the lip corner and is treated as a weak cue.
NEGATIVE_AUS: dict[str, float] = {
    "AU4": 1.0, "AU9": 1.0, "AU14": 1.0, "AU15": 1.0, "AU23_24": 1.0, "gaze_away": 1.0,
    "AU12_asym": 0.5,
}
CONTEXT_AUS = ("AU1", "AU2", "AU7")   # reported, never counted as divergence
WEAK_WEIGHT = 0.5                      # SPEC: AU12 without AU6 = weak (0.5)

# Per-call, per-AU guard (real clip calibration 2026-11-27, docs/EVAL.md and DECISIONS.md).
# Real blendshape noise is heavy tailed and autocorrelated, so z >= 3 is crossed far more often
# than on Gaussian noise. Three parts:
# (1) Tail-scaled micro threshold. The SPEC's z 3.0 sits TAIL_RATIO times above the GUARD_PCTL
#     percentile of z on Gaussian noise. Each AU gets the same distance above its OWN percentile
#     in this call: max(MICRO_Z, TAIL_RATIO * own percentile). On Gaussian noise that is 3.0, so
#     nothing changes there; on a heavy tailed AU the threshold rises. Shifts are not scaled.
# (2) Refractory: of two events of the same AU closer than REFRACTORY_S, the weaker is dropped.
# (3) Budget: at most MAX_PER_MIN events per AU per minute of visible face (at least 1), the
#     strongest kept.
GUARD_PCTL = 99.7
GAUSS_PCTL_Z = 2.748      # the 99.7th percentile of a standard normal
TAIL_RATIO = MICRO_Z / GAUSS_PCTL_Z
# The percentile is estimated only when its tail holds at least this many frames (about 3334
# frames, 2.2 min at 25 fps). On a short clip the 99.7th percentile IS the clip's own biggest
# movement, so the scaled threshold could never be reached and micro events would vanish.
TAIL_MIN_FRAMES = 10
REFRACTORY_S = 1.0
MAX_PER_MIN = 3.0

# Speech guard. Mouth AU proxies move with articulation and laughter, so while the person's own
# mouth is busy (jaw_open moving, or their own utterance when the transcript is given), mouth AUs
# make no events. Upper face cues (AU4, AU9, gaze_away) are unaffected.
MOUTH_AUS = ("AU12", "AU12_asym", "AU14", "AU15", "AU23_24")
JAW_WIN_S = 1.0          # rolling window for jaw movement
JAW_SD_MIN = 0.04        # rolling SD of jaw_open (blendshape units) that counts as talking
SPEECH_PAD_S = 0.3       # widened by this on both sides

# ---------------------------------------------------------------- voice
# SPEC values are pitch z <= -1.5 or >= 2, rate z <= -1.5, latency z >= 2. On noise-only
# utterances the two -1.5 cut-offs each fire on about 7%, above the 5% target, so those two move
# to -2.0. The others keep the SPEC value. Latency keeps the SPEC 2.0 but is z-scored on log seconds: pause lengths are skewed,
# and on raw seconds the long tail fires on about 6% of ordinary replies. EVAL.md has the numbers.
SPEC_VOICE = {"pitch_low": -1.5, "pitch_high": 2.0, "rate_low": -1.5, "latency_high": 2.0}
VOICE = {"pitch_low": -2.0, "pitch_high": 2.0, "rate_low": -2.0, "latency_high": 2.0}
LATENCY_FLOOR_S = 0.05     # overlaps and instant replies are clamped before the log
# Spread floors on 1.4826*MAD. A speaker whose values barely move would otherwise turn a tiny
# wobble (200.0 Hz vs 200.4 Hz, or a 0.0 s vs 0.3 s reply) into z in the thousands or millions.
PITCH_FLOOR_HZ = 5.0       # and at least PITCH_FLOOR_REL of the speaker's median pitch
PITCH_FLOOR_REL = 0.03
RATE_FLOOR_WPS = 0.3
LOG_LATENCY_FLOOR = 0.3    # natural log units, about a factor of 1.35
FILLED_PAUSES_MIN = 2      # SPEC: >= 2 in one utterance
FILLED_PAUSES_OVER_MEDIAN = 2  # and at least this many above the speaker's own median
RATE_MIN_WORDS = 3         # words per second is meaningless on a one-word "yes"
RATE_MIN_S = 1.0

# ---------------------------------------------------------------- body
LEAN_Z = -2.0            # SPEC: torso_size z <= -2
LEAN_SMOOTH_S = 1.0
LEAN_MIN_S = 1.0
NOD_WINDOW_S = 10.0      # SPEC: >= 2 nods per 10 s
NOD_MIN_COUNT = 2
NOD_QUIET_S = 3.0        # "rate drops to 0": no nod for this long after the last one
NOD_PROMINENCE_SD = 4.0  # a nod is a pitch excursion of this many robust SDs from trend
NOD_DETREND_S = 2.0
FREEZE_RATIO = 0.3       # rolling motion below 30% of the person's median motion
FREEZE_SMOOTH_S = 1.0
FREEZE_MIN_S = 1.0       # SPEC is silent; 1 s of near stillness after 1 s smoothing
TOUCH_DIST = 0.6         # wrist within 0.6 shoulder widths of the nose
TOUCH_MIN_S = 0.5        # SPEC: >= 0.5 s
SHOULDERS_MIN = 0.5      # body events only where shoulders are seen in >= 50% of frames
SHOULDERS_PRE_S = 1.0    # of the event span widened like a fusion window
SHOULDERS_POST_S = 2.0


# ================================================================ shared helpers
def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Inclusive (first, last) index pairs of consecutive True values."""
    m = np.asarray(mask, dtype=bool)
    if m.size == 0:
        return []
    d = np.diff(np.concatenate(([0], m.astype(np.int8), [0])))
    starts = np.flatnonzero(d == 1)
    ends = np.flatnonzero(d == -1) - 1
    return list(zip(starts.tolist(), ends.tolist(), strict=True))


def rolling_mean_time(
    t: np.ndarray, x: np.ndarray, width_s: float, min_valid: float = 0.5, fps: float | None = None
) -> np.ndarray:
    """Centred rolling mean over `width_s` seconds, NaN-safe, works on irregular `t`.

    A window with fewer than `min_valid` of its expected frames finite returns NaN.
    """
    t = np.asarray(t, dtype=float)
    x = np.asarray(x, dtype=float)
    n = t.size
    if n == 0:
        return np.zeros(0)
    ok = np.isfinite(x)
    cs = np.concatenate(([0.0], np.cumsum(np.where(ok, x, 0.0))))
    cn = np.concatenate(([0], np.cumsum(ok)))
    lo = np.searchsorted(t, t - width_s / 2, side="left")
    hi = np.searchsorted(t, t + width_s / 2, side="right")
    cnt = cn[hi] - cn[lo]
    expected = width_s * fps if fps and fps > 0 else (hi - lo)
    out = np.full(n, np.nan)
    good = (cnt > 0) & (cnt >= min_valid * np.asarray(expected))
    out[good] = (cs[hi] - cs[lo])[good] / cnt[good]
    return out


def _frame_dt(t: np.ndarray, fps: float) -> float:
    if fps and fps > 0:
        return 1.0 / fps
    if t.size > 1:
        return float(np.median(np.diff(t)))
    return 0.04


def _face_to_speaker(speaker_face_map: Mapping[str, int]) -> dict[int, str]:
    return {fid: spk for spk, fid in speaker_face_map.items()}


def _label(face_id: int, inv: Mapping[int, str]) -> str:
    return inv.get(face_id, f"face{face_id}")


# ================================================================ face
def _au_z(fs: FaceSeries, key: str, call_duration: float | None) -> np.ndarray:
    n = fs.t.size
    raw = fs.au.get(key)
    if raw is None or raw.size != n:
        return np.full(n, np.nan)
    vals = np.asarray(raw, dtype=float).copy()
    box = np.asarray(fs.box_h, dtype=float)
    vals[~(np.isfinite(box) & (box >= MIN_BOX_H))] = np.nan
    return robust_z(vals, fs.t, call_duration, scale_floor=AU_SCALE_FLOOR)


def _micro_runs(z: np.ndarray, t: np.ndarray, dt: float, thr: float = MICRO_Z
                ) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    above = np.isfinite(z) & (z >= thr)
    n = z.size
    for i0, i1 in _runs(above):
        if i1 - i0 + 1 < MICRO_MIN_FRAMES:
            continue
        if np.any(np.diff(t[i0 : i1 + 1]) > 1.5 * dt):
            continue  # a time gap inside the run means dropped frames, not a rise and fall
        if (t[i1] - t[i0]) + dt > MICRO_MAX_S + 1e-9:
            continue
        # Must be seen to rise from and fall back to a measured frame below threshold.
        if i0 == 0 or i1 == n - 1:
            continue
        if not (np.isfinite(z[i0 - 1]) and np.isfinite(z[i1 + 1])):
            continue
        # "Rises and falls": a flicker on top of a held raise is not a micro event.
        before = z[(t >= t[i0] - MICRO_SETTLE_S) & (t < t[i0])]
        after = z[(t > t[i1]) & (t <= t[i1] + MICRO_SETTLE_S)]
        if not (np.nanmin(before) < MICRO_SETTLE_Z and np.nanmin(after) < MICRO_SETTLE_Z):
            continue
        out.append((i0, i1))
    return out


def _macro_runs(
    z: np.ndarray, t: np.ndarray, fps: float
) -> tuple[list[tuple[int, int]], np.ndarray]:
    rm = rolling_mean_time(t, z, MACRO_WIN_S, MACRO_MIN_VALID, fps)
    above = np.isfinite(rm) & (rm >= MACRO_Z)
    dt = _frame_dt(t, fps)
    runs = [(a, b) for a, b in _runs(above) if (t[b] - t[a]) + dt >= MACRO_MIN_S]
    return runs, rm


def _au12_kind(au6z: np.ndarray, i0: int, i1: int, suffix: str) -> tuple[str, bool, float]:
    # Mean, not peak: one jittery AU6 frame should not turn a lone AU12 into a full one.
    seg = au6z[i0 : i1 + 1]
    au6_mean = float(np.nanmean(seg)) if np.any(np.isfinite(seg)) else float("nan")
    if np.isfinite(au6_mean) and au6_mean >= AU6_PRESENT_Z:
        return f"AU12{suffix}", False, 1.0
    return f"AU12_no_AU6{suffix}", True, WEAK_WEIGHT


def speaking_mask(
    fs: FaceSeries, spans: Sequence[tuple[float, float]] = ()
) -> np.ndarray:
    """True on frames where this person's mouth is busy talking (or laughing).

    From jaw movement: rolling SD of jaw_open over JAW_WIN_S at or above JAW_SD_MIN. Plus any
    `spans` (start, end) given, such as the person's own utterances. Widened by SPEECH_PAD_S.
    """
    t = np.asarray(fs.t, dtype=float)
    busy = np.zeros(t.size, dtype=bool)
    jaw = fs.au.get("jaw_open")
    if jaw is not None and jaw.size == t.size:
        j = np.asarray(jaw, dtype=float)
        m1 = rolling_mean_time(t, j, JAW_WIN_S, 0.5, fs.fps)
        m2 = rolling_mean_time(t, j * j, JAW_WIN_S, 0.5, fs.fps)
        sd = np.sqrt(np.maximum(m2 - m1 * m1, 0.0))
        busy |= np.isfinite(sd) & (sd >= JAW_SD_MIN)
    for a, b in spans:
        busy |= (t >= a) & (t <= b)
    if not busy.any():
        return busy
    out = busy.copy()
    for i0, i1 in _runs(busy):
        out |= (t >= t[i0] - SPEECH_PAD_S) & (t <= t[i1] + SPEECH_PAD_S)
    return out


def micro_threshold(z: np.ndarray) -> float:
    """Micro event threshold for this AU in this call: max(MICRO_Z, TAIL_RATIO * the AU's own
    GUARD_PCTL percentile of z). Equals MICRO_Z on Gaussian noise (see the constants), and
    on a series too short for the tail to hold TAIL_MIN_FRAMES frames."""
    fz = z[np.isfinite(z)]
    if fz.size * (1.0 - GUARD_PCTL / 100.0) < TAIL_MIN_FRAMES:
        return MICRO_Z
    return max(MICRO_Z, TAIL_RATIO * float(np.percentile(fz, GUARD_PCTL)))


def _guard(cands: list[Event], minutes: float) -> list[Event]:
    """Refractory period and per-minute budget for one AU. Shifts are kept before micro events
    (a held change is the stronger observation, and a shift's peak is a 3 s mean, not a frame z,
    so the two peaks are not comparable); within each, the higher peak first."""
    budget = max(1, int(MAX_PER_MIN * minutes + 0.5))
    kept: list[Event] = []
    for ev in sorted(cands, key=lambda e: (not e.kind.endswith("_shift"), -e.peak_z)):
        if len(kept) >= budget:
            break
        if any(ev.start < k.end + REFRACTORY_S and k.start < ev.end + REFRACTORY_S
               for k in kept):
            continue
        kept.append(ev)
    return kept


def detect_face_events(
    faces: Iterable[FaceSeries],
    speaker_face_map: Mapping[str, int],
    call_duration: float | None = None,
    utterances: Sequence[Utterance] | None = None,
    guard: bool = True,
    speech_guard: bool = True,
) -> list[Event]:
    """Micro events (<= 0.5 s spikes) and macro shifts (3 s mean) per AU, per face.

    Only AU_KEYS make events; helper keys (jaw_open, box_cx, ...) never do. Faces not in
    `speaker_face_map` are labelled "face<id>" so they never match a speaker. `utterances`, when
    given, add the mapped speaker's own speech to the speech guard. `guard=False` turns off the
    per-AU guard and the speech guard (the detector as it was before 2026-11-27);
    `speech_guard=False` turns off only the speech guard. Both are for evaluation.
    """
    inv = _face_to_speaker(speaker_face_map)
    events: list[Event] = []
    for fs in faces:
        t = np.asarray(fs.t, dtype=float)
        if t.size < 3:
            continue
        dt = _frame_dt(t, fs.fps)
        spk = _label(fs.face_id, inv)
        zs = {k: _au_z(fs, k, call_duration) for k in AU_KEYS if k in fs.au}
        au6z = zs.get("AU6", np.full(t.size, np.nan))
        visible = np.isfinite(np.asarray(fs.box_h, dtype=float))
        minutes = float(visible.sum()) * dt / 60.0
        busy = np.zeros(t.size, dtype=bool)
        if guard and speech_guard:
            spans = [(u.start, u.end) for u in (utterances or ()) if u.speaker == spk]
            busy = speaking_mask(fs, spans)
        for key, z in zs.items():
            if key == "AU6" or not np.any(np.isfinite(z)):
                continue
            if busy.any() and key in MOUTH_AUS:
                z = np.where(busy, np.nan, z)
                if not np.any(np.isfinite(z)):
                    continue
            runs, rm = _macro_runs(z, t, fs.fps)
            cands = [_face_event(key, rm, t, dt, i0, i1, "_shift", spk, au6z, fs)
                     for i0, i1 in runs]
            held = [(t[a], t[b] + dt) for a, b in runs]
            thr = micro_threshold(z) if guard else MICRO_Z
            for i0, i1 in _micro_runs(z, t, dt, thr):
                if any(h0 <= t[i0] and t[i1] <= h1 for h0, h1 in held):
                    continue  # already covered by the shift of the same AU
                cands.append(_face_event(key, z, t, dt, i0, i1, "_micro", spk, au6z, fs))
            events += _guard(cands, minutes) if guard else cands
    events.sort(key=lambda e: (e.start, e.kind))
    return events


def face_divergence_fraction(
    events: Iterable[Event], speaker: str, duration: float, window_s: float = 5.0,
    face: FaceSeries | None = None, min_visible: float = 0.5,
) -> float | None:
    """Share of `window_s` windows tiling [0, duration) that hold a negative-leaning face event
    of `speaker`. A last partial window counts if it is at least half a window long. With
    `face`, only windows where the face is seen in at least `min_visible` of frames count.
    None when no window counts."""
    n = int(duration // window_s) + (1 if duration % window_s >= window_s / 2 else 0)
    evs = [e for e in events if e.channel == "face" and e.negative_leaning
           and e.speaker == speaker]
    hit = total = 0
    for k in range(n):
        w0, w1 = k * window_s, min((k + 1) * window_s, duration)
        if face is not None:
            m = (face.t >= w0) & (face.t < w1)
            if not m.any() or np.isfinite(face.box_h[m]).mean() < min_visible:
                continue
        total += 1
        hit += any(e.start < w1 and e.end > w0 for e in evs)
    return hit / total if total else None


def _face_event(
    key: str, z: np.ndarray, t: np.ndarray, dt: float, i0: int, i1: int,
    suffix: str, spk: str, au6z: np.ndarray, fs: FaceSeries,
) -> Event:
    peak = float(np.nanmax(z[i0 : i1 + 1]))
    if key == "AU12":
        kind, neg, w = _au12_kind(au6z, i0, i1, suffix)
    elif key in NEGATIVE_AUS:
        kind, neg, w = f"{key}{suffix}", True, NEGATIVE_AUS[key]
    else:
        kind, neg, w = f"{key}{suffix}", False, 1.0
    return Event(
        channel="face", kind=kind, start=float(t[i0]), end=float(t[i1] + dt),
        peak_z=peak, speaker=spk, negative_leaning=neg, weight=w,
        details={"au": key, "face_id": fs.face_id, "frames": int(i1 - i0 + 1)},
    )


# ================================================================ voice
@dataclass
class _UttFeat:
    utt: Utterance
    feat: VoiceFeat


def _n_words(u: Utterance) -> int:
    return len(u.words) if u.words else len(u.text.split())


def detect_voice_events(
    voice_feats: Sequence[VoiceFeat],
    utterances: Sequence[Utterance],
    call_duration: float | None = None,
    thresholds: Mapping[str, float] | None = None,
) -> list[Event]:
    """Per-utterance voice events, z-scored per speaker across that speaker's utterances."""
    th = dict(VOICE if thresholds is None else thresholds)
    by_idx = {u.index: u for u in utterances}
    if call_duration is None and utterances:
        call_duration = max(u.end for u in utterances)
    per_spk: dict[str, list[_UttFeat]] = {}
    for vf in voice_feats:
        u = by_idx.get(vf.utt_index)
        if u is not None:
            per_spk.setdefault(u.speaker, []).append(_UttFeat(u, vf))

    events: list[Event] = []
    for spk, rows in per_spk.items():
        rows.sort(key=lambda r: r.utt.start)
        starts = np.array([r.utt.start for r in rows])
        pitch = np.array([_f(r.feat.pitch_mean) for r in rows])
        rate_ok = np.array(
            [_n_words(r.utt) >= RATE_MIN_WORDS and (r.utt.end - r.utt.start) >= RATE_MIN_S
             for r in rows]
        )
        rate = np.where(rate_ok, np.array([_f(r.feat.rate_wps) for r in rows]), np.nan)
        lat = np.array([_f(r.feat.latency_s) for r in rows])
        log_lat = np.log(np.maximum(lat, LATENCY_FLOOR_S))  # NaN stays NaN
        zp = robust_z(pitch, starts, call_duration, min_n=MIN_BASELINE_N_UTT,
                      scale_floor=PITCH_FLOOR_HZ, rel_floor=PITCH_FLOOR_REL)
        zr = robust_z(rate, starts, call_duration, min_n=MIN_BASELINE_N_UTT,
                      scale_floor=RATE_FLOOR_WPS)
        zl = robust_z(log_lat, starts, call_duration, min_n=MIN_BASELINE_N_UTT,
                      scale_floor=LOG_LATENCY_FLOOR)
        fp = np.array([r.feat.filled_pauses for r in rows], dtype=float)
        fp_med = float(np.median(fp)) if fp.size else 0.0
        fp_min = max(FILLED_PAUSES_MIN, fp_med + FILLED_PAUSES_OVER_MEDIAN)

        for i, r in enumerate(rows):
            u = r.utt
            base = {"utt_index": u.index}
            if np.isfinite(zp[i]) and zp[i] <= th["pitch_low"]:
                events.append(_voice(spk, "pitch_down", u.start, u.end, zp[i], base))
            if np.isfinite(zp[i]) and zp[i] >= th["pitch_high"]:
                events.append(_voice(spk, "pitch_up", u.start, u.end, zp[i], base))
            if np.isfinite(zr[i]) and zr[i] <= th["rate_low"]:
                events.append(_voice(spk, "rate_down", u.start, u.end, zr[i], base))
            if np.isfinite(zl[i]) and zl[i] >= th["latency_high"]:
                lat_s = float(lat[i])
                events.append(_voice(spk, "latency_up", u.start - lat_s, u.start, zl[i],
                                     {**base, "latency_s": lat_s}))
            if fp[i] >= fp_min:
                events.append(_voice(spk, "filled_pauses", u.start, u.end, float(fp[i]),
                                     {**base, "count": int(fp[i])}))
    events.sort(key=lambda e: (e.start, e.kind))
    return events


def _f(v: float | None) -> float:
    return float("nan") if v is None else float(v)


def _voice(spk: str, kind: str, s: float, e: float, z: float, details: dict) -> Event:
    return Event(channel="voice", kind=kind, start=float(s), end=float(e), peak_z=float(z),
                 speaker=spk, negative_leaning=True, weight=1.0, details=details)


# ================================================================ body
def detect_body_events(
    bodies: Iterable[BodySeries],
    speaker_face_map: Mapping[str, int],
    call_duration: float | None = None,
) -> list[Event]:
    """Lean back, nodding stops, freeze and self-touch. Arms crossed is skipped in the spike.

    Quality gate: an event is kept only if the shoulders (torso_size finite) are seen in at
    least SHOULDERS_MIN of the frames from 1 s before to 2 s after it. Each kept event carries
    that share in details["shoulders_visible"].
    """
    inv = _face_to_speaker(speaker_face_map)
    events: list[Event] = []
    for bs in bodies:
        t = np.asarray(bs.t, dtype=float)
        if t.size < 3:
            continue
        spk = _label(bs.face_id, inv)
        mine = (_lean_back(bs, t, spk, call_duration) + _nodding_stops(bs, t, spk)
                + _freeze(bs, t, spk, call_duration) + _self_touch(bs, t, spk))
        _shoulders_gate(mine, bs, t)
        events += mine
    events.sort(key=lambda e: (e.start, e.kind))
    return [e for e in events if e.details.get("shoulders_visible", 0.0) >= SHOULDERS_MIN]


def _shoulders_gate(bodies_events: list[Event], bs: BodySeries, t: np.ndarray) -> None:
    seen = np.isfinite(np.asarray(bs.torso_size, dtype=float))
    for e in bodies_events:
        m = (t >= e.start - SHOULDERS_PRE_S) & (t < e.end + SHOULDERS_POST_S)
        e.details["shoulders_visible"] = round(float(seen[m].mean()) if m.any() else 0.0, 3)


def _body(spk: str, kind: str, t: np.ndarray, i0: int, i1: int, dt: float, z: float,
          face_id: int) -> Event:
    return Event(channel="body", kind=kind, start=float(t[i0]), end=float(t[i1] + dt),
                 peak_z=float(z), speaker=spk, negative_leaning=True, weight=1.0,
                 details={"face_id": face_id})


def _lean_back(bs: BodySeries, t: np.ndarray, spk: str, dur: float | None) -> list[Event]:
    dt = _frame_dt(t, bs.fps)
    z = robust_z(np.asarray(bs.torso_size, float), t, dur)
    zs = rolling_mean_time(t, z, LEAN_SMOOTH_S, 0.5, bs.fps)
    out = []
    for i0, i1 in _runs(np.isfinite(zs) & (zs <= LEAN_Z)):
        if t[i1] - t[i0] + dt >= LEAN_MIN_S:
            out.append(_body(spk, "lean_back", t, i0, i1, dt,
                             float(np.nanmin(zs[i0 : i1 + 1])), bs.face_id))
    return out


def find_nods(t: np.ndarray, head_pitch: np.ndarray, fps: float) -> np.ndarray:
    """Times of nods: head pitch excursions far above the person's own jitter."""
    from scipy.signal import find_peaks

    x = np.asarray(head_pitch, dtype=float)
    if x.size < 5 or np.isfinite(x).sum() < 5:
        return np.zeros(0)
    smooth = rolling_mean_time(t, x, 0.12, 0.5, fps)
    trend = rolling_mean_time(t, x, NOD_DETREND_S, 0.5, fps)
    d = smooth - trend
    ok = np.isfinite(d)
    if ok.sum() < 5:
        return np.zeros(0)
    med = np.median(d[ok])
    sd = 1.4826 * np.median(np.abs(d[ok] - med)) + 1e-6
    # Sign conventions for pitch differ between trackers, so a nod is an excursion either way.
    filled = np.abs(np.where(ok, d, med) - med)
    dist = max(1, round(0.25 * (fps if fps > 0 else 25)))
    peaks, _ = find_peaks(filled, height=NOD_PROMINENCE_SD * sd,
                          prominence=NOD_PROMINENCE_SD * sd / 2, distance=dist)
    peaks = peaks[ok[peaks]]
    return t[peaks]


def _nodding_stops(bs: BodySeries, t: np.ndarray, spk: str) -> list[Event]:
    dt = _frame_dt(t, bs.fps)
    nods = find_nods(t, bs.head_pitch, bs.fps)
    if nods.size < NOD_MIN_COUNT:
        return []
    visible = np.isfinite(np.asarray(bs.head_pitch, float))
    out = []
    for k, tn in enumerate(nods):
        nxt = nods[k + 1] if k + 1 < nods.size else np.inf
        if nxt - tn <= NOD_QUIET_S:
            continue  # nodding continues
        recent = int(np.sum((nods > tn - NOD_WINDOW_S) & (nods <= tn)))
        if recent < NOD_MIN_COUNT:
            continue
        # The quiet stretch must actually be observed, or a lost track reads as a stop.
        q0 = int(np.searchsorted(t, tn, side="right"))
        q1 = int(np.searchsorted(t, tn + NOD_QUIET_S, side="right")) - 1
        if q1 <= q0 or t[q1] - tn < NOD_QUIET_S - 2 * dt:
            continue
        if visible[q0 : q1 + 1].mean() < 0.8:
            continue
        ev = _body(spk, "nodding_stop", t, q0, q1, dt, float(recent), bs.face_id)
        ev.details["nods_before"] = recent
        out.append(ev)
    return out


def _freeze(bs: BodySeries, t: np.ndarray, spk: str, dur: float | None) -> list[Event]:
    dt = _frame_dt(t, bs.fps)
    m = np.asarray(bs.motion_energy, dtype=float)
    z = robust_z(m, t, dur)
    if not np.any(np.isfinite(z)):
        return []
    use = np.isfinite(m) & baseline_mask(t, dur)
    if use.sum() < 20:
        use = np.isfinite(m)
    med = float(np.median(m[use]))
    if med <= 0:
        return []
    sm = rolling_mean_time(t, m, FREEZE_SMOOTH_S, 0.5, bs.fps)
    zsm = rolling_mean_time(t, z, FREEZE_SMOOTH_S, 0.5, bs.fps)
    out = []
    for i0, i1 in _runs(np.isfinite(sm) & (sm <= FREEZE_RATIO * med)):
        if t[i1] - t[i0] + dt >= FREEZE_MIN_S:
            out.append(_body(spk, "freeze", t, i0, i1, dt,
                             float(np.nanmin(zsm[i0 : i1 + 1])), bs.face_id))
    return out


def _self_touch(bs: BodySeries, t: np.ndarray, spk: str) -> list[Event]:
    dt = _frame_dt(t, bs.fps)
    d = np.asarray(bs.wrist_face_dist, dtype=float)
    out = []
    for i0, i1 in _runs(np.isfinite(d) & (d <= TOUCH_DIST)):
        if np.any(np.diff(t[i0 : i1 + 1]) > 1.5 * dt):
            continue
        if t[i1] - t[i0] + dt >= TOUCH_MIN_S:
            ev = _body(spk, "self_touch", t, i0, i1, dt, float(np.nanmin(d[i0 : i1 + 1])),
                       bs.face_id)
            ev.details["min_dist"] = ev.peak_z
            out.append(ev)
    return out
