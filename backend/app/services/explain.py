"""Plain-language context under event lines and report changes."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from app.services.text_changes import align, is_prose
from app.services.text_hygiene import fold, split_sentences

RULES_PATH = Path(__file__).resolve().parents[2] / "event_rules" / "explainers.yaml"
# plain text per event type; a separate file because version() hashes RULES_PATH and a change there
# re-tags every disclosure, while these texts are only read when a page is served
TYPES_PATH = RULES_PATH.with_name("type_texts.yaml")
# bump when lead_sentence changes its output (disclosures are then re-tagged); a change to
# highlights belongs to text_changes.METHOD_VERSION, which recomputes report comparisons
METHOD = "lead-v1"
LEAD_MAX = 280
HIGHLIGHT_MIN_WORDS = 10
HIGHLIGHTS = 4

# sentences that say nothing about what happened
_BOILERPLATE = re.compile(  # written in Turkish; folded like the text it is matched against
    (
        r"ekte (yer )?al|ekte sunul|gereğince yapılan açıklama|saygılarımızla|kamuoyunun bilgisine"
        r"|mkk tarafından yapılıyor olması|yatırımcılarımızın bilgisine|^not\b"
        r"|teyit ya da tekeffül"
    ).replace("ı", "i")
)
_NOTABLE = re.compile(
    (
        r"devr|devral|satış|satın al|istifa|görevden ayrıl|atan|yapılan|yapılandır|birleş|bölün"
        r"|iptal|temerrüt|dava|soruştur|tedbir|kayyım|konkordato|sermaye artır|ortaklık yapısı"
    ).replace("ı", "i")
)
_HEADING = re.compile(r"(?:\b[A-ZÇĞİÖŞÜ]{2,}\b[\s’'.,]*){3,}")  # three capitalised words in a row
_WORD = re.compile(r"[^\W\d_]+")


class _Explainer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: list[str] = []
    summary: list[str] = []
    text: str
    with_count: str | None = None


class _TypeText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meaning: str
    sentence_own: list[str] | None = None
    sentence_other: list[str]
    count_noun: str | None = None


class _TypesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_topics: list[str]
    generic_titles: list[str] = []
    types: dict[str, _TypeText]


@dataclass(frozen=True)
class TypeText:
    """What an event type is, and the sentences that can head a row about it: ``sentences_own`` for
    the company's own filing, ``sentences_other`` ({filer} once, the filer's name) for someone
    else's."""

    meaning: str
    sentences_own: tuple[str, ...] | None
    sentences_other: tuple[str, ...]
    count_noun: str | None


def _variants(key: str, kind: str, raw: list[str], filer: bool) -> tuple[str, ...]:
    out = tuple(" ".join(v.split()) for v in raw)
    if len(out) < 2:
        raise ValueError(f"{key}: {kind} needs at least two variants")
    for v in out:
        if "{date}" in v:
            raise ValueError(f"{key}: dates belong to the row, not the sentence")
        if v.count("{filer}") != (1 if filer else 0):
            raise ValueError(f"{key}: {kind} names the filer {'once' if filer else 'never'}")
    return out


@cache
def type_texts() -> dict[str, TypeText]:
    spec = _TypesFile.model_validate(yaml.safe_load(TYPES_PATH.read_bytes()))
    out = {}
    for key, t in spec.types.items():
        own = _variants(key, "sentence_own", t.sentence_own, False) if t.sentence_own else None
        # a type only one authority files has no own sentence and no {filer} in the others
        other = _variants(key, "sentence_other", t.sentence_other, own is not None)
        out[key] = TypeText(" ".join(t.meaning.split()), own, other, t.count_noun)
    return out


@cache
def generic_title_patterns() -> tuple[str, ...]:
    """Titles the page does not lead a row with (see ``generic_titles`` in type_texts.yaml)."""
    spec = _TypesFile.model_validate(yaml.safe_load(TYPES_PATH.read_bytes()))
    for p in spec.generic_titles:
        re.compile(p)
    return tuple(spec.generic_titles)


@cache
def _report_topics() -> tuple[re.Pattern[str], ...]:
    spec = _TypesFile.model_validate(yaml.safe_load(TYPES_PATH.read_bytes()))
    return tuple(re.compile(p) for p in spec.report_topics)


def topic_highlights(sentences: list[str]) -> list[str]:
    """The new sentences of a report that speak of risk, a legal matter, going concern or the
    management's own discussion. Nothing else is featured: a committee appointment or an accounting
    policy is new text, not news."""
    return [s for s in sentences if any(p.search(fold(s)) for p in _report_topics())]


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explainers: list[_Explainer]


@cache
def version() -> str:
    return f"{METHOD}-{hashlib.sha256(RULES_PATH.read_bytes()).hexdigest()[:8]}"


_Compiled = tuple[tuple[re.Pattern[str], ...], tuple[re.Pattern[str], ...], str, str | None]


@cache
def _explainers() -> tuple[_Compiled, ...]:
    spec = _File.model_validate(yaml.safe_load(RULES_PATH.read_bytes()))
    out = []
    for e in spec.explainers:
        if not e.subject and not e.summary:
            raise ValueError(f"explainer without patterns: {e.text[:40]!r}")
        compiled = tuple(
            tuple(re.compile(p.replace("ı", "i")) for p in patterns)
            for patterns in (e.subject, e.summary)
        )
        out.append((compiled[0], compiled[1], " ".join(e.text.split()), e.with_count))
    return tuple(out)


_VBTS_STEPS = (  # highest first
    (4, "tek fiyat", "işlemler tek fiyat yöntemiyle yapılıyor"),
    (3, "emir paketi", "emir girişi ve iptali kısıtlanıyor"),
    (2, "brüt takas", "alım satımlar brüt takasla yapılıyor"),
    (1, "açığa sat", "açığa satış ve kredili işlem yasak"),
)
VBTS_RUNGS = {
    1: "Açığa satış ve kredili işlem yasağı",
    2: "Brüt takas",
    3: "Emir paketi tedbiri",
    4: "Tek fiyat yöntemi",
}
_ORDINAL = {1: "Birinci", 2: "İkinci", 3: "Üçüncü", 4: "Dördüncü"}
_VBTS_DATES = re.compile(r"(\d{2}/\d{2}/\d{4}) tarihli işlemlerden.*?(\d{2}/\d{2}/\d{4}) tarihli")


def vbts_step(text: str | None) -> tuple[int, str, str | None] | None:
    """(rung 1-4, what it means, "from–to") of a VBTS notice, read from its first sentence."""
    first = next(iter(split_sentences(text or "")), "")
    f = fold(first)
    if "volatilite bazli tedbir" not in f:
        return None
    for step, key, meaning in _VBTS_STEPS:
        if fold(key) in f:
            dates = _VBTS_DATES.search(first)
            span = f"{dates.group(1)}–{dates.group(2)}" if dates else None
            return step, meaning, span
    return None


def explain(
    subject: str | None, summary: str | None, *, related_count: int, text: str | None = None
) -> str | None:
    step = vbts_step(text)
    if step:
        rung, meaning, span = step
        when = f", {span} arası" if span else ""
        earlier = " Önceki basamaklardaki tedbirler de sürüyor." if rung > 1 else ""
        return (
            "Fiyat çok oynadığı için Borsa bu paya kademeli tedbir uyguluyor. "
            f"{_ORDINAL[rung]} basamak: {meaning}{when}.{earlier}"
        )
    subject_f, summary_f = fold(subject or ""), fold(summary or "")
    for subject_p, summary_p, text, with_count in _explainers():
        if any(p.search(subject_f) for p in subject_p) or any(
            p.search(summary_f) for p in summary_p
        ):
            if with_count and related_count > 1:  # unknown counts are left out, not guessed
                return f"{text} {with_count.format(count=related_count)}"
            return text
    return None


_CODE_LIST = re.compile(r"^\s*([A-Z0-9]{3,6}(?:\s*,\s*[A-Z0-9]{3,6})+)\s*$", re.MULTILINE)


def codes_in_text(text: str | None) -> list[str]:
    match = _CODE_LIST.search(text or "")
    if not match:
        return []
    return list(dict.fromkeys(c.strip() for c in match.group(1).split(",")))


def _shorten(sentence: str) -> str:
    if len(sentence) <= LEAD_MAX:
        return sentence
    return sentence[:LEAD_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def lead_sentence(text: str | None, title: str | None) -> str | None:
    """The first sentence that says something: not boilerplate, not the title again."""
    title_f = fold(title or "").strip(" .")
    sentences = [" ".join(s.split()) for s in split_sentences(text or "")]
    for i, sentence in enumerate(sentences):
        f = fold(sentence)
        if not is_prose(sentence) or _BOILERPLATE.search(f) or not _is_statement(sentence):
            continue
        if title_f and f.strip(" .") == title_f:
            continue
        # "…iletilen bildirimde;" introduces what follows: keep going into it
        while sentence.endswith((";", ":")) and i + 1 < len(sentences):
            i += 1
            sentence = f"{sentence} {sentences[i]}"
        return _shorten(sentence)
    return None


# a statement ends in punctuation or in a Turkish finite verb; form field labels ("… Son Tarih", "…
# Tutarı (TL)") do neither
_FINITE = re.compile(
    r"(d[ıiuü]r|t[ıiuü]r|d[ıiuü]|t[ıiuü]|m[ıiuü]ş|acak|ecek|yor|maktadır|mektedir)$"
)


def _is_statement(sentence: str) -> bool:
    s = sentence.rstrip()
    if s.endswith((".", "!", ";", ":")):
        return True
    last = fold(s.split()[-1]) if s.split() else ""
    return bool(_FINITE.search(last))


def _substantive(sentence: str) -> bool:
    return (
        is_prose(sentence)
        and len(_WORD.findall(sentence)) >= HIGHLIGHT_MIN_WORDS
        and not _HEADING.search(sentence)
        and "✓" not in sentence
    )


def highlights(before: list[str], after: list[str], limit: int = HIGHLIGHTS) -> list[str]:
    """New sentences of a report against the previous one: substantive prose only (no headings or
    table fragments), those naming an action (a transfer, a sale, an exit, an appointment, a
    restructuring) first, then the rest, each group in document order."""
    new = set(align(before, after).new)
    picked = [s for s in after if s in new and _substantive(s)]
    ranked = sorted(picked, key=lambda s: not _NOTABLE.search(fold(s)))  # stable: keeps order
    return [_shorten(s) for s in ranked[:limit]]
