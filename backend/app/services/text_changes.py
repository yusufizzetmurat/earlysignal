"""What changed between two reports of the same kind, sentence by sentence."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Disclosure, DisclosureAttachment, TextChange
from app.services.keyword_scorer import KeywordScorer
from app.services.report_identity import (
    FINANCIAL,
    FINANCIAL_SUBJECT,
    REPORT_SUBJECT_NAMES,
    TERMS,
    ReportIdentity,
    identity_of,
    is_report_subject,
    previous_period,
    year_ago_period,
)
from app.services.text_hygiene import split_sentences, turkish_lower

log = logging.getLogger(__name__)

# bump when alignment, highlights, pairing or scope change
METHOD_VERSION = "align-v1"
REPORT_SUBJECTS = ("faaliyet raporu%", "finansal rapor%")
MIN_WORDS = 6
EDIT_OVERLAP = 0.7  # word-set Jaccard at or above which two sentences are the same, edited

_WORD = re.compile(r"[^\W\d_]+")
_DIGIT_GROUP = re.compile(r"\d[\d.,/%]*")
_MASK = re.compile(r"[\d.,/%()\-–]+")


def is_prose(sentence: str) -> bool:
    """A real sentence: enough words, mostly letters, not an all-caps heading or a table row
    (several figures, or the "--" placeholders of statement tables)."""
    words = _WORD.findall(sentence)
    if len(words) < MIN_WORDS or "--" in sentence:
        return False
    letters = [c for c in sentence if c.isalpha()]
    visible = [c for c in sentence if not c.isspace()]
    if len(letters) < 0.6 * len(visible):
        return False
    if sum(c.isupper() for c in letters) > 0.5 * len(letters):
        return False
    return len(_DIGIT_GROUP.findall(sentence)) <= 3


def prose_sentences(text: str) -> list[str]:
    return [s for s in split_sentences(text) if is_prose(s)]


def _key(sentence: str) -> str:
    return " ".join(_MASK.sub("#", turkish_lower(sentence)).split())


def _words(sentence: str) -> frozenset[str]:
    return frozenset(_WORD.findall(turkish_lower(sentence)))


@dataclass
class Alignment:
    total: int
    unchanged: int = 0
    edited: int = 0
    new: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def new_share(self) -> float:
        return len(self.new) / self.total if self.total else 0.0

    @property
    def removed_share(self) -> float:
        kept = self.unchanged + self.edited + len(self.removed)
        return len(self.removed) / kept if kept else 0.0


def align(before: list[str], after: list[str]) -> Alignment:
    result = Alignment(total=len(after))
    remaining: dict[str, list[str]] = defaultdict(list)
    for sentence in before:
        remaining[_key(sentence)].append(sentence)
    unmatched_after = []
    for sentence in after:
        same = remaining.get(_key(sentence))
        if same:  # one earlier sentence per match: repeated boilerplate counts once each
            same.pop()
            result.unchanged += 1
        else:
            unmatched_after.append(sentence)
    candidates = [(s, _words(s)) for group in remaining.values() for s in group]
    for sentence in unmatched_after:
        words = _words(sentence)
        best, best_score = -1, 0.0
        for i, (_, other) in enumerate(candidates):
            union = len(words | other)
            score = len(words & other) / union if union else 0.0
            if score > best_score:
                best, best_score = i, score
        if best_score >= EDIT_OVERLAP:
            result.edited += 1
            candidates.pop(best)
        else:
            result.new.append(sentence)
    result.removed = [s for s, _ in candidates]
    return result


# A combined report text can hold the Turkish and the English PDF of one report. Sentences are only
# aligned within the language the later report is mostly written in.
MIN_LANGUAGE_SENTENCES = 5
_ENGLISH = frozenset(
    [
        "the",
        "and",
        "of",
        "to",
        "that",
        "is",
        "for",
        "with",
        "by",
        "are",
        "was",
        "were",
        "has",
        "have",
        "which",
        "this",
        "from",
        "its",
        "not",
        "as",
    ]
)
_TURKISH = frozenset(
    [
        "ve",
        "bir",
        "bu",
        "için",
        "ile",
        "olan",
        "olarak",
        "da",
        "de",
        "ki",
        "gibi",
        "daha",
        "çok",
        "tarafından",
        "ise",
        "ancak",
        "her",
        "veya",
        "kadar",
    ]
)
_TURKISH_LETTERS = frozenset("çğıöşüÇĞİÖŞÜ")


def sentence_language(sentence: str) -> str | None:
    words = _WORD.findall(turkish_lower(sentence))
    english = sum(w in _ENGLISH for w in words)
    turkish = sum(w in _TURKISH for w in words) + (
        2 if any(c in _TURKISH_LETTERS for c in sentence) else 0
    )
    if english > turkish:
        return "en"
    return "tr" if turkish > english else None


def dominant_language(sentences: list[str]) -> str:
    counts = {"tr": 0, "en": 0}
    for sentence in sentences:
        language = sentence_language(sentence)
        if language:
            counts[language] += 1
    return "en" if counts["en"] > counts["tr"] else "tr"


def in_language(sentences: list[str], language: str) -> list[str]:
    """The sentences written in that language, and those that say nothing about it."""
    return [s for s in sentences if sentence_language(s) in (language, None)]


MIN_REAL_CHARS = 1000  # a report's text is at least this long; the HTML form alone is not
MAX_FLAGGED = 40
COMPARED_SUBJECTS = REPORT_SUBJECT_NAMES

OK = "ok"
FIRST = "first"  # no earlier report of this kind at all
MISSING = "missing"  # the previous period's report is not in the data
WAITING = "waiting"  # the previous period's report is there, its text not read yet
UNREAD = "unread"  # its text was processed and holds nothing to read
SUPERSEDED = "superseded"  # a later filing replaced this one for its period
UNIDENTIFIED = "unidentified"  # the period or the reporting entity cannot be read
LANGUAGE = "language"  # the previous report has no text in this report's language

_ORDER = case(
    *((func.lower(func.trim(Disclosure.report_term)) == term, n) for term, n in TERMS.items()),
    else_=None,
)


@dataclass
class Pairing:
    state: str
    identity: ReportIdentity | None = None
    previous: Disclosure | None = None
    year_ago: Disclosure | None = None


def _is_compared_subject() -> Any:
    return or_(*(Disclosure.subject.ilike(name) for name in COMPARED_SUBJECTS))


async def _identity(session: AsyncSession, disclosure: Disclosure) -> ReportIdentity | None:
    names = (
        await session.scalars(
            select(DisclosureAttachment.file_name)
            .where(DisclosureAttachment.disclosure_id == disclosure.id)
            .order_by(DisclosureAttachment.position)
        )
    ).all()
    return identity_of(
        disclosure.subject,
        disclosure.report_year,
        disclosure.report_term,
        disclosure.raw_text,
        list(names),
    )


async def text_state(session: AsyncSession, disclosure: Disclosure) -> str:
    """ "text": the report's own text is stored; WAITING: only its listing was imported; UNREAD:
    there was a body or a file and nothing readable came out of it."""
    if disclosure.parsed_text and len(disclosure.parsed_text) >= MIN_REAL_CHARS:
        return "text"
    files = await session.scalar(
        select(func.count()).where(DisclosureAttachment.disclosure_id == disclosure.id)
    )
    return UNREAD if files or disclosure.raw_text or disclosure.parsed_text else WAITING


def _same_family(disclosure: Disclosure, identity: ReportIdentity) -> Any:
    """Reports of one company that can be of the same kind: the same KAP subject (konsolide and solo
    activity reports have their own; financial reports share one)."""
    return and_(
        Disclosure.company_id == disclosure.company_id,
        func.lower(func.trim(Disclosure.subject))
        == (
            FINANCIAL_SUBJECT
            if identity.kind == FINANCIAL
            else (disclosure.subject or "").strip().lower()
        ),
    )


async def _reports_of_period(
    session: AsyncSession,
    disclosure: Disclosure,
    identity: ReportIdentity,
    period: tuple[int, int],
    cutoff: datetime | None = None,
) -> list[tuple[Disclosure, ReportIdentity]]:
    """Every filing of the company that is this kind of report of the entity for the period, oldest
    first: the report and its re-filings."""
    query = (
        select(Disclosure)
        .where(
            _same_family(disclosure, identity),
            Disclosure.report_year == period[0],
            _ORDER.is_not_distinct_from(period[1]),
        )
        .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    rows = await session.scalars(query)
    out = []
    for row in rows:
        found = identity if row.id == disclosure.id else await _identity(session, row)
        if found is not None and (found.kind, found.entity) == (identity.kind, identity.entity):
            out.append((row, found))
    return out


async def _report_of(
    session: AsyncSession,
    disclosure: Disclosure,
    identity: ReportIdentity,
    period: tuple[int, int],
    cutoff: datetime | None = None,
) -> tuple[str, Disclosure | None]:
    """The report of a period: the latest filing of it that has its text; otherwise why there is
    none."""
    best: Disclosure | None = None
    waiting = unread = False
    for row, _ in await _reports_of_period(session, disclosure, identity, period, cutoff):
        state = await text_state(session, row)
        if state == "text":
            best = row
        elif state == WAITING:
            waiting = True
        else:
            unread = True
    if best is not None:
        return OK, best
    if waiting:
        return WAITING, None
    return (UNREAD if unread else MISSING), None


def _before(identity: ReportIdentity) -> Any:
    return or_(
        Disclosure.report_year < identity.year,
        and_(Disclosure.report_year == identity.year, identity.term > _ORDER),
    )


async def resolve(
    session: AsyncSession, disclosure: Disclosure, cutoff: datetime | None = None
) -> Pairing:
    """What a report is compared with: the report of the previous period and the one of the same
    period a year earlier, of the same company, entity and kind. Never the other entity's report of
    the same period, a re-filing, or a report whose text is not read."""
    identity = await _identity(session, disclosure)
    if identity is None:
        return Pairing(UNIDENTIFIED)
    _, own = await _report_of(session, disclosure, identity, identity.period, cutoff)
    if own is not None and own.id != disclosure.id:
        return Pairing(SUPERSEDED, identity)
    state, previous = await _report_of(
        session, disclosure, identity, previous_period(identity), cutoff
    )
    if previous is None:
        if state == MISSING:
            seen = select(Disclosure.id).where(
                _same_family(disclosure, identity), _before(identity)
            )
            if cutoff is not None:
                seen = seen.where(Disclosure.published_at <= cutoff)
            earlier = await session.scalar(seen.limit(1))
            state = MISSING if earlier is not None else FIRST
        return Pairing(state, identity)
    _, year_ago = await _report_of(session, disclosure, identity, year_ago_period(identity), cutoff)
    if year_ago is not None and year_ago.id == previous.id:
        year_ago = None
    return Pairing(OK, identity, previous, year_ago)


async def comparison_label(session: AsyncSession, disclosure: Disclosure) -> str | None:
    """What a report is, in plain words, for "… ile karşılaştırıldı"."""
    identity = await _identity(session, disclosure)
    return identity.label if identity is not None else None


async def comparison_visible(
    session: AsyncSession, disclosure: Disclosure, change: TextChange, cutoff: datetime | None
) -> bool:
    if cutoff is None:
        return True
    if change.compared_to is None:
        return False
    earlier = await session.get(Disclosure, change.compared_to)
    if earlier is None or earlier.published_at > cutoff:
        return False
    pairing = await resolve(session, disclosure, cutoff)
    wanted = pairing.previous if change.comparison == "previous" else pairing.year_ago
    return wanted is not None and wanted.id == change.compared_to


PENDING_NOTES = (FIRST, MISSING, WAITING, UNREAD, UNIDENTIFIED)


async def unpaired_reports(
    session: AsyncSession,
    company_id: Any,
    cutoff: datetime | None,
    shown: set[Any],
    limit: int = 40,
) -> list[tuple[Disclosure, str, str | None]]:
    query = (
        select(Disclosure)
        .where(
            Disclosure.company_id == company_id,
            Disclosure.report_year.is_not(None),
            _is_compared_subject(),
            Disclosure.parsed_text.is_not(None),
            func.length(Disclosure.parsed_text) >= MIN_REAL_CHARS,
        )
        .order_by(Disclosure.published_at.desc(), Disclosure.kap_disclosure_index.desc())
        .limit(limit)
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    out = []
    for d in (await session.scalars(query)).all():
        if d.id in shown:
            continue
        note = await change_note(session, d, cutoff)
        if note in PENDING_NOTES:
            out.append((d, note, await comparison_label(session, d)))
    return out


async def change_note(
    session: AsyncSession, disclosure: Disclosure, cutoff: datetime | None = None
) -> str | None:
    """Why a report with its text has no comparison (the page says so); None when it has one or is
    not a report."""
    if not is_report_subject(disclosure.subject):
        return None
    if await text_state(session, disclosure) != "text":
        return None
    stored = (
        await session.scalars(
            select(TextChange).where(
                TextChange.disclosure_id == disclosure.id,
                TextChange.method_version == METHOD_VERSION,
                TextChange.comparison == "previous",
            )
        )
    ).first()
    if (
        stored is not None
        and stored.compared_to is not None
        and await comparison_visible(session, disclosure, stored, cutoff)
    ):
        return None
    pairing = await resolve(session, disclosure, cutoff)
    if pairing.state != OK:
        return pairing.state
    # a later re-filing can also be why the stored comparison is empty
    current = await resolve(session, disclosure)
    return LANGUAGE if stored is not None and current.state == OK else None


@dataclass
class ChangeStats:
    compared: int = 0  # stored: a comparison, or the reason there is none
    waiting: int = 0  # the previous report's text is still to come: next run
    failed: int = 0
    remaining: int = 0  # not reached this run


BATCH = 100


async def compute_changes(
    session: AsyncSession, scorer: KeywordScorer, limit: int = 500
) -> ChangeStats:
    """Compare every own report with its text, not yet compared (this method version), with the
    report of the previous period and of the same period a year earlier."""
    done = select(TextChange.disclosure_id).where(
        TextChange.method_version == METHOD_VERSION, TextChange.comparison == "previous"
    )
    pending = select(Disclosure).where(
        Disclosure.company_id.is_not(None),
        Disclosure.parsed_text.is_not(None),
        func.length(Disclosure.parsed_text) >= MIN_REAL_CHARS,
        Disclosure.report_year.is_not(None),
        _is_compared_subject(),
        Disclosure.id.not_in(done),
    )
    order = (Disclosure.published_at, Disclosure.kap_disclosure_index)
    stats = ChangeStats()
    cursor: tuple[Any, Any] | None = None
    while stats.compared + stats.failed < limit:
        page = pending.order_by(*order).limit(BATCH)
        if cursor is not None:
            page = page.where(tuple_(*order) > cursor)
        batch = (await session.scalars(page)).all()
        if not batch:
            break
        for disclosure in batch:
            cursor = (disclosure.published_at, disclosure.kap_disclosure_index)
            try:
                async with session.begin_nested():
                    if await _compare(session, scorer, disclosure):
                        stats.compared += 1
                    else:
                        stats.waiting += 1
            except Exception:  # one bad filing must not stop the rest (or the scoring task)
                log.exception(
                    "text changes for disclosure %s failed", disclosure.kap_disclosure_index
                )
                stats.failed += 1
    await session.flush()
    total = await session.scalar(select(func.count()).select_from(pending.subquery()))
    stats.remaining = max(0, (total or 0) - stats.waiting - stats.failed - stats.compared)
    if stats.remaining:
        log.info("text changes: %d filings left for the next run", stats.remaining)
    return stats


async def _compare(session: AsyncSession, scorer: KeywordScorer, disclosure: Disclosure) -> bool:
    """Store the comparisons for one report, or why there is none; False if it has to wait for the
    previous report's text."""
    pairing = await resolve(session, disclosure)
    if pairing.state == WAITING:
        return False
    after = prose_sentences(disclosure.parsed_text or "")
    previous, year_ago = pairing.previous, pairing.year_ago
    if previous is not None:
        language = dominant_language(after)
        after = in_language(after, language)
        before = in_language(prose_sentences(previous.parsed_text or ""), language)
        if len(before) < MIN_LANGUAGE_SENTENCES <= len(after):
            previous = year_ago = None  # nothing of the previous report in this language
        else:
            await _store(session, scorer, disclosure.id, "previous", previous, before, after)
            if year_ago is not None:
                ago = in_language(prose_sentences(year_ago.parsed_text or ""), language)
                if len(ago) >= MIN_LANGUAGE_SENTENCES:
                    await _store(session, scorer, disclosure.id, "year_ago", year_ago, ago, after)
    if previous is None:
        await _store(session, scorer, disclosure.id, "previous", None, [], after)
    if pairing.identity is not None and pairing.state != SUPERSEDED:
        await _invalidate_dependents(session, disclosure, pairing)
    return True


async def _invalidate_dependents(
    session: AsyncSession, disclosure: Disclosure, pairing: Pairing
) -> None:
    """A report that arrived (or changed) may be the right predecessor of later ones, and replaces
    its own earlier filings: their comparisons are made again."""
    identity = pairing.identity
    assert identity is not None
    drop: list[Any] = [
        row.id
        for row, _ in await _reports_of_period(session, disclosure, identity, identity.period)
        if row.id != disclosure.id
    ]
    later = await session.scalars(
        select(Disclosure.id)
        .join(TextChange, TextChange.disclosure_id == Disclosure.id)
        .where(
            Disclosure.company_id == disclosure.company_id,
            _is_compared_subject(),
            TextChange.method_version == METHOD_VERSION,
            or_(TextChange.compared_to.is_(None), TextChange.compared_to != disclosure.id),
            or_(
                Disclosure.report_year == identity.year + 1,
                and_(Disclosure.report_year == identity.year, identity.term < _ORDER),
            ),
        )
    )
    drop.extend(later)
    if drop:
        await session.execute(
            delete(TextChange).where(
                TextChange.disclosure_id.in_(drop), TextChange.method_version == METHOD_VERSION
            )
        )


def highlights(before: list[str], after: list[str]) -> list[str]:
    from app.services.explain import highlights as pick  # explain imports this module

    return pick(before, after)


async def _store(
    session: AsyncSession,
    scorer: KeywordScorer,
    disclosure_id: Any,
    comparison: str,
    earlier: Disclosure | None,
    before: list[str],
    after: list[str],
) -> None:
    result = align(before, after) if earlier is not None else Alignment(total=len(after))
    flagged = []
    if earlier is not None:
        for sentence in result.new:
            scored = scorer.score(sentence)
            if scored is None:
                continue
            hits = [h for s in scored.sentences for h in s.hits]
            risk = sum(h.weight for h in hits if h.list_name == "risk")
            hedge = sum(h.weight for h in hits if h.list_name == "hedge")
            if risk or hedge:
                flagged.append({"text": sentence, "risk": risk, "hedge": hedge})
        flagged.sort(key=lambda f: -(float(f["risk"]) + float(f["hedge"])))
    await session.execute(
        insert(TextChange)
        .values(
            disclosure_id=disclosure_id,
            compared_to=earlier.id if earlier is not None else None,
            comparison=comparison,
            method_version=METHOD_VERSION,
            prose_sentences=len(after),
            unchanged=result.unchanged,
            edited=result.edited,
            new_count=len(result.new),
            removed_count=len(result.removed),
            new_share=round(result.new_share, 4),
            removed_share=round(result.removed_share, 4),
            flagged_new=flagged[:MAX_FLAGGED],
            flagged_count=len(flagged),
            highlights=highlights(before, after) if earlier is not None else [],
        )
        .on_conflict_do_nothing()
    )
