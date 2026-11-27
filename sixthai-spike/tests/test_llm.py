from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from sixthai import llm
from sixthai.types import Moment, Utterance


class _Block:
    def __init__(self, text: str) -> None:
        self.text = text


class _Resp:
    def __init__(self, text: str) -> None:
        self.content = [_Block(text)]


class FakeClient:
    """Replays recorded replies in order and records every request."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.messages = self

    def create(self, **kw: Any) -> _Resp:
        self.calls.append(kw)
        return _Resp(self.replies[min(len(self.calls), len(self.replies)) - 1])


def utts() -> list[Utterance]:
    return [Utterance(0, "S2", 0.0, 2.0, "Sounds good, we will send it by Friday."),
            Utterance(1, "S2", 3.0, 5.0, "Leider ist das schwierig.")]


GOOD = json.dumps({"results": [
    {"id": 0, "text_sentiment": 0.7, "commitment_level": "firm", "topic": "delivery",
     "is_agreement_phrase": True},
    {"id": 1, "text_sentiment": -0.4, "commitment_level": "none", "topic": "timing problem",
     "is_agreement_phrase": False}]})
BAD = '{"results": [{"id": 0, "text_sentiment": 5}]}'


def test_valid_first_try() -> None:
    c = FakeClient([GOOD])
    out = llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]
    assert out[0]["commitment_level"] == "firm" and out[1]["text_sentiment"] == -0.4
    assert len(c.calls) == 1


def test_invalid_then_valid_retries() -> None:
    c = FakeClient([BAD, "not json at all", GOOD])
    out = llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]
    assert set(out) == {0, 1}
    assert len(c.calls) == 3
    assert "Invalid" in c.calls[1]["messages"][-1]["content"]


def test_always_invalid_raises_after_three_attempts() -> None:
    c = FakeClient([BAD])
    with pytest.raises(llm.ModelOutputError):
        llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]
    assert len(c.calls) == 3


def test_code_fence_tolerated() -> None:
    c = FakeClient(["```json\n" + GOOD + "\n```"])
    assert 0 in llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]


@pytest.mark.parametrize("item", [
    {"text_sentiment": 1.5, "commitment_level": "none", "topic": "a", "is_agreement_phrase": True},
    {"text_sentiment": 0, "commitment_level": "maybe", "topic": "a", "is_agreement_phrase": True},
    {"text_sentiment": 0, "commitment_level": "none", "topic": "a b c d", "is_agreement_phrase": 1},
    {"text_sentiment": True, "commitment_level": "none", "topic": "a", "is_agreement_phrase": True},
    {"text_sentiment": 0, "commitment_level": "none", "topic": "", "is_agreement_phrase": True},
])
def test_schema_rejects(item: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        llm.validate_utterance_result(item)


def test_missing_id_rejected() -> None:
    with pytest.raises(ValueError):
        llm.validate_batch(json.loads(GOOD) | {"results": json.loads(GOOD)["results"][:1]},
                           {0, 1})


def test_german_text_sent_unescaped_and_text_only() -> None:
    c = FakeClient([GOOD])
    llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]
    sent = c.calls[0]["messages"][0]["content"]
    assert "Leider ist das schwierig." in sent
    assert isinstance(sent, str)  # no image or audio blocks


def test_mock_used_without_key(monkeypatch: pytest.MonkeyPatch,
                               caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with caplog.at_level(logging.WARNING, logger="sixthai.llm"):
        out = llm.analyse_text(utts())
    assert "MOCK MODE" in caplog.text
    assert out[0]["is_agreement_phrase"] is True and out[0]["commitment_level"] == "firm"
    assert out[1]["text_sentiment"] < 0
    assert llm.analyse_text(utts()) == out  # deterministic


def test_mock_german_agreement() -> None:
    u = [Utterance(0, "S2", 0, 1, "Klingt gut, einverstanden.")]
    out = llm.analyse_text(u, client=llm.MockClient())  # type: ignore[arg-type]
    assert out[0]["is_agreement_phrase"] and out[0]["text_sentiment"] >= 0.3


def test_model_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_MODEL", "some-model")
    c = FakeClient([GOOD])
    llm.analyse_text(utts(), client=c)  # type: ignore[arg-type]
    assert c.calls[0]["model"] == "some-model"


def moments() -> list[Moment]:
    return [Moment(0, 62.0, 64.0, "Sounds good.", "flagged", ["face", "voice"], "medium", 1.0,
                   ["brow lowered at 00:62"])]


DEB = {"summary": "One moment at [01:02] has agreeable words. Cues differ.",
       "point_to_check": "At [01:02] the words were agreeing while voice and face moved differently. You could ask about timing.",
       "next_questions": ["What is the timeline?", "Who else signs off?"],
       "caveats": ["Cues are movements, not feelings."]}


def test_debrief_valid_and_prompt_rules() -> None:
    c = FakeClient([json.dumps(DEB)])
    out = llm.write_debrief(["timing"], moments(), {"lang": "en"}, client=c)  # type: ignore[arg-type]
    assert out["next_questions"] == DEB["next_questions"]
    sysmsg = c.calls[0]["system"].lower()
    assert "lying" in sysmsg and "timestamp" in sysmsg and "emotion" in sysmsg


@pytest.mark.parametrize("patch", [
    {"summary": "One. Two. Three. Four."},
    {"next_questions": ["Only one?"]},
    {"summary": "The speaker was lying at [01:02]."},
    {"point_to_check": "They seem nervous at [01:02]."},
])
def test_debrief_rejects_bad(patch: dict[str, Any]) -> None:
    c = FakeClient([json.dumps(DEB | patch)])
    with pytest.raises(llm.ModelOutputError):
        llm.write_debrief([], moments(), {}, client=c)  # type: ignore[arg-type]


@pytest.mark.parametrize("word", ["honest", "truthful", "uncomfortable", "hesitant", "reluctant",
                                  "worried", "frustrated", "stressed", "doubt", "sceptical",
                                  "skeptical", "lügt", "lüge", "nervös", "Angst", "ängstlich",
                                  "wütend", "ehrlich", "unehrlich", "gestresst"])
def test_new_banned_words_rejected(word: str) -> None:
    patch = {"point_to_check": f"At [01:02] they were {word} about it."}
    c = FakeClient([json.dumps(DEB | patch)] * 3)
    with pytest.raises(llm.ModelOutputError):
        llm.write_debrief([], moments(), {}, client=c)  # type: ignore[arg-type]


def test_prompt_uses_point_to_check_and_not_concern() -> None:
    assert "point_to_check" in llm.DEBRIEF_SYSTEM
    assert "concern" not in llm.DEBRIEF_SYSTEM.lower()
    assert "likely_unspoken" not in llm.DEBRIEF_SYSTEM


def test_debrief_retry_then_ok() -> None:
    c = FakeClient([json.dumps(DEB | {"summary": "They were lying."}), json.dumps(DEB)])
    assert llm.write_debrief([], moments(), {}, client=c)["summary"]  # type: ignore[arg-type]
    assert len(c.calls) == 2


def test_mock_debrief_passes_own_validation() -> None:
    out = llm.write_debrief(["pricing"], moments(), {}, client=llm.MockClient())  # type: ignore[arg-type]
    assert 2 <= len(out["next_questions"]) <= 3
