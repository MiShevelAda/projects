"""Injected micro-motion on real footage: recall of the flow spotter and the blendshape detector.

    python scripts/flow_inject_eval.py CLIP --fps 25 --mode dense --seed 0 [--keep]

Decodes a private clip from fixtures/private/real/, resamples it to --fps by nearest frame,
and moves the brow or a mouth corner region by a known 1 to 3 px for a known number of frames
(sixthai.synth.shift_region, smooth falloff, placed from the clip's own landmarks). The video
is written with libx264 (crf 18) to a temp folder under /tmp, then the face stage, the flow
stage and both detectors run on it, and also on the same resampled clip without injection
(the chance line: how often an event lands in the same windows anyway).

Modes:
  dense   one injection per second, rotating over 4 regions (each region every 4 s). Far above
          what the per-call guard lets through, so detectors run with that guard off
          (guard=False), like the sensitivity table in docs/EVAL.md. Flow keeps its speech,
          blink and head speed guards; flow is also reported without the speech guard.
  sparse  one injection per region every 30 s (2 per minute), full detectors as deployed.

Prints aggregate numbers only (JSON on the last line), never frames or per-moment details.
The temp folder is deleted unless --keep. Movement only: an injected shift is a known
movement of pixels, not an expression, and recall here says nothing about real expressions.
"""
from __future__ import annotations

import argparse
import json
import pickle
import shutil
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sixthai import flowspot as F
from sixthai.events import detect_face_events
from sixthai.face import analyse_faces
from sixthai.synth import shift_region

REAL = ROOT / "fixtures" / "private" / "real"
INJECT_ROIS = ("brow_l", "mouth_r", "brow_r", "mouth_l")
RADIUS_IOD = {"brow": 0.35, "mouth_corner": 0.15}
DUR_FRAMES_S = (0.0, 0.08, 0.12, 0.2, 0.4)   # 0.0 means a single frame
AMPS_PX = (1.0, 2.0, 3.0, 6.0)   # 6 px added 2026-11-28 for the talking clip
TOL_S = 0.1
BLEND_AUS = {"brow": ("AU1", "AU2", "AU4"),
             "mouth_corner": ("AU12", "AU12_asym", "AU14", "AU15", "AU23_24")}


def n_frames(dur: float, fps: float) -> int:
    return 1 if dur == 0.0 else max(1, round(dur * fps))


def frame_map(n_src: int, fps_in: float, fps_out: float) -> tuple[np.ndarray, float]:
    """Source frame index of every output frame at fps_out (nearest frame), and the output
    rate. Within 1% of the source rate the clip is kept frame for frame."""
    if abs(fps_in - fps_out) / fps_out < 0.01:
        return np.arange(n_src), float(fps_in)
    n_out = int(n_src / fps_in * fps_out)
    idx = np.minimum(np.round(np.arange(n_out) / fps_out * fps_in).astype(int), n_src - 1)
    return idx, float(fps_out)


class _Writer:
    def __init__(self, path: Path, fps: float, shape: tuple[int, ...]):
        import av

        self.out = av.open(str(path), "w")
        self.st = self.out.add_stream("libx264", rate=Fraction(fps).limit_denominator(1001))
        self.st.height, self.st.width = shape[:2]
        self.st.pix_fmt = "yuv420p"
        self.st.options = {"crf": "18", "preset": "veryfast"}
        self._av = av

    def write(self, fr: np.ndarray) -> None:
        for pkt in self.st.encode(self._av.VideoFrame.from_ndarray(fr, format="bgr24")):
            self.out.mux(pkt)

    def close(self) -> None:
        for pkt in self.st.encode():
            self.out.mux(pkt)
        self.out.close()


def write_videos(src: Path, idx: np.ndarray, fps: float, lm_all: np.ndarray, items: list[dict],
                 inj_path: Path, clean_path: Path | None) -> None:
    """One decoding pass: resample, write the clean copy (if asked) and the injected copy."""
    by_frame: dict[int, list[dict]] = {}
    for it in items:
        for i in range(it["f0"], it["f0"] + it["nf"]):
            by_frame.setdefault(i, []).append(it)
    cap = cv2.VideoCapture(str(src))
    writers: list[_Writer] = []
    cur, frame = -1, None
    try:
        for k, si in enumerate(idx):
            while cur < si:
                ok, frame = cap.read()
                if not ok:
                    raise ValueError("clip ended early")
                cur += 1
            assert frame is not None
            if not writers:
                writers = [_Writer(inj_path, fps, frame.shape)]
                if clean_path is not None:
                    writers.append(_Writer(clean_path, fps, frame.shape))
            if clean_path is not None:
                writers[1].write(frame)
            out = frame
            for it in by_frame.get(k, ()):
                lm = lm_all[si]
                iod, roll = F.iod_and_roll(lm)
                c = F._pts(lm, F.ROI_POINTS[it["roi"]][0]).mean(0)
                dx, dy = -np.sin(roll) * it["amp"], np.cos(roll) * it["amp"]
                out = shift_region(out, (float(c[0]), float(c[1])),
                                   RADIUS_IOD[F.GROUP[it["roi"]]] * iod, dx, dy)
            writers[0].write(out)
    finally:
        cap.release()
        for w in writers:
            w.close()


def plan(duration: float, fps: float, mode: str, rng: np.random.Generator) -> list[dict]:
    cells = [(d, a) for d in DUR_FRAMES_S for a in AMPS_PX]
    step, per_roi = (1.0, 4.0) if mode == "dense" else (7.5, 30.0)
    out, k = [], 0
    t0 = 1.5
    order: list[tuple[float, float]] = []
    while t0 < duration - 1.5:
        if not order:
            order = [cells[i] for i in rng.permutation(len(cells))]
        d, a = order.pop()
        roi = INJECT_ROIS[k % len(INJECT_ROIS)]
        f0 = round((t0 + rng.uniform(-0.2, 0.2)) * fps)
        nf = n_frames(d, fps)
        out.append({"roi": roi, "f0": f0, "nf": nf, "dur_s": d, "amp": a,
                    "t0": f0 / fps, "t1": (f0 + nf) / fps})
        k += 1
        t0 += step
    assert per_roi == step * len(INJECT_ROIS)
    return out


def keep_items(items: list[dict], idx: np.ndarray, lm_all: np.ndarray) -> list[dict]:
    """Drop injections at the clip edges or where the face is not tracked in every frame."""
    kept = []
    for it in items:
        frames = range(it["f0"], it["f0"] + it["nf"])
        if it["f0"] < 1 or frames[-1] + 1 >= idx.size:
            continue
        if all(np.isfinite(lm_all[idx[i]]).all() for i in frames):
            kept.append(it)
    return kept


def analyse(path: Path):
    faces = analyse_faces(str(path))
    t0 = time.time()
    flows = F.analyse_flow(str(path), faces)
    return faces, flows, time.time() - t0


def events_for(faces, flows, guard: bool):
    f = max(faces, key=lambda x: int(np.isfinite(x.box_h).sum()))
    spk = {"S2": f.face_id}
    out = {
        "flow": F.detect_flow_events(flows, faces, spk, guard=guard),
        "blend": detect_face_events(faces, spk, guard=guard),
    }
    if not guard:
        out["flow_nospeech"] = F.detect_flow_events(flows, faces, spk, guard=False,
                                                    speech_guard=False)
    return out


def hit(it: dict, evs, kind: str) -> tuple[bool, bool]:
    """(caught, direction down) for one injection."""
    group = F.GROUP[it["roi"]]
    lo, hi = it["t0"] - TOL_S, it["t1"] + TOL_S
    if kind.startswith("flow"):
        m = [e for e in evs if e.details.get("roi") == it["roi"] and e.start < hi and e.end > lo]
        return bool(m), any(e.details.get("direction") == "down" for e in m)
    aus = BLEND_AUS[group]
    m = [e for e in evs if e.details.get("au") in aus and e.start < hi and e.end > lo]
    return bool(m), False


def score(items: list[dict], evs: dict, clean: dict) -> list[dict]:
    rows = []
    for it in items:
        r = {k: it[k] for k in ("roi", "nf", "dur_s", "amp")}
        for name, e in evs.items():
            r[name], r[name + "_down"] = hit(it, e, name)
            r[name + "_chance"] = hit(it, clean[name], name)[0]
        rows.append(r)
    return rows


def score_stored(store: Path, pattern: str = "inj_*.pkl") -> list[dict]:
    """Score every stored injected run in `store` with the detector settings now in force.
    Each row carries the run's tag, mode and fps."""
    rows: list[dict] = []
    for p in sorted(store.glob(pattern)):
        d = pickle.loads(p.read_bytes())
        cf, cfl = pickle.loads((store / f"clean_{d['tag']}.pkl").read_bytes())
        guard = d["mode"] == "sparse"
        for r in score(d["items"], events_for(d["faces"], d["flows"], guard),
                       events_for(cf, cfl, guard)):
            rows.append({**r, "tag": d["tag"], "mode": d["mode"], "fps": round(d["fps"])})
    return rows


def _pct(xs: list[bool]) -> str:
    return f"{100 * np.mean(xs):.0f}% ({sum(xs)}/{len(xs)})" if xs else "-"


def report(rows: list[dict], detectors: tuple[str, ...]) -> str:
    """Markdown tables: recall by duration (rows) and amplitude (columns) per detector and
    region group, and the chance line (the same windows on the clip without injection)."""
    lines: list[str] = []
    for group in ("brow", "mouth_corner"):
        g = [r for r in rows if F.GROUP[r["roi"]] == group]
        if not g:
            continue
        for det in detectors:
            lines.append(f"\n{group}, {det}: recall by injected duration and amplitude")
            lines.append("| frames (s) | " + " | ".join(f"{a:.0f} px" for a in AMPS_PX)
                         + " | all | chance | direction down |")
            lines.append("|---|" + "---|" * (len(AMPS_PX) + 3))
            for nf in sorted({r["nf"] for r in g}):
                rr = [r for r in g if r["nf"] == nf]
                fps = rr[0]["fps"]
                cells = [_pct([r[det] for r in rr if r["amp"] == a]) for a in AMPS_PX]
                caught = [r for r in rr if r[det]]
                down = _pct([r[det + "_down"] for r in caught]) if det != "blend" else "-"
                lines.append(f"| {nf} ({nf / fps:.3f}) | " + " | ".join(cells)
                             + f" | {_pct([r[det] for r in rr])} | "
                             f"{_pct([r[det + '_chance'] for r in rr])} | {down} |")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("clip")
    ap.add_argument("--fps", type=float, required=True)
    ap.add_argument("--mode", choices=("dense", "sparse"), default="dense")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--store", type=Path, default=None,
                    help="keep the analysed series here (a folder under out/), so detector "
                    "settings can be scored again with score_stored() without the face stage")
    ap.add_argument("--report", action="store_true",
                    help="print recall tables from --store (pattern from CLIP) and exit")
    a = ap.parse_args()
    if a.report:
        rows = score_stored(a.store, a.clip)
        for fps in sorted({r["fps"] for r in rows}):
            for mode in ("dense", "sparse"):
                rr = [r for r in rows if r["fps"] == fps and r["mode"] == mode]
                if rr:
                    dets = ("flow", "flow_nospeech", "blend") if mode == "dense" else (
                        "flow", "blend")
                    print(f"\n## {mode}, {fps} fps, {len(rr)} injections")
                    print(report(rr, dets))
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="sixthai_inject_", dir="/tmp"))
    try:
        src = REAL / a.clip
        src_store = a.store / f"src_{Path(a.clip).stem}.pkl" if a.store else None
        if src_store is not None and src_store.exists():
            src_faces = pickle.loads(src_store.read_bytes())
        else:
            src_faces = analyse_faces(str(src))
            if src_store is not None:
                src_store.parent.mkdir(parents=True, exist_ok=True)
                src_store.write_bytes(pickle.dumps(src_faces))
        main = max(src_faces, key=lambda x: int(np.isfinite(x.box_h).sum()))
        cap = cv2.VideoCapture(str(src))
        fps_in = cap.get(cv2.CAP_PROP_FPS) or 25.0
        cap.release()
        idx, fps = frame_map(main.t.size, fps_in, a.fps)
        tag = f"{Path(a.clip).stem}_{round(fps)}"
        clean_store = a.store / f"clean_{tag}.pkl" if a.store else None
        have_clean = clean_store is not None and clean_store.exists()
        rng = np.random.default_rng(a.seed)
        items = keep_items(plan(idx.size / fps, fps, a.mode, rng), idx, main.landmarks)
        inj_path, clean_path = tmp / "inj.mp4", tmp / "clean.mp4"
        write_videos(src, idx, fps, main.landmarks, items, inj_path,
                     None if have_clean else clean_path)
        if have_clean:
            cf, cfl = pickle.loads(clean_store.read_bytes())
        else:
            cf, cfl, _ = analyse(clean_path)
            if clean_store is not None:
                clean_store.write_bytes(pickle.dumps((cf, cfl)))
        guard = a.mode == "sparse"
        jf, jfl, flow_s = analyse(inj_path)
        if a.store is not None:
            (a.store / f"inj_{tag}_{a.mode}_{a.seed}.pkl").write_bytes(
                pickle.dumps({"items": items, "faces": jf, "flows": jfl, "fps": fps,
                              "mode": a.mode, "tag": tag}))
        rows = score(items, events_for(jf, jfl, guard), events_for(cf, cfl, guard))
        summary = {"clip": a.clip, "fps": round(fps, 2), "mode": a.mode, "seed": a.seed,
                   "injections": len(rows), "flow_stage_s": round(flow_s, 1)}
        for name in [k for k in rows[0] if not k.endswith(("_down", "_chance"))
                     and k not in ("roi", "nf", "dur_s", "amp")] if rows else []:
            summary[name] = round(float(np.mean([r[name] for r in rows])), 3)
        print(json.dumps(summary))
    finally:
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
