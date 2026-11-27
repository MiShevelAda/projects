"""End to end on generated audio. Transcription is faked (it needs a model and real speech);
everything else (audio, voice, events, text layer in mock mode, fusion, report) is real."""
from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np

from sixthai import run as run_mod
from sixthai import speech
from sixthai.types import Utterance, Word

SR = 16000
LINES = [
    ("S1", "so would this price work for your team", 150),
    ("S2", "yes sounds interesting", 120),
    ("S1", "great, can we sign this month", 150),
    ("S2", "um uh well maybe, let us see", 100),
    ("S1", "what would you need from us", 150),
    ("S2", "makes sense, let's do it", 125),
    ("S1", "good, I will send the draft", 150),
    ("S2", "sounds good", 120),
    ("S1", "anything else on price", 150),
    ("S2", "no that is fine", 120),
]


def _make_audio(path: Path) -> list[Utterance]:
    chunks: list[np.ndarray] = []
    utts: list[Utterance] = []
    t = 0.0
    for i, (spk, text, f0) in enumerate(LINES):
        gap = 3.5 if i == 5 else 0.6   # a long pause before an agreement phrase
        chunks.append(np.zeros(int(SR * gap)))
        t += gap
        dur = 1.6
        x = np.arange(int(SR * dur)) / SR
        chunks.append(0.3 * np.sin(2 * np.pi * f0 * x))
        words = text.split()
        step = dur / len(words)
        ws = [Word(w, t + k * step, t + (k + 1) * step) for k, w in enumerate(words)]
        utts.append(Utterance(i, spk, t, t + dur, text, ws))
        t += dur
    sig = np.concatenate(chunks)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes((sig * 32767).astype(np.int16).tobytes())
    return utts


def test_audio_only_pipeline_runs_and_writes_blind_sheet(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: utts)
    monkeypatch.setattr(speech, "diarize", lambda wav, u, tok: u)
    summary = run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    assert summary["utterances"] == len(LINES)
    assert summary["counterpart_utterances"] == 5
    assert summary["flagged"] >= 1
    assert summary["flagged"] == summary["control"]
    sheet = Path(summary["sheet"]).read_text()
    key = json.loads(Path(summary["key"]).read_text())
    assert key  # moments are described in the hidden key, not on the page
    for banned in ("flagged", "control", "angry", "lying"):
        assert banned not in sheet.lower()
    # second run reuses the cache and gives the same answer
    again = run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    assert again["flagged"] == summary["flagged"]
