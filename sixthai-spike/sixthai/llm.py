"""Text layer. Only text and numbers are ever sent to the model, never audio or images."""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Protocol

from .types import Moment, Utterance

log = logging.getLogger("sixthai.llm")

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_RETRIES = 2  # retries after the first attempt
COMMITMENT_LEVELS = ("none", "soft", "firm")

# Words that must never appear in model output as facts about a person.
BANNED_WORDS = (
    "lying", "lied", "lie", "liar", "deceit", "deceive", "deceptive", "dishonest",
    "angry", "afraid", "nervous", "anxious", "fear", "scared", "furious",
    "sad", "upset", "happy", "ashamed", "guilty", "contempt", "disgust",
    "honest", "truthful", "uncomfortable", "hesitant", "reluctant", "worried", "frustrated",
    "stressed", "doubt", "sceptical", "skeptical",
    "lügt", "lüge", "nervös", "Angst", "ängstlich", "wütend", "ehrlich", "unehrlich",
    "gestresst",
)
_BANNED_RE = re.compile(r"\b(" + "|".join(BANNED_WORDS) + r")\b", re.IGNORECASE)

ANALYSE_SYSTEM = (
    "You label short utterances from a business call. The text may be German or English. "
    "Reply in the language-neutral JSON format only. You receive a JSON list of objects with "
    "'id' and 'text'. Return ONLY a JSON object, no prose, no code fences, of the form "
    '{"results": [{"id": <int>, "text_sentiment": <number from -1 to 1>, '
    '"commitment_level": "none"|"soft"|"firm", "topic": "<at most 3 words>", '
    '"is_agreement_phrase": <true|false>}]}. '
    "text_sentiment scores only the words on the page: -1 clearly negative wording, 0 neutral, "
    "1 clearly positive wording. commitment_level is firm for a concrete promise or decision, "
    "soft for a hedged or vague intent, none otherwise. is_agreement_phrase is true for short "
    "agreement such as 'sounds good', 'yes, agreed', 'klingt gut', 'einverstanden'. "
    "Return one result for every id. Do not describe the speaker's inner state."
)

DEBRIEF_SYSTEM = (
    "You write a short debrief of a call for the person who was on it. You receive JSON with "
    "topics, moments to check (each with a timestamp in seconds, a quote and observed "
    "movement cues) and call metadata. Return ONLY a JSON object, no prose, no code fences: "
    '{"summary": "<at most 3 sentences>", "point_to_check": "<one sentence>", '
    '"next_questions": ["<open question>", ...], "caveats": ["<caveat>", ...]}. '
    "Rules. Give 2 to 3 open next_questions. Every claim in every field must cite a timestamp "
    "in the form [mm:ss] taken from the input. Never name an emotion as a fact. Never state or "
    "imply that anyone is lying or being dishonest. Describe only observed movements and words, "
    "and write point_to_check as one possibility to ask about, in this form: 'At [mm:ss] the words "
    "were agreeing while voice and face moved differently. You could ask about X.' Caveats must "
    "say that cues are movements, not feelings, and note the small sample if the input is small. "
    "Short plain sentences. No dashes used as punctuation."
)


class SchemaError(ValueError):
    """One piece of model output breaks the schema."""


class ModelOutputError(ValueError):
    """Raised when the model output is still invalid after all retries."""


class _Messages(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class Client(Protocol):
    messages: _Messages


# ---------------------------------------------------------------- mock client

_POS = ("great", "good", "yes", "agree", "sure", "perfect", "happy to", "love", "excellent",
        "gut", "ja", "genau", "super", "einverstanden", "klar", "prima", "gerne", "passt")
_NEG = ("no", "not", "never", "problem", "concern", "worry", "bad", "unfortunately", "can't",
        "cannot", "nein", "nicht", "leider", "kein", "schwierig", "problem")
_AGREE = ("sounds good", "i agree", "agreed", "that works", "deal", "sounds great", "klingt gut",
          "einverstanden", "das passt", "machen wir", "ja, gerne",
          "sounds interesting", "makes sense", "let's do it", "lets do it", "interesting")
_FIRM = ("we will", "i will", "we'll", "i'll", "by friday", "tomorrow", "next week", "wir werden",
         "ich werde", "bis freitag", "morgen", "definitely")
_SOFT = ("maybe", "might", "could", "perhaps", "try", "vielleicht", "könnte", "versuchen", "see")
_STOP = {"the", "a", "an", "and", "or", "to", "of", "in", "is", "it", "that", "we", "i", "you",
         "for", "on", "with", "das", "der", "die", "und", "ist", "ich", "wir", "es", "ein",
         "eine", "zu", "mit", "für", "yes", "no", "so", "be", "are", "this", "but", "not"}


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", text) for w in words)


def _mock_label(text: str) -> dict[str, Any]:
    low = text.lower()
    pos = sum(1 for w in _POS if _has(low, (w,)))
    neg = sum(1 for w in _NEG if _has(low, (w,)))
    sentiment = max(-1.0, min(1.0, 0.4 * (pos - neg)))
    agreement = _has(low, _AGREE)
    if agreement:
        sentiment = max(sentiment, 0.5)
    if _has(low, _FIRM):
        commit = "firm"
    elif _has(low, _SOFT):
        commit = "soft"
    else:
        commit = "none"
    words = [w for w in re.findall(r"[\w']+", low) if w not in _STOP and len(w) > 2]
    topic = " ".join(words[:2]) if words else "general"
    return {"text_sentiment": round(sentiment, 2), "commitment_level": commit,
            "topic": topic, "is_agreement_phrase": agreement}


class _Block:
    def __init__(self, text: str) -> None:
        self.text = text
        self.type = "text"


class _Response:
    def __init__(self, text: str) -> None:
        self.content = [_Block(text)]


class _MockMessages:
    def create(self, **kwargs: Any) -> _Response:
        payload = json.loads(kwargs["messages"][-1]["content"].split("\n", 1)[1])
        if kwargs.get("system", "").startswith("You write a short debrief"):
            return _Response(json.dumps(self._debrief(payload)))
        results = [{"id": u["id"], **_mock_label(u["text"])} for u in payload]
        return _Response(json.dumps({"results": results}))

    @staticmethod
    def _debrief(payload: dict[str, Any]) -> dict[str, Any]:
        moments = payload.get("moments", [])
        topics = payload.get("topics", [])

        def stamp(sec: float) -> str:
            return f"[{int(sec) // 60:02d}:{int(sec) % 60:02d}]"

        if moments:
            first = moments[0]
            summary = (f"{len(moments)} moments are worth checking, the first at "
                       f"{stamp(first['start'])}.")
            point = (f"At {stamp(first['start'])} the words were agreeing while voice and "
                       "face moved differently. You could ask about the timing.")
        else:
            summary = "No moments were flagged in this call [00:00]."
            point = "Nothing to report [00:00]."
        topic_line = ", ".join(topics[:3]) if topics else "none found"
        return {
            "summary": summary + f" Topics: {topic_line} [00:00].",
            "point_to_check": point,
            "next_questions": [
                "What would need to be true for this to go ahead as discussed?",
                "Is there anything about the timing that has not been said yet?",
            ],
            "caveats": ["Cues are movements, not feelings. Check with the person.",
                        "Mock mode: these lines come from keyword rules, not a model."],
        }


class MockClient:
    """Deterministic keyword client with the same shape as the Anthropic client."""

    def __init__(self) -> None:
        self.messages = _MockMessages()


def get_client(client: Client | None = None) -> Client:
    if client is not None:
        return client
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.warning("ANTHROPIC_API_KEY is not set: MOCK MODE is active (keyword rules, no model)")
        return MockClient()  # type: ignore[return-value]
    import anthropic

    return anthropic.Anthropic()  # type: ignore[return-value]


# ---------------------------------------------------------------- validation

def validate_utterance_result(item: Any) -> dict[str, Any]:
    """Return a cleaned result or raise ValueError."""
    if not isinstance(item, dict):
        raise SchemaError("result is not an object")
    s = item.get("text_sentiment")
    if isinstance(s, bool) or not isinstance(s, (int, float)) or not -1.0 <= float(s) <= 1.0:
        raise SchemaError("text_sentiment must be a number from -1 to 1")
    if item.get("commitment_level") not in COMMITMENT_LEVELS:
        raise SchemaError("commitment_level must be none, soft or firm")
    topic = item.get("topic")
    if not isinstance(topic, str) or not topic.strip() or len(topic.split()) > 3:
        raise SchemaError("topic must be 1 to 3 words")
    if not isinstance(item.get("is_agreement_phrase"), bool):
        raise SchemaError("is_agreement_phrase must be a boolean")
    return {"text_sentiment": float(s), "commitment_level": item["commitment_level"],
            "topic": topic.strip(), "is_agreement_phrase": item["is_agreement_phrase"]}


def validate_batch(raw: Any, expected_ids: set[int]) -> dict[int, dict[str, Any]]:
    if not isinstance(raw, dict) or not isinstance(raw.get("results"), list):
        raise SchemaError("top level must be an object with a 'results' list")
    out: dict[int, dict[str, Any]] = {}
    for item in raw["results"]:
        if not isinstance(item, dict) or isinstance(item.get("id"), bool) \
                or not isinstance(item.get("id"), int):
            raise SchemaError("every result needs an integer id")
        out[item["id"]] = validate_utterance_result(item)
    missing = expected_ids - set(out)
    if missing:
        raise SchemaError(f"missing ids: {sorted(missing)}")
    return {i: out[i] for i in expected_ids}


def validate_debrief(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise SchemaError("debrief must be an object")
    summary = raw.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise SchemaError("summary must be text")
    if len([s for s in re.split(r"(?<=[.!?])\s+", summary.strip()) if s]) > 3:
        raise SchemaError("summary has more than 3 sentences")
    point = raw.get("point_to_check")
    if not isinstance(point, str) or not point.strip():
        raise SchemaError("point_to_check must be text")
    qs = raw.get("next_questions")
    if not isinstance(qs, list) or not 2 <= len(qs) <= 3 or not all(
            isinstance(q, str) and q.strip() for q in qs):
        raise SchemaError("next_questions must be 2 to 3 strings")
    cav = raw.get("caveats")
    if not isinstance(cav, list) or not cav or not all(isinstance(c, str) for c in cav):
        raise SchemaError("caveats must be a non-empty list of strings")
    text = " ".join([summary, point, *qs, *cav])
    hit = _BANNED_RE.search(text)
    if hit:
        raise SchemaError(f"banned word in output: {hit.group(0)}")
    if chr(0x2014) in text or chr(0x2013) in text:
        raise SchemaError("dashes are not allowed")
    return {"summary": summary.strip(), "point_to_check": point.strip(),
            "next_questions": [q.strip() for q in qs], "caveats": [c.strip() for c in cav]}


# ---------------------------------------------------------------- calling

def _parse_json(text: str) -> Any:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return json.loads(t)


def _ask(client: Client, system: str, user: str, validate: Any, max_tokens: int = 4096) -> Any:
    model = os.environ.get("ANTHROPIC_MODEL", DEFAULT_MODEL)
    messages = [{"role": "user", "content": user}]
    last_err = "unknown"
    for attempt in range(MAX_RETRIES + 1):
        resp = client.messages.create(model=model, max_tokens=max_tokens, system=system,
                                      messages=messages)
        text = "".join(getattr(b, "text", "") for b in resp.content)
        try:
            return validate(_parse_json(text))
        except (ValueError, TypeError) as e:  # json errors are ValueError
            last_err = str(e)
            log.warning("invalid model output (attempt %d): %s", attempt + 1, last_err)
            messages = [
                {"role": "user", "content": user},
                {"role": "assistant", "content": text or "{}"},
                {"role": "user", "content": f"Invalid: {last_err}. Reply again with ONLY the "
                                            "corrected JSON object."},
            ]
    raise ModelOutputError(f"model output invalid after {MAX_RETRIES + 1} attempts: {last_err}")


def analyse_text(utterances: list[Utterance], client: Client | None = None,
                 batch_size: int = 40) -> dict[int, dict[str, Any]]:
    """Per utterance index: text_sentiment, commitment_level, topic, is_agreement_phrase."""
    cl = get_client(client)
    result: dict[int, dict[str, Any]] = {}
    for i in range(0, len(utterances), batch_size):
        chunk = utterances[i:i + batch_size]
        ids = {u.index for u in chunk}
        payload = json.dumps([{"id": u.index, "text": u.text} for u in chunk],
                             ensure_ascii=False)
        user = "Label these utterances. JSON input follows.\n" + payload
        result.update(_ask(cl, ANALYSE_SYSTEM, user, lambda raw, ids=ids: validate_batch(raw, ids)))
    return result


def write_debrief(topics: list[str], moments: list[Moment], meta: dict[str, Any],
                  client: Client | None = None) -> dict[str, Any]:
    """Short debrief from text and numbers only."""
    cl = get_client(client)
    payload = {
        "topics": topics,
        "meta": {k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool))},
        "moments": [{"start": round(m.start, 1), "end": round(m.end, 1), "quote": m.quote,
                     "channels": m.channels, "confidence": m.confidence, "cues": m.cues}
                    for m in moments if m.kind == "flagged"],
    }
    user = "Write the debrief. JSON input follows.\n" + json.dumps(payload, ensure_ascii=False)
    return _ask(cl, DEBRIEF_SYSTEM, user, validate_debrief, max_tokens=1500)
