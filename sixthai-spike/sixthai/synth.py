"""Synthetic face, voice and body data with injected events of known timing.

Used by the tests and scripts/eval_synthetic.py. Nothing here comes from a real recording.

Noise model: each signal is a constant per-person level plus AR(1) noise (phi = 0.5), which is
closer to tracker jitter than independent noise because neighbouring frames move together.
Injected events are sized in units of the signal's own noise SD, so "amp 8" means 8 SD.

`make_face_series(..., noise="heavy")` is the harder model added after the real clip
calibration (2026-11-27): AR(1) with phi 0.85 and Student t (3 df) innovations, scaled so the
robust SD (1.4826 * MAD) is `noise_sd`. Real blendshapes looked like that: heavy tailed and slow
to settle. `noise="heavy_bursts"` adds brief movements that are NOT events (about 3 per minute
per AU, 0.1 to 1.0 s, 3 to 15 robust SD), a guess at habit movements. Most bursts are as large as
the injected events, so no threshold can separate them: it is a stress case, reported in
docs/EVAL.md, not a target. The default stays "ar1" so the older tests keep their meaning.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np

from sixthai.types import (
    AU_KEYS,
    BodySeries,
    Event,
    FaceSeries,
    Utterance,
    VoiceFeat,
    Word,
)

AR_PHI = 0.5
HEAVY_PHI = 0.85
HEAVY_DF = 3.0
BURSTS_PER_MIN = 3.0
BURST_DUR_S = (0.1, 1.0)
BURST_AMP_SD = (3.0, 15.0)


@dataclass
class Injected:
    """Ground truth for one injected event. `kind` is the event kind a detector should emit."""
    channel: str
    kind: str
    start: float
    end: float
    speaker: str = "S2"
    details: dict = field(default_factory=dict)


@dataclass
class FaceInjection:
    """`au` is an AU_KEYS name. shape is "micro" (sine bump) or "macro" (plateau with ramps).
    For AU12, `with_au6` raises AU6 alongside it."""
    au: str
    t0: float
    dur: float
    amp_sd: float
    shape: str = "micro"
    with_au6: bool = False


def ar1(n: int, sd: float, rng: np.random.Generator, phi: float = AR_PHI) -> np.ndarray:
    """AR(1) noise with marginal SD `sd`."""
    if n == 0:
        return np.zeros(0)
    e = rng.normal(0.0, sd * np.sqrt(1 - phi**2), n)
    x = np.empty(n)
    x[0] = rng.normal(0.0, sd)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + e[i]
    return x


def heavy_noise(n: int, sd: float, rng: np.random.Generator) -> np.ndarray:
    """AR(1) noise with Student t innovations, scaled so 1.4826 * MAD equals `sd`."""
    if n == 0:
        return np.zeros(0)
    e = rng.standard_t(HEAVY_DF, n)
    x = np.empty(n)
    x[0] = e[0]
    for i in range(1, n):
        x[i] = HEAVY_PHI * x[i - 1] + e[i]
    x -= np.median(x)
    return x * sd / (1.4826 * float(np.median(np.abs(x))) + 1e-12)


def _bursts(t: np.ndarray, sd: float, rng: np.random.Generator,
            protect: np.ndarray) -> np.ndarray:
    """Habit movements: brief raises that are not events. None inside `protect`."""
    out = np.zeros_like(t)
    duration = float(t[-1]) if t.size else 0.0
    for _ in range(rng.poisson(BURSTS_PER_MIN * duration / 60.0)):
        t0 = rng.uniform(0, duration)
        dur = rng.uniform(*BURST_DUR_S)
        env = _envelope(t, t0, dur, "micro")
        if np.any(protect & (env > 0)):
            continue
        out += rng.uniform(*BURST_AMP_SD) * sd * env
    return out


def _envelope(t: np.ndarray, t0: float, dur: float, shape: str) -> np.ndarray:
    env = np.zeros_like(t)
    if shape == "micro":
        m = (t >= t0) & (t < t0 + dur)
        env[m] = np.sin(np.pi * (t[m] - t0) / dur)
    else:
        ramp = min(0.5, dur / 4)
        env = np.clip(np.minimum((t - t0) / ramp, (t0 + dur - t) / ramp), 0.0, 1.0)
    return env


def _expected_face_kind(inj: FaceInjection) -> str:
    suffix = "_micro" if inj.shape == "micro" else "_shift"
    if inj.au == "AU12":
        return f"AU12{suffix}" if inj.with_au6 else f"AU12_no_AU6{suffix}"
    return f"{inj.au}{suffix}"


def make_face_series(
    duration: float = 300.0,
    fps: float = 25.0,
    injections: Sequence[FaceInjection] = (),
    seed: int = 0,
    face_id: int = 0,
    speaker: str = "S2",
    noise_sd: float = 0.02,
    dropout_rate_per_min: float = 2.0,
    box_h: float = 160.0,
    noise: str = "ar1",
) -> tuple[FaceSeries, list[Injected]]:
    """A face track with noise on every AU, random NaN dropouts, and injected events.

    `noise` is "ar1" (Gaussian AR(1), phi 0.5), "heavy" or "heavy_bursts" (module docstring).
    Dropouts and heavy-noise bursts never overlap an injection (+-1 s), so recall measures the
    detector, not luck.
    """
    if noise not in ("ar1", "heavy", "heavy_bursts"):
        raise ValueError(f"unknown noise model {noise}")
    rng = np.random.default_rng(seed)
    n = round(duration * fps)
    t = np.arange(n) / fps
    au: dict[str, np.ndarray] = {}
    for k in AU_KEYS:
        level = rng.uniform(0.05, 0.25)
        if noise.startswith("heavy"):
            au[k] = level + heavy_noise(n, noise_sd, rng)
        else:
            au[k] = level + ar1(n, noise_sd, rng)
    truth: list[Injected] = []
    protect = np.zeros(n, dtype=bool)
    for inj in injections:
        env = _envelope(t, inj.t0, inj.dur, inj.shape)
        au[inj.au] = au[inj.au] + inj.amp_sd * noise_sd * env
        if inj.au == "AU12" and inj.with_au6:
            au["AU6"] = au["AU6"] + max(6.0, inj.amp_sd) * noise_sd * env
        protect |= (t >= inj.t0 - 1.0) & (t <= inj.t0 + inj.dur + 1.0)
        truth.append(Injected("face", _expected_face_kind(inj), inj.t0, inj.t0 + inj.dur,
                              speaker, {"amp_sd": inj.amp_sd}))
    if noise == "heavy_bursts":
        for k in AU_KEYS:
            au[k] = au[k] + _bursts(t, noise_sd, rng, protect)
    for k in AU_KEYS:
        au[k] = np.clip(au[k], 0.0, 1.0)

    visible = np.ones(n, dtype=bool)
    n_gaps = rng.poisson(dropout_rate_per_min * duration / 60.0)
    for _ in range(n_gaps):
        g0 = rng.uniform(0, duration)
        gl = rng.uniform(0.2, 2.0)
        visible[(t >= g0) & (t < g0 + gl)] = False
    visible |= protect
    for k in AU_KEYS:
        au[k][~visible] = np.nan
    bh = box_h + ar1(n, 3.0, rng)
    bh[~visible] = np.nan
    conf = np.where(visible, 0.95, np.nan)
    fs = FaceSeries(
        face_id=face_id, t=t, fps=fps, au=au, box_h=bh, conf=conf,
        yaw=np.where(visible, ar1(n, 2.0, rng), np.nan),
        pitch=np.where(visible, ar1(n, 2.0, rng), np.nan),
        roll=np.where(visible, ar1(n, 1.0, rng), np.nan),
    )
    return fs, truth


# ---------------------------------------------------------------- body
@dataclass
class BodyInjection:
    """kind: lean_back | nod_bout | freeze | self_touch."""
    kind: str
    t0: float
    dur: float
    amp_sd: float = 5.0
    n_nods: int = 4


def make_body_series(
    duration: float = 300.0,
    fps: float = 25.0,
    injections: Sequence[BodyInjection] = (),
    seed: int = 0,
    face_id: int = 0,
    speaker: str = "S2",
) -> tuple[BodySeries, list[Injected]]:
    rng = np.random.default_rng(seed)
    n = round(duration * fps)
    t = np.arange(n) / fps
    torso_sd, pitch_sd = 0.004, 0.6
    torso = 0.35 + ar1(n, torso_sd, rng)
    head = 2.0 * np.sin(2 * np.pi * t / rng.uniform(20, 40)) + ar1(n, pitch_sd, rng)
    motion = rng.gamma(4.0, 0.25, n) * (1 + 0.2 * ar1(n, 1.0, rng)).clip(0.2)
    wrist = 1.6 + ar1(n, 0.1, rng)
    truth: list[Injected] = []
    for inj in injections:
        if inj.kind == "lean_back":
            torso = torso - inj.amp_sd * torso_sd * _envelope(t, inj.t0, inj.dur, "macro")
            truth.append(Injected("body", "lean_back", inj.t0, inj.t0 + inj.dur, speaker))
        elif inj.kind == "freeze":
            m = (t >= inj.t0) & (t < inj.t0 + inj.dur)
            motion[m] *= 0.1
            truth.append(Injected("body", "freeze", inj.t0, inj.t0 + inj.dur, speaker))
        elif inj.kind == "self_touch":
            env = _envelope(t, inj.t0, inj.dur, "macro")
            wrist = wrist - (1.6 - 0.3) * env
            truth.append(Injected("body", "self_touch", inj.t0, inj.t0 + inj.dur, speaker))
        elif inj.kind == "nod_bout":
            spacing = inj.dur / max(1, inj.n_nods)
            last = inj.t0
            for k in range(inj.n_nods):
                tk = inj.t0 + k * spacing
                head = head - inj.amp_sd * pitch_sd * _envelope(t, tk, 0.4, "micro")
                last = tk + 0.2
            truth.append(Injected("body", "nodding_stop", last, last + 3.0, speaker,
                                  {"n_nods": inj.n_nods}))
        else:
            raise ValueError(f"unknown body injection {inj.kind}")
    bs = BodySeries(face_id=face_id, t=t, fps=fps, torso_size=torso, head_pitch=head,
                    motion_energy=motion, wrist_face_dist=wrist)
    return bs, truth


# ---------------------------------------------------------------- voice and transcript
@dataclass
class VoiceInjection:
    """kind: pitch_down | pitch_up | rate_down | latency_up | filled_pauses. `amp_sd` is in
    robust SDs of the speaker's own noise-only values."""
    utt_pos: int          # position among the target speaker's utterances
    kind: str
    amp_sd: float = 4.0


@dataclass
class SynthCall:
    utterances: list[Utterance]
    voice: list[VoiceFeat]
    truth: list[Injected]


_WORDS = ["we", "could", "look", "at", "the", "numbers", "again", "next", "week", "and", "see", "where", "that", "leaves", "the", "plan"]


def make_call(
    n_utt: int = 80,
    speakers: Sequence[str] = ("S1", "S2"),
    injections: Sequence[VoiceInjection] = (),
    target: str = "S2",
    seed: int = 0,
    start_at: float = 0.0,
) -> SynthCall:
    """Alternating-speaker transcript plus voice features. Injections land on `target`."""
    rng = np.random.default_rng(seed)
    base_pitch = {s: rng.uniform(100, 230) for s in speakers}
    utts: list[Utterance] = []
    raw: list[dict] = []
    t = start_at
    for i in range(n_utt):
        spk = speakers[i % len(speakers)]
        lat = float(rng.lognormal(np.log(0.4), 0.4)) if i > 0 and len(speakers) > 1 else None
        gap = lat if lat is not None else float(rng.uniform(0.2, 0.8))
        dur = float(rng.uniform(1.5, 6.0))
        rate = float(rng.normal(2.6, 0.35))
        n_words = max(3, round(rate * dur))
        s = t + gap
        wt = np.sort(rng.uniform(s, s + dur, n_words))
        words = [Word(_WORDS[k % len(_WORDS)], float(a), float(a) + 0.2) for k, a in
                 enumerate(wt)]
        text = " ".join(w.w for w in words)
        utts.append(Utterance(i, spk, s, s + dur, text, words))
        raw.append({
            "pitch": float(rng.normal(base_pitch[spk], 0.08 * base_pitch[spk])),
            "rate": rate, "lat": lat, "fp": int(rng.poisson(0.3)),
        })
        t = s + dur
    tgt_rows = [i for i, u in enumerate(utts) if u.speaker == target]

    def robust(vals: list[float]) -> tuple[float, float]:
        a = np.array(vals, dtype=float)
        if a.size == 0:
            return float("nan"), float("nan")
        med = float(np.median(a))
        return med, 1.4826 * float(np.median(np.abs(a - med)))

    pm, ps = robust([raw[i]["pitch"] for i in tgt_rows])
    rm, rs = robust([raw[i]["rate"] for i in tgt_rows])
    # Latency is sized in robust SDs of log seconds, matching how the detector scores it.
    lm, ls = robust([np.log(raw[i]["lat"]) for i in tgt_rows if raw[i]["lat"] is not None])
    truth: list[Injected] = []
    for inj in injections:
        i = tgt_rows[inj.utt_pos]
        u = utts[i]
        start, end = u.start, u.end
        if inj.kind == "pitch_down":
            raw[i]["pitch"] = pm - inj.amp_sd * ps
        elif inj.kind == "pitch_up":
            raw[i]["pitch"] = pm + inj.amp_sd * ps
        elif inj.kind == "rate_down":
            raw[i]["rate"] = rm - inj.amp_sd * rs
        elif inj.kind == "latency_up":
            if raw[i]["lat"] is None:
                raise ValueError("cannot inject latency on an utterance with no latency")
            raw[i]["lat"] = float(np.exp(lm + inj.amp_sd * ls))
            start, end = u.start - raw[i]["lat"], u.start
        elif inj.kind == "filled_pauses":
            raw[i]["fp"] = int(max(2, round(inj.amp_sd)))
        else:
            raise ValueError(f"unknown voice injection {inj.kind}")
        truth.append(Injected("voice", inj.kind, start, end, target, {"utt_index": u.index}))
    # Only the latency number changes; the utterance times stay where they were.
    voice = [
        VoiceFeat(u.index, r["pitch"], 0.1 * r["pitch"], 65.0, r["rate"], r["lat"], r["fp"])
        for u, r in zip(utts, raw, strict=True)
    ]
    return SynthCall(utts, voice, truth)


def overlaps(a0: float, a1: float, b0: float, b1: float, tol: float = 0.0) -> bool:
    return a0 < b1 + tol and a1 > b0 - tol


# ---------------------------------------------------------------- scoring helpers
def match_recall(truth: Sequence[Injected], events: Sequence[Event], tol: float = 0.25
                 ) -> tuple[int, int, list[Injected]]:
    """(hits, total, missed). A hit is an event of the same kind and speaker overlapping the
    injected span, widened by `tol` seconds on each side."""
    missed = []
    hits = 0
    for tr in truth:
        ok = any(e.kind == tr.kind and e.speaker == tr.speaker
                 and overlaps(e.start, e.end, tr.start, tr.end, tol) for e in events)
        hits += ok
        if not ok:
            missed.append(tr)
    return hits, len(truth), missed


def window_fp_counts(events: Sequence[Event], duration: float, window_s: float = 6.0
                     ) -> tuple[dict[str, int], int]:
    """For noise-only data: per event kind, how many `window_s` windows hold at least one event
    of that kind; plus the number of windows. Kind "channel:<name>" counts any negative-leaning
    event on that channel."""
    n_win = int(duration // window_s)
    hit: dict[str, set[int]] = {}
    for e in events:
        w0 = int(e.start // window_s)
        w1 = int(max(e.start, e.end - 1e-9) // window_s)
        keys = [e.kind] + ([f"channel:{e.channel}"] if e.negative_leaning else [])
        for k in keys:
            hit.setdefault(k, set()).update(w for w in range(w0, w1 + 1) if 0 <= w < n_win)
    return {k: len(v) for k, v in hit.items()}, n_win


# ---------------------------------------------------------------- random injection plans
FACE_TARGET_AUS = ("AU4", "AU9", "AU14", "AU15", "AU23_24", "gaze_away", "AU12")


def random_face_plan(duration: float, rng: np.random.Generator, spacing: float = 20.0
                     ) -> list[FaceInjection]:
    """One injection every `spacing` seconds: micro (7 to 12 SD, 0.12 to 0.45 s) or macro
    (3 to 5 SD, 3 to 8 s), random AU, AU12 with or without AU6."""
    plan = []
    t0 = 10.0
    while t0 + 10.0 < duration:
        au = str(rng.choice(FACE_TARGET_AUS))
        if rng.random() < 0.7:
            inj = FaceInjection(au, t0 + rng.uniform(0, 3), rng.uniform(0.12, 0.45),
                                rng.uniform(7, 12), "micro", bool(rng.random() < 0.5))
        else:
            inj = FaceInjection(au, t0 + rng.uniform(0, 3), rng.uniform(3, 8),
                                rng.uniform(3, 5), "macro", bool(rng.random() < 0.5))
        plan.append(inj)
        t0 += spacing
    return plan


def random_body_plan(duration: float, rng: np.random.Generator, spacing: float = 25.0
                     ) -> list[BodyInjection]:
    plan = []
    t0 = 15.0
    while t0 + 15.0 < duration:
        kind = str(rng.choice(["lean_back", "nod_bout", "freeze", "self_touch"]))
        if kind == "lean_back":
            plan.append(BodyInjection(kind, t0, rng.uniform(2, 6), rng.uniform(4, 7)))
        elif kind == "nod_bout":
            n = int(rng.integers(3, 6))
            plan.append(BodyInjection(kind, t0, n * rng.uniform(0.6, 1.0), rng.uniform(8, 12), n))
        elif kind == "freeze":
            plan.append(BodyInjection(kind, t0, rng.uniform(2, 4)))
        else:
            # With ramps, 1 s is the shortest touch that holds near the face >= 0.5 s.
            plan.append(BodyInjection(kind, t0, rng.uniform(1.0, 3.0)))
        t0 += spacing
    return plan


VOICE_KINDS = ("pitch_down", "pitch_up", "rate_down", "latency_up", "filled_pauses")


def random_voice_plan(n_target_utts: int, rng: np.random.Generator, every: int = 4
                      ) -> list[VoiceInjection]:
    """One injection on every `every`-th target utterance, 3.5 to 6 SD (3 to 4 filled pauses)."""
    plan = []
    for pos in range(1, n_target_utts, every):
        kind = str(rng.choice(VOICE_KINDS))
        amp = float(rng.integers(3, 5)) if kind == "filled_pauses" else rng.uniform(3.5, 6)
        plan.append(VoiceInjection(pos, kind, amp))
    return plan


# ---------------------------------------------------------------- end-to-end fusion scenario
@dataclass
class FusionScenario:
    utterances: list[Utterance]
    voice: list[VoiceFeat]
    faces: list[FaceSeries]
    bodies: list[BodySeries]
    sentiments: dict[int, dict[str, object]]
    speaker_face_map: dict[str, int]
    mismatch: list[int]      # utt indices built as agreement words plus two diverging channels
    consistent: list[int]    # utt indices built as agreement words with a full smile only


def make_fusion_scenario(seed: int = 0, n_utt: int = 120, every: int = 6,
                         fps: float = 25.0) -> FusionScenario:
    """A two-person call. On every `every`-th S2 utterance, alternately: a mismatch (agreement
    phrase, a brief brow lowering inside the utterance, and a long pause before it), or a
    consistent positive (agreement phrase, lip corners up with cheek raise, nothing else).
    All other S2 utterances get neutral text sentiment. S1 is the user and is never read."""
    rng = np.random.default_rng(seed)
    s2_pos = list(range(2, n_utt // 2 - 1, every))
    plan_kinds = ["mismatch" if k % 2 == 0 else "consistent" for k in range(len(s2_pos))]
    vinj = [VoiceInjection(p, "latency_up", float(rng.uniform(4, 6)))
            for p, k in zip(s2_pos, plan_kinds, strict=True) if k == "mismatch"]
    call = make_call(n_utt, injections=vinj, seed=seed)
    s2 = [u for u in call.utterances if u.speaker == "S2"]
    duration = call.utterances[-1].end + 5.0
    finj: list[FaceInjection] = []
    mismatch, consistent = [], []
    for p, k in zip(s2_pos, plan_kinds, strict=True):
        u = s2[p]
        mid = (u.start + u.end) / 2
        if k == "mismatch":
            finj.append(FaceInjection("AU4", mid, float(rng.uniform(0.15, 0.4)),
                                      float(rng.uniform(8, 11))))
            mismatch.append(u.index)
        else:
            finj.append(FaceInjection("AU12", u.start + 0.2, min(3.0, u.end - u.start),
                                      4.0, "macro", True))
            consistent.append(u.index)
    face2, _ = make_face_series(duration, fps, finj, seed + 1, face_id=1)
    face1, _ = make_face_series(duration, fps, [], seed + 2, face_id=0, speaker="S1")
    body2, _ = make_body_series(duration, fps, [], seed + 3, face_id=1)
    sents: dict[int, dict[str, object]] = {}
    for u in call.utterances:
        sents[u.index] = {"text_sentiment": float(rng.uniform(-0.2, 0.2)),
                          "is_agreement_phrase": False}
    for i in mismatch + consistent:
        sents[i] = {"text_sentiment": 0.6, "is_agreement_phrase": True}
    return FusionScenario(call.utterances, call.voice, [face1, face2], [body2], sents,
                          {"S1": 0, "S2": 1}, mismatch, consistent)


# ---------------------------------------------------------------- frames for the flow spotter
# Frontal face landmark layout in units of the distance between the eyes (IOD), relative to
# mesh point 168 (between the eyes), x to the image right (the person's left), y down.
# Rounded from one frontal frame and made symmetric. Used only to build synthetic frames.
FACE_TEMPLATE_IOD: dict[int, tuple[float, float]] = {
    70: (-0.94, -0.22), 63: (-0.86, -0.32), 105: (-0.72, -0.39), 66: (-0.51, -0.39),
    107: (-0.27, -0.36), 300: (0.94, -0.22), 293: (0.86, -0.32), 334: (0.72, -0.39),
    296: (0.51, -0.39), 336: (0.27, -0.36),
    33: (-0.72, 0.05), 160: (-0.62, -0.02), 159: (-0.54, -0.03), 158: (-0.46, -0.02),
    133: (-0.28, 0.10), 263: (0.72, 0.05), 387: (0.62, -0.02), 386: (0.54, -0.03),
    385: (0.46, -0.02), 362: (0.28, 0.10),
    168: (0.0, 0.0), 6: (0.0, 0.15), 197: (0.0, 0.28), 195: (0.0, 0.40), 5: (0.0, 0.53),
    4: (0.0, 0.68), 129: (-0.32, 0.74), 358: (0.32, 0.74), 48: (-0.28, 0.75),
    278: (0.28, 0.75),
    61: (-0.36, 1.25), 291: (0.36, 1.25), 0: (0.0, 1.15), 17: (0.0, 1.39),
    18: (0.0, 1.53), 200: (0.0, 1.66), 199: (0.0, 1.80), 175: (0.0, 1.91), 152: (0.0, 1.98),
    10: (0.0, -0.83), 109: (-0.30, -0.82), 338: (0.30, -0.82),
    127: (-1.08, 0.13), 356: (1.08, 0.13), 234: (-1.08, 0.37), 454: (1.08, 0.37),
}


def template_landmarks(cx: float, cy: float, iod: float, roll_deg: float = 0.0) -> np.ndarray:
    """(len(FLOW_LANDMARKS), 2) pixel landmarks of a frontal face with point 168 at (cx, cy)."""
    from sixthai.face import FLOW_LANDMARKS

    a = np.deg2rad(roll_deg)
    rot = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    p = np.array([FACE_TEMPLATE_IOD[i] for i in FLOW_LANDMARKS], dtype=float) * iod
    return (p @ rot.T + (cx, cy)).astype(np.float32)


def texture_image(h: int, w: int, rng: np.random.Generator, blur: float = 2.0) -> np.ndarray:
    """A grey uint8 image of smoothed noise: enough texture for optical flow everywhere."""
    import cv2

    img = rng.random((h, w)).astype(np.float32)
    img = cv2.GaussianBlur(img, (0, 0), blur)
    img = (img - img.min()) / max(float(img.max() - img.min()), 1e-6)
    return (40 + 175 * img).astype(np.uint8)


def similarity_warp(img: np.ndarray, pts: np.ndarray, centre: tuple[float, float], dx: float,
                    dy: float, scale: float = 1.0, rot_deg: float = 0.0
                    ) -> tuple[np.ndarray, np.ndarray]:
    """Move the whole image (a head motion): rotate and scale about `centre`, then shift.
    Returns the warped image and the landmarks moved the same way."""
    import cv2

    m = cv2.getRotationMatrix2D(centre, rot_deg, scale)
    m[:, 2] += (dx, dy)
    out = cv2.warpAffine(img, m, (img.shape[1], img.shape[0]), flags=cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REFLECT)
    p = np.asarray(pts, float) @ m[:, :2].T + m[:, 2]
    return out, p.astype(np.float32)


def shift_region(img: np.ndarray, centre: tuple[float, float], radius: float, dx: float,
                 dy: float) -> np.ndarray:
    """Move the content around `centre` by (dx, dy) px: the full shift within `radius`, a
    smooth cosine falloff to nothing at 1.5 x radius, the rest of the image untouched. This is
    how the evaluation injects a known micro-motion into real frames: the whole region moves,
    as skin over a brow does, instead of one point."""
    import cv2

    if dx == 0 and dy == 0:
        return img
    h, w = img.shape[:2]
    half = int(np.ceil(1.5 * radius)) + 2
    x0, x1 = max(0, int(centre[0]) - half), min(w, int(centre[0]) + half + 1)
    y0, y1 = max(0, int(centre[1]) - half), min(h, int(centre[1]) + half + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return img
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    r = np.hypot(xx - centre[0], yy - centre[1]) / max(radius, 0.5)
    g = np.where(r <= 1.0, 1.0, 0.5 + 0.5 * np.cos(np.pi * np.clip((r - 1.0) / 0.5, 0.0, 1.0)))
    g = g.astype(np.float32)
    mx = (xx - dx * g).astype(np.float32)
    my = (yy - dy * g).astype(np.float32)
    out = img.copy()
    out[y0:y1, x0:x1] = cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return out
