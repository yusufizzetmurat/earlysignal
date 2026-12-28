from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from app.services.text_hygiene import split_sentences, turkish_lower

PHRASE_DIR = Path(__file__).resolve().parents[2] / "phrase_lists"
LIST_NAMES = ("risk", "positive", "hedge")
NEGATED_WEIGHT = 0.25

_NEGATION = re.compile(
    r"(?<!\w)(bulunmamakta\w*|bulunmamış\w*|yoktur|yok\b|değil\w*|olmamış\w*|olmamakta\w*)"
)
# Negative verb suffix (-ma/-me followed by tense/person/another -ma). A lone -ma/-me is the
# verbal-noun suffix ("dağıtılması", its distribution) and is not negation.
_SUFFIX_NEGATION = re.compile(r"m[ae](m[ae]|m[ıi]ş|z|d[ıi]|y[ae]c|y[ae]n)|m[ıiuü]yor")
# A negation only reaches to the end of its own clause.
_CLAUSE_END = re.compile(r"[,;:]|\s(?:ve|olup|ancak|ama|fakat|ayrıca)\s")
# Words ending in -acak/-ecek that are nouns, not future tense (receivable, payable, ...).
_FUTURE_NOUNS = r"(?!(?:alacak|verecek|içecek|yiyecek)\w*)"
_FORWARD = re.compile(
    r"(?<!\w)(hedefl\w*|bekliyor\w*|bekle\w*|öngör\w*|planla\w*|tahmin\w*)"
    rf"|(?<!\w){_FUTURE_NOUNS}\w+(acak|ecek)\w*"
)
# Turkish softens a final p/ç/t/k before a vowel: temerrüt -> temerrüde, batık -> batığa.
_SOFTENED = {"p": "[pb]", "ç": "[çc]", "t": "[td]", "k": "[kğ]"}
_FIGURE = re.compile(
    r"%\s?\d|\d\s?%|\d[\d.,]*\s*(tl|milyon|milyar|bin|adet|şube|usd|eur|dolar|avro)(?!\w)"
)


@dataclass(frozen=True)
class PhraseHit:
    list_name: str
    phrase: str
    weight: float  # after negation


@dataclass(frozen=True)
class SentenceResult:
    index: int
    text: str
    attribution: float  # > 0 pushes toward risk/negative, < 0 toward positive
    hits: tuple[PhraseHit, ...]
    forward_looking: bool
    has_figure: bool


@dataclass(frozen=True)
class AxisScores:
    sentiment: str
    sentiment_p: float
    confidence: str
    confidence_p: float
    risk: str
    risk_p: float
    forward_guidance: str
    forward_guidance_p: float


@dataclass(frozen=True)
class ScoreResult:
    version: str
    axes: AxisScores
    sentences: tuple[SentenceResult, ...]


@dataclass(frozen=True)
class _Phrase:
    list_name: str
    phrase: str
    weight: float
    pattern: re.Pattern[str]


class KeywordScorer:
    def __init__(self, phrase_dir: Path = PHRASE_DIR) -> None:
        self.phrase_dir = phrase_dir
        self._raw = {
            name: (phrase_dir / f"{name}_phrases.json").read_bytes() for name in LIST_NAMES
        }
        self._phrases: dict[str, list[_Phrase]] = {}
        excludes: list[str] = []
        for name, raw in self._raw.items():
            data = json.loads(raw)
            compiled = [
                _Phrase(
                    name, p["phrase"], float(p["weight"]), _compile(p["phrase"], p.get("pattern"))
                )
                for p in data["phrases"]
            ]
            self._phrases[name] = sorted(compiled, key=lambda p: len(p.phrase), reverse=True)
            excludes.extend(data.get("exclude", []))
        self._excludes = [_compile(e) for e in sorted(excludes, key=len, reverse=True)]

    @cached_property
    def version(self) -> str:
        digest = hashlib.sha256(b"".join(self._raw[name] for name in LIST_NAMES)).hexdigest()
        return f"rules-v1-{digest[:8]}"

    def score(self, text: str) -> ScoreResult | None:
        sentences = [self._score_sentence(i, s) for i, s in enumerate(split_sentences(text))]
        if not sentences:
            return None
        return ScoreResult(self.version, _aggregate(sentences), tuple(sentences))

    def _score_sentence(self, index: int, sentence: str) -> SentenceResult:
        lowered = turkish_lower(sentence)
        masked = lowered
        for pattern in self._excludes:
            masked = _mask(masked, pattern)

        hits: list[PhraseHit] = []
        for name in LIST_NAMES:
            remaining = masked
            for phrase in self._phrases[name]:
                for match in phrase.pattern.finditer(remaining):
                    negated = name != "hedge" and _is_negated(lowered, match, phrase)
                    weight = phrase.weight * (NEGATED_WEIGHT if negated else 1.0)
                    hits.append(PhraseHit(name, phrase.phrase, weight))
                remaining = _mask(remaining, phrase.pattern)

        total = {name: sum(h.weight for h in hits if h.list_name == name) for name in LIST_NAMES}
        attribution = total["risk"] + 0.5 * total["hedge"] - total["positive"]
        return SentenceResult(
            index=index,
            text=sentence,
            attribution=round(attribution, 4),
            hits=tuple(hits),
            forward_looking=_FORWARD.search(lowered) is not None,
            has_figure=_FIGURE.search(lowered) is not None,
        )


def _compile(phrase: str, pattern: str | None = None) -> re.Pattern[str]:
    if pattern:
        return re.compile(pattern)
    return re.compile(
        r"(?<!\w)" + r"\w*\s+".join(_stem(t) for t in turkish_lower(phrase).split()) + r"\w*"
    )


def _stem(token: str) -> str:
    last = token[-1]
    return re.escape(token[:-1]) + _SOFTENED.get(last, re.escape(last))


def _is_negated(lowered: str, match: re.Match[str], phrase: _Phrase) -> bool:
    """Negated by a suffix on the matched word itself, or by a negator later in the clause."""
    last_word = match.group(0).split()[-1]
    stem_length = len(turkish_lower(phrase.phrase).split()[-1])
    if _SUFFIX_NEGATION.search(last_word[stem_length - 1 :]):
        return True
    clause_end = _CLAUSE_END.search(lowered, match.end())
    end = clause_end.start() if clause_end else len(lowered)
    return _NEGATION.search(lowered, match.end(), end) is not None


def _mask(text: str, pattern: re.Pattern[str]) -> str:
    return pattern.sub(lambda m: " " * len(m.group(0)), text)


REFERENCE_SENTENCES = 40


def _aggregate(sentences: list[SentenceResult]) -> AxisScores:
    def weight(name: str) -> float:
        return sum(h.weight for s in sentences for h in s.hits if h.list_name == name)

    risk_w, positive_w, hedge_w = weight("risk"), weight("positive"), weight("hedge")

    length_scale = min(1.0, REFERENCE_SENTENCES / len(sentences))
    risk_p = 1 - math.exp(-risk_w * length_scale / 2)
    risk = "high" if risk_p >= 0.6 else "medium" if risk_p >= 0.3 else "low"

    net = (positive_w - risk_w) / (positive_w + risk_w + 1)
    if net >= 0.25:
        sentiment, sentiment_p = "positive", 0.5 + net / 2
    elif net <= -0.25:
        sentiment, sentiment_p = "negative", 0.5 - net / 2
    else:
        sentiment, sentiment_p = "neutral", 1 - abs(net)

    confidence_p = math.exp(-1.5 * hedge_w / len(sentences))
    confidence = "high" if confidence_p >= 0.66 else "medium" if confidence_p >= 0.4 else "low"

    forward = [s for s in sentences if s.forward_looking]
    if not forward:
        guidance, guidance_p = "absent", 1.0
    else:
        share = sum(s.has_figure for s in forward) / len(forward)
        guidance, guidance_p = ("quantified", share) if share >= 0.5 else ("vague", 1 - share)

    return AxisScores(
        sentiment=sentiment,
        sentiment_p=round(sentiment_p, 4),
        confidence=confidence,
        confidence_p=round(confidence_p, 4),
        risk=risk,
        risk_p=round(risk_p, 4),
        forward_guidance=guidance,
        forward_guidance_p=round(guidance_p, 4),
    )
