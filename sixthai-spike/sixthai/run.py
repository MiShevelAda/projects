"""CLI: python -m sixthai.run <video-or-audio> --counterpart S2 --lang en

Each step caches its output in out/<name>/ so a rerun skips finished steps.
Other modules are imported lazily inside the steps.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import importlib
import json
import logging
import os
import pickle
import shutil
import sys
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


CODE_VERSION_TAG = "1"
CACHE_FILES = ("audio.wav", "probe.json", "utterances.json", "voice.json", "faces.pkl",
               "body.pkl", "mapping.json", "events.json", "text_layer.json", "rating_sheet.html")


class RunError(Exception):
    """A problem the person can fix; shown as a plain message, not a traceback."""


def code_version() -> str:
    """Version tag plus a hash of the package sources, so a code change drops old caches."""
    h = hashlib.sha256()
    for f in sorted(Path(__file__).resolve().parent.glob("*.py")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return f"{CODE_VERSION_TAG}-{h.hexdigest()[:12]}"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    """Write to a .tmp file beside the target, then rename, so no reader sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def cached(path: Path, compute: Callable[[], Any], dump: Callable[[Any], Any],
           load: Callable[[Any], Any]) -> Any:
    """JSON cache. dump makes JSON-safe data, load rebuilds the objects."""
    if path.exists():
        log.info("cached: %s", path.name)
        return load(json.loads(path.read_text(encoding="utf-8")))
    value = compute()
    atomic_write(path, json.dumps(dump(value), ensure_ascii=False).encode("utf-8"))
    return value


def cached_pickle(path: Path, compute: Callable[[], Any]) -> Any:
    """Pickle cache for numpy-heavy series. Files stay inside the gitignored out/ dir."""
    if path.exists():
        log.info("cached: %s", path.name)
        return pickle.loads(path.read_bytes())
    value = compute()
    atomic_write(path, pickle.dumps(value))
    return value


def _asdict_list(items: list[Any]) -> list[dict[str, Any]]:
    return [dataclasses.asdict(i) for i in items]


def check_manifest(out: Path, manifest: dict[str, Any]) -> bool:
    """Drop every cache if the inputs or code changed. Returns True when caches were kept."""
    path = out / "manifest.json"
    old: Any = None
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            old = None
    if old == manifest:
        return True
    if old is not None:
        log.warning("inputs or code changed since the last run: dropping cached results")
    for name in (*CACHE_FILES, "manifest.json"):
        (out / name).unlink(missing_ok=True)
    for tmp in out.glob("*.tmp"):
        tmp.unlink(missing_ok=True)
    shutil.rmtree(out / "sealed", ignore_errors=True)
    atomic_write(path, json.dumps(manifest, indent=2).encode("utf-8"))
    return False


def check_out_root(out_root: Path, allow_unsafe: bool = False) -> None:
    """Refuse an output folder inside the repo unless it is under out/ (which is gitignored)."""
    target = out_root.resolve()
    inside_repo = target == ROOT or ROOT in target.parents
    in_out = target == ROOT / "out" or (ROOT / "out") in target.parents
    if inside_repo and not in_out and not allow_unsafe:
        raise RunError(
            f"Refusing --out {out_root}: it is inside the repo but outside out/, so results "
            "of a real call could be committed to a public repo. Use a folder under out/ or "
            "outside the repo, or pass --allow-unsafe-out if you are sure.")


def run(src: Path, counterpart: str, lang: str, model_size: str = "small",
        out_root: Path | None = None, seed: int = 7,
        allow_unsafe_out: bool = False) -> dict[str, Any]:
    name = src.stem
    root = out_root or ROOT / "out"
    check_out_root(root, allow_unsafe_out)
    out = root / name
    out.mkdir(parents=True, exist_ok=True)
    sealed = out / "sealed"
    has_video = src.suffix.lower() in VIDEO_EXT
    check_manifest(out, {"input_sha256": file_sha256(src), "counterpart": counterpart,
                         "lang": lang, "model_size": model_size, "seed": seed,
                         "code_version": code_version()})
    sealed.mkdir(exist_ok=True)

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

    cp_utts = [u for u in utts if u.speaker == counterpart]
    if not cp_utts:
        labels = sorted({u.speaker for u in utts})
        raise RunError(
            f"No utterances for counterpart label {counterpart!r}. Speaker labels found: "
            f"{', '.join(labels) if labels else '(none, the transcript is empty)'}. "
            "Rerun with --counterpart set to one of them.")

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

    duration = float(info.get("duration") or 0.0) if isinstance(info, dict) else 0.0
    if duration <= 0.0:
        duration = max((u.end for u in utts), default=0.0)
        log.warning("probe gave no duration: using the last utterance end (%.1f s)", duration)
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

    sentiments: dict[int, dict[str, Any]] = cached(
        out / "text_layer.json", lambda: llm.analyse_text(cp_utts),
        lambda d: {str(k): v for k, v in d.items()},
        lambda d: {int(k): v for k, v in d.items()})

    moments: list[Moment] = cached(
        sealed / "moments.json",
        lambda: _mod("fusion").find_moments(
            utts, sentiments, events, faces, has_video, seed,
            counterpart={counterpart}, speaker_face_map=spk_face, bodies=bodies),
        _asdict_list, lambda d: [Moment(**x) for x in d])

    topics = sorted({v["topic"] for v in sentiments.values()})[:8]
    meta = {"source_has_video": has_video, "counterpart": counterpart, "language": lang,
            "duration_s": duration}
    cached(sealed / "debrief.json", lambda: llm.write_debrief(topics, moments, meta),
           lambda d: d, lambda d: d)

    sheet, key = out / "rating_sheet.html", sealed / "key.json"
    if not (sheet.exists() and key.exists()):
        # One sheet, one key: a rerun must not reshuffle under ratings already given.
        sheet, key = report.build_rating_sheet(moments, utts, out)
    summary = {"name": name, "utterances": len(utts), "counterpart_utterances": len(cp_utts),
               "moments": len(moments), "sheet": str(sheet), "key": str(key),
               "sealed": str(sealed)}
    print_summary(summary, has_video)
    return summary


def _hf_token() -> str | None:
    return os.environ.get("HF_TOKEN")


def print_summary(s: dict[str, Any], has_video: bool) -> None:
    """Console output. Nothing here may reveal which moments are flagged: no timestamps,
    quotes or counts. That stays sealed until ratings exist (see reveal)."""
    print(f"\nSixthAI run: {s['name']}")
    print(f"  Input type: {'video' if has_video else 'audio only (no face or body)'}")
    print(f"  Utterances: {s['utterances']} ({s['counterpart_utterances']} from the counterpart)")
    print(f"\nOpen this file and rate every moment first: {s['sheet']}")
    print("Rate before you look at anything else from this run. When you have saved your "
          "ratings CSV, run: python -m sixthai.run reveal <out-dir> --ratings <ratings.csv>")


def reveal(out_dir: Path, ratings: Path | None) -> int:
    """Print the sealed debrief and the score, only once a ratings CSV exists."""
    if ratings is None or not ratings.is_file():
        print("Refusing to reveal: give the path of your finished ratings CSV with "
              "--ratings, and rate every moment first.", file=sys.stderr)
        return 2
    sealed = out_dir / "sealed"
    if not (sealed / "debrief.json").exists() or not (sealed / "key.json").exists():
        print(f"No sealed results found in {sealed}. Run the analysis first.", file=sys.stderr)
        return 2
    d = json.loads((sealed / "debrief.json").read_text(encoding="utf-8"))
    print(f"Summary: {d['summary']}")
    print(f"Point to check: {d['point_to_check']}")
    for q in d["next_questions"]:
        print(f"Question: {q}")
    for c in d["caveats"]:
        print(f"Caveat: {c}")
    r = report.score_ratings(ratings, sealed / "key.json")
    for kind in ("flagged", "control"):
        a = r[kind]
        print(f"{kind}: {a['yes']} yes, {a['no']} no, {a['unsure']} unsure, "
              f"{a['unanswered']} unanswered")
    for c in r["caveats"]:
        print(f"Caveat: {c}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args and args[0] == "reveal":
        rp = argparse.ArgumentParser(prog="sixthai.run reveal")
        rp.add_argument("out_dir", type=Path)
        rp.add_argument("--ratings", type=Path, default=None)
        ra = rp.parse_args(args[1:])
        return reveal(ra.out_dir, ra.ratings)
    p = argparse.ArgumentParser(prog="sixthai.run")
    p.add_argument("source", type=Path)
    p.add_argument("--counterpart", default="S2")
    p.add_argument("--lang", default="en")
    p.add_argument("--model-size", default="small")
    p.add_argument("--out", type=Path, default=None, help="output root (default: out/)")
    p.add_argument("--allow-unsafe-out", action="store_true",
                   help="allow --out inside the repo but outside out/ (not recommended)")
    a = p.parse_args(args)
    if not a.source.exists():
        p.error(f"file not found: {a.source}")
    try:
        run(a.source, a.counterpart, a.lang, a.model_size, a.out,
            allow_unsafe_out=a.allow_unsafe_out)
    except RunError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
