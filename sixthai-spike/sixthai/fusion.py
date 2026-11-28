"""Fusion: find moments where the words are positive or agreeing but other channels lean the
other way, and draw an equal number of random control moments for blind rating.

Output is "moments to check" with the observed movements, never a reading of a feeling.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from sixthai.types import BodySeries, Event, FaceSeries, Moment, Utterance

log = logging.getLogger("sixthai.fusion")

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
MIN_SHOULDERS = 0.5       # body counts only if shoulders are seen in >= 50% of window frames
FACE_QUALITY_PREFIXES = ("no_face_found", "low_fps", "face_visible", "face_small")

LEVELS = ("low", "medium", "high")

# Optical-flow events (sixthai.flowspot) are face channel events whose kind starts with this.
# They count towards the face channel like blendshape events; find_moments(use_flow=False)
# drops them, so the blind test can be scored with and without the flow spotter.
FLOW_PREFIX = "flow_"
ROI_TEXT: dict[str, str] = {
    "brow_l": "left brow", "brow_r": "right brow", "eyelid_l": "left upper eyelid",
    "eyelid_r": "right upper eyelid", "nose": "nose", "mouth_l": "left mouth corner",
    "mouth_r": "right mouth corner", "chin": "chin",
}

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


def is_flow(ev: Event) -> bool:
    return ev.kind.startswith(FLOW_PREFIX)


def cue_for(ev: Event) -> str:
    """Plain description of the observed movement, with timing."""
    if is_flow(ev):
        roi = ROI_TEXT.get(str(ev.details.get("roi")), "face")
        moved = " ".join(["moved", str(ev.details.get("direction", "")).strip()]).strip()
        return (f"{roi} region {moved} (brief, {ev.end - ev.start:.2f} s at "
                f"{ev.start:.1f} s, optical flow)")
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
    span: tuple[float, float] | None = None   # all merged windows, used to keep controls clear
    flow_hit: bool = False                    # a negative-leaning flow event is in the window
    channels_no_flow: list[str] = field(default_factory=list)  # channels if flow is ignored
    flagged_without_flow: bool = False        # set by find_moments

    @property
    def n_words(self) -> int:
        return len(self.utt.words) if self.utt.words else len(self.utt.text.split())

    def covers(self) -> tuple[float, float]:
        return self.span or (self.w0, self.w1)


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


def _shoulder_frac(body: BodySeries, w0: float, w1: float) -> float:
    t = np.asarray(body.t, dtype=float)
    m = (t >= w0) & (t < w1)
    if not m.any():
        return 0.0
    return float(np.isfinite(np.asarray(body.torso_size, dtype=float)[m]).mean())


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
    body: BodySeries | None = None,
    check_body: bool = False,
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
    body_flags: list[str] = []
    if "body" in usable and check_body:
        frac = _shoulder_frac(body, w0, w1) if body is not None else 0.0
        if frac < MIN_SHOULDERS:
            usable.discard("body")
            body_flags.append(f"shoulders_visible_{frac * 100:.0f}pct")
    hits: dict[str, list[Event]] = {}
    for ev in events:
        if ev.speaker != u.speaker or not ev.negative_leaning or ev.channel not in usable:
            continue
        if ev.start < w1 and ev.end > w0:
            hits.setdefault(ev.channel, []).append(ev)
    channels = sorted(hits)
    flow_hit = any(is_flow(e) for e in hits.get("face", []))
    channels_no_flow = sorted(ch for ch, evs in hits.items()
                              if any(not is_flow(e) for e in evs))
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
    quality += body_flags
    audio_rule = (not source_has_video) or not face_found
    return _Cand(u, w0, w1, positive, channels, round(score, 3), cues, quality, audio_rule,
                 flow_hit=flow_hit, channels_no_flow=channels_no_flow)


def _to_moment(c: _Cand, kind: str, use_flow: bool = True) -> Moment:
    limited = any(q.startswith(FACE_QUALITY_PREFIXES) for q in c.quality_flags)
    conf = _confidence(len(c.channels), limited, c.audio_rule) if kind == "flagged" else "low"
    flags = list(c.quality_flags)
    if c.merged:
        flags.append("merged_utts_" + "_".join(str(i) for i in c.merged))
    return Moment(
        utt_index=c.utt.index, start=round(c.w0, 3), end=round(c.w1, 3), quote=c.utt.text,
        kind=kind,  # type: ignore[arg-type]
        channels=list(c.channels), confidence=conf,  # type: ignore[arg-type]
        score=c.score, cues=list(c.cues), quality_flags=flags,
        flow={"flow_on": use_flow, "flow_event_in_window": c.flow_hit,
              "flagged_without_flow": c.flagged_without_flow if kind == "flagged" else False},
    )


def _merge(flagged: list[_Cand]) -> list[_Cand]:
    """Merge flagged candidates whose windows are closer than MERGE_GAP_S.

    A merged moment stands for ONE utterance, the best scoring one: its window, quote,
    channels, score, cues and quality, so the confidence is that of a single utterance and not
    of the union. The other indices are kept in quality_flags ("merged_utts_...") and in
    `span`, so controls stay clear of every merged window.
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
        best = max(g, key=lambda c: (c.score, len(c.channels), -c.w0))
        if len(g) == 1:
            out.append(best)
            continue
        out.append(_Cand(
            best.utt, best.w0, best.w1, True, list(best.channels), best.score,
            list(best.cues), list(best.quality_flags), best.audio_rule,
            merged=[c.utt.index for c in g],
            span=(min(c.w0 for c in g), max(c.w1 for c in g)),
            flow_hit=any(c.flow_hit for c in g),
            channels_no_flow=list(best.channels_no_flow),
            flagged_without_flow=any(c.flagged_without_flow for c in g),
        ))
    return out


def _pick_controls(flagged: list[_Cand], pool: list[_Cand], seed: int) -> list[_Cand]:
    """Nearest neighbour on word count, without replacement, same speaker preferred.

    `pool` holds only eligible candidates (agreeing words, not flagged, clear of every flagged
    window). Flagged moments are matched in a seeded random order and ties are broken at
    random, so a fixed seed gives a fixed draw. If the pool runs out, fewer controls come back.
    """
    rng = np.random.default_rng(seed)
    left = list(pool)
    out: list[_Cand] = []
    for k in rng.permutation(len(flagged)).tolist():
        if not left:
            break
        f = flagged[k]
        noise = rng.random(len(left))
        best = min(range(len(left)), key=lambda i: (
            left[i].utt.speaker != f.utt.speaker, abs(left[i].n_words - f.n_words), noise[i]))
        out.append(left.pop(best))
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
    bodies: Sequence[BodySeries] | None = None,
    use_flow: bool = True,
) -> list[Moment]:
    """Flagged moments plus the same number of random controls, sorted by start time.

    `counterpart` names the speaker(s) being read (the outside party). `speaker_face_map` says
    which face belongs to which speaker. A speaker absent from it is UNMAPPED and has no face.
    Without a map, faces that carry jaw data are mapped here (sixthai.mapping); only when no
    face carries jaw data does a call with exactly one face assume it is the counterpart.
    A counterpart with no face in a video call falls back to the audio-only rule.

    `bodies`, when given, adds a quality gate: the body channel counts in a window only if the
    counterpart's shoulders are seen in at least half its frames.

    Controls come only from counterpart utterances that are not flagged, whose words are
    agreeing (the same test flagged moments pass), and whose window is clear of every flagged
    window, matched on word count. If there are fewer than flagged moments, fewer are returned
    and a warning is logged; the caller counts flagged and control moments.

    `use_flow=False` ignores optical-flow events (kind "flow_..."), so the same call can be
    scored with and without the flow spotter. Each moment's `flow` records whether flow was on,
    whether a flow event was in its window, and (flagged only) whether it would have been
    flagged without flow. That record goes to the sealed key only.

    Raises ValueError if a counterpart label has no utterances (a wrong label, usually).
    """
    evs = [e for e in events if use_flow or not is_flow(e)]
    spoken = {u.speaker for u in utterances}
    missing = sorted(set(counterpart) - spoken)
    if missing:
        raise ValueError(
            f"counterpart label(s) {', '.join(missing)} have no utterances; speakers found: "
            f"{', '.join(sorted(spoken)) or 'none'}")
    by_id = {f.face_id: f for f in faces}
    body_by_id = {b.face_id: b for b in bodies} if bodies is not None else {}
    if speaker_face_map is None:
        speaker_face_map = {}
        if any("jaw_open" in f.au for f in faces):
            from sixthai.mapping import map_speakers_to_faces

            speaker_face_map = {k: v[0] for k, v in
                                map_speakers_to_faces(list(faces), list(utterances)).items()}
        elif len(faces) == 1 and len(counterpart) == 1:
            speaker_face_map = {next(iter(counterpart)): faces[0].face_id}

    cands: list[_Cand] = []
    for u in sorted(utterances, key=lambda x: x.start):
        if u.speaker not in counterpart:
            continue
        fid = speaker_face_map.get(u.speaker)
        face = by_id.get(fid) if fid is not None else None
        body = body_by_id.get(fid) if fid is not None else None
        cands.append(_evaluate(u, sentiments.get(u.index), evs, face, source_has_video,
                               body, check_body=bodies is not None))

    def is_mismatch(c: _Cand) -> bool:
        need = MIN_CHANNELS_AUDIO if c.audio_rule else MIN_CHANNELS_VIDEO
        return c.positive and len(c.channels) >= need

    for c in cands:
        need = MIN_CHANNELS_AUDIO if c.audio_rule else MIN_CHANNELS_VIDEO
        c.flagged_without_flow = c.positive and len(c.channels_no_flow) >= need
    flagged = _merge([c for c in cands if is_mismatch(c)])
    flagged_idx = {i for c in flagged for i in (c.merged or [c.utt.index])}

    pool = [c for c in cands if c.positive and c.utt.index not in flagged_idx
            and not any(c.w0 < f.covers()[1] and c.w1 > f.covers()[0] for f in flagged)]
    controls = _pick_controls(flagged, pool, seed) if flagged else []
    if len(controls) < len(flagged):
        log.warning("only %d control moments for %d flagged: too few agreeing counterpart "
                    "utterances outside the flagged windows", len(controls), len(flagged))
    moments = [_to_moment(c, "flagged", use_flow) for c in flagged] + [
        _to_moment(c, "control", use_flow) for c in controls
    ]
    moments.sort(key=lambda m: (m.start, m.kind))
    return moments
