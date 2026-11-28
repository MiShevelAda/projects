"""Event rates of the face detectors on real clips. Prints a markdown table.

    python scripts/real_clip_rates.py [folder] [--cache DIR]

Runs face analysis and face event detection on every video in fixtures/private/real/ (or the
folder given) and prints, per clip: duration, share of frames with a face, median face box
height, events by kind per minute, negative-leaning events per minute, and the share of 5 s
windows in which the face channel diverges (holds a negative-leaning face event). Three
detector settings are shown: "none" (no guard, the detector before 2026-11-27, on the current
face series), "AU guard" (per-AU guard only) and "full" (per-AU guard plus speech guard).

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

from sixthai.events import detect_face_events, face_divergence_fraction
from sixthai.face import analyse_faces
from sixthai.types import FaceSeries

VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
SETTINGS = {"none": {"guard": False}, "AU guard": {"speech_guard": False}, "full": {}}
TARGET = 0.25   # DECISIONS.md: face channel diverges in at most 25% of 5 s windows


def main_face(faces: list[FaceSeries]) -> FaceSeries | None:
    return max(faces, key=lambda f: int(np.isfinite(f.box_h).sum())) if faces else None


def clip_rates(faces: list[FaceSeries], duration: float, **kw: bool) -> dict:
    """Rates for the face seen most, labelled S2."""
    f = main_face(faces)
    if f is None:
        return {"events": 0, "neg_per_min": 0.0, "by_kind": {}, "div_seen": None,
                "div_all": None}
    ev = [e for e in detect_face_events(faces, {"S2": f.face_id}, **kw) if e.speaker == "S2"]
    minutes = duration / 60.0
    neg = [e for e in ev if e.negative_leaning]
    return {
        "events": len(ev),
        "neg_per_min": len(neg) / minutes if minutes else 0.0,
        "by_kind": {k: v / minutes for k, v in sorted(Counter(e.kind for e in ev).items())},
        "div_seen": face_divergence_fraction(ev, "S2", duration, face=f),
        "div_all": face_divergence_fraction(ev, "S2", duration),
    }


def load_faces(path: Path, cache: Path | None) -> list[FaceSeries]:
    if cache is not None:
        c = cache / (path.name + ".faces.pkl")
        if c.exists() and c.stat().st_mtime >= path.stat().st_mtime:
            with c.open("rb") as fh:
                return pickle.load(fh)
    faces = analyse_faces(str(path))
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        with (cache / (path.name + ".faces.pkl")).open("wb") as fh:
            pickle.dump(faces, fh)
    return faces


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
    for p in clips:
        faces = load_faces(p, a.cache)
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
            r = clip_rates(faces, duration, **kw)
            kinds = ", ".join(f"{k} {v:.1f}" for k, v in r["by_kind"].items()) or "none"
            print(f"| {p.name} | {duration:.1f} | {100 * seen:.0f}% | {box} | {name} | "
                  f"{r['neg_per_min']:.1f} | {_pct(r['div_seen'])} | {_pct(r['div_all'])} | "
                  f"{kinds} |")
    print(f"\nTarget (working bar, DECISIONS.md): div at most {_pct(TARGET)} on clips with nothing "
          "to detect. Only you can judge by eye whether a clip has nothing to detect.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
