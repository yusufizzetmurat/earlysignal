"""The migrated schema enforces what the import relies on."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import (
    Base,
    Company,
    Disclosure,
    DisclosureCompany,
    Embedding,
    Score,
    SentenceScore,
)

pytestmark = pytest.mark.db


async def test_migration_matches_models(db_session: AsyncSession) -> None:
    conn = await db_session.connection()
    tables = await conn.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    assert set(Base.metadata.tables) <= tables
    ext = await db_session.scalar(
        text("SELECT extversion FROM pg_extension WHERE extname='vector'")
    )
    assert ext is not None


def _company() -> Company:
    return Company(bist_ticker="AKCAL", kap_id="member-1", name_tr="AKÇALI TASARRUF")


def _disclosure(company: Company | None, index: int = 900000010) -> Disclosure:
    return Disclosure(
        company_id=company.id if company else None,
        kap_disclosure_index=index,
        filer_name="AKÇALI TASARRUF FİNANSMAN A.Ş.",
        category="ozel_durum",
        published_at=datetime(2026, 9, 9, 13, 30, tzinfo=UTC),
    )


async def test_server_defaults_fill_ids_and_timestamps(db_session: AsyncSession) -> None:
    company = _company()
    db_session.add(company)
    await db_session.flush()
    assert company.id is not None
    disclosure = _disclosure(company)
    db_session.add(disclosure)
    await db_session.flush()
    await db_session.refresh(disclosure)
    assert disclosure.ingested_at is not None
    assert disclosure.source_url == "https://www.kap.org.tr/tr/Bildirim/900000010"


async def test_kap_disclosure_index_is_an_idempotency_key(db_session: AsyncSession) -> None:
    db_session.add(_disclosure(None))
    await db_session.flush()
    db_session.add(_disclosure(None))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_third_party_disclosure_links_to_related_companies(db_session: AsyncSession) -> None:
    company = _company()
    db_session.add(company)
    await db_session.flush()
    disclosure = _disclosure(None)  # filed by someone we do not track
    db_session.add(disclosure)
    await db_session.flush()
    db_session.add(DisclosureCompany(disclosure_id=disclosure.id, company_id=company.id))
    await db_session.flush()
    linked = await db_session.scalar(
        select(DisclosureCompany.disclosure_id).where(DisclosureCompany.company_id == company.id)
    )
    assert linked == disclosure.id


async def test_embedding_vector_round_trips(db_session: AsyncSession) -> None:
    disclosure = _disclosure(None)
    db_session.add(disclosure)
    await db_session.flush()
    vector = [0.0] * 767 + [1.0]
    db_session.add(Embedding(disclosure_id=disclosure.id, model_version="test", vector=vector))
    await db_session.flush()
    stored = await db_session.scalar(select(Embedding.vector))
    assert stored is not None and list(stored) == vector


async def _expect_integrity_error(db_session: AsyncSession, *rows: object) -> None:
    db_session.add_all(rows)
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


async def test_unknown_category_is_rejected(db_session: AsyncSession) -> None:
    disclosure = _disclosure(None)
    disclosure.category = "ozel-durum"
    await _expect_integrity_error(db_session, disclosure)


async def test_score_probabilities_are_bounded_and_paired(db_session: AsyncSession) -> None:
    disclosure = _disclosure(None)
    db_session.add(disclosure)
    await db_session.flush()
    for bad in (
        {"risk": "high", "risk_p": 1.5},
        {"risk": "high"},  # label without probability
        {"risk": "extreme", "risk_p": 0.5},
    ):
        with pytest.raises(IntegrityError):
            async with db_session.begin_nested():
                db_session.add(Score(disclosure_id=disclosure.id, scorer_version="v1", **bad))
                await db_session.flush()


async def test_sentence_scores_require_a_matching_score(db_session: AsyncSession) -> None:
    disclosure = _disclosure(None)
    db_session.add(disclosure)
    await db_session.flush()
    orphan = SentenceScore(
        disclosure_id=disclosure.id,
        scorer_version="v1",
        sentence_index=0,
        sentence_text="Zarar açıklandı.",
        attribution_score=0.4,
    )
    await _expect_integrity_error(db_session, orphan)
