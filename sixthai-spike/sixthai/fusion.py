"""Fusion: find moments where the words are positive or agreeing but other channels lean the
other way, and draw an equal number of random control moments for blind rating.

Output is "moments to check" with the observed movements, never a reading of a feeling.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from sixthai.types import Event, FaceSeries, Moment, Utterance

PRE_S = 1.0               # SPEC: window starts 1.0 s before the utterance
POST_S = 2.0              # SPEC: and ends 2.0 s after it
POSITIVE_SENTIMENT = 0.3  # SPEC: text_sentiment >= 0.3
MIN_CHANNELS_VIDEO = 2    # SPEC
MIN_CHANNELS_AUDIO = 1    # SPEC: audio only needs one diverging channel, capped at low
MERGE_GAP_S = 5.0         # SPEC: merge flagged moments closer than 5 s
MIN_VISIBLE = 0.70        # SPEC: face visible in < 70% of window frames limits quality
MIN_BOX_H = 120.0         # SPEC
MIN_FPS = 20.0            # SPEC
Z_CAP = 8.0               # one extreme value should not dominate the score

LEVELS = ("low", "medium", "high")

CUE_TEXT: dict[str, str] = {
    "AU1": "inner brows raised",
    "AU2": "outer brows raised",
    "AU4": "brows lowered and drawn together",
    "AU7": "lower eyelids tightened",
    "AU9": "nose wrinkled",
    "AU12": "lip corners pulled up, with cheek raise",
    "AU12_no_AU6": "lip corners pulled up, no cheek raise",
    "AU12_asym": "one lip corner pulled up more than the other",
    "AU14": "dimple on one side of the mouth",
    "AU15": "lip corners pulled down",
    "AU23_24": "lips pressed together",
    "gaze_away": "gaze turned away",
    "pitch_down": "voice pitch lower than this speaker's usual",
    "pitch_up": "voice pitch higher than this speaker's usual",
    "rate_down": "speaking slower than this speaker's usual",
    "latency_up": "longer pause than usual before answering",
    "filled_pauses": "several filled pauses (uh, um)",
    "lean_back": "leaned back from the camera",
    "nodding_stop": "nodding stopped after repeated nods",
    "freeze": "body movement dropped far below usual",
    "self_touch": "hand raised to the face",
}


def cue_for(ev: Event) -> str:
    """Plain description of the observed movement, with timing."""
    base = ev.kind
    how = ""
    for suffix, label in (("_micro", "brief"), ("_shift", "held")):
        if base.endswith(suffix):
            base, how = base[: -len(suffix)], label
    text = CUE_TEXT.get(base, base.replace("_", " "))
    dur = ev.end - ev.start
    if how:
        return f"{text} ({how}, {dur:.2f} s at {ev.start:.1f} s)"
    return f"{text} (at {ev.start:.1f} s)"


@dataclass
class _Cand:
    utt: Utterance
    w0: float
    w1: float
    positive: bool
    channels: list[str]
    score: float
    cues: list[str]
    quality_flags: list[str]
    audio_rule: bool
    merged: list[int] = field(default_factory=list)


def _window(u: Utterance) -> tuple[float, float]:
    return max(0.0, u.start - PRE_S), u.end + POST_S


def _face_quality(face: FaceSeries | None, w0: float, w1: float) -> list[str]:
    if face is None:
        return ["no_face_found"]
    flags: list[str] = []
    if face.fps < MIN_FPS:
        flags.append(f"low_fps_{face.fps:.0f}")
    t = np.asarray(face.t, dtype=float)
    m = (t >= w0) & (t < w1)
    expected = max(1.0, (w1 - w0) * (face.fps if face.fps > 0 else 25.0))
    box = np.asarray(face.box_h, dtype=float)[m]
    seen = np.isfinite(box)
    frac = float(seen.sum()) / expected
    if frac < MIN_VISIBLE:
        flags.append(f"face_visible_{min(frac, 1.0) * 100:.0f}pct")
    if seen.any() and float(np.median(box[seen])) < MIN_BOX_H:
        flags.append(f"face_small_{float(np.median(box[seen])):.0f}px")
    return flags


def _confidence(n_channels: int, limited: bool, audio_rule: bool) -> str:
    lvl = 2 if n_channels >= 3 else 1 if n_channels == 2 else 0
    if limited:
        lvl = max(0, lvl - 1)
    if audio_rule:
        lvl = 0
    return LEVELS[lvl]


def _evaluate(
    u: Utterance,
    sent: Mapping[str, object] | None,
    events: Sequence[Event],
    face: FaceSeries | None,
    source_has_video: bool,
) -> _Cand:
    w0, w1 = _window(u)
    positive = False
    if sent is not None:
        ts = sent.get("text_sentiment")
        positive = bool(sent.get("is_agreement_phrase", False)) or (
            isinstance(ts, (int, float)) and np.isfinite(ts) and ts >= POSITIVE_SENTIMENT
        )
    face_found = face is not None
    # Body tracks are keyed by face id, so without a face there is no body to read either.
    usable = {"voice"} | ({"face", "body"} if source_has_video and face_found else set())
    hits: dict[str, list[Event]] = {}
    for ev in events:
        if ev.speaker != u.speaker or not ev.negative_leaning or ev.channel not in usable:
            continue
        if ev.start < w1 and ev.end > w0:
            hits.setdefault(ev.channel, []).append(ev)
    channels = sorted(hits)
    score = 0.0
    cues: list[str] = []
    for ch in channels:
        evs = sorted(hits[ch], key=lambda e: -e.weight * min(abs(e.peak_z), Z_CAP))
        score += evs[0].weight * min(abs(evs[0].peak_z), Z_CAP)
        cues += [cue_for(e) for e in evs[:3]]
    if source_has_video:
        quality = _face_quality(face, w0, w1)
    else:
        quality = ["audio_only"]
    audio_rule = (not source_has_video) or not face_found
    return _Cand(u, w0, w1, positive, channels, round(score, 3), cues, quality, audio_rule)


def _to_moment(c: _Cand, kind: str) -> Moment:
    limited = any(q != "audio_only" for q in c.quality_flags)
    conf = _confidence(len(c.channels), limited, c.audio_rule) if kind == "flagged" else "low"
    flags = list(c.quality_flags)
    if c.merged:
        flags.append("merged_utts_" + "_".join(str(i) for i in c.merged))
    return Moment(
        utt_index=c.utt.index, start=round(c.w0, 3), end=round(c.w1, 3), quote=c.utt.text,
        kind=kind,  # type: ignore[arg-type]
        channels=list(c.channels), confidence=conf,  # type: ignore[arg-type]
        score=c.score, cues=list(c.cues), quality_flags=flags,
    )


def _merge(flagged: list[_Cand]) -> list[_Cand]:
    """Merge flagged candidates whose windows are closer than MERGE_GAP_S.

    The merged moment keeps the strongest utterance's index, quote and quality, spans all of
    them, and takes the union of channels and cues.
    """
    flagged = sorted(flagged, key=lambda c: c.w0)
    groups: list[list[_Cand]] = []
    for c in flagged:
        if groups and c.w0 - max(g.w1 for g in groups[-1]) < MERGE_GAP_S:
            groups[-1].append(c)
        else:
            groups.append([c])
    out: list[_Cand] = []
    for g in groups:
        best = max(g, key=lambda c: (len(c.channels), c.score))
        if len(g) == 1:
            out.append(best)
            continue
        cues: list[str] = []
        for c in g:
            cues += [q for q in c.cues if q not in cues]
        out.append(_Cand(
            best.utt, min(c.w0 for c in g), max(c.w1 for c in g), True,
            sorted({ch for c in g for ch in c.channels}), max(c.score for c in g), cues,
            best.quality_flags, best.audio_rule,
            merged=[c.utt.index for c in g],
        ))
    return out


def find_moments(
    utterances: Sequence[Utterance],
    sentiments: Mapping[int, Mapping[str, object]],
    events: Iterable[Event],
    faces: Sequence[FaceSeries],
    source_has_video: bool,
    seed: int = 0,
    *,
    counterpart: set[str],
    speaker_face_map: Mapping[str, int] | None = None,
) -> list[Moment]:
    """Flagged moments plus the same number of random controls, sorted by start time.

    `counterpart` names the speaker(s) being read (the outside party). `speaker_face_map` says
    which face belongs to which speaker; without it, a call with exactly one face assumes that
    face is the counterpart, and any other call treats the counterpart as having no face.
    A counterpart with no face found in a video call falls back to the audio-only rule.
    """
    evs = list(events)
    by_id = {f.face_id: f for f in faces}
    if speaker_face_map is None:
        speaker_face_map = {}
        if len(faces) == 1 and len(counterpart) == 1:
            speaker_face_map = {next(iter(counterpart)): faces[0].face_id}

    cands: list[_Cand] = []
    for u in sorted(utterances, key=lambda x: x.start):
        if u.speaker not in counterpart:
            continue
        fid = speaker_face_map.get(u.speaker)
        face = by_id.get(fid) if fid is not None else None
        cands.append(_evaluate(u, sentiments.get(u.index), evs, face, source_has_video))

    def is_mismatch(c: _Cand) -> bool:
        need = MIN_CHANNELS_AUDIO if c.audio_rule else MIN_CHANNELS_VIDEO
        return c.positive and len(c.channels) >= need

    flagged = _merge([c for c in cands if is_mismatch(c)])
    flagged_idx = {i for c in flagged for i in (c.merged or [c.utt.index])}

    # Controls: counterpart utterances that were not flagged, preferring ones whose window does
    # not touch a flagged moment, so a rater never sees the same seconds twice.
    pool = [c for c in cands if c.utt.index not in flagged_idx]
    clear = [c for c in pool if not any(c.w0 < f.w1 and c.w1 > f.w0 for f in flagged)]
    rng = np.random.default_rng(seed)
    n = len(flagged)
    controls: list[_Cand] = []
    if n and len(clear) >= n:
        picks = rng.choice(len(clear), size=n, replace=False)
        controls = [clear[i] for i in sorted(picks)]
    elif n:
        # Not enough clean candidates: take every clean one, fill the rest from the pool.
        rest = [c for c in pool if c not in clear]
        m = min(n - len(clear), len(rest))
        extra = rng.choice(len(rest), size=m, replace=False) if m else np.zeros(0, int)
        controls = clear + [rest[i] for i in sorted(extra)]
    moments = [_to_moment(c, "flagged") for c in flagged] + [
        _to_moment(c, "control") for c in controls
    ]
    moments.sort(key=lambda m: (m.start, m.kind))
    return moments
