from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

from sixthai import report
from sixthai.types import Moment, Utterance


def mk(i: int, kind: str) -> Moment:
    cues = ["inner brow raised (face)", "pitch dropped (voice)"] if kind == "flagged" else []
    return Moment(i, i * 10.0, i * 10.0 + 2, f"Quote number {i}.", kind,  # type: ignore[arg-type]
                  ["face", "voice"] if kind == "flagged" else [], "medium", 1.0, cues)


MOMENTS = [mk(i, "flagged") for i in range(1, 6)] + [mk(i, "control") for i in range(6, 11)]
UTTS = [Utterance(i, "S2", i * 10.0, i * 10.0 + 2, f"Quote number {i}.") for i in range(12)]


def keymap(k: Path) -> dict:
    return json.loads(k.read_text())["moments"]


def test_files_and_no_leak(tmp_path: Path) -> None:
    h, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    page = h.read_text()
    key = keymap(k)
    assert k.parent.name == "sealed" and not (tmp_path / "key.json").exists()
    assert len(key) == 10
    assert {v["kind"] for v in key.values()} == {"flagged", "control"}
    for word in ("flagged", "control", "key.json", "sealed"):
        assert word not in page
    assert "<script src" not in page and "http" not in page


def strip_variable(card: str) -> str:
    card = re.sub(r"Moment m\d+", "Moment X", card)
    card = re.sub(r'm\d\d', "mXX", card)
    card = re.sub(r"\d\d:\d\d", "TT", card)
    card = re.sub(r"<blockquote>.*?</blockquote>", "<blockquote/>", card)
    card = re.sub(r'<p class="ctx">.*?</p>', "<ctx/>", card)
    return card


def test_flagged_and_control_cards_have_same_structure(tmp_path: Path) -> None:
    h, _ = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    cards = re.findall(r"<section.*?</section>", h.read_text(), re.DOTALL)
    assert len(cards) == 10
    assert len({strip_variable(c) for c in cards}) == 1
    assert not any("cue" in c.lower() for c in cards)


def test_cards_show_start_only(tmp_path: Path) -> None:
    h, _ = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    page = h.read_text()
    assert " to " not in "".join(re.findall(r'<p class="time">.*?</p>', page))
    assert len(re.findall(r"\d\d:\d\d", page)) == 10


def test_fresh_seed_stored_and_reproducible(tmp_path: Path) -> None:
    seeds = set()
    for n in range(4):
        _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / str(n))
        seeds.add(json.loads(k.read_text())["seed"])
    assert len(seeds) > 1
    a, ka = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / "a", seed=5)
    b, kb = report.build_rating_sheet(list(reversed(MOMENTS)), UTTS, tmp_path / "b", seed=5)
    assert a.read_text() == b.read_text() and ka.read_text() == kb.read_text()
    kinds = [v["kind"] for v in keymap(ka).values()]
    assert kinds != sorted(kinds, reverse=True) and kinds != sorted(kinds)


def test_neighbours_avoid_own_and_other_moment_quotes(tmp_path: Path) -> None:
    moms = [mk(3, "flagged"), mk(8, "control")]
    h, _ = report.build_rating_sheet(moms, UTTS, tmp_path, seed=1)
    for card in re.findall(r"<section.*?</section>", h.read_text(), re.DOTALL):
        ctx = " ".join(re.findall(r'<p class="ctx">(.*?)</p>', card))
        quote = re.search(r"<blockquote>(.*?)</blockquote>", card).group(1)
        assert quote not in ctx
        assert "Quote number 3." not in ctx or "number 3" in quote
        assert "Quote number 8." not in ctx or "number 8" in quote
    # moment 3 sits next to utterances 2 and 4, neither of which is a moment
    assert "Quote number 2." in h.read_text() and "Quote number 4." in h.read_text()


def test_html_escaped(tmp_path: Path) -> None:
    m = Moment(1, 0, 1, "<script>alert(1)</script>", "control", [], "low", 0.0)
    h, _ = report.build_rating_sheet([m], [], tmp_path)
    assert "<script>alert" not in h.read_text()


def write_ratings(path: Path, key: dict, useful: dict[str, int], total: dict[str, int],
                  unsure_every: int = 2) -> None:
    ids = {"flagged": [i for i, v in key.items() if v["kind"] == "flagged"],
           "control": [i for i, v in key.items() if v["kind"] == "control"]}
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "rating"])
        for kind in ids:
            for n, i in enumerate(ids[kind][: total[kind]]):
                w.writerow([i, "yes" if n < useful[kind] else
                            ("unsure" if n % unsure_every else "no")])


def make_pairs(tmp_path: Path, calls: int, useful: dict[str, int],
               unsure_every: int = 2) -> list[tuple[Path, Path]]:
    pairs = []
    for c in range(calls):
        _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / f"c{c}")
        r = tmp_path / f"r{c}.csv"
        write_ratings(r, keymap(k), useful, {"flagged": 5, "control": 5}, unsure_every)
        pairs.append((r, k))
    return pairs


def test_one_call_is_not_assessable(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    csv_path = tmp_path / "r.csv"
    write_ratings(csv_path, keymap(k), {"flagged": 4, "control": 1}, {"flagged": 5, "control": 5})
    r = report.score_ratings(csv_path, k)
    assert r["flagged"]["useful_rate"] == 0.8 and r["control"]["useful_rate"] == 0.2
    assert r["bar_met"] is None
    assert any("Not assessable" in c for c in r["caveats"])


def test_pooled_bar_met_under_both_treatments(tmp_path: Path) -> None:
    r = report.score_many(make_pairs(tmp_path, 10, {"flagged": 4, "control": 1}, unsure_every=1))
    assert r["calls"] == 10 and r["flagged"]["n"] == 50
    assert r["bar_met"] is True
    assert r["fisher_p"] is not None and r["fisher_p"] < 0.001
    lo, hi = r["flagged"]["useful_rate_ci95"]
    assert lo < 0.8 < hi


def test_bar_must_hold_under_both_treatments(tmp_path: Path) -> None:
    # flagged: 3 yes, 2 unsure per call -> 0.6 with unsure as not useful, 1.0 excluded.
    # control: 1 yes, 2 unsure, 2 no -> 0.2 and 0.33 excluded, which breaks the control bar.
    pairs = []
    for c in range(10):
        _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / f"c{c}")
        key = keymap(k)
        r = tmp_path / f"r{c}.csv"
        with open(r, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["id", "rating"])
            seq = {"flagged": ["yes"] * 3 + ["unsure"] * 2,
                   "control": ["yes", "unsure", "unsure", "no", "no"]}
            for kind, ratings in seq.items():
                for i, rating in zip([i for i, v in key.items() if v["kind"] == kind],
                                     ratings, strict=True):
                    w.writerow([i, rating])
        pairs.append((r, k))
    r = report.score_many(pairs)
    assert r["bar_met_unsure_as_not_useful"] is True
    assert r["bar_met_unsure_excluded"] is False
    assert r["bar_met"] is False


def test_bar_not_met(tmp_path: Path) -> None:
    r = report.score_many(make_pairs(tmp_path, 10, {"flagged": 2, "control": 2}))
    assert r["flagged"]["useful_rate"] == 0.4 and r["bar_met"] is False


def test_too_few_per_arm_not_assessable(tmp_path: Path) -> None:
    r = report.score_many(make_pairs(tmp_path, 5, {"flagged": 5, "control": 0}))
    assert r["bar_met"] is None  # 25 per arm


def test_duplicate_ids_rejected(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    p = tmp_path / "r.csv"
    p.write_text("id,rating\nm01,yes\nm01,no\n")
    with pytest.raises(ValueError, match="duplicate"):
        report.score_ratings(p, k)


def test_unanswered_counted_not_dropped(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    p = tmp_path / "r.csv"
    p.write_text("id,rating\nm01,yes\nm02,\nm03,maybe\n")
    r = report.score_ratings(p, k)
    assert r["flagged"]["unanswered"] + r["control"]["unanswered"] == 9
    assert r["flagged"]["yes"] + r["control"]["yes"] == 1
    assert any("Unanswered" in c for c in r["caveats"])


def test_score_ratings_empty(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    p = tmp_path / "r.csv"
    p.write_text("id,rating\n")
    r = report.score_ratings(p, k)
    assert r["flagged"]["useful_rate"] is None and r["bar_met"] is None
    assert r["flagged"]["unanswered"] == 5 and r["fisher_p"] is None


def test_wilson_bounds() -> None:
    assert report.wilson(0, 0) is None
    lo, hi = report.wilson(5, 10)  # type: ignore[misc]
    assert 0.23 < lo < 0.24 and 0.76 < hi < 0.77
    assert report.wilson(10, 10)[1] == 1.0  # type: ignore[index]


def test_single_flagged_vs_control_differ_only_in_text(tmp_path: Path) -> None:
    f, c = mk(3, "flagged"), mk(3, "control")
    c.quote, c.start, c.end = "Other words.", 50.0, 52.0
    pages = []
    for m in (f, c):
        h, _ = report.build_rating_sheet([m], UTTS, tmp_path / m.kind)
        pages.append(h.read_text())
    def skeleton(p: str) -> str:
        p = re.sub(r"<blockquote>.*?</blockquote>", "<q/>", p, flags=re.DOTALL)
        p = re.sub(r"\d\d:\d\d", "TT", p)
        return re.sub(r'(<p class="ctx">)(Before|After): .*?</p>', r"\1\2</p>", p)
    assert skeleton(pages[0]) == skeleton(pages[1])
    for p in pages:
        low = p.lower()
        assert not any(w in low for w in ("flagged", "control", "cue", "confidence", "channel"))
    key = keymap(tmp_path / "flagged" / "sealed" / "key.json")
    assert key["m01"]["cues"] and key["m01"]["confidence"] == "medium"


def test_flow_record_goes_to_the_sealed_key_only(tmp_path: Path) -> None:
    ms = [mk(i, "flagged") for i in range(1, 4)] + [mk(i, "control") for i in range(4, 7)]
    for m in ms:
        m.flow = {"flow_on": True, "flow_event_in_window": m.kind == "flagged",
                  "flagged_without_flow": False}
    h, k = report.build_rating_sheet(ms, UTTS, tmp_path, seed=3)
    assert "flow" not in h.read_text().lower()
    km = keymap(k)
    assert all(v["flow"]["flow_on"] is True for v in km.values())
    assert sorted(v["flow"]["flow_event_in_window"] for v in km.values()) == [False] * 3 + [
        True] * 3
