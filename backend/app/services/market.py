"""Market-wide facts for the home page."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany, EventFile
from app.services.event_files import file_id, file_key, files_version, primary_family
from app.services.event_radar import (
    ISTANBUL,
    UnusualMonth,
    covered_by_month,
    current_tags,
    event_types,
    notable_about,
    unusual_months,
)


@dataclass
class MarketStatus:
    latest_published: datetime | None  # the newest disclosure visible
    latest_ingested: datetime | None  # when the system last stored a disclosure
    since: datetime
    until: datetime
    scanned: int  # disclosures published in the window
    notable: int  # of those, with a notable event about a company
    notable_files: int  # the developments those belong to (one per company page)
    # the açıklama side of "N gelişme (M açıklama)" market-wide: a disclosure counted once per
    # company page it is notable on, as developments are
    notable_links: int
    companies_filing: int  # companies that filed themselves in the window
    covered_companies: int  # companies that filed themselves in the last 90 days
    total_companies: int
    # the last 90 days, for the coverage line: disclosures stored, and those stored from KAP's list
    # alone (title, type, date; no text yet)
    scanned_90: int = 0
    without_text_90: int = 0


async def market_status(session: AsyncSession, until: datetime, days: int = 7) -> MarketStatus:
    since = until - timedelta(days=days)
    window = [Disclosure.published_at > since, Disclosure.published_at <= until]
    scanned = await session.scalar(select(func.count()).select_from(Disclosure).where(*window))
    notable = await session.scalar(
        select(func.count(func.distinct(Disclosure.id)))
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(*window, notable_about())
    )
    notable_files, notable_links = (
        await session.execute(
            select(func.count(func.distinct(file_key())), func.count())
            .select_from(DisclosureCompany)
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .where(*window, notable_about())
        )
    ).one()
    filing = await session.scalar(
        select(func.count(func.distinct(Disclosure.company_id))).where(*window)
    )
    covered = await session.scalar(
        select(func.count(func.distinct(Disclosure.company_id))).where(
            Disclosure.published_at > until - timedelta(days=90),
            Disclosure.published_at <= until,
        )
    )
    last_90 = [
        Disclosure.published_at > until - timedelta(days=90),
        Disclosure.published_at <= until,
    ]
    scanned_90, no_text_90 = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Disclosure.parsed_text.is_(None)),
            )
            .select_from(Disclosure)
            .where(*last_90)
        )
    ).one()
    return MarketStatus(
        latest_published=await session.scalar(
            select(func.max(Disclosure.published_at)).where(Disclosure.published_at <= until)
        ),
        latest_ingested=await session.scalar(
            select(func.max(Disclosure.ingested_at)).where(Disclosure.published_at <= until)
        ),
        since=since,
        until=until,
        scanned=scanned or 0,
        notable=notable or 0,
        notable_files=notable_files or 0,
        notable_links=notable_links or 0,
        companies_filing=filing or 0,
        covered_companies=covered or 0,
        total_companies=await session.scalar(select(func.count()).select_from(Company)) or 0,
        scanned_90=scanned_90 or 0,
        without_text_90=no_text_90 or 0,
    )


@dataclass
class Week:
    start: datetime  # a rolling 7-day period: (start, start + 7 days]
    total: int = 0  # disclosures with a notable event
    by_family: dict[str, int] = field(default_factory=dict)
    files: int = 0  # developments with a notable item in the week
    files_by_family: dict[str, int] = field(default_factory=dict)
    links: int = 0  # notable disclosures per company page


@dataclass
class WeeklyCounts:
    weeks: list[Week]  # oldest first; the last one ends at ``until``
    baseline: float  # median ``total`` of the periods before the last
    files_baseline: float = 0.0  # the same for developments


async def weekly_counts(session: AsyncSession, until: datetime, weeks: int = 13) -> WeeklyCounts:
    """Notable events in consecutive 7-day periods ending at ``until``: the last period is the one
    market_status(days=7) describes, so the two never disagree."""
    first = until - timedelta(weeks=weeks)
    tags = event_types()
    rows = (
        await session.execute(
            select(
                Disclosure.id, Disclosure.published_at, DisclosureCompany.event_types, file_key()
            )
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .where(
                Disclosure.published_at > first,
                Disclosure.published_at <= until,
                notable_about(),
            )
        )
    ).all()

    def week_of(published: datetime) -> int:
        return weeks - 1 - int((until - published) / timedelta(weeks=1))

    # a disclosure and a development each count once per week, whatever the number of links
    buckets = [Week(first + timedelta(weeks=i)) for i in range(weeks)]
    by_disclosure: dict[Any, tuple[int, set[str]]] = {}
    by_file: dict[tuple[str, int], set[str]] = {}
    for d_id, published, link_types, key in rows:
        index = week_of(published)
        if not 0 <= index < weeks:
            continue
        by_disclosure.setdefault(d_id, (index, set()))[1].update(link_types)
        by_file.setdefault((key, index), set()).update(link_types)
        buckets[index].links += 1
    for index, types in by_disclosure.values():
        week = buckets[index]
        week.total += 1
        for family in {
            tags[t].family for t in types if t in tags and tags[t].severity != "recurring"
        }:
            week.by_family[family] = week.by_family.get(family, 0) + 1
    for (_key, index), types in by_file.items():
        week = buckets[index]
        week.files += 1
        if (main := primary_family(types)) is not None:
            week.files_by_family[main] = week.files_by_family.get(main, 0) + 1
    earlier = buckets[:-1]
    return WeeklyCounts(
        buckets,
        statistics.median(w.total for w in earlier) if earlier else 0.0,
        statistics.median(w.files for w in earlier) if earlier else 0.0,
    )


@dataclass
class UnusualCompany:
    ticker: str
    name: str
    type: str
    label: str
    month: str
    count: int
    market_typical: float
    peer_count: int


def _month_col() -> Any:
    return func.to_char(func.timezone("Europe/Istanbul", Disclosure.published_at), "YYYY-MM")


async def unusual_companies(
    session: AsyncSession, until: datetime, months: int = 2
) -> list[UnusualCompany]:
    """Unusual months in the last ``months`` calendar months, highest count first."""
    local = until.astimezone(ISTANBUL)
    year, month_no = local.year, local.month - (months - 1)
    while month_no < 1:
        year, month_no = year - 1, month_no + 12
    since = local.replace(
        year=year, month=month_no, day=1, hour=0, minute=0, second=0, microsecond=0
    )
    window = [Disclosure.published_at >= since, Disclosure.published_at <= until]
    month = _month_col()
    covered = await covered_by_month(session, month, *window)
    names = dict((await session.execute(select(Company.id, Company.bist_ticker))).all())
    titles = dict((await session.execute(select(Company.id, Company.name_tr))).all())
    tags = event_types()
    found: list[UnusualCompany] = []
    for event_type in (t for t, tag in tags.items() if tag.severity == "recurring"):
        counts: dict[str, dict[Any, int]] = defaultdict(dict)
        query: Select[Any] = (
            select(month, DisclosureCompany.company_id, func.count())
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .where(
                *window,
                current_tags(),
                DisclosureCompany.event_types.contains([event_type]),
            )
            .group_by(month, DisclosureCompany.company_id)
        )
        for m, c, n in (await session.execute(query)).all():
            counts[m][c] = n
        for m, by_company in counts.items():
            for company_id, n in by_company.items():
                peers = [by_company.get(c, 0) for c in covered[m] if c != company_id]
                hit: dict[str, UnusualMonth] = unusual_months({m: n}, {m: peers})
                if m in hit:
                    u = hit[m]
                    found.append(
                        UnusualCompany(
                            names[company_id],
                            titles[company_id],
                            event_type,
                            tags[event_type].label,
                            m,
                            u.count,
                            u.market_typical,
                            u.peer_count,
                        )
                    )
    return sorted(found, key=lambda u: (u.month, u.count), reverse=True)


@dataclass
class TopDevelopment:
    company_id: Any
    ticker: str
    name: str
    disclosure_id: str  # the development's newest high step in the window
    kap_disclosure_index: int
    published_at: datetime
    summary: str | None
    subject: str | None
    filer_name: str
    own_filing: bool
    explain: str | None
    types: list[str]  # the step's notable (non-recurring) event types, on this company's page
    file_id: str
    file_count: int = 1
    file_first_at: datetime | None = None
    file_latest_at: datetime | None = None
    line: str | None = None  # a state list's own line for the row ("Brüt takas, 14 Ocak'a kadar")


async def top_developments(
    session: AsyncSession, until: datetime, days: int = 7, limit: int = 5
) -> list[TopDevelopment]:
    """The home page's first list. The rule, said on the page in one sentence: developments with a
    high-severity event about the company itself (the feed's predicate: a list naming dozens of
    companies, routine notices and recurring types are out), the newest such step of each company,
    newest first."""
    window = [
        Disclosure.published_at > until - timedelta(days=days),
        Disclosure.published_at <= until,
    ]
    key = file_key()
    rows = (
        await session.execute(
            select(
                Disclosure.id,
                Disclosure.kap_disclosure_index,
                Disclosure.published_at,
                Disclosure.summary,
                Disclosure.subject,
                Disclosure.filer_name,
                Disclosure.explain,
                Disclosure.company_id,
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
    tags = event_types()
    out: list[TopDevelopment] = []
    seen: set[Any] = set()
    for (
        d_id,
        index,
        published,
        summary,
        subject,
        filer,
        explain,
        owner,
        c_id,
        ticker,
        name,
        types,
        k,
    ) in rows:
        if c_id in seen:
            continue
        seen.add(c_id)
        out.append(
            TopDevelopment(
                company_id=c_id,
                ticker=ticker,
                name=name,
                disclosure_id=str(d_id),
                kap_disclosure_index=index,
                published_at=published,
                summary=summary,
                subject=subject,
                filer_name=filer,
                own_filing=owner == c_id,
                explain=explain,
                types=[t for t in types if t in tags and tags[t].severity != "recurring"],
                # a link not filed yet is a development of its own (as on the company page)
                file_id=k if ":" not in k else str(file_id(c_id, d_id)),
                file_first_at=published,
                file_latest_at=published,
            )
        )
        if len(out) >= limit:
            break
    await _fill_top_files(session, out, until)
    return out


async def _fill_top_files(
    session: AsyncSession, items: list[TopDevelopment], until: datetime
) -> None:
    """Each stored development's count and dates from its disclosures up to ``until`` only."""
    stored = [uuid.UUID(i.file_id) for i in items]
    if not stored:
        return
    counts = {
        f_id: (n, latest)
        for f_id, n, latest in (
            await session.execute(
                select(
                    DisclosureCompany.event_file_id,
                    func.count(),
                    func.max(Disclosure.published_at),
                )
                .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
                .where(
                    DisclosureCompany.event_file_id.in_(stored),
                    DisclosureCompany.files_version == files_version(),
                    Disclosure.published_at <= until,
                )
                .group_by(DisclosureCompany.event_file_id)
            )
        ).all()
    }
    firsts = dict(
        (
            await session.execute(
                select(EventFile.id, Disclosure.published_at)
                .join(Disclosure, Disclosure.id == EventFile.anchor_disclosure_id)
                .where(EventFile.id.in_(stored), Disclosure.published_at <= until)
            )
        ).all()
    )
    for item in items:
        f_id = uuid.UUID(item.file_id)
        if f_id in counts:
            item.file_count, item.file_latest_at = counts[f_id]
        if f_id in firsts:
            item.file_first_at = firsts[f_id]
