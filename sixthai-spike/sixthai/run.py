"""CLI: python -m sixthai.run <video-or-audio> --counterpart S2 --lang en

Each step caches its output in out/<name>/ so a rerun skips finished steps.
Other modules are imported lazily inside the steps.
"""
from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import logging
import pickle
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import llm, report
from .types import BodySeries, Event, FaceSeries, Moment, Utterance, VoiceFeat, Word

log = logging.getLogger("sixthai.run")
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
ROOT = Path(__file__).resolve().parent.parent


def _mod(name: str) -> Any:
    return importlib.import_module(f"sixthai.{name}")


def _utt_from_dict(d: dict[str, Any]) -> Utterance:
    return Utterance(**{**d, "words": [Word(**w) for w in d.get("words", [])]})


def cached(path: Path, compute: Callable[[], Any], dump: Callable[[Any], Any],
           load: Callable[[Any], Any]) -> Any:
    """JSON cache. dump makes JSON-safe data, load rebuilds the objects."""
    if path.exists():
        log.info("cached: %s", path.name)
        return load(json.loads(path.read_text(encoding="utf-8")))
    value = compute()
    path.write_text(json.dumps(dump(value), ensure_ascii=False), encoding="utf-8")
    return value


def cached_pickle(path: Path, compute: Callable[[], Any]) -> Any:
    """Pickle cache for numpy-heavy series. Files stay inside the gitignored out/ dir."""
    if path.exists():
        log.info("cached: %s", path.name)
        return pickle.loads(path.read_bytes())
    value = compute()
    path.write_bytes(pickle.dumps(value))
    return value


def _asdict_list(items: list[Any]) -> list[dict[str, Any]]:
    return [dataclasses.asdict(i) for i in items]


def run(src: Path, counterpart: str, lang: str, model_size: str = "small",
        out_root: Path | None = None, seed: int = 7) -> dict[str, Any]:
    name = src.stem
    out = (out_root or ROOT / "out") / name
    out.mkdir(parents=True, exist_ok=True)
    has_video = src.suffix.lower() in VIDEO_EXT

    wav = out / "audio.wav"
    if not wav.exists():
        _mod("audio").extract_audio(str(src), str(wav))
    info = cached(out / "probe.json", lambda: _mod("audio").probe(str(src)),
                  lambda x: x, lambda x: x)

    speech = _mod("speech")
    utts: list[Utterance] = cached(
        out / "utterances.json",
        lambda: speech.diarize(str(wav), speech.transcribe(str(wav), model_size, lang),
                               _hf_token()),
        _asdict_list, lambda d: [_utt_from_dict(x) for x in d])

    voice: list[VoiceFeat] = cached(
        out / "voice.json", lambda: _mod("voice").voice_features(str(wav), utts),
        _asdict_list, lambda d: [VoiceFeat(**x) for x in d])

    faces: list[FaceSeries] = []
    bodies: list[BodySeries] = []
    mapping: dict[str, Any] = {}
    if has_video:
        faces = cached_pickle(out / "faces.pkl", lambda: _mod("face").analyse_faces(str(src)))
        bodies = cached_pickle(out / "body.pkl",
                               lambda: _mod("body").analyse_body(str(src), faces))
        mapping = cached(out / "mapping.json",
                         lambda: _mod("mapping").map_speakers_to_faces(faces, utts),
                         lambda m: m, lambda m: m)

    duration = float(info.get("duration", 0.0)) if isinstance(info, dict) else 0.0
    spk_face = {str(k): int(v[0]) for k, v in mapping.items()}

    def detect() -> list[Event]:
        events_mod = _mod("events")
        evs: list[Event] = []
        evs += events_mod.detect_voice_events(voice, utts, duration)
        if has_video:
            evs += events_mod.detect_face_events(faces, spk_face, duration)
            evs += events_mod.detect_body_events(bodies, spk_face, duration)
        return evs

    events: list[Event] = cached(out / "events.json", detect, _asdict_list,
                                 lambda d: [Event(**x) for x in d])

    cp_utts = [u for u in utts if u.speaker == counterpart]
    sentiments: dict[int, dict[str, Any]] = cached(
        out / "text_layer.json", lambda: llm.analyse_text(cp_utts),
        lambda d: {str(k): v for k, v in d.items()},
        lambda d: {int(k): v for k, v in d.items()})

    moments: list[Moment] = cached(
        out / "moments.json",
        lambda: _mod("fusion").find_moments(
            utts, sentiments, events, faces, has_video, seed,
            counterpart={counterpart}, speaker_face_map=spk_face or None),
        _asdict_list, lambda d: [Moment(**x) for x in d])

    topics = sorted({v["topic"] for v in sentiments.values()})[:8]
    meta = {"source_has_video": has_video, "counterpart": counterpart, "language": lang,
            "duration_s": float(info.get("duration", 0.0)) if isinstance(info, dict) else 0.0}
    debrief = cached(out / "debrief.json",
                     lambda: llm.write_debrief(topics, moments, meta),
                     lambda d: d, lambda d: d)

    sheet, key = report.build_rating_sheet(moments, utts, out)
    flagged = [m for m in moments if m.kind == "flagged"]
    summary = {"name": name, "utterances": len(utts), "counterpart_utterances": len(cp_utts),
               "events": len(events), "flagged": len(flagged),
               "control": len(moments) - len(flagged), "sheet": str(sheet), "key": str(key),
               "debrief": debrief}
    print_summary(summary, has_video)
    return summary


def _hf_token() -> str | None:
    import os
    return os.environ.get("HF_TOKEN")


def print_summary(s: dict[str, Any], has_video: bool) -> None:
    print(f"\nSixthAI run: {s['name']}")
    print(f"  Input type: {'video' if has_video else 'audio only (no face or body)'}")
    print(f"  Utterances: {s['utterances']} ({s['counterpart_utterances']} from the counterpart)")
    print(f"  Movement events found: {s['events']}")
    print(f"  Moments to check: {s['flagged']} flagged, {s['control']} control")
    d = s["debrief"]
    print(f"  Summary: {d['summary']}")
    print(f"  Possible unspoken concern (to check): {d['likely_unspoken_concern']}")
    for q in d["next_questions"]:
        print(f"  Question: {q}")
    for c in d["caveats"]:
        print(f"  Caveat: {c}")
    print(f"\nOpen this file and rate each moment: {s['sheet']}")
    print(f"Keep this file apart until you finish rating: {s['key']}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="sixthai.run")
    p.add_argument("source", type=Path)
    p.add_argument("--counterpart", default="S2")
    p.add_argument("--lang", default="en")
    p.add_argument("--model-size", default="small")
    p.add_argument("--out", type=Path, default=None, help="output root (default: out/)")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not a.source.exists():
        p.error(f"file not found: {a.source}")
    run(a.source, a.counterpart, a.lang, a.model_size, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
