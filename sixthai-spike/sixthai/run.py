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
from .audio import NoAudioTrackError
from .types import BodySeries, Event, FaceSeries, Moment, Utterance, VoiceFeat, Word

log = logging.getLogger("sixthai.run")
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
ROOT = Path(__file__).resolve().parent.parent


def _mod(name: str) -> Any:
    return importlib.import_module(f"sixthai.{name}")


def _utt_from_dict(d: dict[str, Any]) -> Utterance:
    return Utterance(**{**d, "words": [Word(**w) for w in d.get("words", [])]})


# "2" (2026-11-27): FaceSeries carries landmarks for the optical-flow spotter, flow.pkl added.
CODE_VERSION_TAG = "2"
CACHE_FILES = ("audio.wav", "probe.json", "utterances.json", "voice.json", "faces.pkl",
               "body.pkl", "flow.pkl", "mapping.json", "events.json", "text_layer.json",
               "rating_sheet.html")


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


# Results that depend on which speaker is the counterpart. When only the counterpart changes,
# only these are dropped, so the transcript and the signal readings are kept.
COUNTERPART_FILES = ("text_layer.json", "rating_sheet.html")


def _base(manifest: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in manifest.items() if k != "counterpart"}


def check_manifest(out: Path, manifest: dict[str, Any]) -> bool:
    """Drop every cache if the inputs or code changed. Returns True when caches were kept.

    A manifest whose counterpart is None (phase 1 only) keeps whatever is there when the rest
    matches. A changed counterpart drops only the results that depend on it.
    """
    path = out / "manifest.json"
    old: Any = None
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            old = None
    if old == manifest:
        return True
    if isinstance(old, dict) and _base(old) == _base(manifest):
        if manifest.get("counterpart") is None:
            return True
        for name in COUNTERPART_FILES:
            (out / name).unlink(missing_ok=True)
        shutil.rmtree(out / "sealed", ignore_errors=True)
        atomic_write(path, json.dumps(manifest, indent=2).encode("utf-8"))
        return False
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


StepHook = Callable[[str, float], None]
SAMPLE_QUOTES = 3
SAMPLE_QUOTE_CHARS = 160


def _noop(step: str, progress: float) -> None:
    return None


def _whisper_lang(lang: str) -> str | None:
    return None if lang in ("auto", "", None) else lang


def flow_spotter_on() -> bool:
    """The FLOW_SPOTTER engine setting (environment variable, default off). It is part of the
    manifest, so switching it drops the cached results."""
    return bool(_mod("flowspot").flow_enabled())


def _manifest(src: Path, counterpart: str | None, lang: str, model_size: str,
              seed: int) -> dict[str, Any]:
    return {"input_sha256": file_sha256(src), "counterpart": counterpart, "lang": lang,
            "model_size": model_size, "seed": seed, "code_version": code_version(),
            "flow_spotter": flow_spotter_on()}


def speaker_samples(utts: list[Utterance]) -> list[dict[str, Any]]:
    """Per speaker label: up to three of the longest utterances, in time order."""
    out: list[dict[str, Any]] = []
    for label in sorted({u.speaker for u in utts}):
        own = [u for u in utts if u.speaker == label]
        longest = sorted(own, key=lambda u: (-len(u.text), u.start))[:SAMPLE_QUOTES]
        quotes = [u.text[:SAMPLE_QUOTE_CHARS] for u in sorted(longest, key=lambda u: u.start)]
        out.append({"label": label, "sample_quotes": quotes, "utterance_count": len(own)})
    return out


def run_phase1(src: Path, out: Path, lang: str = "en", model_size: str = "small",
               seed: int = 7, on_step: StepHook | None = None) -> dict[str, Any]:
    """Audio, probe, transcription and speaker labels. Cached in `out` like `run`.

    Returns the utterances, the probe info, has_video, duration and one entry per speaker
    with sample quotes, so a person can say which speaker is the counterpart.
    """
    hook = on_step or _noop
    out.mkdir(parents=True, exist_ok=True)
    check_manifest(out, _manifest(src, None, lang, model_size, seed))
    hook("transcribing", 0.02)
    wav = out / "audio.wav"
    if not wav.exists():
        _mod("audio").extract_audio(str(src), str(wav))
    info = cached(out / "probe.json", lambda: _mod("audio").probe(str(src)),
                  lambda x: x, lambda x: x)
    speech = _mod("speech")

    def transcribe_and_label() -> list[Utterance]:
        raw = speech.transcribe(str(wav), model_size, _whisper_lang(lang))
        hook("labelling_speakers", 0.35)
        result: list[Utterance] = speech.diarize(str(wav), raw, _hf_token())
        return result

    utts: list[Utterance] = cached(out / "utterances.json", transcribe_and_label,
                                   _asdict_list, lambda d: [_utt_from_dict(x) for x in d])
    hook("labelling_speakers", 0.4)
    has_video = src.suffix.lower() in VIDEO_EXT and bool(
        info.get("has_video", True) if isinstance(info, dict) else True)
    duration = float(info.get("duration") or 0.0) if isinstance(info, dict) else 0.0
    if duration <= 0.0:
        duration = max((u.end for u in utts), default=0.0)
        log.warning("probe gave no duration: using the last utterance end (%.1f s)", duration)
    return {"utterances": utts, "probe": info, "has_video": has_video, "duration": duration,
            "speakers": speaker_samples(utts)}


def run_phase2(src: Path, out: Path, counterpart: str, lang: str = "en",
               model_size: str = "small", seed: int = 7, on_step: StepHook | None = None,
               rating_sheet: bool = True) -> dict[str, Any]:
    """Everything after the counterpart is known: voice, face, body, events, text layer,
    moments and debrief. Reuses the phase 1 caches in `out` (and runs phase 1 if needed)."""
    hook = on_step or _noop
    p1 = run_phase1(src, out, lang, model_size, seed)
    check_manifest(out, _manifest(src, counterpart, lang, model_size, seed))
    sealed = out / "sealed"
    sealed.mkdir(exist_ok=True)
    utts: list[Utterance] = p1["utterances"]
    has_video: bool = p1["has_video"]
    duration: float = p1["duration"]
    wav = out / "audio.wav"

    cp_utts = [u for u in utts if u.speaker == counterpart]
    if not cp_utts:
        labels = sorted({u.speaker for u in utts})
        raise RunError(
            f"No utterances for counterpart label {counterpart!r}. Speaker labels found: "
            f"{', '.join(labels) if labels else '(none, the transcript is empty)'}. "
            "Rerun with --counterpart set to one of them.")

    hook("reading_voice", 0.45)
    voice: list[VoiceFeat] = cached(
        out / "voice.json", lambda: _mod("voice").voice_features(str(wav), utts),
        _asdict_list, lambda d: [VoiceFeat(**x) for x in d])

    faces: list[FaceSeries] = []
    bodies: list[BodySeries] = []
    flows: list[Any] = []
    mapping: dict[str, Any] = {}
    use_flow = flow_spotter_on()
    if has_video:
        hook("reading_face", 0.55)
        faces = cached_pickle(out / "faces.pkl", lambda: _mod("face").analyse_faces(str(src)))
        if use_flow:
            flows = cached_pickle(out / "flow.pkl",
                                  lambda: _mod("flowspot").analyse_flow(str(src), faces))
        bodies = cached_pickle(out / "body.pkl",
                               lambda: _mod("body").analyse_body(str(src), faces))
        mapping = cached(out / "mapping.json",
                         lambda: _mod("mapping").map_speakers_to_faces(faces, utts),
                         lambda m: m, lambda m: m)
    spk_face = {str(k): int(v[0]) for k, v in mapping.items()}

    def detect() -> list[Event]:
        events_mod = _mod("events")
        evs: list[Event] = []
        evs += events_mod.detect_voice_events(voice, utts, duration)
        if has_video:
            evs += events_mod.detect_face_events(faces, spk_face, duration, utterances=utts)
            if use_flow:
                evs += _mod("flowspot").detect_flow_events(flows, faces, spk_face, duration,
                                                           utterances=utts)
            evs += events_mod.detect_body_events(bodies, spk_face, duration)
        return evs

    hook("finding_moments", 0.75)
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
            counterpart={counterpart}, speaker_face_map=spk_face, bodies=bodies,
            use_flow=use_flow),
        _asdict_list, lambda d: [Moment(**x) for x in d])

    hook("writing_debrief", 0.85)
    topics = sorted({v["topic"] for v in sentiments.values()})[:8]
    meta = {"source_has_video": has_video, "counterpart": counterpart, "language": lang,
            "duration_s": duration}
    debrief: dict[str, Any] = cached(
        sealed / "debrief.json", lambda: llm.write_debrief(topics, moments, meta),
        lambda d: d, lambda d: d)

    sheet, key = out / "rating_sheet.html", sealed / "key.json"
    if rating_sheet and not (sheet.exists() and key.exists()):
        # One sheet, one key: a rerun must not reshuffle under ratings already given.
        sheet, key = report.build_rating_sheet(moments, utts, out)
    return {"utterances": utts, "counterpart_utterances": cp_utts, "moments": moments,
            "debrief": debrief, "sentiments": sentiments, "events": events,
            "has_video": has_video, "duration": duration, "probe": p1["probe"],
            "faces": faces, "sheet": sheet, "key": key, "sealed": sealed}


def run(src: Path, counterpart: str, lang: str, model_size: str = "small",
        out_root: Path | None = None, seed: int = 7,
        allow_unsafe_out: bool = False) -> dict[str, Any]:
    name = src.stem
    root = out_root or ROOT / "out"
    check_out_root(root, allow_unsafe_out)
    out = root / name
    r = run_phase2(src, out, counterpart, lang, model_size, seed)
    summary = {"name": name, "utterances": len(r["utterances"]),
               "counterpart_utterances": len(r["counterpart_utterances"]),
               "moments": len(r["moments"]), "sheet": str(r["sheet"]), "key": str(r["key"]),
               "sealed": str(r["sealed"])}
    print_summary(summary, r["has_video"])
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
    except NoAudioTrackError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
