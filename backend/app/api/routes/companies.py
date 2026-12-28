import bisect
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.deps import AsOf, get_scorer
from app.database import get_db
from app.models.db import (
    Company,
    Disclosure,
    DisclosureCompany,
    DriftEvent,
    Score,
    TextChange,
)
from app.schemas.public import (
    AxisScore,
    AxisScores,
    ChangeItem,
    ChangeList,
    CompanyDetail,
    CompanyList,
    CompanyStatus,
    CompanySummary,
    DisclosureDetail,
    DisclosurePage,
    DisclosureRow,
    Drift,
    DriftDetail,
    EventFamily,
    EventFileOut,
    EventFileRef,
    EventStepRef,
    EventTagOut,
    FlaggedSentence,
    Overview,
    OverviewEvent,
    OverviewFamily,
    OverviewReport,
    PendingReport,
    PhraseMatch,
    Radar,
    RadarItem,
    Relevance,
    SentenceAttribution,
    StatusLine,
    StatusSource,
    TextChangeOut,
    Timeline,
    TimelineItem,
    UnusualMonthOut,
)
from app.services.embedding_engine import MODEL_VERSION as DRIFT_MODEL
from app.services.event_files import FileView, company_files
from app.services.event_radar import (
    Party,
    RadarEvent,
    classify,
    company_radar,
    event_types,
    families,
    for_company,
    notable_about,
    stored_version,
    types_of,
)
from app.services.explain import topic_highlights, type_texts
from app.services.kap_client import ISTANBUL
from app.services.keyword_scorer import KeywordScorer
from app.services.overview import build_overview
from app.services.prices import INDEX as PRICE_INDEX
from app.services.prices import dividends as price_dividends
from app.services.prices import event_day as price_event_day
from app.services.prices import series as price_series
from app.services.relevance import DEFAULT_VIEW
from app.services.status import company_status
from app.services.text_changes import METHOD_VERSION as CHANGES_METHOD
from app.services.text_changes import (
    change_note,
    comparison_label,
    comparison_visible,
    unpaired_reports,
)
from app.services.text_hygiene import turkish_lower
from app.services.trades import company_trades, trader_key

router = APIRouter(prefix="/companies", tags=["companies"])

Db = Annotated[AsyncSession, Depends(get_db)]
Scorer = Annotated[KeywordScorer, Depends(get_scorer)]


def _company_stats(until: datetime) -> Select[Company, int, datetime, datetime, int]:
    """Companies with filing counts and dates up to ``until``. The date sits on the join, so a
    company with no filing by then is still listed, with a count of 0."""
    visible = (Disclosure.id == DisclosureCompany.disclosure_id) & (
        Disclosure.published_at <= until
    )
    return (
        select(
            Company,
            func.count(Disclosure.id),
            func.min(Disclosure.published_at),
            func.max(Disclosure.published_at),
            func.count(Disclosure.id).filter(Disclosure.company_id == Company.id),
        )
        .outerjoin(DisclosureCompany, DisclosureCompany.company_id == Company.id)
        .outerjoin(Disclosure, visible)
        .group_by(Company.id)
        .order_by(Company.bist_ticker)
    )


def _match_rank(needle: str, ticker: str, name: str) -> int | None:
    """0 exact ticker, 1 ticker prefix, 2 a word of the name starts with it, 3 anywhere; None if it
    does not match. Turkish-aware (Postgres lower() maps I to i, not ı)."""
    ticker, name = turkish_lower(ticker), turkish_lower(name)
    if ticker == needle:
        return 0
    if ticker.startswith(needle):
        return 1
    if any(word.startswith(needle) for word in name.split()):
        return 2
    if needle in ticker or needle in name:
        return 3
    return None


@router.get("", response_model=CompanyList)
async def list_companies(
    db: Db,
    until: AsOf,
    search: Annotated[str | None, Query(max_length=100)] = None,
    sector: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 1000,
) -> CompanyList:
    """With ``search``, best matches first; without it, most recently active companies first."""
    query = _company_stats(until)
    if sector:
        query = query.where(Company.sector == sector)
    rows = (await db.execute(query)).all()
    needle = turkish_lower(search.strip()) if search else ""
    ranked: list[tuple[int, float, str, CompanySummary]] = []
    for company, count, _first, latest, _own in rows:
        rank = _match_rank(needle, company.bist_ticker, company.name_tr) if needle else 0
        if rank is None:
            continue
        summary = CompanySummary(
            ticker=company.bist_ticker,
            name=company.name_tr,
            sector=company.sector,
            disclosure_count=count,
            latest_disclosure_at=latest,
        )
        recency = -latest.timestamp() if latest else float("inf")
        ranked.append((rank, recency, company.bist_ticker, summary))
    ranked.sort(key=lambda item: item[:3])
    return CompanyList(items=[item[3] for item in ranked[:limit]], total=len(ranked))


@router.get("/{ticker}", response_model=CompanyDetail)
async def get_company(ticker: str, db: Db, until: AsOf) -> CompanyDetail:
    row = (
        await db.execute(_company_stats(until).where(Company.bist_ticker == ticker.upper()))
    ).first()
    if row is None:
        raise HTTPException(404, f"Unknown ticker {ticker.upper()}")
    company, count, first, latest, own = row
    return CompanyDetail(
        ticker=company.bist_ticker,
        name=company.name_tr,
        sector=company.sector,
        disclosure_count=count,
        own_disclosure_count=own,
        first_disclosure_at=first,
        latest_disclosure_at=latest,
    )


@router.get("/{ticker}/scores", response_model=Timeline)
async def score_timeline(
    ticker: str,
    db: Db,
    scorer: Scorer,
    until: AsOf,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: Annotated[date | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> Timeline:
    company = await _company_or_404(db, ticker)
    query = (
        select(Disclosure, Score, DriftEvent)
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .outerjoin(
            Score,
            (Score.disclosure_id == Disclosure.id) & (Score.scorer_version == scorer.version),
        )
        .outerjoin(
            DriftEvent,
            (DriftEvent.disclosure_id == Disclosure.id) & (DriftEvent.model_version == DRIFT_MODEL),
        )
        .where(DisclosureCompany.company_id == company.id, Disclosure.published_at <= until)
        .order_by(Disclosure.published_at.desc())
        .limit(limit)
    )
    if from_:
        query = query.where(Disclosure.published_at >= _day_start(from_))
    if to:
        query = query.where(Disclosure.published_at < _day_start(to, next_day=True))
    rows = (await db.execute(query)).all()
    items = [_timeline_item(d, s, company, drift) for d, s, drift in reversed(rows)]  # oldest first
    return Timeline(
        ticker=company.bist_ticker,
        scorer_version=scorer.version,
        items=items,
    )


@router.get("/{ticker}/disclosures/{disclosure_id}", response_model=DisclosureDetail)
async def disclosure_detail(
    ticker: str,
    disclosure_id: uuid.UUID,
    db: Db,
    scorer: Scorer,
    until: AsOf,
) -> DisclosureDetail:
    company = await _company_or_404(db, ticker)
    prior = aliased(Disclosure)
    query = (
        select(
            Disclosure,
            Score,
            DriftEvent,
            prior,
            DisclosureCompany.relevance,
            DisclosureCompany.event_types,
        )
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .outerjoin(
            Score,
            (Score.disclosure_id == Disclosure.id) & (Score.scorer_version == scorer.version),
        )
        .outerjoin(
            DriftEvent,
            (DriftEvent.disclosure_id == Disclosure.id) & (DriftEvent.model_version == DRIFT_MODEL),
        )
        .outerjoin(prior, prior.id == DriftEvent.prior_disclosure_id)
        .where(
            DisclosureCompany.company_id == company.id,
            Disclosure.id == disclosure_id,
            Disclosure.published_at <= until,
        )
    )
    row = (await db.execute(query)).first()
    if row is None:
        raise HTTPException(404, "Disclosure not found for this company")
    disclosure, score, drift, prior_disclosure, relevance, link_types = row
    # Re-scoring is deterministic for a given scorer version, and it recovers which phrases matched
    # in each sentence (the stored rows keep only the attribution).
    result = scorer.score(disclosure.parsed_text or "")
    sentences = [
        SentenceAttribution(
            index=s.index,
            text=s.text,
            attribution=s.attribution,
            phrases=[
                PhraseMatch.model_validate(
                    {"kind": h.list_name, "phrase": h.phrase, "weight": h.weight}
                )
                for h in s.hits
            ],
        )
        for s in (result.sentences if result else ())
    ]
    item = _timeline_item(disclosure, score, company, None)
    drift_detail = (
        DriftDetail(
            score=drift.drift_score,
            flagged=drift.flagged,
            prior_disclosure_id=drift.prior_disclosure_id,
            prior_kap_disclosure_index=prior_disclosure.kap_disclosure_index,
            prior_published_at=prior_disclosure.published_at,
            prior_subject=prior_disclosure.subject,
        )
        if drift is not None and prior_disclosure is not None
        else None
    )
    earlier = aliased(Disclosure)
    change_rows = (
        await db.execute(
            select(TextChange, earlier.kap_disclosure_index, earlier.published_at, earlier)
            .join(earlier, earlier.id == TextChange.compared_to)
            .where(
                TextChange.disclosure_id == disclosure.id,
                TextChange.method_version == CHANGES_METHOD,
            )
            .order_by(TextChange.comparison)
        )
    ).all()
    change_rows = [
        row for row in change_rows if await comparison_visible(db, disclosure, row[0], until)
    ]
    changes = [
        TextChangeOut(
            comparison=change.comparison,
            compared_to_id=change.compared_to,
            compared_to_kap_disclosure_index=index,
            compared_to_published_at=published,
            compared_to_label=await comparison_label(db, earlier_row),
            prose_sentences=change.prose_sentences,
            unchanged=change.unchanged,
            edited=change.edited,
            new_count=change.new_count,
            removed_count=change.removed_count,
            new_share=change.new_share,
            flagged_new=[FlaggedSentence.model_validate(f) for f in change.flagged_new],
            highlights=topic_highlights(list(change.highlights or [])),
        )
        for change, index, published, earlier_row in change_rows
    ]
    return DisclosureDetail(
        **item.model_dump(exclude={"drift"}),
        kap_class=disclosure.kap_class,
        sentences=sentences,
        drift=drift_detail,
        changes=changes,
        change_note=None if changes else await change_note(db, disclosure, until),
        relevance=relevance or "about",
        has_text=disclosure.parsed_text is not None,
        lead=disclosure.lead,
        explain=disclosure.explain,
        events=[
            EventTagOut(type=t.type, label=t.label, severity=t.severity, family=t.family)
            for t in (
                # the types on this company's page (a deal differs between its parties)
                [event_types()[x] for x in link_types if x in event_types()]
                if disclosure.events_version == stored_version()
                else for_company(
                    classify(
                        disclosure.subject,
                        disclosure.summary,
                        disclosure.is_late,
                        disclosure.parsed_text,
                    ),
                    Party(company.bist_ticker, company.name_tr),
                    own=disclosure.company_id == company.id,
                    filer_name=disclosure.filer_name,
                    filer_listed=disclosure.company_id is not None,
                    subject=disclosure.subject,
                    summary=disclosure.summary,
                    text=disclosure.parsed_text,
                    related=disclosure.related_codes or (),
                )
            )
        ],
        file=await _file_ref(db, company.id, disclosure.id, until),
    )


async def _file_ref(
    db: AsyncSession, company_id: uuid.UUID, disclosure_id: uuid.UUID, until: datetime
) -> EventFileRef | None:
    for f in await company_files(db, company_id, until):
        if disclosure_id in f.disclosure_ids:
            rows = {
                d.id: d
                for d in (
                    await db.execute(select(Disclosure).where(Disclosure.id.in_(f.disclosure_ids)))
                ).scalars()
            }
            steps = [
                EventStepRef(
                    disclosure_id=i,
                    published_at=rows[i].published_at,
                    title=(rows[i].summary or "").strip() or rows[i].subject,
                )
                for i in f.disclosure_ids
                if i in rows
            ]
            return EventFileRef(
                file_id=f.id,
                title=f.title,
                filer_name=f.filer_name,
                count=f.count,
                first_at=f.first_at,
                latest_at=f.latest_at,
                position=1 + [s.disclosure_id for s in steps].index(disclosure_id),
                steps=steps,
            )
    return None


def file_out(f: FileView) -> EventFileOut:
    tags, labels = event_types(), families()
    return EventFileOut(
        file_id=f.id,
        family=f.family,
        family_label=labels.get(f.family, f.family),
        title=f.title,
        filer_name=f.filer_name,
        severity=f.severity,
        first_at=f.first_at,
        latest_at=f.latest_at,
        count=f.count,
        notable=f.notable,
        recurring_type=f.recurring_type,
        recurring_label=tags[f.recurring_type].label
        if f.recurring_type and f.recurring_type in tags
        else None,
        month=f.month,
        previous_file_id=f.previous_id,
        disclosure_ids=list(f.disclosure_ids),
    )


async def _company_or_404(db: AsyncSession, ticker: str) -> Company:
    company = await db.scalar(select(Company).where(Company.bist_ticker == ticker.upper()))
    if company is None:
        raise HTTPException(404, f"Unknown ticker {ticker.upper()}")
    return company


def _day_start(day: date, *, next_day: bool = False) -> datetime:
    start = datetime.combine(day, time.min, tzinfo=ISTANBUL)  # KAP days are Istanbul days
    return start + timedelta(days=1) if next_day else start


def _timeline_item(
    disclosure: Disclosure, score: Score | None, company: Company, drift: DriftEvent | None
) -> TimelineItem:
    return TimelineItem(
        disclosure_id=disclosure.id,
        kap_disclosure_index=disclosure.kap_disclosure_index,
        published_at=disclosure.published_at,
        category=disclosure.category,
        subject=disclosure.subject,
        summary=disclosure.summary,
        filer_name=disclosure.filer_name,
        own_filing=disclosure.company_id == company.id,
        source_url=disclosure.source_url,
        scores=_axis_scores(score),
        drift=(
            Drift(
                score=drift.drift_score,
                flagged=drift.flagged,
                prior_disclosure_id=drift.prior_disclosure_id,
            )
            if drift is not None
            else None
        ),
    )


def _axis_scores(score: Score | None) -> AxisScores | None:
    if score is None:
        return None

    def axis(label: str | None, p: float | None) -> AxisScore:
        return AxisScore(label=label or "unknown", probability=p or 0.0)

    return AxisScores(
        scorer_version=score.scorer_version,
        sentiment=axis(score.sentiment, score.sentiment_p),
        confidence=axis(score.confidence, score.confidence_p),
        risk=axis(score.risk, score.risk_p),
        forward_guidance=axis(score.forward_guidance, score.forward_guidance_p),
    )


@router.get("/{ticker}/events", response_model=Radar)
async def event_radar(ticker: str, db: Db, until: AsOf) -> Radar:
    """What happened to the company, by event type, and months in which recurring events were
    unusual compared with the market."""
    company = await _company_or_404(db, ticker)
    radar = await company_radar(db, company.id, cutoff=until)
    files = await company_files(db, company.id, until)
    file_of = {d: f.id for f in files for d in f.disclosure_ids}
    labels = event_types()
    return Radar(
        ticker=company.bist_ticker,
        rules_version=radar.rules_version,
        families=[EventFamily(key=k, label=v) for k, v in families().items()],
        items=[
            RadarItem(
                disclosure_id=e.disclosure_id,
                kap_disclosure_index=e.kap_disclosure_index,
                published_at=e.published_at,
                subject=e.subject,
                summary=e.summary,
                filer_name=e.filer_name,
                own_filing=e.own_filing,
                relevance=e.relevance,
                lead=e.lead,
                explain=e.explain,
                events=[
                    EventTagOut(type=t.type, label=t.label, severity=t.severity, family=t.family)
                    for t in e.tags
                ],
                file_id=file_of.get(e.disclosure_id),
            )
            for e in radar.events
        ],
        files=[file_out(f) for f in sorted(files, key=lambda f: f.latest_at, reverse=True)],
        unusual=[
            UnusualMonthOut(
                type=event_type,
                label=labels[event_type].label,
                month=m.month,
                count=m.count,
                market_typical=m.market_typical,
                peer_count=m.peer_count,
            )
            for event_type, months in sorted(radar.unusual.items())
            for m in sorted(months.values(), key=lambda m: m.month)
        ],
    )


@router.get("/{ticker}/changes", response_model=ChangeList)
async def company_changes(ticker: str, db: Db, until: AsOf) -> ChangeList:
    """The company's own filings compared with its previous filing of the same subject (and the one
    a year earlier): how much prose is new. Filings with nothing earlier to compare with are left
    out."""
    company = await _company_or_404(db, ticker)
    earlier = aliased(Disclosure)
    query = (
        select(TextChange, Disclosure, earlier)
        .join(Disclosure, Disclosure.id == TextChange.disclosure_id)
        .join(earlier, earlier.id == TextChange.compared_to)
        .where(
            Disclosure.company_id == company.id,
            TextChange.method_version == CHANGES_METHOD,
            Disclosure.published_at <= until,
        )
        .order_by(Disclosure.published_at, TextChange.comparison)
    )
    rows = [
        row
        for row in (await db.execute(query)).all()
        if await comparison_visible(db, row[1], row[0], until)
    ]
    shown = {d.id for _, d, _ in rows}
    return ChangeList(
        ticker=company.bist_ticker,
        pending=[
            PendingReport(
                disclosure_id=d.id,
                published_at=d.published_at,
                subject=d.subject or "",
                label=label,
                note=note,
            )
            for d, note, label in await unpaired_reports(db, company.id, until, shown)
        ],
        items=[
            ChangeItem(
                disclosure_id=d.id,
                kap_disclosure_index=d.kap_disclosure_index,
                published_at=d.published_at,
                subject=d.subject or "",
                comparison=change.comparison,
                label=await comparison_label(db, d),
                compared_to_published_at=compared_row.published_at,
                compared_to_label=await comparison_label(db, compared_row),
                prose_sentences=change.prose_sentences,
                unchanged=change.unchanged,
                edited=change.edited,
                new_count=change.new_count,
                removed_count=change.removed_count,
                new_share=change.new_share,
                flagged_count=change.flagged_count,
                highlights=topic_highlights(list(change.highlights or [])),
            )
            for change, d, compared_row in rows
        ],
    )


def _overview_event(
    e: RadarEvent,
    file_of: dict[Any, Any] | None = None,
) -> OverviewEvent:
    notable = [t for t in e.tags if t.severity in ("high", "medium")]
    return OverviewEvent(
        disclosure_id=e.disclosure_id,
        kap_disclosure_index=e.kap_disclosure_index,
        published_at=e.published_at,
        summary=e.summary,
        subject=e.subject,
        filer_name=e.filer_name,
        own_filing=e.own_filing,
        labels=[t.label for t in notable],
        families=list(dict.fromkeys(t.family for t in notable)),
        high=any(t.severity == "high" for t in notable),
        events=[
            EventTagOut(type=t.type, label=t.label, severity=t.severity, family=t.family)
            for t in notable
        ],
        lead=e.lead,
        explain=e.explain,
        file_id=(file_of or {}).get(e.disclosure_id),
    )


@router.get("/{ticker}/status", response_model=CompanyStatus)
async def company_status_card(ticker: str, db: Db, until: AsOf) -> CompanyStatus:
    """The status card: exchange measure, auditor's opinion, last report and developments,
    each with its source."""
    company = await _company_or_404(db, ticker)
    status = await company_status(db, company.id, until)
    return CompanyStatus(
        ticker=company.bist_ticker,
        as_of=status.as_of,
        lines=[
            StatusLine(
                key=line.key,
                label=line.label,
                state=line.state,
                text=line.text,
                sources=[
                    StatusSource(
                        role=s.role,
                        disclosure_id=s.disclosure_id,
                        kap_disclosure_index=s.kap_disclosure_index,
                        published_at=s.published_at,
                    )
                    for s in line.sources
                ],
                notes=list(line.notes),
            )
            for line in status.lines
        ],
    )


@router.get("/{ticker}/overview", response_model=Overview)
async def company_overview(ticker: str, db: Db, until: AsOf) -> Overview:
    """What the company page's summary says, as facts."""
    company = await _company_or_404(db, ticker)
    row = (await db.execute(_company_stats(until).where(Company.id == company.id))).first()
    if row is None or row[2] is None:
        raise HTTPException(404, f"No visible disclosures for {company.bist_ticker}")
    _company, _count, first, _latest, _own = row
    facts = await build_overview(db, company.id, first, until)
    labels = {t: tag.label for t, tag in event_types().items()}
    return Overview(
        ticker=company.bist_ticker,
        name=company.name_tr,
        anchor=facts.anchor,
        recent_from=facts.recent_from,
        before_from=facts.before_from,
        covered_from=facts.covered_from,
        recent_total=facts.recent_total,
        before_total=facts.before_total,
        recent_files=facts.recent_files,
        before_files=facts.before_files,
        families=[OverviewFamily(**f.__dict__) for f in facts.families],
        latest_high=_overview_event(facts.latest_high) if facts.latest_high else None,
        latest_events=[_overview_event(e, facts.file_of) for e in facts.latest_events],
        main_event=_overview_event(facts.main_event) if facts.main_event else None,
        list_from=facts.list_from,
        text_from=facts.text_from,
        unusual=[
            UnusualMonthOut(
                type=t,
                label=labels[t],
                month=m.month,
                count=m.count,
                market_typical=m.market_typical,
                peer_count=m.peer_count,
            )
            for t, m in facts.unusual
        ],
        report=OverviewReport(**facts.report.__dict__) if facts.report else None,
        latest_files=[file_out(f) for f in facts.latest_files],
    )


class DisclosureFilters(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    relevance: list[Relevance] = list(DEFAULT_VIEW)  # pydantic copies the default per request
    family: str | None = Field(None, max_length=40)
    severity: Literal["high"] | None = None
    from_: date | None = Field(None, alias="from")
    to: date | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=100)


@router.get("/{ticker}/disclosures", response_model=DisclosurePage)
async def company_disclosures(
    ticker: str,
    db: Db,
    scorer: Scorer,
    until: AsOf,
    filters_in: Annotated[DisclosureFilters, Query()],
) -> DisclosurePage:
    """The company's disclosures, newest first, by relevance (default: its own filings and others'
    filings about it), event family and severity."""
    company = await _company_or_404(db, ticker)
    tags = event_types()
    scope = [DisclosureCompany.company_id == company.id, Disclosure.published_at <= until]
    relevance, family, severity = filters_in.relevance, filters_in.family, filters_in.severity
    from_, to, page, page_size = (
        filters_in.from_,
        filters_in.to,
        filters_in.page,
        filters_in.page_size,
    )
    if from_:
        scope.append(Disclosure.published_at >= _day_start(from_))
    if to:
        scope.append(Disclosure.published_at < _day_start(to, next_day=True))
    base = select(Disclosure).join(
        DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id
    )

    counts = dict.fromkeys(("own", "about", "listed", "routine"), 0)
    for value, n in (
        await db.execute(
            select(DisclosureCompany.relevance, func.count())
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .where(*scope)
            .group_by(DisclosureCompany.relevance)
        )
    ).all():
        counts[value or "about"] += n

    # a link not processed yet counts as "about"
    chosen: ColumnElement[bool] = DisclosureCompany.relevance.in_(relevance)
    if "about" in relevance:
        chosen = or_(chosen, DisclosureCompany.relevance.is_(None))
    filters = [*scope, chosen]
    if family:
        # as the overview counts families: recurring notices (insider trades, circuit breakers) are
        # counted per month, not listed under their family
        types = [
            t for t, tag in tags.items() if tag.family == family and tag.severity != "recurring"
        ]
        filters.append(DisclosureCompany.event_types.overlap(types or ["-"]))
    if severity == "high":
        filters.append(DisclosureCompany.event_types.overlap(types_of("high")))
    total = await db.scalar(select(func.count()).select_from(base.where(*filters).subquery()))
    rows = (
        await db.execute(
            select(Disclosure, DisclosureCompany.relevance, DisclosureCompany.event_types, Score)
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .outerjoin(
                Score,
                (Score.disclosure_id == Disclosure.id) & (Score.scorer_version == scorer.version),
            )
            .where(*filters)
            .order_by(Disclosure.published_at.desc(), Disclosure.kap_disclosure_index.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    items = []
    for d, rel, link_types, score in rows:
        # stored tags, the same ones the family and severity filters match
        found = [tags[t] for t in link_types if t in tags]
        axes = _axis_scores(score)
        items.append(
            DisclosureRow(
                disclosure_id=d.id,
                kap_disclosure_index=d.kap_disclosure_index,
                published_at=d.published_at,
                subject=d.subject,
                summary=d.summary,
                filer_name=d.filer_name,
                own_filing=d.company_id == company.id,
                relevance=rel or "about",
                lead=d.lead,
                explain=d.explain,
                events=[
                    EventTagOut(type=t.type, label=t.label, severity=t.severity, family=t.family)
                    for t in found
                ],
                risk=axes.risk if axes else None,
                source_url=d.source_url,
            )
        )
    return DisclosurePage(
        items=items, total=total or 0, page=page, page_size=page_size, counts=counts
    )


class TradeOut(BaseModel):
    disclosure_id: uuid.UUID
    published_at: datetime
    day: date | None
    trader: str | None
    kind: str | None  # institution | person_or_company (a heuristic on the name)
    bought: float | None  # nominal
    sold: float | None
    stake_before: float | None  # % of capital
    stake_after: float | None


class TraderOut(BaseModel):
    trader: str
    kind: str | None
    notices: int
    notices_with_figures: int  # bought and sold cover only these
    bought: float  # nominal, over the notices whose figures could be read
    sold: float
    last_stake: float | None
    last_at: datetime  # the day the last notice was published
    last_day: date  # the day of the last trade: its own day, else the notice's


class TradesOut(BaseModel):
    ticker: str
    since: datetime
    meaning: str  # what an insider or large holder trade notice is, plainly (once, on the tab)
    items: list[TradeOut]
    traders: list[TraderOut]  # people and their companies first, then institutions


@router.get("/{ticker}/trades", response_model=TradesOut)
async def company_trade_list(ticker: str, db: Db, until: AsOf) -> TradesOut:
    """Insider and major-holder trade notices of the last 12 months, read from their text, and the
    net per trader."""
    company = await _company_or_404(db, ticker)
    since = until - timedelta(days=365)
    notices = await company_trades(db, company.id, company.name_tr, since, until)
    by_trader: dict[str, TraderOut] = {}
    for n in reversed(notices):  # oldest first, so the last stake is the latest
        t = n.trade
        if not t.trader:
            continue
        key = trader_key(t.trader)
        row = by_trader.get(key) or TraderOut(
            trader=t.trader,
            kind=t.kind,
            notices=0,
            notices_with_figures=0,
            bought=0,
            sold=0,
            last_stake=None,
            last_at=n.published_at,
            last_day=n.trade.day or n.published_at.astimezone(ISTANBUL).date(),
        )
        row.notices += 1
        row.notices_with_figures += t.bought is not None
        row.bought += t.bought or 0
        row.sold += t.sold or 0
        row.last_stake = t.stake_after if t.stake_after is not None else row.last_stake
        row.last_at = n.published_at
        row.last_day = t.day or n.published_at.astimezone(ISTANBUL).date()
        by_trader[key] = row
    return TradesOut(
        ticker=company.bist_ticker,
        since=since,
        meaning=type_texts()["insider_trade"].meaning,
        items=[
            TradeOut(
                disclosure_id=n.disclosure_id,
                published_at=n.published_at,
                day=n.trade.day,
                trader=n.trade.trader,
                kind=n.trade.kind,
                bought=n.trade.bought,
                sold=n.trade.sold,
                stake_before=n.trade.stake_before,
                stake_after=n.trade.stake_after,
            )
            for n in notices
        ],
        traders=sorted(
            by_trader.values(), key=lambda r: (r.kind == "institution", -r.last_at.timestamp())
        ),
    )


class PricePoint(BaseModel):
    day: date
    close: float
    index: float | None  # XU100 on the same day


class PriceMarker(BaseModel):
    day: date  # the trading day the events count from (as in the event study)
    disclosure_ids: list[uuid.UUID]
    labels: list[str]


class PriceDividend(BaseModel):
    day: date  # the ex-day: the price fell by the dividend, the line is not broken
    disclosure_id: uuid.UUID | None


class PricesOut(BaseModel):
    ticker: str
    source: str
    points: list[PricePoint]
    markers: list[PriceMarker]  # high-severity events about the company, by trading day
    dividends: list[PriceDividend] = []  # cash-dividend ex-days, for a marker


@router.get("/{ticker}/prices", response_model=PricesOut)
async def company_prices(ticker: str, db: Db, until: AsOf) -> PricesOut:
    company = await _company_or_404(db, ticker)
    since = until.astimezone(ISTANBUL).date() - timedelta(days=365)
    rows = await price_series(db, [company.bist_ticker, PRICE_INDEX])
    share, index = rows.get(company.bist_ticker), rows.get(PRICE_INDEX)
    by_day = dict(zip(index.days, index.closes, strict=True)) if index else {}
    points = [
        PricePoint(day=d, close=c, index=by_day.get(d))
        for d, c in (zip(share.days, share.closes, strict=True) if share else [])
        if since <= d <= until.astimezone(ISTANBUL).date()
    ]
    tags = event_types()
    high = types_of("high")
    query = (
        select(Disclosure.id, Disclosure.published_at, DisclosureCompany.event_types)
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(
            DisclosureCompany.company_id == company.id,
            notable_about(("high",)),
            Disclosure.published_at >= datetime.combine(since, time(), tzinfo=UTC),
            Disclosure.published_at <= until,
        )
        .order_by(Disclosure.published_at)
    )
    # one marker per trading day: weekends, holidays and evenings count from the next one
    marker_at: dict[date, PriceMarker] = {}
    days = share.days if share else []
    for d_id, published, types in (await db.execute(query)).all():
        i = bisect.bisect_left(days, price_event_day(published))
        if i >= len(days):
            continue  # after the last price
        marker = marker_at.setdefault(
            days[i], PriceMarker(day=days[i], disclosure_ids=[], labels=[])
        )
        marker.disclosure_ids.append(d_id)
        for t in types:
            if t in high and tags[t].label not in marker.labels:
                marker.labels.append(tags[t].label)
    markers = list(marker_at.values())
    return PricesOut(
        ticker=company.bist_ticker,
        source="Gün sonu kapanış",
        points=points,
        markers=markers,
        dividends=[
            PriceDividend(day=d, disclosure_id=n)
            for d, n in await price_dividends(db, company.bist_ticker, company.id, since, until)
        ],
    )
