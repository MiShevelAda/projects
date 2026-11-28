"""Event rates of the face detectors on real clips. Prints a markdown table.

    python scripts/real_clip_rates.py [folder] [--cache DIR]

Runs face analysis and face event detection on every video in fixtures/private/real/ (or the
folder given) and prints, per clip: duration, share of frames with a face, median face box
height, events by kind per minute, negative-leaning events per minute, and the share of 5 s
windows in which the face channel diverges (holds a negative-leaning face event). Detector
settings: "none" (no guard, the blendshape detector before 2026-11-27, on the current face
series), "AU guard" (per-AU guard only), "full" (per-AU guard plus speech guard), "flow" (the
optical-flow spotter alone, sixthai.flowspot) and "full + flow" (the face channel as the
engine now builds it: blendshape and flow events together). A timing line per clip gives the
face stage, the flow stage and both against the clip length ("cached" when read from --cache).

Windows: "seen" counts only 5 s windows with a face in at least half the frames; "all" counts
every window, so a window without a face counts as not diverging.

The clips are private and gitignored. This prints numbers only, never frames. Movement signals
only: an event says a blendshape proxy moved, not what the person felt.
"""
from __future__ import annotations

import argparse
import pickle
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import time

from sixthai.events import detect_face_events, face_divergence_fraction
from sixthai.face import analyse_faces
from sixthai.flowspot import FlowSeries, analyse_flow, detect_flow_events
from sixthai.types import FaceSeries

VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
SETTINGS = {"none": {"guard": False}, "AU guard": {"speech_guard": False}, "full": {},
            "flow": {"_flow": "only"}, "full + flow": {"_flow": "with"}}
TARGET = 0.25   # DECISIONS.md: face channel diverges in at most 25% of 5 s windows


def main_face(faces: list[FaceSeries]) -> FaceSeries | None:
    return max(faces, key=lambda f: int(np.isfinite(f.box_h).sum())) if faces else None


def clip_rates(faces: list[FaceSeries], duration: float, flows: list[FlowSeries] | None = None,
               _flow: str = "", **kw: bool) -> dict:
    """Rates for the face seen most, labelled S2. `_flow` "only" uses flow events alone,
    "with" adds them to the full blendshape detector."""
    f = main_face(faces)
    if f is None:
        return {"events": 0, "neg_per_min": 0.0, "by_kind": {}, "div_seen": None,
                "div_all": None}
    smap = {"S2": f.face_id}
    ev = [] if _flow == "only" else detect_face_events(faces, smap, **kw)
    if _flow:
        ev += detect_flow_events(flows or [], faces, smap)
    ev = [e for e in ev if e.speaker == "S2"]
    minutes = duration / 60.0
    neg = [e for e in ev if e.negative_leaning]
    return {
        "events": len(ev),
        "neg_per_min": len(neg) / minutes if minutes else 0.0,
        "by_kind": {k: v / minutes for k, v in sorted(Counter(e.kind for e in ev).items())},
        "div_seen": face_divergence_fraction(ev, "S2", duration, face=f),
        "div_all": face_divergence_fraction(ev, "S2", duration),
    }


def _cached(path: Path, cache: Path | None, suffix: str, compute, valid=lambda v: True
            ) -> tuple[object, float | None]:
    """(value, seconds it took, or None when read from the cache)."""
    if cache is not None:
        c = cache / (path.name + suffix)
        if c.exists() and c.stat().st_mtime >= path.stat().st_mtime:
            with c.open("rb") as fh:
                v = pickle.load(fh)
            if valid(v):
                return v, None
    t0 = time.perf_counter()
    v = compute()
    took = time.perf_counter() - t0
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        with (cache / (path.name + suffix)).open("wb") as fh:
            pickle.dump(v, fh)
    return v, took


def load_faces(path: Path, cache: Path | None) -> tuple[list[FaceSeries], float | None]:
    """Face series; a cache made before FaceSeries carried landmarks is recomputed."""
    def has_lm(faces) -> bool:
        return all(getattr(f, "landmarks", None) is not None for f in faces)

    return _cached(path, cache, ".faces.pkl", lambda: analyse_faces(str(path)), has_lm)


def load_flows(path: Path, faces: list[FaceSeries], cache: Path | None, fresh: bool
               ) -> tuple[list[FlowSeries], float | None]:
    if fresh and cache is not None:
        (cache / (path.name + ".flow.pkl")).unlink(missing_ok=True)
    return _cached(path, cache, ".flow.pkl", lambda: analyse_flow(str(path), faces))


def _took(v: float | None, duration: float) -> str:
    if v is None:
        return "cached"
    return f"{v:.1f} s ({v / duration:.2f}x)" if duration else f"{v:.1f} s"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{100 * v:.0f}%"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", type=Path, default=ROOT / "fixtures/private/real")
    ap.add_argument("--cache", type=Path, default=None,
                    help="keep face series here between runs (use a folder under out/)")
    a = ap.parse_args()
    clips = sorted(p for p in a.folder.iterdir() if p.suffix.lower() in VIDEO_EXT)
    if not clips:
        print(f"no clips in {a.folder}")
        return 1
    print("| clip | s | face | box px | setting | neg/min | div seen | div all | events per min |")
    print("|---|---|---|---|---|---|---|---|---|")
    timings: list[str] = []
    for p in clips:
        faces, face_s = load_faces(p, a.cache)
        flows, flow_s = load_flows(p, faces, a.cache, fresh=face_s is not None)
        f = main_face(faces)
        if f is not None:
            dt = float(np.median(np.diff(f.t))) if f.t.size > 1 else 0.04
            duration = float(f.t[-1]) + dt
            seen = float(np.isfinite(f.box_h).mean())
            box = f"{np.nanmedian(f.box_h):.0f}"
        else:
            from sixthai.face import read_frame_times

            t, _ = read_frame_times(str(p))
            duration = float(t[-1]) if t.size else 0.0
            seen, box = 0.0, "-"
        for name, kw in SETTINGS.items():
            r = clip_rates(faces, duration, flows, **kw)
            kinds = ", ".join(f"{k} {v:.1f}" for k, v in r["by_kind"].items()) or "none"
            print(f"| {p.name} | {duration:.1f} | {100 * seen:.0f}% | {box} | {name} | "
                  f"{r['neg_per_min']:.1f} | {_pct(r['div_seen'])} | {_pct(r['div_all'])} | "
                  f"{kinds} |")
        both = "" if face_s is None or flow_s is None or not duration else \
            f", face + flow {(face_s + flow_s) / duration:.2f}x real time"
        timings.append(f"timing {p.name}: {duration:.1f} s clip, face stage "
                       f"{_took(face_s, duration)}, flow stage {_took(flow_s, duration)}{both}")
    print()
    for line in timings:
        print(line)
    print(f"\nTarget (working bar, DECISIONS.md): div at most {_pct(TARGET)} on clips with nothing "
          "to detect. Only you can judge by eye whether a clip has nothing to detect.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
