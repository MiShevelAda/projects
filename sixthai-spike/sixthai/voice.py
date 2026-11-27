"""Voice features per utterance, measured with Praat (parselmouth)."""
from __future__ import annotations

import re

import numpy as np
import parselmouth

from sixthai.types import Utterance, VoiceFeat

FILLED = {"uh", "um", "uhm", "hmm", "er", "erm", "ah"}
_PUNCT = re.compile(r"[^\w]+", re.UNICODE)


def count_filled_pauses(u: Utterance) -> int:
    """Count filled-pause words in an utterance, case-insensitive, punctuation stripped."""
    tokens = [w.w for w in u.words] if u.words else u.text.split()
    return sum(1 for t in tokens if _PUNCT.sub("", t.lower()) in FILLED)


def _rate_wps(u: Utterance) -> float:
    if u.words:
        span = u.words[-1].end - u.words[0].start
        n = len(u.words)
    else:
        span = u.end - u.start
        n = len(u.text.split())
    return n / span if span > 0 else 0.0


def _latency(utts: list[Utterance], i: int) -> float | None:
    u = utts[i]
    prev = [p for j, p in enumerate(utts)
            if j != i and p.speaker != u.speaker and p.start < u.start]
    if not prev:
        return None
    last = max(prev, key=lambda p: p.end)
    gap = u.start - last.end
    return gap if gap >= 0 else None


def voice_features(wav_path: str, utterances: list[Utterance]) -> list[VoiceFeat]:
    """Pitch (75 to 400 Hz, unvoiced excluded), intensity, rate, latency, filled pauses."""
    snd = parselmouth.Sound(wav_path)
    pitch = snd.to_pitch(pitch_floor=75, pitch_ceiling=400)
    p_t = pitch.xs()
    p_f = pitch.selected_array["frequency"]
    inten = snd.to_intensity(minimum_pitch=75)
    i_t = inten.xs()
    i_v = inten.values[0]
    out: list[VoiceFeat] = []
    for i, u in enumerate(utterances):
        sel = (p_t >= u.start) & (p_t <= u.end) & (p_f > 0)
        f0 = p_f[sel]
        isel = (i_t >= u.start) & (i_t <= u.end)
        out.append(VoiceFeat(
            utt_index=u.index,
            pitch_mean=float(f0.mean()) if f0.size else None,
            pitch_sd=float(f0.std()) if f0.size else None,
            intensity_db=float(np.mean(i_v[isel])) if isel.any() else None,
            rate_wps=_rate_wps(u),
            latency_s=_latency(utterances, i),
            filled_pauses=count_filled_pauses(u),
        ))
    return out
