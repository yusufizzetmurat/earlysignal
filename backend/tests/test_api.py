"""Every route, over the invented market of ``app.demo``."""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app import demo
from app.api.middleware.response_sanitiser import is_blocked
from app.database import get_db
from app.main import API_PREFIX, create_app
from app.services.importer import (
    CompanyRow,
    FilingRow,
    PriceRow,
    import_companies,
    import_filings,
    import_prices,
    read_rows,
)
from app.services.pipeline import process

pytestmark = [pytest.mark.db, pytest.mark.asyncio(loop_scope="module")]
EARLIER = "2026-05-15"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def market(
    database_url: str, tmp_path_factory: pytest.TempPathFactory
) -> AsyncIterator[AsyncConnection]:
    """The demo, imported once for the module in a transaction that is rolled back."""
    files = demo.write(tmp_path_factory.mktemp("demo"))
    engine = create_async_engine(database_url, poolclass=NullPool)
    async with engine.connect() as conn:
        transaction = await conn.begin()
        async with AsyncSession(conn, join_transaction_mode="create_savepoint") as session:
            await import_companies(session, read_rows(files.companies, CompanyRow))
            await import_filings(session, read_rows(files.filings, FilingRow))
            await import_prices(session, read_rows(files.prices, PriceRow))
            await process(session)
            await session.commit()
        yield conn
        await transaction.rollback()
    await engine.dispose()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def api(market: AsyncConnection) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()

    async def session() -> AsyncIterator[AsyncSession]:
        async with AsyncSession(market, join_transaction_mode="create_savepoint") as s:
            yield s

    app.dependency_overrides[get_db] = session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=f"http://test{API_PREFIX}") as c:
        yield c


async def get(api: httpx.AsyncClient, path: str, **params: Any) -> Any:
    response = await api.get(path, params=params)
    assert response.status_code == 200, (path, response.text)
    return response.json()


def moments(value: Any, key: str = "") -> list[tuple[str, str]]:
    """Every (key, value) of a response that says when something was published."""
    if isinstance(value, dict):
        return [m for k, v in value.items() for m in moments(v, k)]
    if isinstance(value, list):
        return [m for v in value for m in moments(v, key)]
    return [(key, value)] if key.endswith("_at") and isinstance(value, str) else []


def keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


COMPANY_PATHS = [
    "",
    "/scores",
    "/events",
    "/changes",
    "/status",
    "/overview",
    "/disclosures",
    "/trades",
    "/prices",
    "/report-periods",
]
MARKET_PATHS = [
    "/companies",
    "/reports/periods",
    "/reports/season",
    "/events/recent",
    "/events/search?types=buyback",
    "/market/status",
    "/market/top",
    "/market/weekly",
    "/market/unusual",
    "/market/event-study",
    "/screener/questions",
]


@pytest.mark.parametrize("path", [*(f"/companies/DM04{p}" for p in COMPANY_PATHS), *MARKET_PATHS])
async def test_no_route_gives_advice_or_looks_past_the_asked_day(
    api: httpx.AsyncClient, path: str
) -> None:
    now = await api.get(path)
    assert now.status_code == 200, now.text
    assert not [k for k in keys(now.json()) if is_blocked(k)]
    then = (await api.get(f"{path}{'&' if '?' in path else '?'}as_of={EARLIER}")).json()
    seen = [v for _, v in moments(then)]
    assert all(v[:10] <= EARLIER for v in seen), (path, max(seen, default=None))


async def test_the_openapi_document_lists_only_reads(api: httpx.AsyncClient) -> None:
    paths = create_app().openapi()["paths"]
    assert {method for item in paths.values() for method in item} == {"get"}


async def test_search_finds_companies_whatever_the_case_of_the_letters(
    api: httpx.AsyncClient,
) -> None:
    everyone = await get(api, "/companies")
    assert everyone["total"] == 24
    for text in ("incir", "İNCİR", "İncir"):
        assert [c["ticker"] for c in (await get(api, "/companies", search=text))["items"]] == [
            "DM10"
        ]
    assert (await get(api, "/companies", search="dm1", limit=3))["total"] == 10
    assert (await get(api, "/companies", search="zzz"))["items"] == []


async def test_an_unknown_company_or_filing_is_a_problem_response(api: httpx.AsyncClient) -> None:
    missing = await api.get("/companies/NOPE")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    unknown = "00000000-0000-0000-0000-000000000000"
    assert (await api.get(f"/companies/DM04/disclosures/{unknown}")).status_code == 404
    assert (await api.get("/companies/DM04/disclosures/not-a-uuid")).status_code == 422
    assert (await api.get("/companies", params={"as_of": "yesterday"})).status_code == 422


async def test_the_disclosure_list_pages_without_gaps_and_counts_what_it_holds(
    api: httpx.AsyncClient,
) -> None:
    path = "/companies/DM04/disclosures"
    whole = await get(api, path, page_size=100)
    ids = [d["disclosure_id"] for d in whole["items"]]
    paged = []
    for page in range(1, len(ids) // 7 + 2):
        paged += [
            d["disclosure_id"] for d in (await get(api, path, page=page, page_size=7))["items"]
        ]
    assert paged == ids and len(ids) == whole["total"] == len(set(ids))
    assert {d["relevance"] for d in whole["items"]} <= {"own", "about"}
    routine = await get(api, path, relevance="routine", page_size=100)
    assert all(d["relevance"] == "routine" for d in routine["items"])


async def test_a_filing_shows_its_sentences_scores_and_comparison(api: httpx.AsyncClient) -> None:
    changes = (await get(api, "/companies/DM04/changes"))["items"]
    assert changes
    last = changes[-1]
    body = await get(api, f"/companies/DM04/disclosures/{last['disclosure_id']}")
    assert [s["index"] for s in body["sentences"]] == list(range(len(body["sentences"])))
    assert any(s["phrases"] for s in body["sentences"])
    assert body["scores"]["risk"]["label"] in {"low", "medium", "high"}
    assert last["unchanged"] + last["edited"] + last["new_count"] == last["prose_sentences"]
    assert body["source_url"].endswith(f"/{body['kap_disclosure_index']}")


async def test_the_two_sides_of_a_deal_see_their_own_event(api: httpx.AsyncClient) -> None:
    found: Counter[tuple[bool, str]] = Counter()
    for n in range(1, 25):
        for event in (await get(api, f"/companies/DM{n:02d}/events"))["items"]:
            for tag in event["events"]:
                if tag["type"] in ("acquisition", "control_change"):
                    found[(event["own_filing"], tag["type"])] += 1
    assert set(found) == {(True, "acquisition"), (False, "control_change")}
    assert found[(True, "acquisition")] == found[(False, "control_change")]


async def test_the_overview_counts_what_the_events_and_files_hold(api: httpx.AsyncClient) -> None:
    for ticker in ("DM01", "DM04", "DM13"):
        overview = await get(api, f"/companies/{ticker}/overview")
        radar = await get(api, f"/companies/{ticker}/events")
        start = datetime.fromisoformat(overview["recent_from"])
        end = datetime.fromisoformat(overview["anchor"])

        def recent(event: dict[str, Any], start: datetime = start, end: datetime = end) -> bool:
            return start < datetime.fromisoformat(event["published_at"]) <= end

        notable = [
            e
            for e in radar["items"]
            if recent(e)
            and e["relevance"] in ("own", "about")
            and any(t["severity"] in ("high", "medium") for t in e["events"])
        ]
        assert overview["recent_total"] == len(notable), ticker
        assert overview["recent_files"] <= overview["recent_total"]


async def test_the_season_adds_up(api: httpx.AsyncClient) -> None:
    newest = (await get(api, "/reports/periods"))["items"][0]
    season = await get(api, "/reports/season")
    assert season["period_end"] == newest["period_end"] == "2026-09-30"
    assert season["filed"] == newest["filed"] == sum(d["companies"] for d in season["by_day"]) == 21
    assert season["kap_marked"] == 3
    assert {c["ticker"] for c in season["not_yet"]["items"]} == {"DM08", "DM16", "DM24"}
    assert (
        await api.get("/reports/season", params={"period_end": "2027-03-31"})
    ).status_code == 422


async def test_a_screener_question_counts_its_own_list(api: httpx.AsyncClient) -> None:
    index = await get(api, "/screener/questions")
    questions = index["items"]
    assert len(questions) > 8
    for q in questions:
        page = await get(api, "/screener/list", question=q["key"], days=90, limit=2)
        assert page["total"] == q["companies_90"], q["key"]
        tickers = [row["company"]["ticker"] for row in page["items"]]
        while page["next_cursor"]:
            page = await get(
                api,
                "/screener/list",
                question=q["key"],
                days=90,
                limit=2,
                cursor=page["next_cursor"],
            )
            tickers += [row["company"]["ticker"] for row in page["items"]]
        assert len(tickers) == len(set(tickers)) == q["companies_90"], q["key"]
    assert (await api.get("/screener/list", params={"question": "nope"})).status_code == 404
    bad = {"question": questions[0]["key"], "cursor": "broken"}
    assert (await api.get("/screener/list", params=bad)).status_code == 422


async def test_an_unknown_event_type_is_refused(api: httpx.AsyncClient) -> None:
    assert (await api.get("/events/search", params={"types": "nope"})).status_code == 422


async def test_weekly_counts_end_with_the_market_status_week(api: httpx.AsyncClient) -> None:
    status = await get(api, "/market/status")
    weekly = await get(api, "/market/weekly")
    assert weekly["weeks"][-1]["total"] == status["notable"]
    assert status["covered_companies"] == status["total_companies"] == 24


async def test_prices_stand_beside_the_index_and_mark_dividends(api: httpx.AsyncClient) -> None:
    prices = await get(api, "/companies/DM01/prices")
    days = [date.fromisoformat(p["day"]) for p in prices["points"]]
    assert days == sorted(days) and days[-1] - days[0] <= timedelta(days=366)
    assert all(p["index"] for p in prices["points"])
    assert len(prices["dividends"]) == 1


async def test_a_trade_notice_names_its_trader_and_stake(api: httpx.AsyncClient) -> None:
    trades = (await get(api, "/companies/DM04/trades"))["items"]
    assert trades and all(t["trader"] and t["stake_after"] for t in trades)


async def test_the_status_card_has_its_four_lines(api: httpx.AsyncClient) -> None:
    for ticker in ("DM04", "DM08", "DM12"):
        lines = {x["key"]: x for x in (await get(api, f"/companies/{ticker}/status"))["lines"]}
        assert list(lines) == ["measure", "audit", "report", "developments"]
        assert all(x["text"] for x in lines.values())
