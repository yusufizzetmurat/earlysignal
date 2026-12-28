"""Market-wide views: what happened across companies recently (the home page)."""

import uuid
from datetime import date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AsOf
from app.database import get_db
from app.models.db import Company, Disclosure, DisclosureCompany, EventFile
from app.schemas.public import EventTagOut
from app.services.event_files import file_id, file_key, files_version
from app.services.event_radar import event_types, families, notable_about
from app.services.explain import type_texts
from app.services.kap_client import ISTANBUL
from app.services.market import market_status, top_developments, unusual_companies, weekly_counts
from app.services.prices import event_study

router = APIRouter(prefix="/events", tags=["market"])

Db = Annotated[AsyncSession, Depends(get_db)]


class CompanyRef(BaseModel):
    ticker: str
    name: str


class MarketEvent(BaseModel):
    disclosure_id: str
    kap_disclosure_index: int
    published_at: datetime
    subject: str | None
    summary: str | None
    filer_name: str
    own_filing: bool  # the company is the filer (not someone else writing about it)
    labels: list[str]
    families: list[str]
    events: list[EventTagOut]  # with their severity
    lead: str | None  # the disclosure's own first substantive sentence
    explain: str | None  # what this kind of notice is
    companies: list[CompanyRef]  # the company whose development it is
    file_id: str
    file_title: str | None  # its first disclosure's own title
    file_filer_name: str  # who wrote that title
    file_count: int  # disclosures in it
    file_first_at: datetime


class ActiveCompany(CompanyRef):
    count: int  # developments with a notable disclosure in the window
    disclosures: int  # the disclosures those are


class MarketFeed(BaseModel):
    since: datetime
    until: datetime
    items: list[MarketEvent]  # newest first
    active_companies: list[ActiveCompany]


@router.get("/recent", response_model=MarketFeed)
async def recent_events(
    db: Db,
    until: AsOf,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> MarketFeed:
    """Developments with a high-severity event in the last ``days`` across all companies, each shown
    by its latest such event, where the company is the filer or the subject (not one name in a
    list); and the companies with the most developments."""
    tags = event_types()
    since = until - timedelta(days=days)
    window = [Disclosure.published_at > since, Disclosure.published_at <= until]
    key = file_key()
    rows = (
        await db.execute(
            select(
                Disclosure,
                DisclosureCompany.company_id,
                Company.bist_ticker,
                Company.name_tr,
                DisclosureCompany.event_types,
                key,
            )
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .join(Company, Company.id == DisclosureCompany.company_id)
            .where(*window, notable_about(("high",)))
            .order_by(
                Disclosure.published_at.desc(),
                Disclosure.kap_disclosure_index.desc(),
                Company.bist_ticker,
            )
        )
    ).all()
    cards: dict[str, MarketEvent] = {}
    for d, company_id, ticker, name, link_types, k in rows:
        if k in cards:
            continue  # an earlier high event of a development already shown
        if len(cards) >= limit:
            break
        events = [
            EventTagOut(
                type=t, label=tags[t].label, severity=tags[t].severity, family=tags[t].family
            )
            for t in link_types
            if t in tags and tags[t].severity != "recurring"
        ]
        cards[k] = MarketEvent(
            disclosure_id=str(d.id),
            kap_disclosure_index=d.kap_disclosure_index,
            published_at=d.published_at,
            subject=d.subject,
            summary=d.summary,
            filer_name=d.filer_name,
            own_filing=d.company_id == company_id,
            labels=[e.label for e in events],
            families=list(dict.fromkeys(e.family for e in events)),
            events=events,
            lead=d.lead,
            explain=d.explain,
            companies=[CompanyRef(ticker=ticker, name=name)],
            # a link not filed yet is a development of its own (as on the company page)
            file_id=k if ":" not in k else str(file_id(company_id, d.id)),
            file_title=d.summary or d.subject,
            file_filer_name=d.filer_name,
            file_count=1,
            file_first_at=d.published_at,
        )
    await _fill_files(db, [c for k, c in cards.items() if ":" not in k], until)

    active = (
        await db.execute(
            select(
                Company.bist_ticker,
                Company.name_tr,
                func.count(func.distinct(key)),
                func.count(func.distinct(Disclosure.id)),
            )
            .join(DisclosureCompany, DisclosureCompany.company_id == Company.id)
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .where(*window, notable_about())
            .group_by(Company.bist_ticker, Company.name_tr)
            .order_by(func.count(func.distinct(key)).desc(), Company.bist_ticker)
            .limit(10)
        )
    ).all()
    return MarketFeed(
        since=since,
        until=until,
        items=list(cards.values()),
        active_companies=[
            ActiveCompany(ticker=t, name=n, count=c, disclosures=d) for t, n, c, d in active
        ],
    )


async def _fill_files(db: AsyncSession, cards: list[MarketEvent], until: datetime) -> None:
    """Each stored development's count, first date and title, from its disclosures up to ``until``
    only (its first disclosure is the earliest, so it is visible)."""
    if not cards:
        return
    ids = [uuid.UUID(c.file_id) for c in cards]
    counts = dict(
        (
            await db.execute(
                select(DisclosureCompany.event_file_id, func.count())
                .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
                .where(
                    DisclosureCompany.event_file_id.in_(ids),
                    DisclosureCompany.files_version == files_version(),
                    Disclosure.published_at <= until,
                )
                .group_by(DisclosureCompany.event_file_id)
            )
        ).all()
    )
    anchors = {
        f_id: (summary or subject, filer, published)
        for f_id, summary, subject, filer, published in (
            await db.execute(
                select(
                    EventFile.id,
                    Disclosure.summary,
                    Disclosure.subject,
                    Disclosure.filer_name,
                    Disclosure.published_at,
                )
                .join(Disclosure, Disclosure.id == EventFile.anchor_disclosure_id)
                .where(EventFile.id.in_(ids), Disclosure.published_at <= until)
            )
        ).all()
    }
    for card in cards:
        f_id = uuid.UUID(card.file_id)
        card.file_count = counts.get(f_id, 1)
        if f_id in anchors:
            card.file_title, card.file_filer_name, card.file_first_at = anchors[f_id]


summary_router = APIRouter(prefix="/market", tags=["market"])


class StatusOut(BaseModel):
    latest_published: datetime | None
    latest_ingested: datetime | None
    since: datetime
    until: datetime
    scanned: int
    notable: int
    notable_files: int  # the developments those belong to, one per company page
    notable_links: int  # notable disclosures per company page: the açıklama beside them
    companies_filing: int
    covered_companies: int
    total_companies: int
    scanned_90: int  # disclosures stored for the last 90 days, for the coverage line
    without_text_90: int  # of those, stored from KAP's list alone: no text yet
    as_of: date


class WeekOut(BaseModel):
    start: datetime
    total: int  # disclosures with a notable event
    by_family: dict[str, int]
    files: int  # developments with a notable disclosure in the week
    files_by_family: dict[str, int]
    links: int  # notable disclosures per company page: the açıklama beside ``files``


class WeeklyOut(BaseModel):
    weeks: list[WeekOut]
    baseline: float  # median of the loaded weeks before the current one
    files_baseline: float  # the same as ``baseline``, for developments
    families: list[dict[str, str]]


class UnusualOut(BaseModel):
    ticker: str
    name: str
    type: str
    label: str
    month: str
    count: int
    market_typical: float
    peer_count: int
    count_noun: str | None = None  # one notice of this type, for a sentence about its count


@summary_router.get("/status", response_model=StatusOut)
async def status(db: Db, until: AsOf, days: Annotated[int, Query(ge=1, le=90)] = 7) -> StatusOut:
    s = await market_status(db, until=until, days=days)
    return StatusOut(**s.__dict__, as_of=until.astimezone(ISTANBUL).date())


class TopOut(BaseModel):
    company: CompanyRef
    disclosure_id: str  # the development's newest high step in the window
    kap_disclosure_index: int
    published_at: datetime
    summary: str | None  # KAP's one-line title of that step
    subject: str | None
    filer_name: str
    own_filing: bool
    events: list[EventTagOut]
    explain: str | None
    file_id: str
    file_count: int
    file_first_at: datetime
    file_latest_at: datetime


class TopList(BaseModel):
    since: datetime
    until: datetime
    items: list[TopOut]


@summary_router.get("/top", response_model=TopList)
async def top(
    db: Db,
    until: AsOf,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
) -> TopList:
    tags = event_types()
    found = await top_developments(db, until=until, days=days, limit=limit)
    return TopList(
        since=until - timedelta(days=days),
        until=until,
        items=[
            TopOut(
                company=CompanyRef(ticker=t.ticker, name=t.name),
                disclosure_id=t.disclosure_id,
                kap_disclosure_index=t.kap_disclosure_index,
                published_at=t.published_at,
                summary=t.summary,
                subject=t.subject,
                filer_name=t.filer_name,
                own_filing=t.own_filing,
                events=[
                    EventTagOut(
                        type=x,
                        label=tags[x].label,
                        severity=tags[x].severity,
                        family=tags[x].family,
                    )
                    for x in t.types
                ],
                explain=t.explain,
                file_id=t.file_id,
                file_count=t.file_count,
                file_first_at=t.file_first_at or t.published_at,
                file_latest_at=t.file_latest_at or t.published_at,
            )
            for t in found
        ],
    )


@summary_router.get("/weekly", response_model=WeeklyOut)
async def weekly(db: Db, until: AsOf, weeks: Annotated[int, Query(ge=2, le=52)] = 13) -> WeeklyOut:
    w = await weekly_counts(db, until=until, weeks=weeks)
    return WeeklyOut(
        weeks=[
            WeekOut(
                start=x.start,
                total=x.total,
                by_family=x.by_family,
                files=x.files,
                files_by_family=x.files_by_family,
                links=x.links,
            )
            for x in w.weeks
        ],
        baseline=w.baseline,
        files_baseline=w.files_baseline,
        families=[{"key": k, "label": v} for k, v in families().items()],
    )


@summary_router.get("/unusual", response_model=list[UnusualOut])
async def unusual(
    db: Db, until: AsOf, months: Annotated[int, Query(ge=1, le=6)] = 2
) -> list[UnusualOut]:
    texts = type_texts()
    return [
        UnusualOut(**u.__dict__, count_noun=texts[u.type].count_noun if u.type in texts else None)
        for u in await unusual_companies(db, until=until, months=months)
    ]


class StudyOut(BaseModel):
    type: str
    label: str
    window: str  # short: [-1, +1] trading days; week: [0, +5]
    events: int
    companies: int
    top_company: str
    top_share: float
    top_month: str
    month_share: float
    median: float
    lower: float
    upper: float
    negative_share: float


@summary_router.get("/event-study", response_model=list[StudyOut])
async def study(db: Db, until: AsOf) -> list[StudyOut]:
    """How prices moved against the BIST 100 after earlier events of each kind: a description of the
    past, with how many events and companies it rests on."""
    return [StudyOut(**s.__dict__) for s in await event_study(db, until)]
