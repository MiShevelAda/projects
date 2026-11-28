"""Synthetic evaluation of the detectors and fusion. Prints a markdown report.

    python scripts/eval_synthetic.py [--seeds 20]

Targets: recall >= 95% on injected events, false positive rate <= 5% per detector on noise
(Gaussian AR(1) noise); on the heavier tailed model, face recall >= 90% and FP <= 5% (25 fps).
Synthetic data only; this says the code does what the SPEC says, not that the SPEC is right.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sixthai import events as E
from sixthai.baseline import MIN_BASELINE_N_UTT, robust_z
from sixthai.fusion import find_moments
from sixthai.synth import (
    VOICE_KINDS,
    FaceInjection,
    make_body_series,
    make_call,
    make_face_series,
    make_fusion_scenario,
    match_recall,
    random_body_plan,
    random_face_plan,
    random_voice_plan,
    window_fp_counts,
)

RECALL_MIN, FP_MAX = 0.95, 0.05
HEAVY_RECALL_MIN = 0.90   # DECISIONS.md, 2026-11-27: on the heavy noise model


def pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f}%" if b else "n/a"


def recall_table(name: str, runs: list[tuple[list, list]]) -> tuple[list[str], float]:
    by: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    H = T = 0
    for truth, evs in runs:
        for tr in truth:
            h, _, _ = match_recall([tr], evs)
            by[tr.kind][0] += h
            by[tr.kind][1] += 1
            H += h
            T += 1
    rows = [f"| {name} | {k} | {h}/{n} | {pct(h, n)} |" for k, (h, n) in sorted(by.items())]
    rows.append(f"| {name} | **all** | {H}/{T} | **{pct(H, T)}** |")
    return rows, H / T


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=20)
    args = ap.parse_args()
    S = args.seeds
    rng = np.random.default_rng(2026)
    out: list[str] = []
    fail: list[str] = []

    # ------------------------------------------------ recall
    face_runs, body_runs, voice_runs = [], [], []
    for s in range(S):
        fs, tr = make_face_series(300, 25, random_face_plan(300, rng), s)
        face_runs.append((tr, E.detect_face_events([fs], {"S2": 0})))
        fs, tr = make_face_series(300, 30, random_face_plan(300, rng), 10_000 + s)
        face_runs.append((tr, E.detect_face_events([fs], {"S2": 0})))
        bs, tr = make_body_series(300, 25, random_body_plan(300, rng), s)
        body_runs.append((tr, E.detect_body_events([bs], {"S2": 0})))
        call = make_call(80, injections=random_voice_plan(40, rng), seed=s)
        voice_runs.append((call.truth, E.detect_voice_events(call.voice, call.utterances)))
    out += ["## Recall on injected events", "",
            "| channel | event kind | detected | recall |", "|---|---|---|---|"]
    for name, runs in (("face", face_runs), ("body", body_runs), ("voice", voice_runs)):
        rows, r = recall_table(name, runs)
        out += rows
        if r < RECALL_MIN:
            fail.append(f"{name} recall {r:.3f}")

    # ------------------------------------------------ sensitivity: where recall breaks
    out += ["", "## Sensitivity: micro event recall by size (AU4, 25 fps)", "",
            ("Not a target. Shows where the detector stops seeing a brief raise. Run WITHOUT the "
             "per-AU guard (`guard=False`): 25 raises of one AU in 4.5 min is far above the "
             "rate the guard lets through, which the next table measures."), "",
            "| amplitude (noise SD) | 0.08 s | 0.12 s | 0.24 s | 0.40 s |", "|---|---|---|---|---|"]
    for amp in (3.0, 4.0, 5.0, 6.0, 8.0):
        cells = []
        for dur in (0.08, 0.12, 0.24, 0.40):
            hit = tot = 0
            for s in range(S):
                plan = [FaceInjection("AU4", 10.0 + 10 * k + rng.uniform(0, 2), dur, amp)
                        for k in range(25)]
                fs, tr = make_face_series(270, 25, plan, 50_000 + s)
                h, n, _ = match_recall(tr, E.detect_face_events([fs], {"S2": 0}, guard=False))
                hit, tot = hit + h, tot + n
            cells.append(pct(hit, tot))
        out.append(f"| {amp:.0f} | " + " | ".join(cells) + " |")

    out += ["", "## Cost of the per-AU guard: recall by how often one AU fires (AU4, 25 fps)", "",
            ("Not a target. 8 SD, 0.24 s raises of AU4 at a steady rate over 300 s of Gaussian "
             "noise, with and without the guard. The guard reads an AU that fires often as this "
             "person's habit and keeps only its strongest raises."), "",
            "| raises per minute | without guard | with guard |", "|---|---|---|"]
    for per_min in (0.5, 1.0, 2.0, 4.0, 6.0):
        cells = []
        for guard in (False, True):
            hit = tot = 0
            for s in range(S):
                gap = 60.0 / per_min
                plan = [FaceInjection("AU4", 5.0 + gap * k + rng.uniform(0, 1), 0.24, 8.0)
                        for k in range(int(290 / gap))]
                fs, tr = make_face_series(300, 25, plan, 55_000 + s)
                h, n, _ = match_recall(tr, E.detect_face_events([fs], {"S2": 0}, guard=guard))
                hit, tot = hit + h, tot + n
            cells.append(pct(hit, tot))
        out.append(f"| {per_min:g} | " + " | ".join(cells) + " |")

    # ------------------------------------------------ false positives on noise
    out += ["", "## False positives on noise-only data", "",
            ("Face and body: share of 6 s windows holding at least one event of that kind "
            f"({S} series x 600 s, 25 fps). Voice: share of utterances "
            f"({S} calls x 120 utterances, two speakers)."), "",
            "| channel | detector | rate | target |", "|---|---|---|---|"]
    for name in ("face", "body"):
        agg: dict[str, int] = defaultdict(int)
        nw = 0
        for s in range(S):
            if name == "face":
                fs, _ = make_face_series(600, 25, [], seed=20_000 + s)
                evs = E.detect_face_events([fs], {"S2": 0})
            else:
                bs, _ = make_body_series(600, 25, [], seed=20_000 + s)
                evs = E.detect_body_events([bs], {"S2": 0})
            c, n = window_fp_counts(evs, 600)
            nw += n
            for k, v in c.items():
                agg[k] += v
        for k in sorted(agg):
            if k.startswith("channel:"):
                continue
            out.append(f"| {name} | {k} | {pct(agg[k], nw)} | <= 5% |")
            if agg[k] / nw > FP_MAX:
                fail.append(f"{name} {k} FP {agg[k] / nw:.3f}")
        if not [k for k in agg if not k.startswith("channel:")]:
            out.append(f"| {name} | every detector | 0.0% | <= 5% |")
        out.append(f"| {name} | *any negative-leaning (channel)* | "
                   f"{pct(agg.get('channel:' + name, 0), nw)} | not a per-detector target |")

    def voice_fp(th: dict[str, float] | None) -> tuple[dict[str, int], int, int]:
        vagg: dict[str, int] = defaultdict(int)
        n = 0
        any_utt = 0
        for s in range(S):
            call = make_call(120, seed=30_000 + s)
            n += len(call.utterances)
            evs = E.detect_voice_events(call.voice, call.utterances, thresholds=th)
            for e in evs:
                vagg[e.kind] += 1
            any_utt += len({e.details["utt_index"] for e in evs})
        return vagg, n, any_utt

    vagg, n, any_utt = voice_fp(None)
    spec_agg, _, spec_any = voice_fp(E.SPEC_VOICE)
    for k in VOICE_KINDS:
        out.append(f"| voice | {k} | {pct(vagg.get(k, 0), n)} (SPEC cut-off: "
                   f"{pct(spec_agg.get(k, 0), n)}) | <= 5% |")
        if vagg.get(k, 0) / n > FP_MAX:
            fail.append(f"voice {k} FP {vagg.get(k, 0) / n:.3f}")
    out.append(f"| voice | *any (channel)* | {pct(any_utt, n)} (SPEC: {pct(spec_any, n)}) "
               "| not a per-detector target |")

    # latency on raw seconds, for the record
    raw_hits = raw_n = 0
    for s in range(S):
        call = make_call(120, seed=30_000 + s)
        for spk in ("S1", "S2"):
            pairs = [(u, v) for u, v in zip(call.utterances, call.voice, strict=True)
                     if u.speaker == spk]
            lat = [v.latency_s for _, v in pairs]
            z = robust_z(lat, [u.start for u, _ in pairs], min_n=MIN_BASELINE_N_UTT)
            raw_hits += int(np.sum(np.nan_to_num(z, nan=-9) >= 2.0))
            raw_n += len(pairs)
    out.append(f"| voice | latency_up on raw seconds, z >= 2 (not used) | "
               f"{pct(raw_hits, raw_n)} | <= 5% |")

    # ------------------------------------------------ heavier tailed noise (2026-11-27)
    out += ["", "## Face detectors on heavier tailed noise", "",
            ("Noise models: `ar1` is the model above (Gaussian AR(1), phi 0.5). `heavy` is AR(1) "
             "with phi 0.85 and Student t (3 df) innovations, scaled to the same robust SD. "
             "`heavy_bursts` adds about 3 brief non-event movements per minute per AU, 3 to 15 "
             "SD (a stress case, not a target). Detector `old` is the face detector before "
             "2026-11-27 (`guard=False`); `new` has the per-AU guard. Recall uses the same "
             f"injection plans as above ({S} series x 300 s); false positives are the worst "
             f"single detector and the whole face channel, share of 6 s windows ({S} x 600 s)."),
            "", "| noise | fps | detector | recall | worst detector FP | face channel FP | target |",
            "|---|---|---|---|---|---|---|"]
    for noise, fps in (("ar1", 25), ("heavy", 25), ("heavy", 30), ("heavy_bursts", 25)):
        for label, guard in (("old", False), ("new", True)):
            prng = np.random.default_rng(7_000)
            h_all = t_all = 0
            for s in range(S):
                fs, tr = make_face_series(300, fps, random_face_plan(300, prng), 60_000 + s,
                                          noise=noise)
                h, n, _ = match_recall(tr, E.detect_face_events([fs], {"S2": 0}, guard=guard))
                h_all, t_all = h_all + h, t_all + n
            agg: dict[str, int] = defaultdict(int)
            nw = 0
            for s in range(S):
                fs, _ = make_face_series(600, fps, [], 70_000 + s, noise=noise)
                c, n = window_fp_counts(E.detect_face_events([fs], {"S2": 0}, guard=guard), 600)
                nw += n
                for k, v in c.items():
                    agg[k] += v
            worst = max(((v, k) for k, v in agg.items() if not k.startswith("channel:")),
                        default=(0, "none"))
            target = ""
            if noise == "heavy" and fps == 25 and guard:
                target = "recall >= 90%, FP <= 5%"
                if h_all / t_all < HEAVY_RECALL_MIN:
                    fail.append(f"heavy recall {h_all / t_all:.3f}")
                if worst[0] / nw > FP_MAX:
                    fail.append(f"heavy {worst[1]} FP {worst[0] / nw:.3f}")
            out.append(f"| {noise} | {fps} | {label} | {pct(h_all, t_all)} | "
                       f"{pct(worst[0], nw)} ({worst[1]}) | "
                       f"{pct(agg.get('channel:face', 0), nw)} | {target} |")

    # ------------------------------------------------ fusion end to end
    out += ["", "## Fusion, end to end", "",
            ("Two-person call, 120 utterances. Every 6th counterpart utterance is either a "
            "constructed mismatch (agreement phrase, brief brow lowering inside the utterance, "
            "long pause before it) or a consistent positive (agreement phrase, lip corners up "
            "with cheek raise, nothing else). Detectors run on the noisy series; fusion sees "
            "only their events."), "",
            ("| input | mismatches flagged | confidence of those | consistent positives "
            "flagged | other utterances flagged | controls drawn / flagged |"),
            "|---|---|---|---|---|---|"]
    logging.getLogger("sixthai.fusion").setLevel(logging.ERROR)  # shortfall is counted below
    for audio in (False, True):
        mh = mt = ch = ct = other = 0
        confs: dict[str, int] = defaultdict(int)
        n_fl = n_ctl = 0
        ctl_ok = True
        for s in range(S):
            sc = make_fusion_scenario(seed=40_000 + s)
            evs = E.detect_voice_events(sc.voice, sc.utterances)
            if not audio:
                evs += E.detect_face_events(sc.faces, sc.speaker_face_map)
                evs += E.detect_body_events(sc.bodies, sc.speaker_face_map)
            ms = find_moments(sc.utterances, sc.sentiments, evs, [] if audio else sc.faces,
                              not audio, seed=s, counterpart={"S2"},
                              speaker_face_map=sc.speaker_face_map)
            fl = [m for m in ms if m.kind == "flagged"]
            ctl = [m for m in ms if m.kind == "control"]
            n_fl, n_ctl = n_fl + len(fl), n_ctl + len(ctl)
            pos = {i for i, v in sc.sentiments.items() if v["is_agreement_phrase"]
                   or v["text_sentiment"] >= 0.3}
            ctl_ok &= all(m.utt_index in pos for m in ctl) and len(ctl) <= len(fl)
            got = {m.utt_index: m for m in fl}
            for i in sc.mismatch:
                mt += 1
                if i in got:
                    mh += 1
                    confs[got[i].confidence] += 1
            ct += len(sc.consistent)
            ch += len(set(got) & set(sc.consistent))
            other += len(set(got) - set(sc.mismatch) - set(sc.consistent))
        label = "audio only" if audio else "video"
        conf_s = ", ".join(f"{k} {v}" for k, v in sorted(confs.items()))
        out.append(f"| {label} | {mh}/{mt} ({pct(mh, mt)}) | {conf_s} | {ch}/{ct} "
                   f"({pct(ch, ct)}) | {other} | {n_ctl}/{n_fl}"
                   f"{'' if ctl_ok else ' (NON-AGREEING CONTROL)'} |")
        if mh / mt < RECALL_MIN:
            fail.append(f"fusion {label} mismatch recall {mh / mt:.3f}")
        if not ctl_ok:
            fail.append(f"fusion {label} drew a control from non-agreeing words")
        if not audio and ch / ct > FP_MAX:
            fail.append(f"fusion video consistent flagged {ch / ct:.3f}")

    print(f"# Synthetic eval run {dt.date.today().isoformat()}, {S} seeds\n")
    print("\n".join(out))
    print("\n## Result\n")
    print("All targets met." if not fail else "FAILED: " + "; ".join(fail))
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
