"""Blind rating package: one HTML page, a separate key file, and a scorer."""
from __future__ import annotations

import csv
import html
import json
import random
from pathlib import Path
from typing import Any

from .types import Moment, Utterance

SEED = 7
PASS_FLAGGED = 0.60
PASS_CONTROL = 0.30
SMALL_N = 10
RATINGS = ("yes", "no", "unsure")


def _stamp(sec: float) -> str:
    s = int(sec)
    return f"{s // 60:02d}:{s % 60:02d}"


def _neighbour(utterances: list[Utterance], index: int, step: int) -> str:
    """Text of the previous (step -1) or next (step 1) utterance with its speaker label."""
    hit = [u for u in utterances if u.index == index + step]
    return f"{hit[0].speaker}: {hit[0].text}" if hit else "(none)"


def _card(mid: str, m: Moment, utterances: list[Utterance]) -> str:
    return (
        f'<section class="card" data-id="{mid}">\n'
        f'  <h2>Moment {mid}</h2>\n'
        f'  <p class="time">{_stamp(m.start)} to {_stamp(m.end)}</p>\n'
        f'  <p class="ctx">Before: {html.escape(_neighbour(utterances, m.utt_index, -1))}</p>\n'
        f'  <blockquote>{html.escape(m.quote)}</blockquote>\n'
        f'  <p class="ctx">After: {html.escape(_neighbour(utterances, m.utt_index, 1))}</p>\n'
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
                       out_dir: str | Path) -> tuple[Path, Path]:
    """Write rating_sheet.html and key.json. Returns (html_path, key_path)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    order = list(moments)
    random.Random(SEED).shuffle(order)
    cards: list[str] = []
    key: dict[str, dict[str, Any]] = {}
    for i, m in enumerate(order, start=1):
        mid = f"m{i:02d}"
        cards.append(_card(mid, m, utterances))
        key[mid] = {"kind": m.kind, "utt_index": m.utt_index, "cues": m.cues,
                    "confidence": m.confidence, "channels": m.channels}
    page = _PAGE.replace("__CARDS__", "".join(cards))
    html_path = out / "rating_sheet.html"
    key_path = out / "key.json"
    html_path.write_text(page, encoding="utf-8")
    key_path.write_text(json.dumps(key, indent=2), encoding="utf-8")
    return html_path, key_path


def score_ratings(ratings_csv: str | Path, key_json: str | Path) -> dict[str, Any]:
    """Useful-rate for flagged vs control against the pre-set pass bar.

    Useful rate = yes / answered moments. 'unsure' counts as answered and not useful.
    """
    key = json.loads(Path(key_json).read_text(encoding="utf-8"))
    counts = {k: {"yes": 0, "no": 0, "unsure": 0} for k in ("flagged", "control")}
    with open(ratings_csv, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            mid, rating = row["id"].strip(), row["rating"].strip().lower()
            if mid not in key or rating not in RATINGS:
                continue
            counts[key[mid]["kind"]][rating] += 1
    result: dict[str, Any] = {}
    for kind, c in counts.items():
        n = sum(c.values())
        result[kind] = {"n": n, **c, "useful_rate": (c["yes"] / n) if n else None}
    fr, cr = result["flagged"]["useful_rate"], result["control"]["useful_rate"]
    met = fr is not None and cr is not None and fr >= PASS_FLAGGED and cr <= PASS_CONTROL
    caveats = []
    if min(result["flagged"]["n"], result["control"]["n"]) < SMALL_N:
        caveats.append(f"Small counts (fewer than {SMALL_N} rated per group). "
                       "Treat the rates as a first look, not a result.")
    caveats.append("The bar in SPEC.md is set over 10 or more calls. One call cannot pass it.")
    result["pass_bar"] = {"flagged_min": PASS_FLAGGED, "control_max": PASS_CONTROL}
    result["bar_met"] = bool(met)
    result["caveats"] = caveats
    return result
