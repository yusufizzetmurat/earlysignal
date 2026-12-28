"""The screener's questions that no event type answers alone."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany, ReportExtension
from app.services.event_radar import about_company, current_tags
from app.services.kap_client import ISTANBUL
from app.services.status import (
    LOOKBACK,
    READ_CHARS,
    Source,
    _measure_text,
    decide_measure,
    parse_measure,
)
from app.services.status import until as until_text
from app.services.text_hygiene import fold, split_sentences

MARKET_CHANGE = "Pazar Değişikliği"  # KAP's title of the exchange's list of market changes
YIP_READ_CHARS = 6000  # a notice may list a dozen companies, one sentence each


@dataclass(frozen=True)
class Pick:
    """One company of a state list: the notice its row stands on."""

    company_id: uuid.UUID
    ticker: str
    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    line: str | None = None  # the row's own line ("Brüt takas, 14 Ocak'a kadar")


@dataclass
class Found:
    picks: list[Pick]
    left_out: int  # companies a candidate text we do not have could have put on the list
    # a company's newest candidate that could not be read (Yakın İzleme only)
    unread: dict[uuid.UUID, datetime] | None = None

    def since(self, start: datetime) -> Found:
        """The same reading for a shorter window: the picks inside it, and the companies whose
        unreadable candidate is inside it and who have no pick there."""
        picks = [p for p in self.picks if p.published_at >= start]
        have = {p.company_id for p in picks}
        unread = {c: at for c, at in (self.unread or {}).items() if at >= start and c not in have}
        return Found(picks, len(unread), unread)


_YIP = r"yakin izleme pazari"
# "Yakın İzleme Pazarı'na alınmasına ... karar verilmiştir", "... alınmıştır", "... alınacaktır"
_MOVE_IN = re.compile(rf"{_YIP}'?na alin(?P<form>miştir|acaktir|masina)")
# the exchange's list of market changes: one sentence a company, "(CODE.E), ... Yakın İzleme
# Pazarı'nda işlem görmeye başlayacaktır"
_STARTS_IN = re.compile(rf"{_YIP}'?nda işlem (görmeye başla(yacaktir|miştir)|görecektir)")
_NOT_A_MOVE = re.compile(
    r"gerek bulunma|bulunmadığ|bulunmama|değil|yok|reddedil|uygun görülme|halinde|durumunda"
    r"|takdirde|talep"
)
# a conditional before the market's name ("şartların oluşması halinde ... alınmasına") too
_CONDITIONAL = re.compile(r"halinde|durumunda|takdirde")
_CODE = re.compile(r"\b([a-z0-9]{3,6})\.e\b")
# KAP's own titles of a notice that is no move into the market: the VBTS ladder, the halting and
# reopening of a share, a cancelled trade
_OTHER_TITLE = re.compile(
    r"volatilite bazli tedbir|işlem sirasi|pay sirasinin|işlem iptali|devre kesici"
)
_TITLE_MOVE = re.compile(rf"{_YIP}'?na alinmasi$")


def _norm(text: str) -> str:
    return fold(text.replace("’", "'").replace("`", "'"))


def _states_move(ticker: str, text: str) -> bool:
    """Does a sentence of the text say the exchange moves ``ticker``'s shares into the market?"""
    mine = ticker.lower()
    for sentence in split_sentences(text):
        s = _norm(sentence)
        codes = set(_CODE.findall(s))
        if (codes and mine not in codes) or len(codes) > 1:
            continue  # a line of the list about another company, or about two at once
        for move in _MOVE_IN.finditer(s):
            rest = s[move.end() :]
            if move["form"] == "masina" and "karar veril" not in rest:
                continue
            if not _NOT_A_MOVE.search(rest) and not _CONDITIONAL.search(s[: move.start()]):
                return True
        starts = _STARTS_IN.search(s)
        if (
            starts
            and mine in codes
            and not _NOT_A_MOVE.search(s[starts.end() :])
            and not _CONDITIONAL.search(s[: starts.start()])
        ):
            return True
    return False


def yip_move(ticker: str, summary: str | None, text: str | None) -> bool | None:
    """Does this notice say the exchange moves ``ticker``'s shares into Yakın İzleme Pazarı? True or
    False when it can be told, None when it cannot (no text, and a title that does not say)."""
    if text and text.strip():
        return _states_move(ticker, text)
    title = _norm(summary or "").strip()
    if _TITLE_MOVE.search(title):
        return True
    if _OTHER_TITLE.search(title):
        return False
    return None  # a "Pazar Değişikliği" or a title we cannot place, without its text


def _columns(ids: Any, text_chars: int) -> Select[Any]:
    """The links of the disclosures ``ids`` (a CTE of ids) to listed companies, with the opening of
    their texts. Driven from the disclosures of a window (the date index), never from the companies:
    the planner's statistics on that table make it start there."""
    return (
        select(
            DisclosureCompany.company_id,
            Company.bist_ticker,
            Disclosure.id,
            Disclosure.kap_disclosure_index,
            Disclosure.published_at,
            Disclosure.summary,
            func.left(Disclosure.parsed_text, text_chars),
        )
        .select_from(ids)
        .join(Disclosure, Disclosure.id == ids.c.id)
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .join(Company, Company.id == DisclosureCompany.company_id)
    )


async def yip_picks(session: AsyncSession, since: datetime, until: datetime) -> Found:
    """Per listed company, its newest notice in the window that moves its shares into the market;
    companies with only unreadable candidates are counted in ``left_out``."""
    ids = (
        select(Disclosure.id)
        .where(Disclosure.published_at >= since, Disclosure.published_at <= until, current_tags())
        .cte("recent")
        .prefix_with("MATERIALIZED")
    )
    rows = (
        await session.execute(
            _columns(ids, YIP_READ_CHARS)
            .where(
                or_(
                    DisclosureCompany.event_types.contains(["exchange_measure"]),
                    # the exchange's list of market changes is tagged from its text: without the
                    # text it is no candidate to the tags, but it may name a move
                    and_(Disclosure.parsed_text.is_(None), Disclosure.summary == MARKET_CHANGE),
                ),
                about_company(),
            )
            .order_by(Disclosure.published_at.desc(), Disclosure.kap_disclosure_index.desc())
        )
    ).all()
    picks: dict[uuid.UUID, Pick] = {}
    unread: dict[uuid.UUID, datetime] = {}
    for company_id, ticker, d_id, index, published, summary, text in rows:
        if company_id in picks:
            continue
        verdict = yip_move(ticker, summary, text)
        if verdict:
            picks[company_id] = Pick(company_id, ticker, d_id, index, published)
        elif verdict is None:
            unread.setdefault(company_id, published)
    return Found(list(picks.values()), 0, unread).since(since)


async def extension_picks(session: AsyncSession, since: datetime, until: datetime) -> Found:
    """Per listed company, its newest SPK notice in the window that gives it extra time for a report
    (a row of ``report_extensions``: the company's name and a last day read from the notice's own
    line, services/report_season.py), with the row's own line, "31 Aralık'a kadar"."""
    today = until.astimezone(ISTANBUL).date()
    rows = (
        await session.execute(
            select(
                ReportExtension.company_id,
                Company.bist_ticker,
                Disclosure.id,
                Disclosure.kap_disclosure_index,
                Disclosure.published_at,
                ReportExtension.period_end,
                ReportExtension.extended_to,
            )
            .join(Disclosure, Disclosure.id == ReportExtension.disclosure_id)
            .join(Company, Company.id == ReportExtension.company_id)
            .join(
                DisclosureCompany,
                and_(
                    DisclosureCompany.disclosure_id == Disclosure.id,
                    DisclosureCompany.company_id == ReportExtension.company_id,
                ),
            )
            .where(
                Disclosure.published_at >= since,
                Disclosure.published_at <= until,
            )
            .order_by(
                Disclosure.published_at.desc(),
                Disclosure.kap_disclosure_index.desc(),
                ReportExtension.period_end.desc(),
                ReportExtension.extended_to.desc(),
            )
        )
    ).all()
    picks: dict[uuid.UUID, Pick] = {}
    for company_id, ticker, d_id, index, published, _end, extended_to in rows:
        if company_id not in picks:  # the newest notice; within it the latest period's line
            picks[company_id] = Pick(
                company_id,
                ticker,
                d_id,
                index,
                published,
                f"Ek süre, {until_text(extended_to, today)}",
            )
    return Found(list(picks.values()), 0)


async def measure_picks(session: AsyncSession, until: datetime) -> Found:
    as_of: date = until.astimezone(ISTANBUL).date()
    window = [Disclosure.published_at > until - LOOKBACK, Disclosure.published_at <= until]

    tagged_ids = (
        select(Disclosure.id)
        .where(*window, current_tags())
        .cte("tagged")
        .prefix_with("MATERIALIZED")
    )
    untagged_ids = (
        select(Disclosure.id)
        .where(*window, or_(Disclosure.events_version.is_(None), ~current_tags()))
        .cte("untagged")
        .prefix_with("MATERIALIZED")
    )
    tagged = _columns(tagged_ids, READ_CHARS).where(
        DisclosureCompany.event_types.contains(["exchange_measure"]), about_company()
    )
    untagged = _columns(untagged_ids, READ_CHARS)
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    rows = []
    for statement in (tagged, untagged):
        for r in (await session.execute(statement)).all():
            if (r[0], r[2]) not in seen:
                seen.add((r[0], r[2]))
                rows.append(r)
    rows.sort(key=lambda r: (str(r[0]), r[4], r[3]))  # per company, oldest notice first
    by_company: dict[uuid.UUID, list[tuple[str, uuid.UUID, int, datetime, str | None]]] = (
        defaultdict(list)
    )
    for company_id, ticker, d_id, index, published, _summary, text in rows:
        by_company[company_id].append((ticker, d_id, index, published, text))
    picks: list[Pick] = []
    left_out = 0
    for company_id, notices in by_company.items():
        pick, unsure = _company_measure(company_id, notices, as_of)
        left_out += unsure
        if pick is not None:
            picks.append(pick)
    return Found(picks, left_out)


def _company_measure(
    company_id: uuid.UUID,
    notices: list[tuple[str, uuid.UUID, int, datetime, str | None]],
    as_of: date,
) -> tuple[Pick | None, bool]:
    """(the company's pick when a measure is in force on ``as_of``, whether a notice without text
    could change the answer)."""
    measures = []
    lifts: list[tuple[datetime, date]] = []
    unreadable: list[datetime] = []
    for ticker, d_id, index, published, text in notices:
        if not text:
            unreadable.append(published)
            continue
        found, lifted = parse_measure(ticker, text, Source("measure", d_id, index, published))
        if found:
            measures.append(found)
        if lifted:
            lifts.append((published, lifted))
    state, notice, notes = decide_measure(measures, lifts, unreadable, as_of)
    if state == "no_data" or (state == "in_force" and notes):
        return None, True
    if state != "in_force" or notice is None:
        return None, False
    s = notice.source
    pick = Pick(
        company_id,
        notices[0][0],
        s.disclosure_id,
        s.kap_disclosure_index,
        s.published_at,
        _measure_text(notice, "in_force", as_of),
    )
    return pick, False
