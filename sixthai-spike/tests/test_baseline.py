import numpy as np
import pytest

from sixthai.baseline import MAD_SCALE, baseline_mask, median_mad, robust_z


def test_formula_matches_spec():
    x = np.array([1.0, 2.0, 3.0, 4.0, 100.0] * 5)
    med, mad = median_mad(x)
    z = robust_z(x)
    assert z[4] == pytest.approx((100.0 - med) / (MAD_SCALE * mad + 1e-6))
    assert med == 3.0 and mad == 1.0


def test_nan_safe():
    x = np.r_[np.random.default_rng(0).normal(0, 1, 100), [np.nan] * 10]
    z = robust_z(x)
    assert np.isnan(z[-10:]).all()
    assert np.isfinite(z[:100]).all()


def test_all_nan_and_empty():
    assert np.isnan(robust_z(np.full(50, np.nan))).all()
    assert robust_z(np.zeros(0)).size == 0


def test_too_few_samples_gives_nan():
    assert np.isnan(robust_z(np.arange(5.0))).all()
    assert np.isfinite(robust_z(np.arange(5.0), min_n=5)).all()


def test_none_values_accepted():
    z = robust_z([1.0, None, 2.0, 3.0, 4.0, 5.0], min_n=5)
    assert np.isnan(z[1]) and np.isfinite(z[0])


def test_head_skip_only_on_long_calls():
    t = np.linspace(0, 600, 601)
    assert not baseline_mask(t)[:60].any() and baseline_mask(t)[60:].all()
    short = np.linspace(0, 400, 401)
    assert baseline_mask(short).all()
    assert baseline_mask(short, call_duration=900)[60:].all()
    assert not baseline_mask(short, call_duration=900)[:60].any()


def test_head_skip_changes_baseline():
    t = np.arange(0, 600, 0.5)
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, t.size)
    x[t < 60] += 10.0        # a settling-in first minute should not pull the median
    z = robust_z(x, t)
    assert np.median(z[t >= 60]) == pytest.approx(0.0, abs=0.1)
    assert np.median(z[t < 60]) > 5


def test_head_skip_falls_back_when_baseline_too_small():
    t = np.r_[np.linspace(0, 59, 100), [700.0]]   # long call, nearly everything in the head
    z = robust_z(np.r_[np.random.default_rng(2).normal(0, 1, 100), 0.0], t)
    assert np.isfinite(z).all()


def test_constant_signal_and_scale_floor():
    x = np.zeros(100)
    x[50] = 0.01
    assert robust_z(x)[50] > 1000          # SPEC formula: MAD = 0 explodes
    assert robust_z(x, scale_floor=0.005)[50] == pytest.approx(2.0, rel=1e-3)


def test_shape_mismatch_raises():
    with pytest.raises(ValueError):
        robust_z(np.zeros(30), np.zeros(10))


def test_relative_scale_floor():
    x = np.full(20, 200.0)
    x[-1] = 200.4
    z = robust_z(x, rel_floor=0.03)
    assert z[-1] == pytest.approx(0.4 / 6.0, rel=1e-3)
