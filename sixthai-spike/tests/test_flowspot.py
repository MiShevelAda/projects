"""Optical-flow spotter on generated frames and generated motion series. No real footage.

Movement only: these tests check that a region that moved is found where and when it moved,
in the right direction. Nothing here says what a movement means.
"""
import pickle

import numpy as np
import pytest

from sixthai import flowspot as F
from sixthai.face import FLOW_LANDMARKS
from sixthai.synth import (
    shift_region,
    similarity_warp,
    template_landmarks,
    texture_image,
)
from sixthai.types import AU_KEYS, FaceSeries

IOD = 100.0
CX, CY = 240.0, 190.0


def face_from(lms: np.ndarray, fps: float = 25.0, jaw: np.ndarray | None = None,
              blink: np.ndarray | None = None, box_h: float = 250.0) -> FaceSeries:
    n = lms.shape[0]
    t = np.arange(n) / fps
    au = {k: np.zeros(n) for k in AU_KEYS}
    au["eye_h"] = np.zeros(n)
    au["eye_v"] = np.zeros(n)
    if blink is not None:
        au["eye_v"][blink] = np.nan
    au["jaw_open"] = np.zeros(n) if jaw is None else jaw
    z = np.zeros(n)
    return FaceSeries(0, t, fps, au, np.full(n, box_h), z + 1, z, z, z, lms.astype(np.float32))


def flow_series(n: int = 1500, fps: float = 25.0, sd: float = 0.0004, seed: int = 0
                ) -> F.FlowSeries:
    """Per-frame region motion of white noise around zero (IOD), no head motion."""
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fps
    roi = {r: rng.normal(0, sd, (n, 2)) for r in F.ROIS}
    return F.FlowSeries(0, t, fps, roi, np.full(n, 0.001), np.full(n, 0.001),
                        np.full(n, IOD))


def add_bump(fl: F.FlowSeries, roi: str, f0: int, nf: int, dx: float, dy: float) -> None:
    """Displace `roi` by (dx, dy) IOD for frames f0 .. f0 + nf - 1, then back."""
    fl.roi[roi][f0] += (dx, dy)
    fl.roi[roi][f0 + nf] -= (dx, dy)


def detect(fl, face=None, **kw):
    face = face or face_from(np.zeros((fl.t.size, len(FLOW_LANDMARKS), 2)), fl.fps)
    return F.detect_flow_events([fl], [face], {"S2": 0}, **kw)


# ---------------------------------------------------------------- stabilisation
def test_similarity_fit_recovers_known_motion():
    rng = np.random.default_rng(3)
    xy = rng.uniform(-100, 100, (8, 2))
    params = np.array([0.01, -0.02, 1.5, -0.7])
    p, res = F.fit_similarity(xy, F.predict_similarity(params, xy))
    assert np.allclose(p, params, atol=1e-9) and res.max() < 1e-9


def test_rigid_fit_drops_one_moving_patch():
    rng = np.random.default_rng(4)
    xy = rng.uniform(-100, 100, (8, 2))
    params = np.array([0.0, 0.0, 2.0, 1.0])
    uv = F.predict_similarity(params, xy)
    uv[0] += (3.0, -3.0)           # one patch moves on its own
    for model in ("affine", "similarity"):
        m, resid = F.robust_rigid_fit(xy, uv, unit=64.0, model=model)
        pred = xy @ m[:, :2].T + m[:, 2]
        assert np.allclose(pred, F.predict_similarity(params, xy), atol=1e-6), model
        assert resid < 1e-6


@pytest.mark.parametrize("dx,dy,scale,rot", [(3, -2, 1.0, 0.0), (0, 0, 1.0, 1.5),
                                             (0, 0, 1.02, 0.0), (2, 1, 1.01, 1.0)])
def test_head_motion_is_removed_from_every_region(dx, dy, scale, rot):
    img = texture_image(480, 480, np.random.default_rng(0))
    lm = template_landmarks(CX, CY, IOD)
    f1, lm1 = similarity_warp(img, lm, (CX, CY), dx, dy, scale, rot)
    rois, head, _resid, iod = F.pair_motion(img, f1, lm, lm1, F._flow_engine("dis"))
    assert head > 0.005                       # the head did move
    assert abs(iod - IOD) < 1.0
    for name, v in rois.items():
        assert np.hypot(*v) < 0.003, (name, v)   # under 0.3 px left at IOD 100


def test_local_brow_shift_shows_in_that_region_only():
    img = texture_image(480, 480, np.random.default_rng(1))
    lm = template_landmarks(CX, CY, IOD)
    c = F._pts(lm, F.ROI_POINTS["brow_r"][0]).mean(0)
    f1 = shift_region(img, (float(c[0]), float(c[1])), 0.35 * IOD, 0.0, 2.0)
    rois, *_ = F.pair_motion(img, f1, lm, lm, F._flow_engine("dis"))
    dxr, dyr = rois["brow_r"]
    assert dyr > 0.012 and abs(dxr) < 0.004            # about 2 px down at IOD 100
    for name in ("brow_l", "nose", "mouth_l", "mouth_r", "chin", "eyelid_l"):
        assert np.hypot(*rois[name]) < 0.004, name


def test_regions_sit_in_face_order():
    lm = template_landmarks(CX, CY, IOD)
    b = F.roi_boxes(lm, IOD)
    cy = {k: (v[1] + v[3]) / 2 for k, v in b.items()}
    cx = {k: (v[0] + v[2]) / 2 for k, v in b.items()}
    assert cy["brow_l"] < cy["eyelid_l"] < cy["nose"] < cy["mouth_l"] < cy["chin"]
    assert cx["brow_r"] < CX < cx["brow_l"] and cx["mouth_r"] < CX < cx["mouth_l"]
    for k, (x0, y0, x1, y1) in b.items():
        assert x1 > x0 and y1 > y0, k


def test_roll_turns_motion_into_the_face_frame():
    """A face rolled 20 degrees whose brow moves down its own axis reads as 'down'."""
    img = texture_image(480, 480, np.random.default_rng(2))
    lm = template_landmarks(CX, CY, IOD, roll_deg=20.0)
    iod, roll = F.iod_and_roll(lm)
    assert abs(np.degrees(roll) - 20.0) < 0.5
    c = F._pts(lm, F.ROI_POINTS["brow_l"][0]).mean(0)
    f1 = shift_region(img, (float(c[0]), float(c[1])), 0.35 * iod,
                      -np.sin(roll) * 2.0, np.cos(roll) * 2.0)
    rois, *_ = F.pair_motion(img, f1, lm, lm, F._flow_engine("dis"))
    dx, dy = rois["brow_l"]
    assert dy > 0.012 and abs(dx) < 0.3 * dy


# ---------------------------------------------------------------- frames to events
def test_end_to_end_brief_brow_lowering_on_generated_frames():
    rng = np.random.default_rng(5)
    base = texture_image(400, 480, rng)
    lm = template_landmarks(CX, 170.0, IOD)
    n = 80
    c = F._pts(lm, F.ROI_POINTS["brow_l"][0]).mean(0)
    frames = []
    for i in range(n):
        f = base if not 40 <= i < 44 else shift_region(base, (float(c[0]), float(c[1])),
                                                       0.35 * IOD, 0.0, 2.0)
        noise = rng.normal(0, 1.0, f.shape)
        frames.append(np.clip(f + noise, 0, 255).astype(np.uint8))
    face = face_from(np.repeat(lm[None], n, 0))
    flows = F.flow_from_frames(frames, [face])
    evs = F.detect_flow_events(flows, [face], {"S2": 0}, guard=False)
    neg = [e for e in evs if e.negative_leaning]
    assert len(neg) == 1, [(e.kind, e.details["roi"], e.start) for e in evs]
    e = neg[0]
    assert e.kind == "flow_brow_micro" and e.details["roi"] == "brow_l"
    assert e.details["direction"] == "down" and e.channel == "face" and e.speaker == "S2"
    assert 40 / 25 - 0.05 <= e.start <= 41 / 25 and e.end <= 45 / 25 + 0.05


def test_face_without_landmarks_is_skipped_and_old_pickles_load():
    lm = np.zeros((10, len(FLOW_LANDMARKS), 2))
    fs = face_from(lm)
    del fs.__dict__["landmarks"]          # a FaceSeries pickled before the field existed
    old = pickle.loads(pickle.dumps(fs))
    assert old.landmarks is None
    assert F.flow_from_frames(iter([]), [old]) == []
    assert F.analyse_flow("does-not-matter.mp4", [old]) == []


# ---------------------------------------------------------------- peak logic
@pytest.mark.parametrize("nf", [2, 5, 10])
def test_brief_bump_is_found_with_its_direction(nf):
    fl = flow_series()
    add_bump(fl, "brow_l", 500, nf, 0.0, 0.02)
    evs = detect(fl, guard=False)
    hits = [e for e in evs if e.details["roi"] == "brow_l" and 19.5 < e.start < 20.5]
    assert len(hits) == 1
    assert hits[0].details["direction"] == "down" and hits[0].negative_leaning


def test_one_frame_bump_long_bump_and_held_step_make_no_event():
    fl = flow_series()
    add_bump(fl, "brow_l", 300, 1, 0.0, 0.03)       # 0.04 s: below 2 frames
    add_bump(fl, "brow_l", 600, 20, 0.0, 0.03)      # 0.8 s: longer than 0.5 s
    fl.roi["brow_l"][900] += (0.0, 0.03)            # moves and stays
    evs = [e for e in detect(fl, guard=False) if e.details["roi"] == "brow_l"]
    assert evs == [], [(e.start, e.end) for e in evs]


@pytest.mark.parametrize("roi,dx,dy,direction,neg", [
    ("brow_l", 0.0, -0.02, "up", False),
    ("brow_l", -0.02, 0.0, "inward", True),      # the person's left brow moves to the middle
    ("brow_r", 0.02, 0.0, "inward", True),
    ("brow_r", -0.02, 0.0, "outward", False),
    ("nose", 0.0, -0.02, "up", True),
    ("nose", 0.0, 0.02, "down", False),
    ("mouth_l", 0.0, 0.02, "down", True),
    ("mouth_r", 0.0, -0.02, "up", False),
    ("eyelid_l", 0.0, 0.02, "down", False),
    ("chin", 0.0, -0.02, "up", False),
])
def test_direction_decides_negative_leaning(roi, dx, dy, direction, neg):
    fl = flow_series()
    add_bump(fl, roi, 500, 5, dx, dy)
    hits = [e for e in detect(fl, guard=False) if e.details["roi"] == roi
            and 19.5 < e.start < 20.5]
    assert len(hits) == 1
    assert hits[0].details["direction"] == direction and hits[0].negative_leaning is neg


def test_mouth_regions_are_silent_while_the_jaw_moves():
    fl = flow_series()
    add_bump(fl, "mouth_l", 500, 5, 0.0, 0.02)
    add_bump(fl, "brow_l", 505, 5, 0.0, 0.02)
    n = fl.t.size
    jaw = 0.2 + 0.1 * np.sin(2 * np.pi * 4 * fl.t)    # talking all the time
    face = face_from(np.zeros((n, len(FLOW_LANDMARKS), 2)), jaw=jaw)
    rois = {e.details["roi"] for e in detect(fl, face, guard=False)
            if 19.5 < e.start < 20.8}
    assert "mouth_l" not in rois and "brow_l" in rois
    rois_off = {e.details["roi"] for e in detect(fl, face, guard=False, speech_guard=False)
                if 19.5 < e.start < 20.8}
    assert "mouth_l" in rois_off


def test_brow_is_silent_at_a_blink_and_everything_while_the_head_moves_fast():
    fl = flow_series()
    add_bump(fl, "brow_l", 500, 3, 0.0, 0.02)
    add_bump(fl, "nose", 800, 3, 0.0, -0.02)
    n = fl.t.size
    blink = np.zeros(n, dtype=bool)
    blink[500:503] = True
    face = face_from(np.zeros((n, len(FLOW_LANDMARKS), 2)), blink=blink)
    fl.head[790:815] = 0.08                       # 2 IOD per second at 25 fps
    evs = detect(fl, face, guard=False)
    assert not [e for e in evs if e.details["roi"] == "brow_l" and 19.5 < e.start < 20.5]
    assert not [e for e in evs if e.details["roi"] == "nose" and 31.5 < e.start < 32.5]


def test_guard_caps_events_per_region_per_minute():
    fl = flow_series(n=25 * 60)
    for k in range(12):                           # 12 bumps in one minute
        add_bump(fl, "brow_l", 50 + 115 * k, 4, 0.0, 0.01 + 0.002 * k)
    raw = [e for e in detect(fl, guard=False) if e.details["roi"] == "brow_l"]
    kept = [e for e in detect(fl) if e.details["roi"] == "brow_l"]
    assert len(raw) >= 10
    assert len(kept) <= 3
    assert min(e.details["amp_iod"] for e in kept) >= sorted(
        e.details["amp_iod"] for e in raw)[-4] - 1e-9     # the strongest are kept


def test_tiny_movement_under_the_amplitude_floor_is_ignored():
    fl = flow_series(sd=0.00002)
    add_bump(fl, "brow_l", 500, 5, 0.0, 0.5 * F.MIN_AMP_IOD)
    assert not [e for e in detect(fl, guard=False) if e.details["roi"] == "brow_l"]


def test_flow_setting(monkeypatch):
    monkeypatch.delenv("FLOW_SPOTTER", raising=False)
    assert not F.flow_enabled()  # off by default until the blind test supports it
    for v in ("0", "false", "OFF", "no", ""):
        monkeypatch.setenv("FLOW_SPOTTER", v)
        assert not F.flow_enabled()
    for v in ("1", "true", "ON", "yes"):
        monkeypatch.setenv("FLOW_SPOTTER", v)
        assert F.flow_enabled()


def test_detected_events_carry_movement_words_only():
    fl = flow_series()
    add_bump(fl, "brow_l", 500, 5, 0.0, 0.02)
    for e in detect(fl, guard=False):
        assert e.kind.startswith("flow_") and e.kind.endswith("_micro")
        assert e.details["direction"] in ("up", "down", "inward", "outward", "sideways")
