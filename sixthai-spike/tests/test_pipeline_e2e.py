"""End to end on generated audio. Transcription is faked (it needs a model and real speech);
everything else (audio, voice, events, text layer in mock mode, fusion, report) is real."""
from __future__ import annotations

import json
import re
import wave
from pathlib import Path

import numpy as np
import pytest

from sixthai import run as run_mod
from sixthai import speech
from sixthai.types import Utterance, Word

SR = 16000
REPEATS = 3  # the voice baseline needs at least 10 utterances from the counterpart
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
    for i, (spk, text, f0) in enumerate(LINES * REPEATS):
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


def _patch(monkeypatch, utts):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(speech, "transcribe", lambda *a, **k: utts)
    monkeypatch.setattr(speech, "diarize", lambda wav, u, tok: u)


def test_audio_only_pipeline_runs_and_writes_blind_sheet(tmp_path, monkeypatch, capsys):
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    _patch(monkeypatch, utts)
    summary = run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    printed = capsys.readouterr().out
    assert summary["utterances"] == len(LINES) * REPEATS
    assert summary["counterpart_utterances"] == 5 * REPEATS
    sealed = Path(summary["sealed"])
    assert sealed.name == "sealed"
    for f in ("key.json", "moments.json", "debrief.json"):
        assert (sealed / f).exists()
    assert not (sealed.parent / "key.json").exists()
    assert not (sealed.parent / "debrief.json").exists()
    key = json.loads(Path(summary["key"]).read_text())
    kinds = [v["kind"] for v in key["moments"].values()]
    assert kinds.count("flagged") >= 1 and kinds.count("flagged") == kinds.count("control")
    # blinding: nothing on the console points at a moment
    assert not re.search(r"\d{1,2}:\d{2}", printed)
    assert "flagged" not in printed.lower() and "control" not in printed.lower()
    assert "rating_sheet.html" in printed
    sheet = Path(summary["sheet"]).read_text()
    for banned in ("flagged", "control", "angry", "lying"):
        assert banned not in sheet.lower()
    # second run reuses the cache and the same sheet and key
    again = run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    assert again["moments"] == summary["moments"]
    assert Path(again["key"]).read_text() == Path(summary["key"]).read_text()


def test_manifest_change_invalidates_caches(tmp_path, monkeypatch):
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    _patch(monkeypatch, utts)
    out_root = tmp_path / "out"
    run_mod.run(src, "S2", "en", out_root=out_root)
    out = out_root / "call"
    m = json.loads((out / "manifest.json").read_text())
    assert set(m) >= {"input_sha256", "counterpart", "lang", "model_size", "seed",
                      "code_version"}
    (out / "utterances.json").write_text("[]")  # a stale cache that must not be trusted
    run_mod.run(src, "S2", "de", out_root=out_root)  # language changed
    assert len(json.loads((out / "utterances.json").read_text())) == len(LINES) * REPEATS
    assert json.loads((out / "manifest.json").read_text())["lang"] == "de"
    assert not list(out.glob("*.tmp"))


def test_unknown_counterpart_lists_labels(tmp_path, monkeypatch):
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    _patch(monkeypatch, utts)
    with pytest.raises(run_mod.RunError, match="S1, S2"):
        run_mod.run(src, "S9", "en", out_root=tmp_path / "out")
    assert run_mod.main([str(src), "--counterpart", "S9", "--out", str(tmp_path / "o2")]) == 2


def test_probe_without_duration_falls_back(tmp_path, monkeypatch):
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    _patch(monkeypatch, utts)
    seen = {}
    real = run_mod._mod

    class Audio:
        extract_audio = staticmethod(real("audio").extract_audio)

        @staticmethod
        def probe(p):
            return {"duration": 0.0}

    def fake_mod(name):
        return Audio if name == "audio" else real(name)

    from sixthai import events
    orig = events.detect_voice_events
    monkeypatch.setattr(events, "detect_voice_events",
                        lambda v, u, d: seen.setdefault("d", d) and orig(v, u, d))
    monkeypatch.setattr(run_mod, "_mod", fake_mod)
    run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    assert seen["d"] == max(u.end for u in utts)


def test_out_inside_repo_refused(tmp_path):
    src = tmp_path / "call.wav"
    src.write_bytes(b"x")
    bad = run_mod.ROOT / "scratch_out"
    with pytest.raises(run_mod.RunError, match="allow-unsafe-out"):
        run_mod.run(src, "S2", "en", out_root=bad)
    assert not bad.exists()
    run_mod.check_out_root(run_mod.ROOT / "out" / "x")
    run_mod.check_out_root(bad, allow_unsafe=True)
    run_mod.check_out_root(tmp_path)


def test_reveal_needs_existing_ratings(tmp_path, monkeypatch, capsys):
    src = tmp_path / "call.wav"
    utts = _make_audio(src)
    _patch(monkeypatch, utts)
    summary = run_mod.run(src, "S2", "en", out_root=tmp_path / "out")
    out = Path(summary["sealed"]).parent
    capsys.readouterr()
    assert run_mod.main(["reveal", str(out)]) == 2
    assert run_mod.main(["reveal", str(out), "--ratings", str(tmp_path / "nope.csv")]) == 2
    assert "Point to check" not in capsys.readouterr().out
    ratings = tmp_path / "ratings.csv"
    ratings.write_text("id,rating\nm01,yes\n")
    assert run_mod.main(["reveal", str(out), "--ratings", str(ratings)]) == 0
    assert "Point to check" in capsys.readouterr().out
