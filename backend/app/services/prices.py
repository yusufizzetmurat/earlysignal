from __future__ import annotations

import bisect
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, DailyPrice, Disclosure, DisclosureCompany
from app.services.event_radar import ISTANBUL, event_types, notable_about, types_of

INDEX = "XU100"
CLOSE = time(18, 0)
WINDOWS = {"short": (-1, 1), "week": (0, 5)}
MIN_EVENTS = 8  # fewer events of a kind are not summarised


async def store(session: AsyncSession, rows: list[dict[str, Any]]) -> int:
    """Insert or update rows of (ticker, day, close, volume, adj_close)."""
    columns = {c.name for c in DailyPrice.__table__.columns}
    updated = sorted(columns - {"ticker", "day"})
    for start in range(0, len(rows), 1000):
        statement = insert(DailyPrice).values(rows[start : start + 1000])
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=["ticker", "day"],
                set_={c: statement.excluded[c] for c in updated},
            )
        )
    await session.flush()
    return len(rows)


def _most(counts: Counter[str]) -> tuple[str, int]:
    return min(counts.items(), key=lambda kv: (-kv[1], kv[0]))


@dataclass
class Series:
    days: list[date]
    closes: list[float]

    def at(self, i: int) -> float | None:
        return self.closes[i] if 0 <= i < len(self.closes) else None


async def series(
    session: AsyncSession, tickers: list[str], *, total_return: bool = False
) -> dict[str, Series]:
    """Closes by day."""
    column: Any = DailyPrice.close
    if total_return:
        column = func.coalesce(DailyPrice.adj_close, DailyPrice.close)
    rows = (
        await session.execute(
            select(DailyPrice.ticker, DailyPrice.day, column)
            .where(DailyPrice.ticker.in_(tickers))
            .order_by(DailyPrice.ticker, DailyPrice.day)
        )
    ).all()
    result: dict[str, Series] = defaultdict(lambda: Series([], []))
    for ticker, day, close in rows:
        result[ticker].days.append(day)
        result[ticker].closes.append(close)
    return dict(result)


DIVIDEND_SUBJECTS = (
    "Kar Payı Dağıtım İşlemlerine İlişkin Bildirim",
    "Kar Payı Avansı Ödemesi İşlemlerine İlişkin Bildirim",
    "Kar Payı Bildirimi",
    "Hak Kullanımı",
    "Pay Mali Hak Kullanım İşlemi - Nakit Ödeme",
)
DIVIDEND_MIN = 0.001  # the smallest jump of adj_close / close read as a cash dividend
DIVIDEND_NOTICE_DAYS = 90  # the notice of a dividend comes at most this long before its ex-day
DIVIDEND_PAID_DAYS = 5  # ... or, the payment's notice, at most this long after it


def ex_days(rows: list[tuple[date, float, float | None]]) -> list[date]:
    """The ex-days of cash dividends in one share's stored bars (day, close, adj_close), oldest
    first: the source's ``adj_close`` is the close times the product of the dividend factors still
    to come, so ``adj_close / close`` rises on every ex-day and is flat between them."""
    found: list[date] = []
    last: float | None = None
    for day, close, adj in rows:
        if not adj or not close:
            last = None
            continue
        ratio = adj / close
        if last is not None and ratio / last - 1 > DIVIDEND_MIN:
            found.append(day)
        last = ratio
    return found


async def dividends(
    session: AsyncSession,
    ticker: str,
    company_id: Any,
    since: date,
    cutoff: datetime,
) -> list[tuple[date, Any]]:
    """The cash-dividend ex-days of a share from ``since``, each with the company's latest dividend
    notice published in the DIVIDEND_NOTICE_DAYS before it (the ex-day included), else its first in
    the DIVIDEND_PAID_DAYS after, or None: none, or not yet visible to the reader (published after
    ``cutoff``)."""
    rows = await session.execute(
        select(DailyPrice.day, DailyPrice.close, DailyPrice.adj_close)
        .where(DailyPrice.ticker == ticker, DailyPrice.day >= since)
        .order_by(DailyPrice.day)
    )
    days = ex_days([(d, c, a) for d, c, a in rows.all()])
    if not days:
        return []
    earliest = datetime.combine(days[0] - timedelta(days=DIVIDEND_NOTICE_DAYS), time(), ISTANBUL)
    query = (
        select(Disclosure.id, Disclosure.published_at)
        .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
        .where(
            DisclosureCompany.company_id == company_id,
            Disclosure.subject.in_(DIVIDEND_SUBJECTS),
            Disclosure.published_at >= earliest,
        )
        .order_by(Disclosure.published_at)
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    notices = [(p.astimezone(ISTANBUL).date(), i) for i, p in (await session.execute(query)).all()]
    out: list[tuple[date, Any]] = []
    for day in days:
        near = [i for d, i in notices if day - timedelta(days=DIVIDEND_NOTICE_DAYS) <= d <= day]
        paid = [i for d, i in notices if day < d <= day + timedelta(days=DIVIDEND_PAID_DAYS)]
        out.append((day, near[-1] if near else paid[0] if paid else None))
    return out


def event_day(published_at: datetime) -> date:
    local = published_at.astimezone(ISTANBUL)
    return local.date() + timedelta(days=1) if local.time() >= CLOSE else local.date()


def excess_return(
    share: Series,
    index: Series,
    day: date,
    window: tuple[int, int],
) -> float | None:
    """The share's return over the window minus the index's; None without the prices."""
    a, b = window
    i = bisect.bisect_left(share.days, day)
    if i >= len(share.days):
        return None
    start_s, end_s = share.at(i + a - 1), share.at(i + b)
    if start_s is None or end_s is None or i + a - 1 < 0:
        return None
    start_day, end_day = share.days[i + a - 1], share.days[i + b]
    j0, j1 = bisect.bisect_left(index.days, start_day), bisect.bisect_left(index.days, end_day)
    if j1 >= len(index.days) or index.days[j0] != start_day or index.days[j1] != end_day:
        return None
    return (end_s / start_s - 1) - (index.closes[j1] / index.closes[j0] - 1)


@dataclass(frozen=True)
class TypeStudy:
    type: str
    label: str
    window: str
    events: int
    companies: int  # distinct companies the events are about
    top_company: str  # the company with the most events
    top_share: float  # the share of events about it: a high share means one story
    top_month: str  # the month with the most events (YYYY-MM)
    month_share: float  # their share: several companies of one story fall in one month
    median: float  # median excess return
    lower: float  # 25th percentile
    upper: float  # 75th percentile
    negative_share: float


async def event_study(session: AsyncSession, until: datetime) -> list[TypeStudy]:
    """For each high or medium event type: excess returns after earlier events about a company (own
    or about, not lists or routine), one per company and day."""
    tags = event_types()
    notable = types_of("high", "medium")
    rows = (
        await session.execute(
            select(Company.bist_ticker, Disclosure.published_at, DisclosureCompany.event_types)
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .join(Company, Company.id == DisclosureCompany.company_id)
            .where(Disclosure.published_at <= until, notable_about())
        )
    ).all()
    prices = await series(session, sorted({r[0] for r in rows} | {INDEX}), total_return=True)
    index = prices.get(INDEX)
    if index is None:
        return []
    seen: set[tuple[str, str, date]] = set()  # one event per company, type and day
    returns: dict[tuple[str, str], list[float]] = defaultdict(list)
    whose: dict[tuple[str, str], list[str]] = defaultdict(list)
    when: dict[tuple[str, str], list[str]] = defaultdict(list)
    for ticker, published, types in rows:
        share = prices.get(ticker)
        if share is None:
            continue
        day = event_day(published)
        for t in set(types) & set(notable):
            if (ticker, t, day) in seen:
                continue
            seen.add((ticker, t, day))
            for name, window in WINDOWS.items():
                r = excess_return(share, index, day, window)
                if r is not None:
                    returns[(t, name)].append(r)
                    whose[(t, name)].append(ticker)
                    when[(t, name)].append(f"{day:%Y-%m}")
    studies = []
    for (t, name), values in sorted(returns.items()):
        if len(values) < MIN_EVENTS:
            continue
        q = statistics.quantiles(values, n=4)
        # ties go to the first ticker or month, not to the order the database returned rows
        top, top_n = _most(Counter(whose[(t, name)]))
        month, month_n = _most(Counter(when[(t, name)]))
        studies.append(
            TypeStudy(
                t,
                tags[t].label,
                name,
                len(values),
                len(set(whose[(t, name)])),
                top,
                top_n / len(values),
                month,
                month_n / len(values),
                statistics.median(values),
                q[0],
                q[2],
                sum(v < 0 for v in values) / len(values),
            )
        )
    return studies
