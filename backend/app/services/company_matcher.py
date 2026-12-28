"""Match the names and share codes written in a filing to companies in the database."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company
from app.services.text_hygiene import turkish_lower

log = logging.getLogger(__name__)

ISTANBUL = ZoneInfo("Europe/Istanbul")
_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")
_NOT_WORD = re.compile(r"[^0-9a-z]+")


def name_key(name: str) -> str:
    """A company title reduced to what stays the same between KAP's own spellings: case,
    Turkish letters, punctuation, the word "ve" and "sanayii" for "sanayi" are ignored."""
    lowered = turkish_lower(name).replace("i̇", "i").translate(_ASCII)
    words = _NOT_WORD.sub(" ", lowered).split()
    return " ".join("sanayi" if w == "sanayii" else w for w in words if w != "ve")


def code_key(code: str) -> str:
    return code.strip().upper()


def istanbul_day(moment: datetime | None) -> date | None:
    return moment.astimezone(ISTANBUL).date() if moment is not None else None


@dataclass
class Matcher:
    by_name: dict[str, Any] = field(default_factory=dict)
    by_code: dict[str, Any] = field(default_factory=dict)

    def add(self, company_id: Any, name: str, codes: Iterable[str]) -> None:
        key = name_key(name)
        if self.by_name.setdefault(key, company_id) != company_id:
            log.warning("two companies share the name %r; filings match the first", name)
        for code in codes:
            self.by_code[code_key(code)] = company_id

    def name(self, name: str) -> Any:
        return self.by_name.get(name_key(name))

    def code(self, code: str) -> Any:
        return self.by_code.get(code_key(code))

    def filer(self, title: str, codes: Iterable[str] = ()) -> Any:
        """The filing company: by its title, else by its codes when they agree."""
        by_title = self.name(title)
        if by_title is not None:
            return by_title
        found = {self.code(c) for c in codes} - {None}
        return found.pop() if len(found) == 1 else None


async def company_matcher(session: AsyncSession) -> Matcher:
    matcher = Matcher()
    rows = await session.execute(
        select(Company.id, Company.name_tr, Company.bist_ticker, Company.kap_codes).order_by(
            Company.created_at, Company.id
        )
    )
    for company_id, name, ticker, codes in rows.all():
        matcher.add(company_id, name, [ticker, *(codes or [])])
    return matcher
