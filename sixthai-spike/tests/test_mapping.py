import numpy as np

from sixthai.mapping import correlate, map_speakers_to_faces, voice_activity
from sixthai.types import AU_KEYS, FaceSeries, Utterance


def _face(fid, jaw, fps=25.0):
    n = len(jaw)
    au = {k: np.zeros(n) for k in AU_KEYS}
    au["jaw_open"] = jaw
    z = np.zeros(n)
    return FaceSeries(fid, np.arange(n) / fps, fps, au, z + 100, z + 1, z, z, z)


def _talking(t, spans, rng):
    jaw = np.full(len(t), 0.05)
    for s, e in spans:
        m = (t >= s) & (t <= e)
        jaw[m] = 0.3 + 0.3 * np.abs(np.sin(t[m] * 12)) + rng.normal(0, 0.02, m.sum())
    return jaw


def test_mapping_two_speakers():
    rng = np.random.default_rng(0)
    t = np.arange(0, 40, 1 / 25)
    a, b = [(2, 8), (20, 28)], [(10, 18), (30, 38)]
    faces = [_face(0, _talking(t, a, rng)), _face(1, _talking(t, b, rng))]
    utts = [Utterance(i, "S1", s, e, "x") for i, (s, e) in enumerate(a)]
    utts += [Utterance(10 + i, "S2", s, e, "y") for i, (s, e) in enumerate(b)]
    m = map_speakers_to_faces(faces, utts)
    assert m["S1"][0] == 0 and m["S2"][0] == 1
    assert m["S1"][1] > 0.3 and m["S2"][1] > 0.3


def test_mapping_swapped_ids_and_nan_face():
    rng = np.random.default_rng(1)
    t = np.arange(0, 20, 1 / 25)
    jaw = _talking(t, [(2, 8), (12, 18)], rng)
    absent = np.full(len(t), np.nan)
    m = map_speakers_to_faces([_face(7, absent), _face(3, jaw)],
                              [Utterance(0, "S1", 2, 8, "a"), Utterance(1, "S1", 12, 18, "b")])
    assert m["S1"][0] == 3


def test_no_signal_gives_low_confidence():
    t = np.arange(0, 20, 1 / 25)
    flat = np.full(len(t), 0.1)
    m = map_speakers_to_faces([_face(0, flat), _face(1, flat)], [Utterance(0, "S1", 2, 8, "a")])
    assert "S1" not in m          # no signal: left unmapped, not guessed


def test_empty_inputs_and_helpers():
    assert map_speakers_to_faces([], []) == {}
    assert correlate(np.array([1.0, 2.0]), np.array([1.0, 2.0])) == 0.0
    va = voice_activity([Utterance(0, "S1", 1, 2, "a")], "S1", np.array([0.0, 1.5, 3.0]))
    assert list(va) == [0.0, 1.0, 0.0]


def test_one_face_two_speakers_maps_at_most_one():
    rng = np.random.default_rng(2)
    t = np.arange(0, 40, 1 / 25)
    a, b = [(2, 8), (20, 28)], [(10, 18), (30, 38)]
    utts = [Utterance(i, "S1", s, e, "x") for i, (s, e) in enumerate(a)]
    utts += [Utterance(10 + i, "S2", s, e, "y") for i, (s, e) in enumerate(b)]
    m = map_speakers_to_faces([_face(4, _talking(t, b, rng))], utts)
    assert m == {"S2": (4, m["S2"][1])}
    assert m["S2"][1] > 0.3


def test_one_to_one_even_when_one_face_wins_twice():
    """Face 0 moves its jaw for everyone (a lip-syncing thumbnail, say), face 1 only for S2.
    Picking the best face per speaker would give face 0 to both speakers."""
    rng = np.random.default_rng(3)
    t = np.arange(0, 40, 1 / 25)
    a, b = [(2, 8), (20, 28)], [(10, 18), (30, 38)]
    utts = [Utterance(i, "S1", s, e, "x") for i, (s, e) in enumerate(a)]
    utts += [Utterance(10 + i, "S2", s, e, "y") for i, (s, e) in enumerate(b)]
    both = _talking(t, a + b, rng)
    m = map_speakers_to_faces([_face(0, both), _face(1, _talking(t, b, rng))], utts)
    fids = [v[0] for v in m.values()]
    assert len(fids) == len(set(fids))


def test_weak_correlation_left_unmapped():
    rng = np.random.default_rng(4)
    t = np.arange(0, 40, 1 / 25)
    noise = 0.2 + rng.normal(0, 0.05, len(t))
    m = map_speakers_to_faces([_face(0, noise)], [Utterance(0, "S1", 2, 8, "a"),
                                                  Utterance(1, "S1", 20, 28, "b")])
    assert m == {}
