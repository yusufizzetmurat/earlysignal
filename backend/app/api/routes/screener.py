"""The screener: the ready-made questions with their company counts, and the list behind a
question."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AsOf
from app.api.routes.market import CompanyRef
from app.database import get_db
from app.schemas.public import EventTagOut
from app.services import screener
from app.services.event_radar import event_types

search_router = APIRouter(prefix="/events", tags=["screener"])
router = APIRouter(prefix="/screener", tags=["screener"])

Db = Annotated[AsyncSession, Depends(get_db)]


class QuestionOut(BaseModel):
    key: str
    group: str
    title: str
    sentence: str  # "{n} şirkette ...": the page puts the period before it
    rule: str
    kind: str  # events | yip | measure | extension
    types: list[str]
    lower_bound: bool  # the count may be low: some of its types are told by a filing's text
    stateful: bool
    companies_30: int
    companies_90: int
    at_least_30: bool  # the count may be low: a text we do not have could add to it
    at_least_90: bool


class GroupOut(BaseModel):
    key: str
    label: str


class QuestionIndex(BaseModel):
    until: datetime
    since_30: datetime
    since_90: datetime
    texts_pending: bool  # many filings of the last 90 days have no text yet
    groups: list[GroupOut]
    items: list[QuestionOut]


class SearchRow(BaseModel):
    company: CompanyRef
    disclosure_id: str  # the development's newest step in the window
    kap_disclosure_index: int
    published_at: datetime
    title: str | None  # KAP's own one-line title of that step (the subject when it has none)
    subject: str | None
    filer_name: str
    own_filing: bool
    events: list[EventTagOut]  # the asked types on that step
    explain: str | None
    line: str | None  # a state list's own line for the row: the measure and its stated end
    file_id: str
    file_count: int
    file_first_at: datetime
    file_latest_at: datetime


class SearchPage(BaseModel):
    since: datetime
    until: datetime  # the first page's cut, the same on every page of a list
    days: int
    sort: str
    total: int  # companies in the whole list
    items: list[SearchRow]
    next_cursor: str | None


@router.get("/questions", response_model=QuestionIndex)
async def question_index(db: Db, until: AsOf) -> QuestionIndex:
    index = await screener.question_counts(db, until)
    by_key = {c.key: c for c in index.counts}
    return QuestionIndex(
        until=until,
        since_30=screener.window_start(until, 30),
        since_90=screener.window_start(until, 90),
        texts_pending=index.texts_pending,
        groups=[GroupOut(key=k, label=v) for k, v in screener.groups().items()],
        items=[
            QuestionOut(
                key=q.key,
                group=q.group,
                title=q.title,
                sentence=q.sentence,
                rule=q.rule,
                kind=q.kind,
                types=list(q.types),
                lower_bound=q.lower_bound,
                stateful=q.stateful,
                companies_30=by_key[q.key].companies_30,
                companies_90=by_key[q.key].companies_90,
                at_least_30=by_key[q.key].at_least_30,
                at_least_90=by_key[q.key].at_least_90,
            )
            for q in screener.questions()
        ],
    )


def _page(found: screener.SearchResult, days: int, sort: str) -> SearchPage:
    tags = event_types()
    return SearchPage(
        since=screener.window_start(found.until, days),
        until=found.until,
        days=days,
        sort=sort,
        total=found.total,
        items=[
            SearchRow(
                company=CompanyRef(ticker=r.ticker, name=r.name),
                disclosure_id=r.disclosure_id,
                kap_disclosure_index=r.kap_disclosure_index,
                published_at=r.published_at,
                title=r.summary or r.subject,
                subject=r.subject,
                filer_name=r.filer_name,
                own_filing=r.own_filing,
                events=[
                    EventTagOut(
                        type=t,
                        label=tags[t].label,
                        severity=tags[t].severity,
                        family=tags[t].family,
                    )
                    for t in r.types
                ],
                explain=r.explain,
                line=r.line,
                file_id=r.file_id,
                file_count=r.file_count,
                file_first_at=r.file_first_at or r.published_at,
                file_latest_at=r.file_latest_at or r.published_at,
            )
            for r in found.rows
        ],
        next_cursor=found.next_cursor,
    )


@search_router.get("/search", response_model=SearchPage)
async def search_events(
    db: Db,
    until: AsOf,
    types: Annotated[list[str], Query(min_length=1, max_length=screener.MAX_TYPES)],
    days: Annotated[int, Query(description="30 or 90")] = 30,
    sort: Literal["date", "ticker"] = "date",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=screener.MAX_LIMIT)] = 25,
) -> SearchPage:
    try:
        if days not in screener.PERIODS:
            raise ValueError("days")
        asked = screener.known_types(types)
        after = screener.decode_cursor(sort, cursor, asked, days) if cursor else None
    except ValueError as e:
        raise HTTPException(422, "Geçersiz sorgu.") from e
    found = await screener.search(
        db, types=asked, until=until, days=days, sort=sort, cursor=after, limit=limit
    )
    return _page(found, days, sort)


@router.get("/list", response_model=SearchPage)
async def question_list(
    db: Db,
    until: AsOf,
    question: Annotated[str, Query(max_length=60)],
    days: Annotated[int, Query(description="30 or 90")] = 30,
    sort: Literal["date", "ticker"] = "date",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=screener.MAX_LIMIT)] = 25,
) -> SearchPage:
    """The list behind one question of the index (its key), whatever its kind: the same rows, sorts,
    paging and cut as /events/search. An unknown question is a 404."""
    q = next((x for x in screener.questions() if x.key == question), None)
    if q is None:
        raise HTTPException(404, "Bu adreste bir soru yok.")
    scope = [q.key] if q.kind != "events" else list(q.types)
    try:
        if days not in screener.PERIODS:
            raise ValueError("days")
        if q.stateful:
            days = screener.PERIODS[0]  # a state has no period: one value, one cache key
        after = screener.decode_cursor(sort, cursor, scope, days) if cursor else None
    except ValueError as e:
        raise HTTPException(422, "Geçersiz sorgu.") from e
    if q.kind == "events":
        found = await screener.search(
            db, types=list(q.types), until=until, days=days, sort=sort, cursor=after, limit=limit
        )
    else:
        found = await screener.search_state(
            db, q, until=until, days=days, sort=sort, cursor=after, limit=limit
        )
    return _page(found, days, sort)
