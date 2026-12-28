from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, ReportExtension
from app.services.company_matcher import istanbul_day
from app.services.report_periods import FINANCIAL, FINANCIAL_REPORT_SUBJECT
from app.services.report_season import (
    CompanyPeriod,
    Extension,
    ExtensionOutcome,
    NotYetFiled,
    _visible,
    as_of_day,
    company_period,
    extension_outcomes,
    not_yet_filed,
    period_extensions,
    period_filings,
    year_before,
)

PERIODS_SHOWN = 8  # the last eight calendar quarter ends
NOT_YET_SHOWN = 100  # rows of the not-yet list in one answer (the count is always whole)
COMPANY_PERIODS = 4
LIST_OPENS_AT = 0.5


def is_quarter_end(day: date) -> bool:
    return (day.month, day.day) in {(3, 31), (6, 30), (9, 30), (12, 31)}


def quarter_ends_before(day: date) -> list[date]:
    """Calendar quarter ends strictly before ``day``, newest first (an endless walk back: callers
    stop it)."""
    year, month = day.year, ((day.month - 1) // 3) * 3  # the last month of the quarter before
    out = []
    while True:
        if month == 0:
            year, month = year - 1, 12
        end = date(year, month, 31 if month in (3, 12) else 30)
        if end < day:
            out.append(end)
            if len(out) >= 40:
                return out
        month -= 3


@dataclass(frozen=True)
class SeasonPeriod:
    period_end: date
    filed: int  # companies with a report for it, as of the cutoff


async def available_periods(
    session: AsyncSession, *, cutoff: datetime | None, limit: int = PERIODS_SHOWN
) -> list[SeasonPeriod]:
    today = as_of_day(cutoff)
    rows = (
        await session.execute(
            select(Disclosure.report_period_end, Disclosure.company_id)
            .join(Company, Company.id == Disclosure.company_id)
            .where(
                Disclosure.subject == FINANCIAL_REPORT_SUBJECT,
                Disclosure.report_period_end.is_not(None),
                Disclosure.report_period_end < today,
                _visible(cutoff),
            )
            .distinct()
        )
    ).all()
    filed: Counter[date] = Counter(end for end, _ in rows if end is not None)
    periods = [
        SeasonPeriod(end, filed.get(end, 0))
        for end in quarter_ends_before(today)
        if filed.get(year_before(end), 0) > 0
    ]
    return periods[:limit]


@dataclass(frozen=True)
class ExtensionRow:
    ticker: str
    name: str
    extended_to: date
    notice_day: date  # the day of the latest notice
    report_day: date | None  # the first report published once SPK's first notice was out
    outcome: str  # within | after | before_notice | none


@dataclass(frozen=True)
class NotYetRow:
    ticker: str
    name: str
    last_year_day: date  # the day the same period's report arrived a year earlier
    extended_to: date | None
    notice_day: date | None


@dataclass(frozen=True)
class ListState:
    """Whether the not-yet list of a period is open, as of the cutoff: of ``base`` companies that
    filed the period a year earlier, ``filed`` have filed it."""

    base: int
    filed: int
    open: bool


async def list_state(
    session: AsyncSession, period_end: date, *, cutoff: datetime | None
) -> ListState:
    before = await period_filings(session, year_before(period_end), cutoff=cutoff)
    missing = await not_yet_filed(session, period_end, cutoff=cutoff)
    return _state(len(before), len(missing))


def _state(base: int, missing: int) -> ListState:
    filed = base - missing
    return ListState(base, filed, base > 0 and filed >= LIST_OPENS_AT * base)


@dataclass(frozen=True)
class Season:
    period_end: date
    as_of: date
    filed: int
    by_day: list[tuple[date, int]]  # days with at least one report, oldest first
    busiest: tuple[date, int] | None  # the day with the most reports (the earliest on a tie)
    kap_marked: int  # companies whose report of the period KAP marked "süresinden sonra"
    extensions: list[ExtensionRow]
    extension_counts: dict[str, int]  # within, after, before_notice, none
    not_yet_total: int
    not_yet: list[NotYetRow]  # empty while the list is closed (list.open)
    list: ListState


def _outcome(o: ExtensionOutcome) -> str:
    return "within" if o.outcome == "on_or_before" else o.outcome


async def _names(session: AsyncSession, ids: set[Any]) -> dict[Any, tuple[str, str]]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Company.id, Company.bist_ticker, Company.name_tr).where(Company.id.in_(ids))
    )
    return {i: (t, n) for i, t, n in rows.all()}


async def season(session: AsyncSession, period_end: date, *, cutoff: datetime | None) -> Season:
    """One period end as of the cutoff. Raises report_season.PeriodNotOver."""
    filings = await period_filings(session, period_end, cutoff=cutoff)
    missing: list[NotYetFiled] = await not_yet_filed(session, period_end, cutoff=cutoff)
    base = len(await period_filings(session, year_before(period_end), cutoff=cutoff))
    state = _state(base, len(missing))
    granted: dict[Any, Extension] = await period_extensions(session, period_end, cutoff=cutoff)
    outcomes = {
        o.company_id: o
        for o in await extension_outcomes(session, cutoff=cutoff)
        if o.period_end == period_end and o.report_kind == FINANCIAL
    }
    days = Counter(istanbul_day(f.filed_at) for f in filings)
    by_day = sorted((d, n) for d, n in days.items() if d is not None)
    busiest = min(by_day, key=lambda x: (-x[1], x[0])) if by_day else None
    have = {f.company_id: (f.ticker, f.name) for f in filings}
    have.update({m.company_id: (m.ticker, m.name) for m in missing})
    have.update(await _names(session, {c for c in granted if c not in have}))
    rows = []
    for company_id, ext in granted.items():
        o = outcomes.get(company_id)
        if company_id not in have or o is None:
            continue
        ticker, name = have[company_id]
        rows.append(
            ExtensionRow(
                ticker,
                name,
                ext.extended_to,
                istanbul_day(ext.notice_published_at) or ext.extended_to,
                o.first_report_day,
                _outcome(o),
            )
        )
    rows.sort(key=lambda r: r.ticker)
    counts = Counter(r.outcome for r in rows)
    return Season(
        period_end=period_end,
        as_of=as_of_day(cutoff),
        filed=len(filings),
        by_day=by_day,
        busiest=busiest,
        kap_marked=sum(1 for f in filings if f.kap_late),
        extensions=rows,
        extension_counts={
            k: counts.get(k, 0) for k in ("within", "after", "before_notice", "none")
        },
        not_yet_total=len(missing),
        not_yet=[
            NotYetRow(
                m.ticker,
                m.name,
                istanbul_day(m.year_before.filed_at) or period_end,
                m.extension.extended_to if m.extension else None,
                istanbul_day(m.extension.notice_published_at) if m.extension else None,
            )
            for m in missing[:NOT_YET_SHOWN]
        ]
        if state.open
        else [],
        list=state,
    )


async def company_periods(
    session: AsyncSession,
    company_id: Any,
    *,
    cutoff: datetime | None,
    season_end: date | None = None,
    season_list: ListState | None = None,
    limit: int = COMPANY_PERIODS,
) -> list[CompanyPeriod]:
    today = as_of_day(cutoff)
    ends: set[date] = set()
    for (end,) in (
        await session.execute(
            select(Disclosure.report_period_end).where(
                Disclosure.company_id == company_id,
                Disclosure.subject == FINANCIAL_REPORT_SUBJECT,
                Disclosure.report_period_end.is_not(None),
                _visible(cutoff),
            )
        )
    ).all():
        if end is not None:
            ends.add(end)
    for (end,) in (
        await session.execute(
            select(ReportExtension.period_end)
            .join(Disclosure, Disclosure.id == ReportExtension.disclosure_id)
            .where(
                ReportExtension.company_id == company_id,
                ReportExtension.report_kind == FINANCIAL,
                _visible(cutoff),
            )
        )
    ).all():
        ends.add(end)
    newest = sorted((e for e in ends if e <= today), reverse=True)[:limit]
    out = []
    for end in newest:
        out.append(await company_period(session, company_id, end, cutoff=cutoff))
    if season_end is not None and season_list is not None and not season_list.open:
        out = [p for p in out if not (p.period_end == season_end and p.filing is None)]
        return out
    if season_end is not None:
        waiting = next((p for p in out if p.period_end == season_end), None)
        if waiting is None:
            waiting = await company_period(session, company_id, season_end, cutoff=cutoff)
        if waiting.filing is None and waiting.year_before is not None:
            rest = [p for p in out if p.period_end != season_end]
            out = [waiting, *rest[: limit - 1]]
    return out


__all__ = [
    "COMPANY_PERIODS",
    "LIST_OPENS_AT",
    "NOT_YET_SHOWN",
    "PERIODS_SHOWN",
    "ExtensionRow",
    "ListState",
    "NotYetRow",
    "Season",
    "SeasonPeriod",
    "available_periods",
    "company_periods",
    "is_quarter_end",
    "list_state",
    "season",
]
