"""Blind rating package: one HTML page, a sealed key file, and a scorer."""
from __future__ import annotations

import csv
import html
import json
import math
import random
import secrets
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .types import Moment, Utterance

PASS_FLAGGED = 0.60
PASS_CONTROL = 0.30
SMALL_N = 10
MIN_CALLS = 10          # the bar is only assessable over at least this many calls
MIN_RATED_PER_ARM = 30  # and at least this many rated moments per arm
RATINGS = ("yes", "no", "unsure")
KINDS = ("flagged", "control")
NEIGHBOUR_REACH = 3     # how many utterances away a Before/After line may come from


def _stamp(sec: float) -> str:
    s = int(sec)
    return f"{s // 60:02d}:{s % 60:02d}"


def _neighbour(utterances: list[Utterance], moment: Moment, step: int,
               others: set[int]) -> str:
    """Nearest utterance before (step -1) or after (step 1) the moment, with its speaker.

    Never the moment's own utterance or any utterance inside its quote. Prefers one that is
    not another moment's utterance, so one card does not show another card's quote. Falls
    back to an utterance that is another moment's only when nothing else is in reach.
    """
    by_index = {u.index: u for u in utterances}
    own = {moment.utt_index} | {u.index for u in utterances
                                if u.text.strip() and u.text.strip() in moment.quote
                                and moment.start - 0.01 <= u.start <= moment.end + 0.01}
    fallback = None
    for k in range(1, NEIGHBOUR_REACH + 1):
        u = by_index.get(moment.utt_index + step * k)
        if u is None:
            continue
        if u.index in own or u.text.strip() == moment.quote.strip():
            continue
        if u.index in others:
            fallback = fallback or u
            continue
        return f"{u.speaker}: {u.text}"
    return f"{fallback.speaker}: {fallback.text}" if fallback else "(none)"


def _card(mid: str, m: Moment, utterances: list[Utterance], others: set[int]) -> str:
    return (
        f'<section class="card" data-id="{mid}">\n'
        f'  <h2>Moment {mid}</h2>\n'
        f'  <p class="time">At {_stamp(m.start)}</p>\n'
        f'  <p class="ctx">Before: {html.escape(_neighbour(utterances, m, -1, others))}</p>\n'
        f'  <blockquote>{html.escape(m.quote)}</blockquote>\n'
        f'  <p class="ctx">After: {html.escape(_neighbour(utterances, m, 1, others))}</p>\n'
        f'  <fieldset><legend>Useful?</legend>\n'
        + "".join(
            f'    <label><input type="radio" name="r_{mid}" value="{v}"> {v}</label>\n'
            for v in RATINGS)
        + '  </fieldset>\n</section>\n'
    )


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Moments to check</title>
<style>
body{font-family:system-ui,sans-serif;max-width:46rem;margin:1.5rem auto;padding:0 1rem;
line-height:1.45}
.card{border:1px solid #bbb;border-radius:8px;padding:.8rem 1rem;margin:1rem 0}
blockquote{margin:.5rem 0;padding-left:.8rem;border-left:4px solid #888}
.time,.ctx{margin:.2rem 0;color:#333}
fieldset{border:0;padding:0;margin:.6rem 0 0}
label{margin-right:1rem}
button{font-size:1rem;padding:.5rem 1rem}
</style></head><body>
<h1>Moments to check</h1>
<p>Each moment below is a point in one call. For each one, answer: was it useful to be
pointed at this moment? Choose yes, no or unsure. When done, press the button to save your ratings as a CSV file.</p>
__CARDS__
<p><button id="save" type="button">Download ratings (CSV)</button>
<span id="status"></span></p>
<script>
document.getElementById("save").addEventListener("click", function () {
  var rows = ["id,rating"], missing = 0;
  document.querySelectorAll(".card").forEach(function (c) {
    var id = c.getAttribute("data-id");
    var sel = c.querySelector("input[type=radio]:checked");
    if (!sel) { missing++; return; }
    rows.push(id + "," + sel.value);
  });
  var blob = new Blob([rows.join("\\n") + "\\n"], {type: "text/csv"});
  var a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "ratings.csv";
  document.body.appendChild(a); a.click(); a.remove();
  document.getElementById("status").textContent =
    missing ? " Saved. " + missing + " moment(s) still unanswered." : " Saved.";
});
</script></body></html>
"""


def build_rating_sheet(moments: list[Moment], utterances: list[Utterance],
                       out_dir: str | Path, seed: int | None = None) -> tuple[Path, Path]:
    """Write rating_sheet.html in out_dir and sealed/key.json beside it.

    The shuffle seed is drawn fresh for every sheet (pass seed only in tests) and stored in
    the sealed key. Moments are sorted by start time first, which only makes the input
    order deterministic; the card order never depends on the moment's kind.
    Returns (html_path, key_path).
    """
    out = Path(out_dir)
    sealed = out / "sealed"
    sealed.mkdir(parents=True, exist_ok=True)
    if seed is None:
        seed = secrets.randbits(32)
    order = sorted(moments, key=lambda m: (m.start, m.end, m.utt_index))
    random.Random(seed).shuffle(order)
    cards: list[str] = []
    key: dict[str, dict[str, Any]] = {}
    for i, m in enumerate(order, start=1):
        mid = f"m{i:02d}"
        others = {o.utt_index for o in moments if o is not m}
        cards.append(_card(mid, m, utterances, others))
        key[mid] = {"kind": m.kind, "utt_index": m.utt_index, "cues": m.cues,
                    "confidence": m.confidence, "channels": m.channels,
                    "flow": dict(getattr(m, "flow", None) or {})}
    page = _PAGE.replace("__CARDS__", "".join(cards))
    html_path = out / "rating_sheet.html"
    key_path = sealed / "key.json"
    html_path.write_text(page, encoding="utf-8")
    key_path.write_text(json.dumps({"seed": seed, "moments": key}, indent=2), encoding="utf-8")
    return html_path, key_path


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson 95 percent interval for k of n. None when n is 0."""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def _fisher(a_yes: int, a_n: int, b_yes: int, b_n: int) -> float | None:
    """One sided Fisher exact p for flagged (a) having a higher useful rate than control (b)."""
    if a_n <= 0 or b_n <= 0:
        return None
    from scipy.stats import fisher_exact  # type: ignore[import-untyped]

    res = fisher_exact([[a_yes, a_n - a_yes], [b_yes, b_n - b_yes]], alternative="greater")
    return float(res[1])


def _load_key(key_json: str | Path) -> dict[str, dict[str, Any]]:
    raw = json.loads(Path(key_json).read_text(encoding="utf-8"))
    return raw["moments"] if "moments" in raw and isinstance(raw["moments"], dict) else raw


def _count_one(ratings_csv: str | Path, key_json: str | Path,
               counts: dict[str, dict[str, int]], notes: list[str]) -> None:
    key = _load_key(key_json)
    seen: set[str] = set()
    with open(ratings_csv, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mid = (row.get("id") or "").strip()
            rating = (row.get("rating") or "").strip().lower()
            if mid in seen:
                raise ValueError(f"duplicate moment id {mid!r} in {ratings_csv}")
            seen.add(mid)
            if mid not in key:
                notes.append(f"Ignored id {mid!r} in {Path(ratings_csv).name}: not in the key.")
                continue
            if rating not in RATINGS:
                counts[key[mid]["kind"]]["unanswered"] += 1
                continue
            counts[key[mid]["kind"]][rating] += 1
    for mid, v in key.items():
        if mid not in seen:
            counts[v["kind"]]["unanswered"] += 1


def _bar(f: float | None, c: float | None) -> bool:
    return f is not None and c is not None and f >= PASS_FLAGGED and c <= PASS_CONTROL


def score_many(pairs: Sequence[tuple[str | Path, str | Path]]) -> dict[str, Any]:
    """Pool several calls. Each pair is (ratings_csv, key_json).

    'unsure' is reported two ways: counted as not useful (A), and left out (B). The bar must
    hold under both. bar_met is None (not assessable) below MIN_CALLS calls or below
    MIN_RATED_PER_ARM rated moments in either arm. Unanswered moments are counted, not dropped.
    """
    counts = {k: {"yes": 0, "no": 0, "unsure": 0, "unanswered": 0} for k in KINDS}
    notes: list[str] = []
    for csv_path, key_path in pairs:
        _count_one(csv_path, key_path, counts, notes)
    result: dict[str, Any] = {"calls": len(pairs)}
    for kind, c in counts.items():
        n = c["yes"] + c["no"] + c["unsure"]
        n_ex = c["yes"] + c["no"]
        result[kind] = {
            "n": n, **c,
            "useful_rate": (c["yes"] / n) if n else None,
            "useful_rate_ci95": wilson(c["yes"], n),
            "useful_rate_excl_unsure": (c["yes"] / n_ex) if n_ex else None,
            "useful_rate_excl_unsure_ci95": wilson(c["yes"], n_ex),
        }
    fl, co = result["flagged"], result["control"]
    result["fisher_p"] = _fisher(fl["yes"], fl["n"], co["yes"], co["n"])
    result["fisher_p_excl_unsure"] = _fisher(
        fl["yes"], fl["yes"] + fl["no"], co["yes"], co["yes"] + co["no"])
    bar_a = _bar(fl["useful_rate"], co["useful_rate"])
    bar_b = _bar(fl["useful_rate_excl_unsure"], co["useful_rate_excl_unsure"])
    assessable = (len(pairs) >= MIN_CALLS
                  and min(fl["n"], co["n"]) >= MIN_RATED_PER_ARM)
    caveats = list(notes)
    if not assessable:
        caveats.append(
            f"Not assessable: the bar needs at least {MIN_CALLS} calls and at least "
            f"{MIN_RATED_PER_ARM} rated moments per arm. This run has {len(pairs)} call(s) and "
            f"{fl['n']} flagged, {co['n']} control rated. Treat the rates as a first look.")
    if fl["unanswered"] or co["unanswered"]:
        caveats.append(f"Unanswered moments: {fl['unanswered']} flagged, "
                       f"{co['unanswered']} control. They are counted, not dropped.")
    result["pass_bar"] = {"flagged_min": PASS_FLAGGED, "control_max": PASS_CONTROL,
                          "min_calls": MIN_CALLS, "min_rated_per_arm": MIN_RATED_PER_ARM}
    result["bar_met_unsure_as_not_useful"] = bar_a
    result["bar_met_unsure_excluded"] = bar_b
    result["bar_met"] = (bar_a and bar_b) if assessable else None
    result["caveats"] = caveats
    return result


def score_ratings(ratings_csv: str | Path, key_json: str | Path) -> dict[str, Any]:
    """Score one call. With one call the bar is always 'not assessable' (None)."""
    return score_many([(ratings_csv, key_json)])
