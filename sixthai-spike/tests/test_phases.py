"""The two-phase entry points used by the web app."""
from __future__ import annotations

from pathlib import Path

from sixthai import run as run_mod

from .test_pipeline_e2e import LINES, REPEATS, _make_audio, _patch


def test_phase1_lists_speakers_with_samples(tmp_path, monkeypatch):
    src = tmp_path / "call.wav"
    _patch(monkeypatch, _make_audio(src))
    steps: list[str] = []
    r = run_mod.run_phase1(src, tmp_path / "w", on_step=lambda s, p: steps.append(s))
    labels = [s["label"] for s in r["speakers"]]
    assert labels == ["S1", "S2"]
    assert all(1 <= len(s["sample_quotes"]) <= 3 for s in r["speakers"])
    assert sum(s["utterance_count"] for s in r["speakers"]) == len(LINES) * REPEATS
    assert steps[0] == "transcribing" and "labelling_speakers" in steps
    assert not (tmp_path / "w" / "sealed").exists()


def test_phase2_counterpart_change_keeps_transcript(tmp_path, monkeypatch):
    src = tmp_path / "call.wav"
    _patch(monkeypatch, _make_audio(src))
    out = tmp_path / "w"
    r = run_mod.run_phase2(src, out, "S2", rating_sheet=False)
    assert r["moments"] and r["debrief"]["summary"]
    assert not (out / "rating_sheet.html").exists()
    before = (out / "utterances.json").stat().st_mtime_ns
    run_mod.run_phase2(src, out, "S1", rating_sheet=False)
    assert (out / "utterances.json").stat().st_mtime_ns == before
    assert Path(out / "manifest.json").read_text().count('"S1"') == 1
