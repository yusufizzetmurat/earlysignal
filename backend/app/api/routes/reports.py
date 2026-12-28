"""When companies filed their financial reports, who has not yet, and how extra time ended."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AsOf
from app.database import get_db
from app.models.db import Company
from app.services import season_view
from app.services.company_matcher import istanbul_day
from app.services.report_season import PeriodNotOver, as_of_day

router = APIRouter(prefix="/reports", tags=["reports"])
company_router = APIRouter(prefix="/companies", tags=["reports"])

Db = Annotated[AsyncSession, Depends(get_db)]


class PeriodOut(BaseModel):
    period_end: date
    filed: int  # companies with a financial report for it, as of the cutoff


class PeriodList(BaseModel):
    as_of: date
    items: list[PeriodOut]  # newest first


class DayCount(BaseModel):
    day: date
    companies: int


class ExtensionOut(BaseModel):
    ticker: str
    name: str
    extended_to: date  # SPK's last day, inclusive, as the latest notice writes it
    notice_day: date
    report_day: date | None  # the day the report arrived after the first notice
    # within: on or before extended_to; after: later than it; before_notice: every report of the
    # period came before any notice; none: no report of the period yet
    outcome: str


class ExtensionCounts(BaseModel):
    total: int
    within: int
    after: int
    before_notice: int
    none: int


class NotYetOut(BaseModel):
    ticker: str
    name: str
    last_year_day: date  # the day the same period's report arrived a year earlier
    extended_to: date | None
    notice_day: date | None


class NotYet(BaseModel):
    total: int  # the whole list; ``items`` may be shorter
    items: list[NotYetOut]  # by ticker


class Busiest(BaseModel):
    day: date
    companies: int


class SeasonOut(BaseModel):
    period_end: date | None  # None: no period has a report yet (an empty answer, not an error)
    as_of: date
    filed: int
    by_day: list[DayCount]  # days with at least one report, oldest first
    busiest: Busiest | None
    kap_marked: int  # companies whose report KAP marked as published after its deadline
    extension_counts: ExtensionCounts
    extensions: list[ExtensionOut]  # by ticker
    not_yet: NotYet  # ``items`` is empty while ``list_open`` is false
    list_open: bool
    list_base: int
    list_filed: int


class CompanyPeriodOut(BaseModel):
    period_end: date
    report_day: date | None  # the day the report arrived; None: no report as of the cutoff
    kap_marked: bool  # KAP marked a report of the period as published after its deadline
    extended_to: date | None
    notice_day: date | None
    last_year_day: date | None  # the same period a year earlier


class CompanyPeriodList(BaseModel):
    ticker: str
    as_of: date
    items: list[CompanyPeriodOut]  # newest first


def _empty(as_of: date) -> SeasonOut:
    return SeasonOut(
        period_end=None,
        as_of=as_of,
        filed=0,
        by_day=[],
        busiest=None,
        kap_marked=0,
        extension_counts=ExtensionCounts(total=0, within=0, after=0, before_notice=0, none=0),
        extensions=[],
        not_yet=NotYet(total=0, items=[]),
        list_open=False,
        list_base=0,
        list_filed=0,
    )


@router.get("/periods", response_model=PeriodList)
async def periods(db: Db, until: AsOf) -> PeriodList:
    found = await season_view.available_periods(db, cutoff=until)
    return PeriodList(
        as_of=as_of_day(until),
        items=[PeriodOut(period_end=p.period_end, filed=p.filed) for p in found],
    )


@router.get("/season", response_model=SeasonOut)
async def season_of(
    db: Db,
    until: AsOf,
    period_end: Annotated[
        date | None,
        Query(description="A calendar quarter end, YYYY-MM-DD; the newest with reports if absent"),
    ] = None,
) -> SeasonOut:
    """One period end: how many companies filed and on which days, how many reports KAP marked as
    late, how SPK's extra time ended, and the companies that filed the same period a year earlier
    and have not filed this one."""
    if period_end is not None and not season_view.is_quarter_end(period_end):
        raise HTTPException(422, "Dönem sonu bir çeyrek sonu olmalı.")
    if period_end is not None and period_end >= as_of_day(until):
        raise HTTPException(422, "Bu dönem henüz bitmedi.")
    known = await season_view.available_periods(db, cutoff=until)
    if period_end is None:
        # the newest period with a report: the one just over, with nobody filed yet, waits
        period_end = next((p.period_end for p in known if p.filed > 0), None)
        if period_end is None:
            return _empty(as_of_day(until))
    elif period_end not in {p.period_end for p in known}:
        raise HTTPException(404, "Bu dönem için rapor görünmüyor.")
    try:
        found = await season_view.season(db, period_end, cutoff=until)
    except PeriodNotOver as e:
        raise HTTPException(422, "Bu dönem henüz bitmedi.") from e
    counts = found.extension_counts
    return SeasonOut(
        period_end=found.period_end,
        as_of=found.as_of,
        filed=found.filed,
        by_day=[DayCount(day=d, companies=n) for d, n in found.by_day],
        busiest=Busiest(day=found.busiest[0], companies=found.busiest[1])
        if found.busiest
        else None,
        kap_marked=found.kap_marked,
        extension_counts=ExtensionCounts(total=sum(counts.values()), **counts),
        extensions=[
            ExtensionOut(
                ticker=e.ticker,
                name=e.name,
                extended_to=e.extended_to,
                notice_day=e.notice_day,
                report_day=e.report_day,
                outcome=e.outcome,
            )
            for e in found.extensions
        ],
        not_yet=NotYet(
            total=found.not_yet_total,
            items=[
                NotYetOut(
                    ticker=r.ticker,
                    name=r.name,
                    last_year_day=r.last_year_day,
                    extended_to=r.extended_to,
                    notice_day=r.notice_day,
                )
                for r in found.not_yet
            ],
        ),
        list_open=found.list.open,
        list_base=found.list.base,
        list_filed=found.list.filed,
    )


@company_router.get("/{ticker}/report-periods", response_model=CompanyPeriodList)
async def company_report_periods(ticker: str, db: Db, until: AsOf) -> CompanyPeriodList:
    """A listed company's newest period ends with a report or an SPK extension: the day the report
    arrived, KAP's late mark, the extension and its date, and the same period a year earlier."""
    company = await db.scalar(select(Company).where(Company.bist_ticker == ticker.upper()))
    if company is None:
        raise HTTPException(404, f"Unknown ticker {ticker.upper()}")
    known = await season_view.available_periods(db, cutoff=until)
    season_end = next((p.period_end for p in known if p.filed > 0), None)
    state = (
        await season_view.list_state(db, season_end, cutoff=until)
        if season_end is not None
        else None
    )
    found = await season_view.company_periods(
        db, company.id, cutoff=until, season_end=season_end, season_list=state
    )
    return CompanyPeriodList(
        ticker=company.bist_ticker,
        as_of=as_of_day(until),
        items=[
            CompanyPeriodOut(
                period_end=p.period_end,
                report_day=istanbul_day(p.filing.filed_at) if p.filing else None,
                kap_marked=p.filing.kap_late if p.filing else False,
                extended_to=p.extension.extended_to if p.extension else None,
                notice_day=istanbul_day(p.extension.notice_published_at) if p.extension else None,
                last_year_day=istanbul_day(p.year_before.filed_at) if p.year_before else None,
            )
            for p in found
        ],
    )
