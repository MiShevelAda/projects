import re

import numpy as np
import pytest

from sixthai.events import detect_body_events, detect_face_events, detect_voice_events
from sixthai.fusion import CUE_TEXT, find_moments
from sixthai.synth import make_face_series, make_fusion_scenario
from sixthai.types import Event, Utterance

BANNED = re.compile(r"\b(angry|anger|afraid|fear|nervous|lying|liar|deceptive|happy|sad|"
                    r"contempt|disgust|anxious|stress)\w*", re.IGNORECASE)


def utt(i, spk, s, e, text="sounds good to me"):
    return Utterance(i, spk, s, e, text)


def ev(ch, kind, s, e, spk="S2", z=4.0, neg=True, w=1.0):
    return Event(ch, kind, s, e, z, spk, neg, w)


def good_face(duration=120.0, box_h=160.0, fps=25.0):
    fs, _ = make_face_series(duration, fps, [], seed=1, face_id=1, dropout_rate_per_min=0,
                             box_h=box_h)
    return fs


AGREE = {"text_sentiment": 0.1, "is_agreement_phrase": True}
NEUTRAL = {"text_sentiment": 0.0, "is_agreement_phrase": False}
NEGATIVE_TEXT = {"text_sentiment": -0.6, "is_agreement_phrase": False}
MAP = {"S1": 0, "S2": 1}


def run(utts, sents, events, faces=None, video=True, seed=0, smap=MAP, **kw):
    faces = [good_face()] if faces is None else faces
    return find_moments(utts, sents, events, faces, video, seed, counterpart={"S2"},
                        speaker_face_map=smap, **kw)


def flagged(ms):
    return [m for m in ms if m.kind == "flagged"]


def background(n=10, start=60.0):
    """Unflagged counterpart utterances, so controls have something to draw from."""
    return [utt(100 + k, "S2", start + 6 * k, start + 6 * k + 2, "ok") for k in range(n)]


# ---------------------------------------------------------------- mismatch rule
def test_constructed_mismatch_two_channels_is_medium():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "latency_up", 8.5, 10.0)]
    f = flagged(run([u, *background()], {1: AGREE}, events))
    assert len(f) == 1
    m = f[0]
    assert m.utt_index == 1 and m.channels == ["face", "voice"] and m.confidence == "medium"
    assert m.start == 9.0 and m.end == 14.0
    assert "brows lowered" in m.cues[0] or "brows lowered" in m.cues[1]


def test_three_channels_good_quality_is_high():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU15_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12),
              ev("body", "lean_back", 12.5, 14.0)]
    f = flagged(run([u, *background()], {1: AGREE}, events))
    assert f[0].confidence == "high" and f[0].quality_flags == []


def test_three_channels_small_face_drops_one_level():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU15_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12),
              ev("body", "lean_back", 12.5, 14.0)]
    f = flagged(run([u], {1: AGREE}, events, faces=[good_face(box_h=100)]))
    assert f[0].confidence == "medium" and any("face_small" in q for q in f[0].quality_flags)


def test_low_fps_and_poor_visibility_limit_quality():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]
    f = flagged(run([u], {1: AGREE}, events, faces=[good_face(fps=15)]))
    assert f[0].confidence == "low" and any("low_fps" in q for q in f[0].quality_flags)
    face = good_face()
    face.box_h[(face.t > 9.5) & (face.t < 13.5)] = np.nan
    f = flagged(run([u], {1: AGREE}, events, faces=[face]))
    assert f[0].confidence == "low" and any("face_visible" in q for q in f[0].quality_flags)


def test_positive_sentiment_without_agreement_phrase_counts():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]
    sent = {1: {"text_sentiment": 0.3, "is_agreement_phrase": False}}
    assert len(flagged(run([u], sent, events))) == 1


def test_consistent_positive_moment_not_flagged():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU12_micro", 10.5, 10.9, neg=False)]
    assert flagged(run([u, *background()], {1: AGREE}, events)) == []


def test_one_channel_on_video_not_flagged():
    u = utt(1, "S2", 10.0, 12.0)
    assert flagged(run([u], {1: AGREE}, [ev("face", "AU4_micro", 11.0, 11.2),
                                         ev("face", "AU9_micro", 11.5, 11.7)])) == []


def test_negative_or_neutral_words_not_flagged():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]
    assert flagged(run([u], {1: NEGATIVE_TEXT}, events)) == []
    assert flagged(run([u], {1: NEUTRAL}, events)) == []
    assert flagged(run([u], {}, events)) == []        # missing sentiment is not positive


def test_events_outside_window_or_other_speaker_ignored():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 14.5, 14.7), ev("voice", "pitch_down", 10, 12, spk="S1"),
              ev("voice", "latency_up", 7.0, 8.9)]
    assert flagged(run([u], {1: AGREE}, events)) == []


def test_user_side_never_flagged():
    u = utt(1, "S1", 10.0, 12.0)
    other = utt(2, "S2", 30.0, 32.0, "ok")
    events = [ev("face", "AU4_micro", 11, 11.2, spk="S1"), ev("voice", "pitch_down", 10, 12,
                                                             spk="S1")]
    assert run([u, other], {1: AGREE}, events) == []


# ---------------------------------------------------------------- audio only and no face
def test_audio_only_one_channel_capped_low():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("voice", "pitch_down", 10, 12), ev("face", "AU4_micro", 11, 11.2)]
    f = flagged(run([u], {1: AGREE}, events, faces=[], video=False))
    assert len(f) == 1 and f[0].confidence == "low" and f[0].channels == ["voice"]
    assert f[0].quality_flags == ["audio_only"]


def test_video_without_counterpart_face_falls_back_to_audio_rule():
    u = utt(1, "S2", 10.0, 12.0)
    f = flagged(run([u], {1: AGREE}, [ev("voice", "pitch_down", 10, 12)], faces=[],
                    smap={}))
    assert len(f) == 1 and f[0].confidence == "low" and "no_face_found" in f[0].quality_flags


def test_single_face_without_map_is_assumed_counterpart():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]
    f = find_moments([u], {1: AGREE}, events, [good_face()], True, counterpart={"S2"})
    assert flagged(f)[0].confidence == "medium"


# ---------------------------------------------------------------- merge and controls
def test_merge_closer_than_five_seconds():
    u1, u2, u3 = utt(1, "S2", 10, 12), utt(2, "S2", 16, 18), utt(3, "S2", 40, 42)
    events = []
    for u in (u1, u2, u3):
        events += [ev("face", "AU4_micro", u.start + 0.5, u.start + 0.7),
                   ev("voice", "pitch_down", u.start, u.end)]
    f = flagged(run([u1, u2, u3, *background()], {1: AGREE, 2: AGREE, 3: AGREE}, events))
    assert len(f) == 2
    assert f[0].start == 9.0 and f[0].end == 14.0      # one utterance's window, not the union
    assert any(q == "merged_utts_1_2" for q in f[0].quality_flags)


def test_controls_match_count_are_unflagged_and_seeded():
    sc = make_fusion_scenario(seed=3)
    # Controls come only from agreeing replies; give the draw more than it needs.
    for u in sc.utterances:
        if u.speaker == "S2" and u.index not in sc.mismatch:
            sc.sentiments[u.index] = {"text_sentiment": 0.5, "is_agreement_phrase": False}
    events = (detect_voice_events(sc.voice, sc.utterances)
              + detect_face_events(sc.faces, sc.speaker_face_map)
              + detect_body_events(sc.bodies, sc.speaker_face_map))
    a = find_moments(sc.utterances, sc.sentiments, events, sc.faces, True, seed=7,
                     counterpart={"S2"}, speaker_face_map=sc.speaker_face_map)
    b = find_moments(sc.utterances, sc.sentiments, events, sc.faces, True, seed=7,
                     counterpart={"S2"}, speaker_face_map=sc.speaker_face_map)
    c = find_moments(sc.utterances, sc.sentiments, events, sc.faces, True, seed=8,
                     counterpart={"S2"}, speaker_face_map=sc.speaker_face_map)
    fl = flagged(a)
    ctl = [m for m in a if m.kind == "control"]
    assert len(fl) == len(ctl) > 0
    assert a == b
    assert [m.utt_index for m in c if m.kind == "control"] != [m.utt_index for m in ctl]
    speakers = {u.index: u.speaker for u in sc.utterances}
    assert all(speakers[m.utt_index] == "S2" for m in ctl)
    assert not {m.utt_index for m in ctl} & {m.utt_index for m in fl}
    for m in ctl:
        assert not any(m.start < f.end and m.end > f.start for f in fl)


def test_too_few_control_candidates():
    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]
    ms = run([u], {1: AGREE}, events)
    assert [m.kind for m in ms] == ["flagged"]       # nobody else to draw from


def test_empty_inputs():
    with pytest.raises(ValueError):
        find_moments([], {}, [], [], False, counterpart={"S2"})
    assert find_moments([utt(1, "S2", 1, 2, "ok")], {}, [], [], False, counterpart={"S2"}) == []


# ---------------------------------------------------------------- end to end
def test_end_to_end_scenario_finds_constructed_mismatches():
    hit = total = consistent_flagged = consistent_total = 0
    for seed in range(4):
        sc = make_fusion_scenario(seed)
        events = (detect_voice_events(sc.voice, sc.utterances)
                  + detect_face_events(sc.faces, sc.speaker_face_map)
                  + detect_body_events(sc.bodies, sc.speaker_face_map))
        ms = flagged(find_moments(sc.utterances, sc.sentiments, events, sc.faces, True,
                                  counterpart={"S2"}, speaker_face_map=sc.speaker_face_map))
        got = {m.utt_index for m in ms}
        hit += len(got & set(sc.mismatch))
        total += len(sc.mismatch)
        consistent_flagged += len(got & set(sc.consistent))
        consistent_total += len(sc.consistent)
        assert all(m.confidence == "medium" for m in ms if m.utt_index in sc.mismatch)
    assert hit / total >= 0.95
    assert consistent_flagged / consistent_total <= 0.05


def test_cues_are_movements_not_feelings():
    for text in CUE_TEXT.values():
        assert not BANNED.search(text), text
    sc = make_fusion_scenario(seed=1)
    events = (detect_voice_events(sc.voice, sc.utterances)
              + detect_face_events(sc.faces, sc.speaker_face_map))
    for m in find_moments(sc.utterances, sc.sentiments, events, sc.faces, True,
                          counterpart={"S2"}, speaker_face_map=sc.speaker_face_map):
        for cue in m.cues:
            assert not BANNED.search(cue), cue


# ---------------------------------------------------------------- review fixes
def _two_flags():
    u = utt(1, "S2", 10.0, 12.0)
    return u, [ev("face", "AU4_micro", 11.0, 11.2), ev("voice", "pitch_down", 10, 12)]


def test_unmapped_counterpart_is_no_face_even_with_one_face_and_no_map():
    """A face that carries jaw data but does not track the counterpart's speech must not be
    assumed to be the counterpart. Fusion falls back to the audio rule, capped at low."""
    u, events = _two_flags()
    face = good_face()
    face.au["jaw_open"] = np.full(face.t.size, 0.1)     # never moves: mapping leaves S2 out
    f = flagged(find_moments([u], {1: AGREE}, events, [face], True, counterpart={"S2"}))
    assert len(f) == 1 and f[0].confidence == "low" and f[0].channels == ["voice"]
    assert "no_face_found" in f[0].quality_flags


def test_counterpart_missing_from_map_falls_back_to_audio_rule():
    u, events = _two_flags()
    f = flagged(run([u], {1: AGREE}, events, smap={"S1": 1}))
    assert f[0].confidence == "low" and f[0].channels == ["voice"]


def test_counterpart_without_utterances_raises():
    with pytest.raises(ValueError, match="S3"):
        find_moments([utt(1, "S2", 10, 12)], {}, [], [], False, counterpart={"S3"})


def test_controls_only_agreeing_and_matched_on_word_count():
    u, events = _two_flags()
    u.text = "yes that sounds good to me"                       # 6 words
    agree = [utt(20 + k, "S2", 40 + 8 * k, 42 + 8 * k, " ".join(["w"] * n))
             for k, n in enumerate([2, 6, 12, 7])]
    neutral = [utt(40 + k, "S2", 100 + 8 * k, 102 + 8 * k, "w w w w w w") for k in range(5)]
    sents = {1: AGREE, **{x.index: AGREE for x in agree}, **{x.index: NEUTRAL for x in neutral}}
    ms = run([u, *agree, *neutral], sents, events)
    ctl = [m for m in ms if m.kind == "control"]
    assert [m.utt_index for m in ctl] == [21]                 # the 6-word agreeing reply


def test_controls_shortfall_never_filled_from_non_agreeing(caplog):
    u1, u2 = utt(1, "S2", 10, 12), utt(2, "S2", 30, 32)
    events = []
    for x in (u1, u2):
        events += [ev("face", "AU4_micro", x.start + 0.5, x.start + 0.7),
                   ev("voice", "pitch_down", x.start, x.end)]
    others = [utt(50, "S2", 60, 62, "ok sure"), *background(5, start=80)]
    sents = {1: AGREE, 2: AGREE, 50: AGREE}
    with caplog.at_level("WARNING"):
        ms = run([u1, u2, *others], sents, events)
    assert len(flagged(ms)) == 2
    assert [m.utt_index for m in ms if m.kind == "control"] == [50]
    assert "control" in caplog.text


def test_merged_moment_shows_one_utterance():
    u1, u2 = utt(1, "S2", 10, 12, "fine by me"), utt(2, "S2", 16, 18, "yes good")
    events = [ev("face", "AU4_micro", 10.5, 10.7, z=3.5), ev("voice", "pitch_down", 10, 12, z=3),
              ev("face", "AU4_micro", 16.5, 16.7, z=6), ev("voice", "pitch_down", 16, 18, z=6),
              ev("body", "lean_back", 15.5, 16.5)]
    f = flagged(run([u1, u2, *background()], {1: AGREE, 2: AGREE}, events))
    assert len(f) == 1
    m = f[0]
    assert (m.utt_index, m.start, m.end, m.quote) == (2, 15.0, 20.0, "yes good")
    assert "merged_utts_1_2" in m.quality_flags
    assert m.channels == ["body", "face", "voice"] and m.confidence == "high"


def test_merged_confidence_comes_from_best_single_utterance():
    u1, u2 = utt(1, "S2", 10, 12), utt(2, "S2", 16, 18)
    events = [ev("face", "AU4_micro", 10.5, 10.7, z=8), ev("voice", "pitch_down", 10, 12, z=8),
              ev("face", "AU4_micro", 16.5, 16.7, z=3), ev("body", "lean_back", 16.0, 16.5)]
    m = flagged(run([u1, u2, *background()], {1: AGREE, 2: AGREE}, events))[0]
    assert m.utt_index == 1 and m.channels == ["face", "voice"] and m.confidence == "medium"


def test_body_channel_needs_visible_shoulders():
    from sixthai.synth import make_body_series

    u = utt(1, "S2", 10.0, 12.0)
    events = [ev("face", "AU4_micro", 11.0, 11.2), ev("body", "freeze", 11, 13)]
    bs, _ = make_body_series(120, 25, [], seed=2, face_id=1)
    assert len(flagged(run([u], {1: AGREE}, events, bodies=[bs]))) == 1
    bs.torso_size[(bs.t > 5) & (bs.t < 13)] = np.nan          # shoulders out of frame
    f = run([u], {1: AGREE}, events, bodies=[bs])
    assert flagged(f) == []


# ---------------------------------------------------------------- optical-flow events
def flow_ev(s, e, roi="brow_l", direction="down", spk="S2", neg=True):
    return Event("face", "flow_brow_micro", s, e, 5.0, spk, neg, 1.0,
                 {"source": "flow", "roi": roi, "direction": direction})


def test_flow_event_counts_in_the_face_channel_and_can_be_left_out():
    u = utt(1, "S2", 10.0, 12.0)
    events = [flow_ev(11.0, 11.12), ev("voice", "latency_up", 8.5, 10.0)]
    f = flagged(run([u, *background()], {1: AGREE}, events))
    assert len(f) == 1 and f[0].channels == ["face", "voice"]
    assert f[0].flow == {"flow_on": True, "flow_event_in_window": True,
                         "flagged_without_flow": False}
    assert any("left brow region moved down" in c for c in f[0].cues)
    assert not any(BANNED.search(c) for c in f[0].cues)
    assert flagged(run([u, *background()], {1: AGREE}, events, use_flow=False)) == []


def test_flow_record_says_when_the_moment_stands_without_flow():
    u = utt(1, "S2", 10.0, 12.0)
    events = [flow_ev(11.0, 11.12), ev("face", "AU4_micro", 11.0, 11.2),
              ev("voice", "latency_up", 8.5, 10.0)]
    ms = run([u, *background()], {1: AGREE}, events)
    f = flagged(ms)
    assert len(f) == 1 and f[0].flow["flagged_without_flow"] is True
    off = flagged(run([u, *background()], {1: AGREE}, events, use_flow=False))
    assert len(off) == 1 and off[0].flow["flow_on"] is False
    for m in ms:
        if m.kind == "control":
            assert m.flow["flagged_without_flow"] is False


def test_neutral_flow_event_does_not_diverge():
    u = utt(1, "S2", 10.0, 12.0)
    events = [flow_ev(11.0, 11.12, direction="up", neg=False),
              ev("voice", "latency_up", 8.5, 10.0)]
    assert flagged(run([u, *background()], {1: AGREE}, events)) == []
