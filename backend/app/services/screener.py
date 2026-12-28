"""The screener: ready-made questions and the companies behind each."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ARRAY, Select, Text, column, func, or_, select, tuple_, values
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany
from app.services.company_matcher import ISTANBUL
from app.services.event_files import file_id, file_key
from app.services.event_radar import (
    TEXT_DEPENDENT_TYPES,
    about_company,
    current_tags,
    event_types,
)
from app.services.market import TopDevelopment, _fill_top_files
from app.services.screener_state import Found, Pick, extension_picks, measure_picks, yip_picks

QUESTIONS_PATH = Path(__file__).resolve().parents[1] / "content" / "screener.yaml"
PERIODS = (30, 90)
Sort = Literal["date", "ticker"]
MAX_LIMIT = 50
MAX_TYPES = 8
# the share of the last 90 days stored from KAP's list alone above which the page says the counts of
# the types only a text tells may be low
TEXTS_PENDING_SHARE = 0.05


Kind = Literal["events", "yip", "measure", "extension"]


class _Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    kind: Kind = "events"
    group: str
    title: str
    sentence: str
    rule: str
    types: list[str]


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid")

    groups: dict[str, str]
    questions: list[_Question]


@dataclass(frozen=True)
class Question:
    key: str
    kind: Kind
    group: str
    title: str
    sentence: str  # "{n} şirkette ...": the page puts the period in front
    rule: str  # one plain sentence on which companies the list holds
    types: tuple[str, ...]

    @property
    def lower_bound(self) -> bool:
        """Some of its types are told only by a filing's text, which not every import
        carries: its count is then a lower bound (event_radar.TEXT_DEPENDENT_TYPES)."""
        return self.kind == "events" and bool(set(self.types) & TEXT_DEPENDENT_TYPES)

    @property
    def stateful(self) -> bool:
        return self.kind == "measure"


@cache
def _spec() -> tuple[str, dict[str, str], tuple[Question, ...]]:
    raw = QUESTIONS_PATH.read_bytes()
    spec = _File.model_validate(yaml.safe_load(raw))
    known = event_types()
    questions = []
    for q in spec.questions:
        if q.group not in spec.groups:
            raise ValueError(f"{q.key}: unknown group {q.group}")
        if "{n}" not in q.sentence:
            raise ValueError(f"{q.key}: the sentence carries the count as {{n}}")
        for t in q.types:
            if t not in known or known[t].severity == "recurring":
                raise ValueError(f"{q.key}: {t} is not a notable event type")
        questions.append(
            Question(q.key, q.kind, q.group, q.title, q.sentence, q.rule, tuple(q.types))
        )
    if len({q.key for q in questions}) != len(questions):
        raise ValueError("question keys must be unique")
    return hashlib.sha1(raw).hexdigest()[:10], spec.groups, tuple(questions)


def questions() -> tuple[Question, ...]:
    return _spec()[2]


def groups() -> dict[str, str]:
    return _spec()[1]


def known_types(types: list[str]) -> list[str]:
    """The types of a search, or ValueError: each must exist and be a notable one."""
    tags = event_types()
    if not types or len(types) > MAX_TYPES:
        raise ValueError("types")
    bad = [t for t in types if t not in tags or tags[t].severity == "recurring"]
    if bad:
        raise ValueError(f"unknown or recurring type: {bad[0]}")
    return list(dict.fromkeys(types))


def window_start(until: datetime, days: int) -> datetime:
    first = until.astimezone(ISTANBUL).date() - timedelta(days=days - 1)
    return datetime.combine(first, time.min, tzinfo=ISTANBUL)


def _links(types: list[str], since: datetime, until: datetime) -> list[Any]:
    return [
        Disclosure.published_at >= since,
        Disclosure.published_at <= until,
        DisclosureCompany.event_types.overlap(types),
        current_tags(),
        about_company(),
    ]


@dataclass
class QuestionCounts:
    key: str
    companies_30: int
    companies_90: int
    at_least_30: bool = False  # the count may be low: a text we do not have could add to it
    at_least_90: bool = False


@dataclass
class Index:
    counts: list[QuestionCounts]
    texts_pending: bool  # many filings of the last 90 days are stored from KAP's list alone


def index_statement(until: datetime) -> Select[Any]:
    """Per question, the distinct companies in the last 30 and 90 days. It drives from the
    disclosures of the 90 days (ix_disclosures_published_at) and walks their links: the window is a
    small part of the table, a company-first plan reads every link of every listed company."""
    since_90 = window_start(until, 90)
    since_30 = window_start(until, 30)
    asked = values(column("key", Text), column("types", ARRAY(Text)), name="q").data(
        [(q.key, list(q.types)) for q in questions() if q.kind == "events"]
    )
    recent = (
        select(Disclosure.id, Disclosure.published_at)
        .where(
            Disclosure.published_at >= since_90,
            Disclosure.published_at <= until,
            current_tags(),
        )
        .cte("recent")
        .prefix_with("MATERIALIZED")
    )
    links = (
        select(
            DisclosureCompany.company_id,
            DisclosureCompany.event_types,
            recent.c.published_at,
        )
        .select_from(recent)
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == recent.c.id)
        .where(about_company())
        .cte("links")
        .prefix_with("MATERIALIZED")
    )
    return (
        select(
            asked.c.key,
            func.count(func.distinct(links.c.company_id)).filter(links.c.published_at >= since_30),
            func.count(func.distinct(links.c.company_id)),
        )
        .select_from(links)
        .join(asked, links.c.event_types.overlap(asked.c.types))
        .join(Company, Company.id == links.c.company_id)
        .group_by(asked.c.key)
    )


async def question_counts(session: AsyncSession, until: datetime) -> Index:
    """Per question, the companies with one of its types in the last 30 and 90 days; for the two
    state questions, the companies their lists hold (services/screener_state.py)."""
    since_90 = window_start(until, 90)
    rows = (await session.execute(index_statement(until))).all()
    found = {k: (c30, c90) for k, c30, c90 in rows}
    scanned, list_only = (
        await session.execute(
            select(func.count(), func.count().filter(Disclosure.parsed_text.is_(None)))
            .select_from(Disclosure)
            .where(
                Disclosure.published_at >= since_90,
                Disclosure.published_at <= until,
            )
        )
    ).one()
    pending = bool(scanned) and list_only > scanned * TEXTS_PENDING_SHARE
    counts = []
    for q in questions():
        if q.kind == "events":
            c30, c90 = found.get(q.key, (0, 0))
            counts.append(
                QuestionCounts(
                    q.key, c30, c90, q.lower_bound and pending, q.lower_bound and pending
                )
            )
        elif q.kind == "measure":
            held = await measure_picks(session, until)
            n, low = len(held.picks), held.left_out > 0
            counts.append(QuestionCounts(q.key, n, n, low, low))  # a state: the same either way
        else:
            pick = extension_picks if q.kind == "extension" else yip_picks
            h90 = await pick(session, window_start(until, 90), until)
            h30 = h90.since(window_start(until, 30))
            counts.append(
                QuestionCounts(
                    q.key, len(h30.picks), len(h90.picks), h30.left_out > 0, h90.left_out > 0
                )
            )
    return Index(counts, texts_pending=pending)


@dataclass(frozen=True)
class Cursor:
    """Where the next page starts, and what the first page fixed for the whole list: the cut
    (``until``) every page reads up to and the total, so later pages neither move with the clock nor
    count again."""

    key: list[Any]
    until: datetime
    total: int


def _scope(sort: Sort, types: list[str], days: int) -> list[Any]:
    """The query a cursor belongs to."""
    return [sort, sorted(set(types)), days]


def encode_cursor(
    sort: Sort, row: TopDevelopment, until: datetime, total: int, types: list[str], days: int
) -> str:
    key: list[Any] = (
        [row.ticker]
        if sort == "ticker"
        else [row.published_at.isoformat(), row.kap_disclosure_index, row.ticker]
    )
    return (
        base64.urlsafe_b64encode(
            json.dumps(
                {"k": key, "u": until.isoformat(), "n": total, "q": _scope(sort, types, days)}
            ).encode()
        )
        .decode()
        .rstrip("=")
    )


def decode_cursor(sort: Sort, cursor: str, types: list[str], days: int) -> Cursor:
    """The cursor, or ValueError when it is malformed or belongs to another query."""
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        parsed = json.loads(raw)
        if parsed["q"] != _scope(sort, types, days):
            raise ValueError("cursor of another query")
        key, total = parsed["k"], parsed["n"]
        until = datetime.fromisoformat(parsed["u"])
        if until.tzinfo is None or not isinstance(total, int) or total < 0:
            raise ValueError
        if sort == "ticker":
            if len(key) != 1 or not isinstance(key[0], str):
                raise ValueError
            return Cursor([key[0]], until, total)
        if len(key) != 3 or not isinstance(key[1], int) or not isinstance(key[2], str):
            raise ValueError
        return Cursor([datetime.fromisoformat(key[0]), key[1], key[2]], until, total)
    except (binascii.Error, ValueError, TypeError, KeyError, UnicodeError, OverflowError) as e:
        raise ValueError("cursor") from e


@dataclass
class SearchResult:
    total: int  # companies in the whole list, not in this page
    until: datetime  # the cut the list is read up to (the first page's, on later pages)
    rows: list[TopDevelopment]
    next_cursor: str | None


async def search(
    session: AsyncSession,
    *,
    types: list[str],
    until: datetime,
    days: int,
    sort: Sort,
    cursor: Cursor | None,
    limit: int,
) -> SearchResult:
    """One row per company: the newest step, up to the cut, with one of ``types`` in the window, and
    the development it belongs to. Keyset paging on the sort's own key."""
    total = None
    if cursor is not None and cursor.until <= until:
        until, total = cursor.until, cursor.total
    since = window_start(until, days)
    where = _links(types, since, until)
    if total is None:
        total = await session.scalar(
            select(func.count(func.distinct(DisclosureCompany.company_id)))
            .select_from(DisclosureCompany)
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .join(Company, Company.id == DisclosureCompany.company_id)
            .where(*where)
        )
    newest = (
        select(*_step_columns())
        .select_from(DisclosureCompany)
        .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
        .join(Company, Company.id == DisclosureCompany.company_id)
        .where(*where)
        .ext(distinct_on(DisclosureCompany.company_id))
        .order_by(
            DisclosureCompany.company_id,
            Disclosure.published_at.desc(),
            Disclosure.kap_disclosure_index.desc(),
        )
        .subquery("newest")
    )
    query = select(newest)
    if sort == "ticker":
        query = query.order_by(newest.c.ticker)
        if cursor:
            query = query.where(newest.c.ticker > cursor.key[0])
    else:
        query = query.order_by(newest.c.published_at.desc(), newest.c.idx.desc(), newest.c.ticker)
        if cursor:
            p, i, t = cursor.key
            query = query.where(
                or_(
                    newest.c.published_at < p,
                    (newest.c.published_at == p)
                    & or_(newest.c.idx < i, (newest.c.idx == i) & (newest.c.ticker > t)),
                )
            )
    found = (await session.execute(query.limit(limit + 1))).all()
    rows = [_development(r, types) for r in found[:limit]]
    await _fill_top_files(session, rows, until)
    return SearchResult(
        total=total or 0,
        rows=rows,
        until=until,
        next_cursor=encode_cursor(sort, rows[-1], until, total or 0, types, days)
        if len(found) > limit and rows
        else None,
    )


async def search_state(
    session: AsyncSession,
    q: Question,
    *,
    until: datetime,
    days: int,
    sort: Sort,
    cursor: Cursor | None,
    limit: int,
) -> SearchResult:
    if cursor is not None and cursor.until <= until:
        until = cursor.until
    held = await _state_found(session, q, until, days)
    order = sorted(held.picks, key=lambda p: p.ticker)
    if sort == "date":  # newest first; the stable sort keeps the ticker order within a tie
        order = sorted(order, key=lambda p: (p.published_at, p.kap_disclosure_index), reverse=True)
    if cursor and sort == "ticker":
        order = [p for p in order if p.ticker > cursor.key[0]]
    elif cursor:
        at, idx, ticker = cursor.key
        order = [
            p
            for p in order
            if (p.published_at, p.kap_disclosure_index) < (at, idx)
            or ((p.published_at, p.kap_disclosure_index) == (at, idx) and p.ticker > ticker)
        ]
    page = order[:limit]
    rows = await _rows_of(session, q, page, until)
    return SearchResult(
        total=len(held.picks),
        rows=rows,
        until=until,
        next_cursor=encode_cursor(sort, rows[-1], until, len(held.picks), [q.key], days)
        if len(order) > limit and rows
        else None,
    )


async def _state_found(session: AsyncSession, q: Question, until: datetime, days: int) -> Found:
    if q.kind == "measure":
        return await measure_picks(session, until)
    if q.kind == "extension":
        return await extension_picks(session, window_start(until, days), until)
    return await yip_picks(session, window_start(until, days), until)


async def _rows_of(
    session: AsyncSession, q: Question, picks: list[Pick], until: datetime
) -> list[TopDevelopment]:
    """The rows of the picked notices, in the picks' order."""
    if not picks:
        return []
    got = (
        await session.execute(
            select(*_step_columns())
            .select_from(DisclosureCompany)
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .join(Company, Company.id == DisclosureCompany.company_id)
            .where(
                tuple_(DisclosureCompany.company_id, DisclosureCompany.disclosure_id).in_(
                    [(p.company_id, p.disclosure_id) for p in picks]
                )
            )
        )
    ).all()
    by_pair = {(r.company_id, r.disclosure_id): r for r in got}
    rows = []
    for p in picks:
        row = _development(by_pair[(p.company_id, p.disclosure_id)], list(q.types))
        row.line = p.line
        rows.append(row)
    await _fill_top_files(session, rows, until)
    return rows


def _step_columns() -> list[Any]:
    """The columns of one step of one company (a disclosure and the company it is linked to)."""
    return [
        Disclosure.id.label("disclosure_id"),
        Disclosure.kap_disclosure_index.label("idx"),
        Disclosure.published_at.label("published_at"),
        Disclosure.summary.label("summary"),
        Disclosure.subject.label("subject"),
        Disclosure.filer_name.label("filer_name"),
        Disclosure.explain.label("explain"),
        Disclosure.company_id.label("filer_id"),
        DisclosureCompany.company_id.label("company_id"),
        Company.bist_ticker.label("ticker"),
        Company.name_tr.label("name"),
        DisclosureCompany.event_types.label("types"),
        file_key().label("fkey"),
    ]


def _development(r: Any, wanted: list[str]) -> TopDevelopment:
    tags = event_types()
    return TopDevelopment(
        company_id=r.company_id,
        ticker=r.ticker,
        name=r.name,
        disclosure_id=str(r.disclosure_id),
        kap_disclosure_index=r.idx,
        published_at=r.published_at,
        summary=r.summary,
        subject=r.subject,
        filer_name=r.filer_name,
        own_filing=r.filer_id == r.company_id,
        explain=r.explain,
        types=[t for t in r.types if t in wanted and t in tags],
        # a link not filed yet is a development of its own (as on the company page)
        file_id=r.fkey if ":" not in r.fkey else str(file_id(r.company_id, r.disclosure_id)),
        file_first_at=r.published_at,
        file_latest_at=r.published_at,
    )
