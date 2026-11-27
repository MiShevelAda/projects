from __future__ import annotations

import numpy as np
from scipy.io import wavfile

from sixthai.types import Utterance, Word
from sixthai.voice import voice_features

SR = 16000


def tone(f0: float, dur: float) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    sig = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in (1, 2, 3))
    return 0.3 * sig / 1.83


def make_wav(path: str) -> None:
    sil = lambda d: np.zeros(int(SR * d))
    audio = np.concatenate([sil(0.5), tone(120, 2.0), sil(0.5), tone(220, 2.0), sil(0.5)])
    wavfile.write(path, SR, (audio * 32767).astype(np.int16))


def words(text: str, start: float, end: float) -> list[Word]:
    toks = text.split()
    step = (end - start) / len(toks)
    return [Word(t, start + i * step, start + (i + 1) * step) for i, t in enumerate(toks)]


def utt(i: int, spk: str, s: float, e: float, text: str) -> Utterance:
    return Utterance(i, spk, s, e, text, words(text, s, e))


def test_pitch_latency_rate(tmp_path) -> None:
    wav = str(tmp_path / "a.wav")
    make_wav(wav)
    utts = [utt(0, "S1", 0.5, 2.5, "one two three four"),
            utt(1, "S2", 3.0, 5.0, "five six")]
    f = voice_features(wav, utts)
    assert abs(f[0].pitch_mean - 120) / 120 < 0.05
    assert abs(f[1].pitch_mean - 220) / 220 < 0.05
    assert f[0].latency_s is None
    assert abs(f[1].latency_s - 0.5) < 0.05
    assert abs(f[0].rate_wps - 2.0) < 0.01
    assert f[0].intensity_db is not None and f[0].pitch_sd is not None


def test_unvoiced_and_overlap(tmp_path) -> None:
    wav = str(tmp_path / "a.wav")
    make_wav(wav)
    utts = [utt(0, "S1", 0.0, 0.4, "x"), utt(1, "S2", 0.3, 0.45, "y")]
    f = voice_features(wav, utts)
    assert f[0].pitch_mean is None
    assert f[1].latency_s is None  # overlaps the previous speaker


def test_latency_uses_different_speaker(tmp_path) -> None:
    wav = str(tmp_path / "a.wav")
    make_wav(wav)
    utts = [utt(0, "S1", 0.5, 1.0, "a b"), utt(1, "S2", 1.2, 1.5, "c d"),
            utt(2, "S2", 1.6, 2.0, "e f")]
    f = voice_features(wav, utts)
    assert abs(f[1].latency_s - 0.2) < 0.05
    assert abs(f[2].latency_s - 0.6) < 0.05


def test_filled_pauses(tmp_path) -> None:
    wav = str(tmp_path / "a.wav")
    make_wav(wav)
    utts = [utt(0, "S1", 0.5, 2.5, "Um, well uh... that is, ERM, fine. Hmm! Ah"),
            utt(1, "S2", 3.0, 5.0, "umbrella human errand")]
    f = voice_features(wav, utts)
    assert f[0].filled_pauses == 5
    assert f[1].filled_pauses == 0
