"""The facts behind a company page's summary, computed once and tested here rather than in the page:
events in the last 90 days against the year before, the latest serious event, unusual months, and
how much the latest report changed."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Disclosure, DisclosureCompany, TextChange
from app.services.event_files import FileView, company_files, developments_in
from app.services.event_radar import RadarEvent, UnusualMonth, company_radar, families
from app.services.explain import topic_highlights
from app.services.text_changes import METHOD_VERSION, comparison_label, comparison_visible

RECENT_DAYS = 90
BEFORE_DAYS = 365
LATEST_EVENTS = 40  # enough for six grouped rows on the page, far fewer than the whole radar
KAP_PLATFORM = (
    "KAMUYU AYDINLATMA PLATFORMU"  # a list notice by KAP itself is no filing by the company
)
LATEST_FILES = 5
MIN_COMPARABLE_SENTENCES = 10


@dataclass
class FamilyCount:
    """Developments (files) of one family with a notable item in each window."""

    key: str
    label: str
    recent: int
    before: int


@dataclass
class ReportChange:
    subject: str
    disclosure_id: Any
    published_at: datetime
    new_share: float
    new_count: int
    prose_sentences: int
    flagged_count: int
    previous_new_share: float | None
    highlights: list[str]
    compared_to_label: str | None = None


@dataclass
class Overview:
    anchor: datetime  # the latest visible disclosure: windows end here
    recent_from: datetime
    before_from: datetime
    covered_from: datetime  # data starts here; later than before_from means partial
    recent_total: int  # disclosures with a notable event in the window
    before_total: int  # distinct filings, as recent_total
    # developments: files with a notable item in the window; a file counts in each window it has one
    # in, and the disclosure count beside it counts that window's only
    recent_files: int
    before_files: int
    families: list[FamilyCount]
    latest_high: RadarEvent | None
    latest_events: list[RadarEvent]  # newest first
    main_event: RadarEvent | None = None
    list_from: datetime | None = None  # the earliest visible disclosure (listed or not)
    text_from: datetime | None = None  # from here on every visible disclosure has its text
    unusual: list[tuple[str, UnusualMonth]] = field(default_factory=list)
    report: ReportChange | None = None
    # developments by their latest notable item: those of latest_events, and at least the
    # LATEST_FILES newest; file_of: each event's development
    latest_files: list[FileView] = field(default_factory=list)
    file_of: dict[Any, Any] = field(default_factory=dict)


def _notable(event: RadarEvent) -> bool:
    """A high or medium event in a filing that is the company's own or about it; a list naming many
    companies or a routine notice does not count."""
    about = event.relevance in ("own", "about", None)
    return about and any(t.severity in ("high", "medium") for t in event.tags)


def main_event(
    notable: list[RadarEvent], recent_from: datetime, latest: datetime
) -> RadarEvent | None:
    """The event the page leads with: in the last 90 days, the newest high event, else the newest
    notable one; a notice by KAP's platform (a list naming the company) only when nothing else of
    that severity is there."""
    window = [e for e in notable if recent_from < e.published_at <= latest]
    for pool in (
        [e for e in window if any(t.severity == "high" for t in e.tags)],
        window,
    ):
        if pool:
            return ([e for e in pool if e.filer_name != KAP_PLATFORM] or pool)[-1]
    return None


async def _text_from(session: AsyncSession, company_id: Any, cutoff: datetime) -> datetime | None:
    """The day from which every disclosure of the company has its text."""
    linked = [DisclosureCompany.company_id == company_id, Disclosure.published_at <= cutoff]
    last_without = await session.scalar(
        select(func.max(Disclosure.published_at))
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(*linked, Disclosure.parsed_text.is_(None))
    )
    query = (
        select(func.min(Disclosure.published_at))
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(*linked)
    )
    if last_without is not None:
        query = query.where(Disclosure.published_at > last_without)
    return await session.scalar(query)


async def build_overview(
    session: AsyncSession, company_id: Any, first: datetime, latest: datetime
) -> Overview:
    """The summary as of ``latest``; ``first`` is the company's earliest disclosure."""
    radar = await company_radar(session, company_id, cutoff=latest)
    files = [
        f
        for f in await company_files(session, company_id, latest)
        if f.recurring_type is None and f.notable
    ]
    recent_from = latest - timedelta(days=RECENT_DAYS)
    before_from = recent_from - timedelta(days=BEFORE_DAYS)
    notable = [e for e in radar.events if _notable(e)]

    def items_in(start: datetime, end: datetime) -> int:
        """Notable disclosures in the window, from the same files as the development count: "3
        gelişme (14 açıklama)" always adds up."""
        return sum(start < t <= end for f in files for t in f.notable_at)

    counts = []
    for key, label in families().items():
        in_family = [f for f in files if f.family == key]
        counts.append(
            FamilyCount(
                key,
                label,
                developments_in(in_family, recent_from, latest),
                developments_in(in_family, before_from, recent_from),
            )
        )
    high = [e for e in notable if any(t.severity == "high" for t in e.tags)]
    year_start = f"{(latest - timedelta(days=365)):%Y-%m}"
    unusual = [
        (event_type, month)
        for event_type, months in sorted(radar.unusual.items())
        for key, month in sorted(months.items())
        if key >= year_start
    ]
    shown = list(reversed(notable))[:LATEST_EVENTS]
    file_of = {d: f.id for f in files for d in f.disclosure_ids}
    newest = sorted(files, key=lambda f: max(f.notable_at), reverse=True)
    return Overview(
        anchor=latest,
        recent_from=recent_from,
        before_from=before_from,
        covered_from=max(first, before_from),
        recent_total=items_in(recent_from, latest),
        before_total=items_in(before_from, recent_from),
        recent_files=developments_in(files, recent_from, latest),
        before_files=developments_in(files, before_from, recent_from),
        families=counts,
        latest_high=high[-1] if high else None,
        latest_events=shown,
        main_event=main_event(notable, recent_from, latest),
        list_from=first,
        text_from=await _text_from(session, company_id, latest),
        unusual=unusual,
        report=await _latest_report(session, company_id, latest),
        latest_files=[
            f
            for n, f in enumerate(newest)
            if n < LATEST_FILES or f.id in {file_of.get(e.disclosure_id) for e in shown}
        ],
        file_of={
            e.disclosure_id: file_of[e.disclosure_id] for e in shown if e.disclosure_id in file_of
        },
    )


async def _latest_report(
    session: AsyncSession, company_id: Any, cutoff: datetime
) -> ReportChange | None:
    """The latest comparison of the activity report, or of the most compared kind."""
    query = (
        select(TextChange, Disclosure)
        .join(Disclosure, Disclosure.id == TextChange.disclosure_id)
        .where(
            Disclosure.company_id == company_id,
            TextChange.method_version == METHOD_VERSION,
            TextChange.comparison == "previous",
            TextChange.compared_to.is_not(None),
            TextChange.prose_sentences >= MIN_COMPARABLE_SENTENCES,
        )
        .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index.desc())
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    by_subject: dict[str, list[tuple[TextChange, Disclosure]]] = {}
    for change, disclosure in (await session.execute(query)).all():
        by_subject.setdefault(disclosure.subject or "", []).append((change, disclosure))
    for key, series in list(by_subject.items()):
        kept = [(c, d) for c, d in series if await comparison_visible(session, d, c, cutoff)]
        if kept:
            by_subject[key] = kept
        else:
            del by_subject[key]
    if not by_subject:
        return None
    subject = max(
        by_subject,
        key=lambda s: (s.startswith("Faaliyet Raporu"), len(by_subject[s])),
    )
    change, disclosure = by_subject[subject][-1]
    # the comparison the previous report itself got: of the same entity, by the pairing rule
    previous = next(
        (c.new_share for c, d in by_subject[subject] if d.id == change.compared_to), None
    )
    earlier = await session.get(Disclosure, change.compared_to)
    return ReportChange(
        subject=subject,
        disclosure_id=disclosure.id,
        published_at=disclosure.published_at,
        new_share=change.new_share,
        new_count=change.new_count,
        prose_sentences=change.prose_sentences,
        flagged_count=change.flagged_count,
        previous_new_share=previous,
        highlights=topic_highlights(list(change.highlights or [])),
        compared_to_label=await comparison_label(session, earlier) if earlier else None,
    )
