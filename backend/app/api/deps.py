from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.db import Disclosure
from app.services.kap_client import ISTANBUL
from app.services.keyword_scorer import KeywordScorer


@lru_cache
def get_scorer() -> KeywordScorer:
    return KeywordScorer()


async def as_of(
    db: Annotated[AsyncSession, Depends(get_db)],
    day: Annotated[
        date | None,
        Query(alias="as_of", description="Read the archive as it stood at the end of this day"),
    ] = None,
) -> datetime:
    """The moment every answer is read at: the end of ``as_of``, else the newest filing."""
    if day is not None:
        return datetime.combine(day + timedelta(days=1), time(), ISTANBUL) - timedelta(
            microseconds=1
        )
    newest = await db.scalar(select(func.max(Disclosure.published_at)))
    return newest or datetime.now(UTC)


AsOf = Annotated[datetime, Depends(as_of)]
