"""Import companies, filings and prices from local files.

Every import can be repeated: companies are matched by ticker, filings by their KAP index
and prices by ticker and day. A filing imported without text gets it when a later file has it.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, DailyPrice, Disclosure, DisclosureAttachment
from app.services import prices
from app.services.company_matcher import ISTANBUL
from app.services.document_parser import parse_kap_body
from app.services.kap_client import (
    Attachment,
    DisclosureDetail,
    DisclosureSummary,
    KapMember,
)
from app.services.pdf_text import MAX_BYTES, extract_pdf_text
from app.services.text_hygiene import turkish_lower

BATCH = 500

_BOARD_WORDS = ("yönetim kurulu", "genel kurul", "denetim komitesi", "genel müdür", "istifa")
_CAPITAL_WORDS = (
    "sermaye",
    "kar payı",
    "kâr payı",
    "temettü",
    "pay alım",
    "pay satış",
    "pay devri",
    "bedelli",
    "bedelsiz",
    "geri alım",
    "borçlanma aracı",
)


class ImportFailed(ValueError):
    """A file that cannot be imported; the message names the file and the row."""


@dataclass
class ImportStats:
    added: int = 0
    updated: int = 0
    unchanged: int = 0

    def __str__(self) -> str:
        return f"{self.added} added, {self.updated} updated, {self.unchanged} unchanged"


def _codes(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [c.upper() for c in value.replace(";", " ").replace(",", " ").split()]
    return value


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_missing(cls, value: Any) -> Any:
        return None if isinstance(value, str) and not value.strip() else value


class CompanyRow(_Row):
    ticker: str
    name: str
    codes: list[str] = []
    sector: str | None = None
    member_id: str | None = None

    _split = field_validator("codes", mode="before")(_codes)


class FilingRow(_Row):
    """``company`` is the filer's title as KAP writes it, ``ticker`` its share code: at least
    one is needed. ``related`` lists the other companies the filing is about."""

    index: int
    published_at: datetime
    company: str | None = None
    ticker: str | None = None
    related: list[str] = []
    kap_class: str | None = None
    subject: str | None = None
    summary: str | None = None
    text: str | None = None
    html: str | None = None
    year: int | None = None
    term: str | None = None
    is_late: bool = False

    _split = field_validator("related", mode="before")(_codes)

    @field_validator("published_at")
    @classmethod
    def _istanbul_time(cls, value: datetime) -> datetime:
        return value if value.tzinfo else value.replace(tzinfo=ISTANBUL)

    @field_validator("is_late", mode="before")
    @classmethod
    def _missing_is_false(cls, value: Any) -> Any:
        return False if value is None else value


class PriceRow(_Row):
    ticker: str
    day: date
    close: float
    volume: float | None = None
    adj_close: float | None = None


def read_rows[R: _Row](path: Path, model: type[R]) -> Iterator[R]:
    """The rows of a .csv file (with a header line) or a .jsonl file."""
    for number, raw in _raw_rows(path):
        try:
            yield model.model_validate(raw)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"])
            raise ImportFailed(f"{path}, line {number}: {where}: {first['msg']}") from exc


def _raw_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    if not path.is_file():
        raise ImportFailed(f"{path} not found")
    with path.open(encoding="utf-8-sig", newline="") as file:
        if path.suffix == ".csv":
            csv.field_size_limit(MAX_BYTES)
            reader = csv.DictReader(file)
            for row in reader:
                if None in row:
                    raise ImportFailed(f"{path}, line {reader.line_num}: too many columns")
                yield reader.line_num, dict(row)
        elif path.suffix == ".jsonl":
            for number, line in enumerate(file, start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError as exc:
                    raise ImportFailed(f"{path}, line {number}: not valid JSON") from exc
                yield number, row
        else:
            raise ImportFailed(f"{path}: expected a .csv or .jsonl file")


def _batches[T](rows: Iterable[T]) -> Iterator[list[T]]:
    batch: list[T] = []
    for row in rows:
        batch.append(row)
        if len(batch) == BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


async def import_companies(session: AsyncSession, rows: Iterable[CompanyRow]) -> ImportStats:
    stats = ImportStats()
    stored = {c.bist_ticker: c for c in await session.scalars(select(Company))}
    for row in rows:
        ticker = row.ticker.upper()
        values: dict[str, Any] = {
            "name_tr": row.name,
            "kap_codes": sorted({ticker, *row.codes}),
        }
        if row.sector:
            values["sector"] = row.sector
        if row.member_id:
            values["kap_id"] = row.member_id
        company = stored.get(ticker)
        if company is None:
            stored[ticker] = company = Company(bist_ticker=ticker, **values)
            session.add(company)
            stats.added += 1
        else:
            _update(company, values, stats)
    await session.flush()
    return stats


def _update(row: Any, values: dict[str, Any], stats: ImportStats) -> None:
    changed = {k: v for k, v in values.items() if getattr(row, k) != v}
    for key, value in changed.items():
        setattr(row, key, value)
    if changed:
        stats.updated += 1
    else:
        stats.unchanged += 1


def categorise(kap_class: str | None, subject: str | None) -> str:
    """KAP's disclosure class and subject as one of the categories in models.db."""
    if kap_class == "FR":
        return "financial"
    text = turkish_lower(subject or "")
    if "finansal rapor" in text or "faaliyet raporu" in text:
        return "financial"
    if kap_class not in ("ODA", None):
        return "other"
    if any(word in text for word in _BOARD_WORDS):
        return "board"
    if any(word in text for word in _CAPITAL_WORDS):
        return "capital"
    return "ozel_durum"


async def import_filings(session: AsyncSession, rows: Iterable[FilingRow]) -> ImportStats:
    stats = ImportStats()
    for batch in _batches(rows):
        stored = {
            d.kap_disclosure_index: d
            for d in await session.scalars(
                select(Disclosure).where(
                    Disclosure.kap_disclosure_index.in_(r.index for r in batch)
                )
            )
        }
        for row in batch:
            if not row.company and not row.ticker:
                raise ImportFailed(f"filing {row.index}: neither company nor ticker is given")
            text = row.text or (parse_kap_body([row.html]) if row.html else None) or None
            disclosure = stored.get(row.index)
            if disclosure is None:
                stored[row.index] = disclosure = Disclosure(
                    kap_disclosure_index=row.index,
                    filer_name=row.company or row.ticker or "",
                    filer_code=row.ticker.upper() if row.ticker else None,
                    kap_class=row.kap_class,
                    category=categorise(row.kap_class, row.subject),
                    subject=row.subject,
                    summary=row.summary,
                    raw_text=row.html,
                    parsed_text=text,
                    published_at=row.published_at,
                    related_codes=row.related,
                    report_year=row.year,
                    report_term=row.term,
                    is_late=row.is_late,
                )
                session.add(disclosure)
                stats.added += 1
            elif text and not disclosure.parsed_text:
                disclosure.parsed_text, disclosure.raw_text = text, row.html
                disclosure.events_version = None
                stats.updated += 1
            else:
                stats.unchanged += 1
        await session.flush()
    return stats


async def import_prices(session: AsyncSession, rows: Iterable[PriceRow]) -> ImportStats:
    stats = ImportStats()
    for batch in _batches(rows):
        values = {
            (r.ticker.upper(), r.day): {**r.model_dump(), "ticker": r.ticker.upper()} for r in batch
        }
        tickers = {t for t, _ in values}
        stored = set(
            (
                await session.execute(
                    select(DailyPrice.ticker, DailyPrice.day).where(
                        DailyPrice.ticker.in_(tickers),
                        DailyPrice.day.in_({d for _, d in values}),
                    )
                )
            ).all()
        )
        await prices.store(session, list(values.values()))
        known = len(stored & values.keys())
        stats.added += len(values) - known
        stats.updated += known
    return stats


# --- a folder written by the fetch command ----------------------------------------------


async def import_export(session: AsyncSession, folder: Path) -> ImportStats:
    """Import what ``fetch`` saved: member.json, list.json, raw/ and attachments/."""
    try:
        saved = json.loads((folder / "member.json").read_text(encoding="utf-8"))
        member, ticker = KapMember.model_validate(saved), str(saved["ticker"])
        listing = json.loads((folder / "list.json").read_text(encoding="utf-8"))
        summaries = [DisclosureSummary.model_validate(row) for row in listing]
    except (OSError, ValueError, KeyError) as exc:
        raise ImportFailed(f"{folder} is not a folder written by the fetch command: {exc}") from exc
    await import_companies(
        session,
        [
            CompanyRow(
                ticker=ticker,
                name=member.title,
                # KAP gives some members a number instead of share codes
                codes=[c for c in _codes(member.company_code) if not c.isdigit()],
                member_id=member.mkk_member_oid,
            )
        ],
    )
    details = {s.disclosure_index: _detail(folder, s.disclosure_index) for s in summaries}
    rows = []
    for s in summaries:
        detail = details[s.disclosure_index]
        related = _codes(s.related_stocks)
        if s.kap_title != member.title and ticker not in related:
            related.append(ticker)
        rows.append(
            FilingRow(
                index=s.disclosure_index,
                published_at=s.publish_date,
                company=s.kap_title,
                related=related,
                kap_class=s.disclosure_class,
                subject=s.subject,
                summary=s.summary,
                html="\n".join(detail.body_html) if detail else None,
                year=s.year,
                term=s.rule_type,
                is_late=s.is_late,
            )
        )
    stats = await import_filings(session, rows)
    for index, detail in details.items():
        if detail and detail.attachments:
            await _import_attachments(session, folder, index, detail.attachments)
    await session.flush()
    return stats


def _detail(folder: Path, index: int) -> DisclosureDetail | None:
    path = folder / "raw" / f"{index}.json"
    if not path.exists():
        return None
    try:
        return DisclosureDetail.model_validate_json(path.read_bytes())
    except ValueError as exc:
        raise ImportFailed(f"{path} is damaged; delete it and run fetch again") from exc


async def _import_attachments(
    session: AsyncSession, folder: Path, index: int, attachments: list[Attachment]
) -> None:
    """Record a filing's files and append the text of its PDFs, once."""
    disclosure = await session.scalar(
        select(Disclosure).where(Disclosure.kap_disclosure_index == index)
    )
    assert disclosure is not None
    done = set(
        await session.scalars(
            select(DisclosureAttachment.position).where(
                DisclosureAttachment.disclosure_id == disclosure.id
            )
        )
    )
    texts = [disclosure.parsed_text] if disclosure.parsed_text else []
    for position, attachment in enumerate(attachments, start=1):
        path = folder / "attachments" / f"{index}_{position}.{attachment.extension}"
        if position in done or not path.exists():
            continue
        row = DisclosureAttachment(
            disclosure_id=disclosure.id, file_name=attachment.file_name, position=position
        )
        text = _read_attachment(path, row)
        session.add(row)
        if text:
            texts.append(text)
            disclosure.events_version = None
    disclosure.parsed_text = "\n\n".join(texts) or None


def _read_attachment(path: Path, row: DisclosureAttachment) -> str | None:
    """The file's text; sets the row's status."""
    if path.suffix != ".pdf" or path.stat().st_size > MAX_BYTES:
        row.status, row.error = "skipped", "not a PDF" if path.suffix != ".pdf" else "too large"
        return None
    try:
        text, row.page_count = extract_pdf_text(path.read_bytes())
    except ValueError as exc:
        row.status, row.error = "failed", str(exc)
        return None
    row.status = "extracted" if text else "empty"
    return text or None
