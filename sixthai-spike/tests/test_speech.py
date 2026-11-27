from __future__ import annotations

import os

os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "20")
os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "20")

import numpy as np
import pytest
from scipy.io import wavfile

from sixthai.audio import extract_audio, probe
from sixthai.speech import diarize, split_at_pauses, transcribe
from sixthai.types import Utterance, Word

SR = 16000


def voiced(f0: float, dur: float, bright: bool) -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    harmonics = (1, 2, 3, 4, 5, 6) if bright else (1, 2)
    sig = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in harmonics)
    return 0.3 * sig / max(abs(sig))


def mk(i: int, s: float, e: float, text: str, gap_at: int | None = None) -> Utterance:
    toks = text.split()
    step = (e - s) / len(toks)
    ws = []
    for k, tok in enumerate(toks):
        off = 1.0 if gap_at is not None and k >= gap_at else 0.0
        ws.append(Word(tok, s + k * step + off, s + (k + 1) * step - 0.05 + off))
    return Utterance(i, "S1", ws[0].start, ws[-1].end, text, ws)


def test_split_at_pauses() -> None:
    u = mk(0, 0.0, 4.0, "a b c d", gap_at=2)
    out = split_at_pauses([u])
    assert len(out) == 2
    assert [x.index for x in out] == [0, 1]
    assert out[0].text == "a b" and out[1].text == "c d"
    assert len(split_at_pauses([mk(0, 0.0, 2.0, "a b c d")])) == 1


def test_diarize_fallback_two_voices(tmp_path) -> None:
    segs, utts, t = [], [], 0.0
    spec = [(110, False), (260, True), (110, False), (260, True), (110, False), (260, True)]
    for i, (f0, bright) in enumerate(spec):
        segs.append(voiced(f0, 1.5, bright))
        utts.append(mk(i, t, t + 1.5, "hello there friend"))
        t += 1.5
        segs.append(np.zeros(int(SR * 1.0)))
        t += 1.0
    wav = str(tmp_path / "v.wav")
    wavfile.write(wav, SR, (np.concatenate(segs) * 32767).astype(np.int16))
    out = diarize(wav, utts, hf_token=None)
    labels = [u.speaker for u in out]
    assert labels[0] == "S1"
    assert set(labels) == {"S1", "S2"}
    assert labels == ["S1", "S2", "S1", "S2", "S1", "S2"]


def test_diarize_single_utterance(tmp_path) -> None:
    wav = str(tmp_path / "v.wav")
    wavfile.write(wav, SR, (voiced(120, 2.0, False) * 32767).astype(np.int16))
    out = diarize(wav, [mk(0, 0.0, 2.0, "hello there")], hf_token=None)
    assert [u.speaker for u in out] == ["S1"]


def test_audio_roundtrip_and_probe(tmp_path) -> None:
    src = str(tmp_path / "in.wav")
    wavfile.write(src, 44100, (np.sin(np.arange(44100 * 2) * 0.05) * 8000).astype(np.int16))
    dst = str(tmp_path / "out.wav")
    dur = extract_audio(src, dst)
    assert abs(dur - 2.0) < 0.05
    sr, data = wavfile.read(dst)
    assert sr == 16000 and data.ndim == 1
    info = probe(src)
    assert info["has_video"] is False
    assert abs(info["duration"] - 2.0) < 0.05


def test_transcribe_smoke(tmp_path) -> None:
    """Runs the real model on a synthetic clip. Skipped if the model cannot be downloaded."""
    wav = str(tmp_path / "t.wav")
    audio = np.concatenate([voiced(130, 1.0, True), np.zeros(SR)])
    wavfile.write(wav, SR, (audio * 32767).astype(np.int16))
    try:
        out = transcribe(wav, model_size="tiny.en")
    except Exception as exc:  # noqa: BLE001  network or model problems
        pytest.skip(f"whisper model unavailable: {exc!r}"[:200])
    assert isinstance(out, list)
    assert all(isinstance(u, Utterance) for u in out)


def test_transcribe_real_speech() -> None:
    from pathlib import Path

    wav = Path(__file__).resolve().parent.parent / "fixtures" / "private" / "dialogue.wav"
    if not wav.exists():
        pytest.skip("fixtures/private/dialogue.wav missing")
    try:
        utts = transcribe(str(wav), "tiny.en", "en")
    except Exception as exc:  # noqa: BLE001  model download or load failure
        pytest.skip(f"whisper model unavailable: {exc!r}"[:200])
    words = [w for u in utts for w in u.words]
    norm = [(w.w.lower().strip(".,?!"), w) for w in words]
    # Spoken turns start at about 0.0, 2.85, 5.22 and 7.96 s in the fixture (1 s gaps).
    for token, t0 in (("price", 0.9), ("interesting", 3.9), ("month", 6.5), ("contract", 8.8)):
        hits = [w for tok, w in norm if tok == token]
        assert hits, f"{token!r} not transcribed: {[t for t, _ in norm]}"
        assert abs(hits[0].start - t0) < 0.8, (token, hits[0].start)
