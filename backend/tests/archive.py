"""A small archive for database tests, filled through the importer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure
from app.services.importer import (
    CompanyRow,
    FilingRow,
    PriceRow,
    import_companies,
    import_filings,
    import_prices,
)
from app.services.pipeline import process

NOW = datetime(2026, 11, 25, 15, tzinfo=UTC)
GENERAL = "Özel Durum Açıklaması (Genel)"
EXCHANGE = "BORSA İSTANBUL A.Ş."
PLATFORM = "KAMUYU AYDINLATMA PLATFORMU"


def title(ticker: str) -> str:
    return f"{ticker} ÖRNEK SANAYİ A.Ş."


class Archive:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._index = 900_000_000

    async def companies(self, *tickers: str) -> None:
        await import_companies(self.session, [CompanyRow(ticker=t, name=title(t)) for t in tickers])

    async def filing(self, ticker: str, days_ago: float, **values: Any) -> int:
        """A filing by the company, or about it when ``company`` names another filer."""
        self._index += 1
        if "company" in values:
            values.setdefault("related", [ticker])
        else:
            values["company"] = title(ticker)
        row = {"subject": GENERAL, "kap_class": "ODA", **values}
        await import_filings(
            self.session,
            [FilingRow(index=self._index, published_at=NOW - timedelta(days=days_ago), **row)],
        )
        return self._index

    async def prices(self, ticker: str, closes: dict[Any, float]) -> None:
        rows = [PriceRow(ticker=ticker, day=day, close=close) for day, close in closes.items()]
        await import_prices(self.session, rows)

    async def process(self) -> None:
        await process(self.session)

    async def company_id(self, ticker: str) -> Any:
        return await self.session.scalar(select(Company.id).where(Company.bist_ticker == ticker))

    async def disclosure(self, index: int) -> Disclosure:
        found = await self.session.scalar(
            select(Disclosure).where(Disclosure.kap_disclosure_index == index)
        )
        assert found is not None
        await self.session.refresh(found)
        return found
