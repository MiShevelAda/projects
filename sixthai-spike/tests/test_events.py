"""Detector tests on synthetic data. Targets: recall >= 95% on injected events, false positive
rate <= 5% per detector on noise-only data. docs/EVAL.md has the larger run."""
import itertools

import numpy as np
import pytest

from sixthai.events import (
    SPEC_VOICE,
    detect_body_events,
    detect_face_events,
    detect_voice_events,
)
from sixthai.synth import (
    BodyInjection,
    FaceInjection,
    VoiceInjection,
    make_body_series,
    make_call,
    make_face_series,
    match_recall,
    random_body_plan,
    random_face_plan,
    random_voice_plan,
    window_fp_counts,
)

RECALL_MIN = 0.95
FP_MAX = 0.05
MAP = {"S2": 0}


# ---------------------------------------------------------------- targets
@pytest.mark.parametrize("fps", [25.0, 30.0])
def test_face_recall(fps):
    rng = np.random.default_rng(10)
    hits = total = 0
    for seed in range(6):
        fs, truth = make_face_series(300, fps, random_face_plan(300, rng), seed)
        h, n, _ = match_recall(truth, detect_face_events([fs], MAP))
        hits, total = hits + h, total + n
    assert total > 50
    assert hits / total >= RECALL_MIN


def test_face_false_positive_rate_per_detector():
    counts: dict[str, int] = {}
    windows = 0
    for seed in range(6):
        fs, _ = make_face_series(600, 25, [], 500 + seed)
        c, n = window_fp_counts(detect_face_events([fs], MAP), 600)
        windows += n
        for k, v in c.items():
            counts[k] = counts.get(k, 0) + v
    per_detector = {k: v / windows for k, v in counts.items() if not k.startswith("channel:")}
    assert per_detector, "noise produced no events at all; the test would be vacuous"
    assert max(per_detector.values()) <= FP_MAX, per_detector


def test_body_recall():
    rng = np.random.default_rng(11)
    hits = total = 0
    for seed in range(8):
        bs, truth = make_body_series(300, 25, random_body_plan(300, rng), seed)
        h, n, _ = match_recall(truth, detect_body_events([bs], MAP))
        hits, total = hits + h, total + n
    assert total > 50
    assert hits / total >= RECALL_MIN


def test_body_false_positive_rate_per_detector():
    counts: dict[str, int] = {}
    windows = 0
    for seed in range(6):
        bs, _ = make_body_series(600, 25, [], 700 + seed)
        c, n = window_fp_counts(detect_body_events([bs], MAP), 600)
        windows += n
        for k, v in c.items():
            counts[k] = counts.get(k, 0) + v
    assert all(v / windows <= FP_MAX for v in counts.values()), counts


def test_voice_recall():
    rng = np.random.default_rng(12)
    hits = total = 0
    for seed in range(8):
        call = make_call(80, injections=random_voice_plan(40, rng), seed=seed)
        h, n, _ = match_recall(call.truth, detect_voice_events(call.voice, call.utterances))
        hits, total = hits + h, total + n
    assert total > 50
    assert hits / total >= RECALL_MIN


def _voice_fp(thresholds=None) -> dict[str, float]:
    counts: dict[str, int] = {}
    n_utt = 0
    for seed in range(15):
        call = make_call(120, seed=900 + seed)
        n_utt += len(call.utterances)
        for e in detect_voice_events(call.voice, call.utterances, thresholds=thresholds):
            counts[e.kind] = counts.get(e.kind, 0) + 1
    return {k: v / n_utt for k, v in counts.items()}


def test_voice_false_positive_rate_per_detector():
    rates = _voice_fp()
    assert rates and max(rates.values()) <= FP_MAX, rates


def test_spec_voice_thresholds_documented_as_failing():
    """Guards the claim in docs/EVAL.md: the SPEC -1.5 cut-offs exceed 5% on noise."""
    rates = _voice_fp(SPEC_VOICE)
    assert rates["pitch_down"] > FP_MAX and rates["rate_down"] > FP_MAX


# ---------------------------------------------------------------- face specifics
def _one(inj, **kw):
    fs, truth = make_face_series(120, 25, [inj], seed=3, dropout_rate_per_min=0, **kw)
    return fs, truth, detect_face_events([fs], MAP)


def test_example_au4_spike_at_42s():
    _, _, ev = _one(FaceInjection("AU4", 42.0, 0.12, 8.0))
    hit = [e for e in ev if e.kind == "AU4_micro" and abs(e.start - 42.0) < 0.2]
    assert hit and hit[0].negative_leaning and hit[0].weight == 1.0
    assert hit[0].end - hit[0].start <= 0.5


def test_au12_without_au6_is_weak_negative():
    _, _, ev = _one(FaceInjection("AU12", 50.0, 0.3, 9.0, "micro", with_au6=False))
    e = [x for x in ev if x.details["au"] == "AU12" and abs(x.start - 50) < 0.5]
    assert e and e[0].kind == "AU12_no_AU6_micro" and e[0].negative_leaning
    assert e[0].weight == 0.5


def test_au12_with_au6_is_not_negative():
    _, _, ev = _one(FaceInjection("AU12", 50.0, 0.3, 9.0, "micro", with_au6=True))
    e = [x for x in ev if x.details["au"] == "AU12" and abs(x.start - 50) < 0.5]
    assert e and e[0].kind == "AU12_micro" and not e[0].negative_leaning


def test_raise_longer_than_half_second_is_not_micro():
    _, _, ev = _one(FaceInjection("AU15", 60.0, 1.2, 10.0))
    assert not [e for e in ev if e.kind == "AU15_micro" and 59 < e.start < 62]


def test_macro_shift_and_no_micro_fragments_inside_it():
    _, _, ev = _one(FaceInjection("AU23_24", 60.0, 6.0, 4.0, "macro"))
    shifts = [e for e in ev if e.kind == "AU23_24_shift"]
    assert len(shifts) == 1 and shifts[0].end - shifts[0].start >= 1.5
    assert not [e for e in ev if e.kind == "AU23_24_micro" and 60 < e.start < 66]


def test_single_frame_spike_rejected():
    fs, _ = make_face_series(120, 25, [], seed=4, dropout_rate_per_min=0)
    fs.au["AU9"][1500] += 0.5
    assert not [e for e in detect_face_events([fs], MAP) if e.kind == "AU9_micro"
                and abs(e.start - 60.0) < 0.2]


def test_spike_next_to_dropout_is_not_counted():
    fs, _ = make_face_series(120, 25, [FaceInjection("AU4", 60.0, 0.2, 10.0)], seed=5,
                             dropout_rate_per_min=0)
    for k in fs.au:
        fs.au[k][1505:1530] = np.nan       # face lost right after the rise
    fs.box_h[1505:1530] = np.nan
    assert not [e for e in detect_face_events([fs], MAP) if e.kind == "AU4_micro"
                and abs(e.start - 60.0) < 0.3]


def test_small_face_ignored():
    _, _, ev = _one(FaceInjection("AU4", 42.0, 0.2, 10.0), box_h=60.0)
    assert ev == []


def test_no_face_and_tiny_series():
    fs, _ = make_face_series(30, 25, [], seed=6)
    for k in fs.au:
        fs.au[k][:] = np.nan
    fs.box_h[:] = np.nan
    assert detect_face_events([fs], MAP) == []
    short, _ = make_face_series(0.5, 25, [], seed=7)
    assert detect_face_events([short], MAP) == []
    assert detect_face_events([], MAP) == []


def test_unmapped_face_gets_its_own_label():
    fs, _ = make_face_series(120, 25, [FaceInjection("AU4", 42.0, 0.2, 10.0)], seed=3,
                             face_id=7, dropout_rate_per_min=0)
    labels = {e.speaker for e in detect_face_events([fs], MAP)}
    assert labels == {"face7"}


# ---------------------------------------------------------------- body specifics
def test_body_example_events():
    inj = [BodyInjection("lean_back", 30, 4, 5), BodyInjection("nod_bout", 60, 3, 10, 4),
           BodyInjection("freeze", 90, 2.5), BodyInjection("self_touch", 120, 1.5)]
    bs, truth = make_body_series(180, 25, inj, seed=8)
    ev = detect_body_events([bs], MAP)
    hits, total, missed = match_recall(truth, ev)
    assert hits == total, missed
    assert all(e.negative_leaning and e.channel == "body" for e in ev)


def test_nodding_lost_track_is_not_a_stop():
    bs, _ = make_body_series(120, 25, [BodyInjection("nod_bout", 60, 3, 10, 4)], seed=9)
    bs.head_pitch[(bs.t > 63.2) & (bs.t < 70)] = np.nan
    assert not [e for e in detect_body_events([bs], MAP) if e.kind == "nodding_stop"]


def test_single_nod_is_not_a_bout():
    bs, _ = make_body_series(120, 25, [BodyInjection("nod_bout", 60, 0.8, 10, 1)], seed=9)
    assert not [e for e in detect_body_events([bs], MAP) if e.kind == "nodding_stop"]


# ---------------------------------------------------------------- voice specifics
def test_voice_per_speaker_baseline():
    """S1 speaks much lower than S2. Pooled, every S1 utterance would be 'pitch_down'."""
    call = make_call(80, seed=13)
    ev = detect_voice_events(call.voice, call.utterances)
    pitch = [e for e in ev if e.kind.startswith("pitch")]
    assert len(pitch) < 0.1 * len(call.utterances)


def test_voice_one_speaker_and_missing_values():
    call = make_call(30, speakers=("S1",), seed=14)
    assert all(v.latency_s is None for v in call.voice)
    for v in call.voice[:10]:
        v.pitch_mean = None
    ev = detect_voice_events(call.voice, call.utterances)
    assert not [e for e in ev if e.kind == "latency_up"]


def test_voice_too_few_utterances_only_counts_filled_pauses():
    call = make_call(6, seed=15)       # three per speaker: no trusted baseline
    call.voice[1].filled_pauses = 3
    call.voice[1].pitch_mean = 20.0
    kinds = {e.kind for e in detect_voice_events(call.voice, call.utterances)}
    assert kinds == {"filled_pauses"}


def test_voice_rate_ignored_on_short_utterance():
    call = make_call(60, injections=[VoiceInjection(5, "rate_down", 8.0)], seed=16)
    u = call.utterances[call.truth[0].details["utt_index"]]
    u.end = u.start + 0.6
    assert not [e for e in detect_voice_events(call.voice, call.utterances)
                if e.kind == "rate_down" and e.details["utt_index"] == u.index]


def test_voice_empty_inputs():
    assert detect_voice_events([], []) == []


# ---------------------------------------------------------------- voice spread floors (review)
def _flat_call(n_per_spk, s2_pitch, s2_lat=None):
    """Two speakers alternating. S2's pitch (and latency) values are given per utterance."""
    from sixthai.types import Utterance, VoiceFeat, Word

    utts, voice = [], []
    t = 0.0
    for i in range(2 * n_per_spk):
        spk = "S1" if i % 2 == 0 else "S2"
        k = i // 2
        words = [Word("ok", t + 0.3 * j, t + 0.3 * j + 0.2) for j in range(6)]
        utts.append(Utterance(i, spk, t, t + 2.0, "ok " * 6, words))
        pitch = s2_pitch[k] if spk == "S2" else 120.0 + (k % 3)
        lat = (s2_lat[k] if s2_lat is not None else 0.4) if spk == "S2" else 0.4 + 0.05 * (k % 3)
        voice.append(VoiceFeat(i, pitch, 10.0, 65.0, 3.0, lat if i > 0 else None, 0))
        t += 2.5
    return utts, voice


def test_voice_pitch_tiny_wobble_on_flat_speaker_is_not_an_event():
    for flat in ([200.0] * 7 + [200.4], [200.0] * 11 + [200.4]):
        utts, voice = _flat_call(len(flat), flat)
        assert not [e for e in detect_voice_events(voice, utts) if e.kind.startswith("pitch")
                    and e.speaker == "S2"]


def test_voice_near_zero_latency_spread_does_not_explode():
    lat = [0.0] * 11 + [0.3]
    utts, voice = _flat_call(12, [200.0 + (k % 3) for k in range(12)], lat)
    lat_ev = [e for e in detect_voice_events(voice, utts) if e.kind == "latency_up"]
    assert all(abs(e.peak_z) < 20 for e in lat_ev), [e.peak_z for e in lat_ev]


def test_voice_needs_ten_utterances_per_speaker():
    from sixthai.baseline import MIN_BASELINE_N_UTT

    assert MIN_BASELINE_N_UTT == 10
    utts, voice = _flat_call(8, [200.0 + 4 * (k % 3) for k in range(7)] + [120.0])
    assert not [e for e in detect_voice_events(voice, utts) if e.kind.startswith("pitch")]


def test_body_events_need_visible_shoulders():
    inj = [BodyInjection("nod_bout", 60, 3, 10, 4), BodyInjection("freeze", 90, 2.5)]
    bs, truth = make_body_series(150, 25, inj, seed=8)
    assert match_recall(truth, detect_body_events([bs], MAP))[0] == 2
    bs.torso_size[(bs.t > 55) & (bs.t < 100)] = np.nan      # head-and-shoulders crop
    ev = detect_body_events([bs], MAP)
    assert not [e for e in ev if 55 < e.start < 100], ev


# ---------------------------------------------------------------- real clip calibration 2026-11-27
HEAVY_RECALL_MIN = 0.90


def test_helper_keys_never_make_events():
    fs, _ = make_face_series(120, 25, [], seed=3, dropout_rate_per_min=0)
    for k in ("box_cx", "box_cy", "jaw_open", "eye_h"):
        x = np.full(fs.t.size, 0.3)
        x[1500:1505] = 0.9                       # a clean 0.2 s spike
        fs.au[k] = x
    kinds = {e.details["au"] for e in detect_face_events([fs], MAP, guard=False)}
    assert not kinds & {"box_cx", "box_cy", "jaw_open", "eye_h"}


def test_micro_threshold_is_spec_value_on_gaussian_and_short_series():
    from sixthai.events import MICRO_Z, micro_threshold

    rng = np.random.default_rng(0)
    assert micro_threshold(rng.normal(size=20_000)) == pytest.approx(MICRO_Z, abs=0.25)
    assert micro_threshold(rng.standard_t(2, size=500) * 10) == MICRO_Z   # too short to judge
    assert micro_threshold(rng.standard_t(2, size=20_000)) > MICRO_Z + 1


def test_refractory_and_budget_keep_the_strongest():
    from sixthai.events import MAX_PER_MIN

    # 12 brief raises of AU4 in 60 s, two of them 0.5 s apart.
    inj = [FaceInjection("AU4", 5.0 + 4.5 * k, 0.2, 8.0 + 0.1 * k) for k in range(12)]
    inj.append(FaceInjection("AU4", 5.0 + 4.5 * 11 + 0.7, 0.2, 12.0))
    fs, _ = make_face_series(60, 25, inj, seed=21, dropout_rate_per_min=0)
    off = [e for e in detect_face_events([fs], MAP, guard=False) if e.kind == "AU4_micro"]
    on = [e for e in detect_face_events([fs], MAP) if e.kind == "AU4_micro"]
    assert len(off) >= 12
    assert len(on) == round(MAX_PER_MIN)
    assert max(e.peak_z for e in on) == pytest.approx(max(e.peak_z for e in off))
    on.sort(key=lambda e: e.start)
    assert all(b.start - a.end >= 1.0 for a, b in itertools.pairwise(on))


def test_speech_guard_blocks_mouth_cues_only_while_talking():
    inj = [FaceInjection("AU15", 30.0, 0.2, 10.0), FaceInjection("AU4", 32.0, 0.2, 10.0),
           FaceInjection("AU15", 80.0, 0.2, 10.0)]
    fs, _ = make_face_series(120, 25, inj, seed=22, dropout_rate_per_min=0)
    rng = np.random.default_rng(1)
    jaw = np.full(fs.t.size, 0.05) + rng.normal(0, 0.005, fs.t.size)
    talk = (fs.t > 20) & (fs.t < 40)
    jaw[talk] += 0.15 * (1 + np.sin(2 * np.pi * 4 * fs.t[talk]))   # 4 Hz articulation
    fs.au["jaw_open"] = jaw
    ev = detect_face_events([fs], MAP)
    au15 = [e for e in ev if e.kind == "AU15_micro"]
    assert [round(e.start) for e in au15] == [80]          # the one while talking is dropped
    assert [e for e in ev if e.kind == "AU4_micro" and abs(e.start - 32) < 0.5]
    assert len([e for e in detect_face_events([fs], MAP, speech_guard=False)
                if e.kind == "AU15_micro"]) == 2
    # The transcript can mark talking too, even without jaw data.
    from sixthai.types import Utterance

    del fs.au["jaw_open"]
    utt = [Utterance(0, "S2", 78.0, 82.0, "yes that works")]
    assert [round(e.start) for e in detect_face_events([fs], MAP, utterances=utt)
            if e.kind == "AU15_micro"] == [30]


def test_face_recall_and_fp_on_heavy_tailed_noise():
    """The harder noise model (Student t, phi 0.85). Targets from DECISIONS.md 2026-11-27."""
    rng = np.random.default_rng(10)
    hits = total = 0
    for seed in range(8):
        fs, truth = make_face_series(300, 25, random_face_plan(300, rng), 300 + seed,
                                     noise="heavy")
        h, n, _ = match_recall(truth, detect_face_events([fs], MAP))
        hits, total = hits + h, total + n
    assert hits / total >= HEAVY_RECALL_MIN
    counts: dict[str, int] = {}
    windows = 0
    for seed in range(8):
        fs, _ = make_face_series(600, 25, [], 800 + seed, noise="heavy")
        c, n = window_fp_counts(detect_face_events([fs], MAP), 600)
        windows += n
        for k, v in c.items():
            counts[k] = counts.get(k, 0) + v
    per = {k: v / windows for k, v in counts.items() if not k.startswith("channel:")}
    assert max(per.values()) <= FP_MAX, per


def test_old_detector_fails_on_heavy_tailed_noise():
    """Guards the claim in docs/EVAL.md that the old detector's FP explodes on this model."""
    fs, _ = make_face_series(600, 25, [], 800, noise="heavy")
    c, n = window_fp_counts(detect_face_events([fs], MAP, guard=False), 600)
    assert c["channel:face"] / n > 0.5


def test_divergence_fraction():
    from sixthai.events import face_divergence_fraction
    from sixthai.types import Event

    ev = [Event("face", "AU4_micro", 1.0, 1.2, 5, "S2", True),
          Event("face", "AU7_micro", 6.0, 6.2, 5, "S2", False),
          Event("face", "AU15_micro", 21.0, 21.2, 5, "S1", True)]
    assert face_divergence_fraction(ev, "S2", 20.0) == 0.25
    assert face_divergence_fraction(ev, "S2", 22.4) == 0.25      # 2.4 s tail is not a window
    assert face_divergence_fraction(ev, "S2", 22.5) == 0.2
    assert face_divergence_fraction([], "S2", 2.0) is None
