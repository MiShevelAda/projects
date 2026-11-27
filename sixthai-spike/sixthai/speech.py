"""Speech to text with word timestamps, plus speaker labelling."""
from __future__ import annotations

import copy
import os
from typing import Any

import numpy as np

from sixthai.types import Utterance, Word

# The sandbox proxy blocks the Xet download route; the plain CDN route works.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

PAUSE_SPLIT_S = 0.8


def transcribe(wav_path: str, model_size: str = "small",
               language: str | None = "en") -> list[Utterance]:
    """Transcribe with faster-whisper (CPU, int8, word timestamps, VAD).

    Every utterance gets speaker "S1". Run `diarize` afterwards to label speakers.
    """
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(wav_path, language=language, word_timestamps=True,
                                       vad_filter=True)
    out: list[Utterance] = []
    for seg in segments:
        words = [Word(w=w.word.strip(), start=float(w.start), end=float(w.end))
                 for w in (seg.words or []) if w.word.strip()]
        text = seg.text.strip()
        if not text:
            continue
        out.append(Utterance(index=len(out), speaker="S1", start=float(seg.start),
                             end=float(seg.end), text=text, words=words))
    return out


def _reindex(utts: list[Utterance]) -> list[Utterance]:
    for i, u in enumerate(utts):
        u.index = i
    return utts


def split_at_pauses(utterances: list[Utterance], pause_s: float = PAUSE_SPLIT_S) -> list[Utterance]:
    """Split utterances wherever two consecutive words are more than `pause_s` apart."""
    out: list[Utterance] = []
    for u in utterances:
        if len(u.words) < 2:
            out.append(copy.deepcopy(u))
            continue
        groups: list[list[Word]] = [[u.words[0]]]
        for prev, cur in zip(u.words, u.words[1:]):
            if cur.start - prev.end > pause_s:
                groups.append([])
            groups[-1].append(cur)
        for g in groups:
            out.append(Utterance(index=0, speaker=u.speaker, start=g[0].start, end=g[-1].end,
                                 text=" ".join(w.w for w in g), words=list(g)))
    return _reindex(out)


def _utt_features(snd: Any, u: Utterance) -> np.ndarray | None:
    """MFCC means (coefficients 1 to 12) plus mean log pitch for one utterance."""
    end = min(u.end, snd.xmax)
    if end - u.start < 0.1:
        return None
    part = snd.extract_part(from_time=u.start, to_time=end, preserve_times=False)
    mfcc = part.to_mfcc(number_of_coefficients=12).to_array()  # (12, frames)
    mfcc_mean = mfcc.mean(axis=1)
    pitch = part.to_pitch(pitch_floor=75, pitch_ceiling=400).selected_array["frequency"]
    voiced = pitch[pitch > 0]
    log_f0 = float(np.log(voiced).mean()) if voiced.size else float("nan")
    return np.concatenate([mfcc_mean, [log_f0]])


def _fallback_diarize(wav_path: str, utterances: list[Utterance]) -> list[Utterance]:
    import parselmouth
    from scipy.cluster.vq import kmeans2

    utts = split_at_pauses(utterances)
    if len(utts) < 2:
        for u in utts:
            u.speaker = "S1"
        return utts
    snd = parselmouth.Sound(wav_path)
    feats = [_utt_features(snd, u) for u in utts]
    ok = [i for i, f in enumerate(feats) if f is not None]
    if len(ok) < 2:
        for u in utts:
            u.speaker = "S1"
        return utts
    mat = np.array([feats[i] for i in ok], dtype=float)
    col_mean = np.nanmean(mat, axis=0)
    col_mean = np.where(np.isnan(col_mean), 0.0, col_mean)
    mat = np.where(np.isnan(mat), col_mean, mat)
    std = mat.std(axis=0)
    std[std < 1e-9] = 1.0
    mat = (mat - mat.mean(axis=0)) / std
    _centroids, labels = kmeans2(mat, 2, minit="++", seed=0)
    label_of = {i: int(lab) for i, lab in zip(ok, labels)}
    first = label_of[ok[0]]
    for i, u in enumerate(utts):
        # Utterances too short to measure inherit the previous label, or the first one.
        lab = label_of.get(i, label_of.get(i - 1, first))
        label_of[i] = lab
        u.speaker = "S1" if lab == first else "S2"
    return utts


def _pyannote_turns(wav_path: str, hf_token: str) -> list[tuple[float, float, str]] | None:
    try:
        from pyannote.audio import Pipeline  # type: ignore[import-not-found]
    except ImportError:
        return None
    name = "pyannote/speaker-diarization-3.1"
    try:
        try:
            pipe = Pipeline.from_pretrained(name, token=hf_token)
        except TypeError:
            pipe = Pipeline.from_pretrained(name, use_auth_token=hf_token)
        if pipe is None:
            return None
        ann = pipe(wav_path)
        ann = getattr(ann, "speaker_diarization", ann)
        return [(float(t.start), float(t.end), str(spk))
                for t, _, spk in ann.itertracks(yield_label=True)]
    except Exception:  # noqa: BLE001  model gated, network down, etc: let caller use the fallback
        return None


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _assign_pyannote(utterances: list[Utterance],
                     turns: list[tuple[float, float, str]]) -> list[Utterance]:
    order: dict[str, str] = {}

    def label(raw: str) -> str:
        if raw not in order:
            order[raw] = f"S{len(order) + 1}"
        return order[raw]

    def best(t0: float, t1: float) -> str | None:
        tot: dict[str, float] = {}
        for s, e, spk in turns:
            ov = _overlap(t0, t1, s, e)
            if ov > 0:
                tot[spk] = tot.get(spk, 0.0) + ov
        return max(tot, key=lambda k: tot[k]) if tot else None

    for s, e, spk in sorted(turns):  # fix label numbering by first appearance
        label(spk)
    out: list[Utterance] = []
    for u in utterances:
        if not u.words:
            raw = best(u.start, u.end)
            out.append(Utterance(0, label(raw) if raw else "S1", u.start, u.end, u.text, []))
            continue
        groups: list[tuple[str, list[Word]]] = []
        prev_spk = "S1"
        for w in u.words:
            raw = best(w.start, w.end)
            spk = label(raw) if raw else prev_spk
            prev_spk = spk
            if groups and groups[-1][0] == spk:
                groups[-1][1].append(w)
            else:
                groups.append((spk, [w]))
        for spk, ws in groups:
            out.append(Utterance(0, spk, ws[0].start, ws[-1].end,
                                 " ".join(w.w for w in ws), list(ws)))
    return _reindex(out)


def diarize(wav_path: str, utterances: list[Utterance],
            hf_token: str | None) -> list[Utterance]:
    """Label speakers. Returns new Utterance objects, re-indexed from 0.

    With `hf_token` and an importable pyannote.audio, uses pyannote/speaker-diarization-3.1
    and gives each word the speaker with the largest time overlap, splitting utterances where
    the speaker changes.

    FALLBACK (no token, no pyannote, or pyannote failed) IS APPROXIMATE. It splits utterances at
    pauses longer than 0.8 s, then clusters per-utterance means of MFCC 1 to 12 and log pitch
    into 2 groups with k-means. It only separates two voices that differ in timbre or pitch, it
    cannot detect overlap or a third speaker, and it can mislabel short utterances. Treat its
    speaker labels as a guess. The first utterance is always "S1".
    """
    if hf_token:
        turns = _pyannote_turns(wav_path, hf_token)
        if turns:
            return _assign_pyannote(utterances, turns)
    return _fallback_diarize(wav_path, utterances)
