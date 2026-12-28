import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, DailyPrice, Disclosure, DisclosureAttachment, DisclosureCompany
from app.services import importer
from app.services.fetch import fetch_company
from app.services.importer import (
    CompanyRow,
    FilingRow,
    ImportFailed,
    PriceRow,
    import_companies,
    import_export,
    import_filings,
    import_prices,
    read_rows,
)
from app.services.kap_client import DisclosureSummary, KapError, KapMember
from tests.archive import Archive


def test_csv_and_jsonl_rows_read_alike(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text(
        'index,published_at,company,related,text\n7,2026-03-02 10:30,ALFA A.Ş.,"BETAX, gamax",\n',
        encoding="utf-8",
    )
    row = {
        "index": 7,
        "published_at": "2026-03-02T10:30",
        "company": "ALFA A.Ş.",
        "related": ["BETAX", "GAMAX"],
    }
    (tmp_path / "a.jsonl").write_text(json.dumps(row) + "\n\n", encoding="utf-8")
    [from_csv] = read_rows(tmp_path / "a.csv", FilingRow)
    [from_json] = read_rows(tmp_path / "a.jsonl", FilingRow)
    assert from_csv == from_json
    assert from_csv.published_at.astimezone(UTC) == datetime(2026, 3, 2, 7, 30, tzinfo=UTC)
    assert from_csv.text is None


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("x.csv", "ticker,day,close\nALFAX,2026-01-05,abc\n", "x.csv.*2.*close"),
        ("x.csv", "ticker,day,close,colour\nALFAX,2026-01-05,1,red\n", "colour"),
        ("x.jsonl", "{not json}\n", "x.jsonl.*1"),
        ("x.xlsx", "", "csv"),
    ],
)
def test_a_bad_file_names_the_row(tmp_path: Path, name: str, content: str, message: str) -> None:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ImportFailed, match=message):
        list(read_rows(path, PriceRow))


def test_a_missing_file_is_reported(tmp_path: Path) -> None:
    with pytest.raises(ImportFailed):
        list(read_rows(tmp_path / "none.csv", PriceRow))


@pytest.mark.db
async def test_repeating_an_import_changes_nothing_and_a_later_text_is_added(
    db_session: AsyncSession, archive: Archive
) -> None:
    companies = [CompanyRow(ticker="ALFAX", name="ALFA A.Ş.", codes="ALFAX, ALFAB")]
    assert (await import_companies(db_session, companies)).added == 1
    assert (await import_companies(db_session, companies)).unchanged == 1

    values: dict[str, Any] = {
        "index": 5,
        "published_at": datetime(2026, 1, 5, 12, tzinfo=UTC),
        "ticker": "ALFAB",
        "subject": "Finansal Rapor",
    }
    assert (await import_filings(db_session, [FilingRow(**values)])).added == 1
    await archive.process()
    assert (await import_filings(db_session, [FilingRow(**values)])).unchanged == 1
    stats = await import_filings(db_session, [FilingRow(**values, text="Olağan bir metin.")])
    assert stats.updated == 1
    filing = await archive.disclosure(5)
    assert filing.parsed_text == "Olağan bir metin." and filing.events_version is None
    assert filing.company_id == await archive.company_id("ALFAX")

    prices = [PriceRow(ticker="ALFAX", day=date(2026, 1, 5), close=10)]
    assert (await import_prices(db_session, prices)).added == 1
    prices[0].close = 11
    await import_prices(db_session, prices)
    assert await db_session.scalar(select(DailyPrice.close)) == 11


@pytest.mark.db
async def test_filings_imported_before_their_company_are_linked_later(archive: Archive) -> None:
    index = await archive.filing("ALFAX", 1, summary="Genel Müdürün İstifası Hakkında")
    await archive.process()
    assert (await archive.disclosure(index)).company_id is None
    await archive.companies("ALFAX")
    await archive.process()
    filing = await archive.disclosure(index)
    assert filing.company_id == await archive.company_id("ALFAX")
    assert filing.event_types == ["leadership_exit"]
    links = await archive.session.scalar(select(func.count()).select_from(DisclosureCompany))
    assert links == 1


OID = "member-1"


class FakeKap:
    """What the KAP client returns, without the network."""

    def __init__(self) -> None:
        self.asked: list[int] = []
        self.broken: set[int] = set()

    def resolve_member(self, ticker: str) -> KapMember:
        return KapMember(company_code="1234", mkk_member_oid=OID, title="ALFA GIDA A.Ş.")

    def list_disclosures(self, member_oid: str, start: date, end: date) -> list[DisclosureSummary]:
        def row(index: int, filer: str, **values: Any) -> DisclosureSummary:
            return DisclosureSummary.model_validate(
                {
                    "disclosureIndex": index,
                    "publishDate": f"0{index}.03.2026 10:00:00",
                    "kapTitle": filer,
                    "subject": "Özel Durum Açıklaması (Genel)",
                    "disclosureClass": "ODA",
                    **values,
                }
            )

        return [
            row(1, "ALFA GIDA A.Ş.", attachmentCount=1),
            row(2, "SERMAYE PİYASASI KURULU", relatedStocks="ALFAX"),
        ]

    def get_detail_raw(self, index: int) -> Any:
        self.asked.append(index)
        if index in self.broken:
            raise KapError("HTTP 500")
        basic = {
            "disclosureId": f"id{index}",
            "disclosureIndex": index,
            "publishDate": f"2026.03.0{index} 10:00:00",
        }
        return {
            "disclosure": {"disclosureBasic": basic},
            "disclosureBody": [
                '<div class="text-block-value"><p>Örnek açıklama metni yayımlanmıştır.</p></div>'
            ],
            "attachments": [{"objId": "f1", "fileName": "ek.txt", "fileExtension": "txt"}]
            if index == 1
            else [],
        }

    def download_attachment(self, obj_id: str) -> bytes:
        return b"plain"


@pytest.mark.db
async def test_what_fetch_saves_can_be_imported(db_session: AsyncSession, tmp_path: Path) -> None:
    kap = FakeKap()
    kap.broken = {2}
    span = date(2026, 3, 1), date(2026, 3, 31)
    first = fetch_company(kap, "alfax", *span, tmp_path)
    assert (first.filings, first.details, first.attachments) == (2, 1, 1)
    assert first.failed == ["2: HTTP 500"]
    kap.broken = set()
    again = fetch_company(kap, "alfax", *span, tmp_path)
    assert not again.failed and kap.asked == [1, 2, 2]  # a saved filing is not asked for again

    assert (await import_export(db_session, tmp_path)).added == 2
    company = await db_session.scalar(select(Company))
    assert company is not None and (company.bist_ticker, company.name_tr) == (
        "ALFAX",
        "ALFA GIDA A.Ş.",
    )
    filings = (
        await db_session.scalars(select(Disclosure).order_by(Disclosure.kap_disclosure_index))
    ).all()
    assert [f.parsed_text for f in filings] == ["Örnek açıklama metni yayımlanmıştır."] * 2
    assert filings[1].related_codes == ["ALFAX"]
    attachment = await db_session.scalar(select(DisclosureAttachment))
    assert attachment is not None and attachment.status == "skipped"
    assert (await import_export(db_session, tmp_path)).unchanged == 2


@pytest.mark.db
async def test_a_folder_fetch_did_not_write_is_refused(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    with pytest.raises(ImportFailed, match="fetch"):
        await importer.import_export(db_session, tmp_path)
