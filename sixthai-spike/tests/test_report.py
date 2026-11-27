from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from sixthai import report
from sixthai.types import Moment, Utterance


def mk(i: int, kind: str) -> Moment:
    cues = ["inner brow raised (face)", "pitch dropped (voice)"] if kind == "flagged" else []
    return Moment(i, i * 10.0, i * 10.0 + 2, f"Quote number {i}.", kind,  # type: ignore[arg-type]
                  ["face", "voice"] if kind == "flagged" else [], "medium", 1.0, cues)


MOMENTS = [mk(i, "flagged") for i in range(1, 6)] + [mk(i, "control") for i in range(6, 11)]
UTTS = [Utterance(i, "S2", i * 10.0, i * 10.0 + 2, f"Quote number {i}.") for i in range(12)]


def test_files_and_no_leak(tmp_path: Path) -> None:
    h, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    page = h.read_text()
    key = json.loads(k.read_text())
    assert len(key) == 10
    assert {v["kind"] for v in key.values()} == {"flagged", "control"}
    for word in ("flagged", "control", "key.json"):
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


def test_shuffled_and_deterministic(tmp_path: Path) -> None:
    a, ka = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / "a")
    b, kb = report.build_rating_sheet(MOMENTS, UTTS, tmp_path / "b")
    assert a.read_text() == b.read_text() and ka.read_text() == kb.read_text()
    kinds = [v["kind"] for v in json.loads(ka.read_text()).values()]
    assert kinds != sorted(kinds, reverse=True) and kinds != sorted(kinds)


def test_html_escaped(tmp_path: Path) -> None:
    m = Moment(1, 0, 1, "<script>alert(1)</script>", "control", [], "low", 0.0)
    h, _ = report.build_rating_sheet([m], [], tmp_path)
    assert "<script>alert" not in h.read_text()


def write_ratings(path: Path, key: dict, useful: dict[str, int], total: dict[str, int]) -> None:
    ids = {"flagged": [i for i, v in key.items() if v["kind"] == "flagged"],
           "control": [i for i, v in key.items() if v["kind"] == "control"]}
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "rating"])
        for kind in ids:
            for n, i in enumerate(ids[kind][: total[kind]]):
                w.writerow([i, "yes" if n < useful[kind] else ("unsure" if n % 2 else "no")])


def test_score_ratings_rates_and_bar(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    key = json.loads(k.read_text())
    csv_path = tmp_path / "r.csv"
    write_ratings(csv_path, key, {"flagged": 4, "control": 1}, {"flagged": 5, "control": 5})
    r = report.score_ratings(csv_path, k)
    assert r["flagged"]["useful_rate"] == 0.8 and r["control"]["useful_rate"] == 0.2
    assert r["bar_met"] is True
    assert any("Small counts" in c for c in r["caveats"])


def test_score_ratings_bar_not_met(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    key = json.loads(k.read_text())
    csv_path = tmp_path / "r.csv"
    write_ratings(csv_path, key, {"flagged": 2, "control": 2}, {"flagged": 5, "control": 5})
    r = report.score_ratings(csv_path, k)
    assert r["flagged"]["useful_rate"] == 0.4 and r["bar_met"] is False


def test_score_ratings_empty(tmp_path: Path) -> None:
    _, k = report.build_rating_sheet(MOMENTS, UTTS, tmp_path)
    p = tmp_path / "r.csv"
    p.write_text("id,rating\n")
    r = report.score_ratings(p, k)
    assert r["flagged"]["useful_rate"] is None and r["bar_met"] is False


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
    key = json.loads((tmp_path / "flagged" / "key.json").read_text())
    assert key["m01"]["cues"] and key["m01"]["confidence"] == "medium"
