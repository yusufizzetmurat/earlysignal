import hashlib
import math
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import EMBEDDING_DIM, Company, Disclosure, DriftEvent, Embedding
from app.services.drift_engine import DriftSettings, compute_drift, embed_pending
from app.services.embedding_engine import chunk_sentences


class FakeEmbedder:
    """Deterministic: identical text gives identical vectors, different text differs."""

    model_version = "fake-v1"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, text: str) -> list[float]:
        self.calls += 1
        seed = hashlib.sha256(text.encode()).digest()
        raw = [((seed[i % 32] + i * 7) % 255) / 255 - 0.5 for i in range(EMBEDDING_DIM)]
        norm = math.sqrt(sum(v * v for v in raw))
        return [v / norm for v in raw]


def test_chunking_respects_the_token_budget() -> None:
    sentences = [f"Cümle numarası {i} burada yer alıyor." for i in range(50)]

    def count(text: str) -> int:
        return len(text.split())

    chunks = chunk_sentences(sentences, count, budget=20)
    assert all(count(c) <= 20 for c in chunks)
    assert " ".join(chunks) == " ".join(sentences)  # nothing lost, order kept


def test_a_sentence_longer_than_the_budget_becomes_its_own_chunk() -> None:
    long = " ".join(["kelime"] * 30)
    chunks = chunk_sentences(["Kısa cümle.", long, "Son cümle."], lambda t: len(t.split()), 10)
    assert long in chunks


async def _company(session: AsyncSession) -> Company:
    company = Company(bist_ticker="AKCAL", kap_id="oid", name_tr="AKÇALI TASARRUF")
    session.add(company)
    await session.flush()
    return company


async def _own(
    session: AsyncSession, company: Company, index: int, text: str, days: int, category: str
) -> Disclosure:
    disclosure = Disclosure(
        company_id=company.id,
        kap_disclosure_index=index,
        filer_name=company.name_tr,
        category=category,
        parsed_text=text,
        published_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=days),
    )
    session.add(disclosure)
    await session.flush()
    return disclosure


@pytest.mark.db
async def test_embed_pending_embeds_once_per_model_version(db_session: AsyncSession) -> None:
    company = await _company(db_session)
    await _own(db_session, company, 1, "Şube açılışı yapılmıştır.", 0, "ozel_durum")
    await _own(db_session, company, 2, "Yeni şube faaliyete başlamıştır.", 5, "ozel_durum")
    embedder = FakeEmbedder()

    assert await embed_pending(db_session, embedder) == 2
    assert await embed_pending(db_session, embedder) == 0
    assert embedder.calls == 2
    rows = (await db_session.scalars(select(Embedding))).all()
    assert {r.model_version for r in rows} == {"fake-v1"}


@pytest.mark.db
async def test_drift_compares_with_previous_own_filing_in_same_category(
    db_session: AsyncSession,
) -> None:
    company = await _company(db_session)
    a = await _own(db_session, company, 1, "Şube açılışı yapılmıştır.", 0, "ozel_durum")
    b = await _own(db_session, company, 2, "Şube açılışı yapılmıştır.", 5, "ozel_durum")
    c = await _own(db_session, company, 3, "Temerrüt oluşmuştur.", 10, "ozel_durum")
    await _own(db_session, company, 4, "Kar payı dağıtılacaktır.", 7, "capital")
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)

    created = await compute_drift(db_session, embedder.model_version, DriftSettings())
    assert created == 2  # b vs a and c vs b; the first filing of a category has no prior

    events = {e.disclosure_id: e for e in (await db_session.scalars(select(DriftEvent))).all()}
    assert events[b.id].prior_disclosure_id == a.id
    assert events[b.id].drift_score == pytest.approx(0.0, abs=1e-6)  # identical text
    assert events[c.id].prior_disclosure_id == b.id
    assert events[c.id].drift_score > 0.1
    assert all(e.model_version == "fake-v1" for e in events.values())

    assert await compute_drift(db_session, embedder.model_version, DriftSettings()) == 0


@pytest.mark.db
async def test_third_party_and_other_category_filings_get_no_drift(
    db_session: AsyncSession,
) -> None:
    company = await _company(db_session)
    await _own(db_session, company, 1, "Genel bilgi formu.", 0, "other")
    await _own(db_session, company, 2, "Genel bilgi formu güncellendi.", 3, "other")
    third = await _own(db_session, company, 3, "Devre kesici uygulandı.", 4, "ozel_durum")
    third.company_id = None
    await _own(db_session, company, 4, "Devre kesici yeniden uygulandı.", 5, "ozel_durum")
    await db_session.flush()
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)
    assert await compute_drift(db_session, embedder.model_version, DriftSettings()) == 0


@pytest.mark.db
async def test_flagging_adapts_to_the_company_history(db_session: AsyncSession) -> None:
    company = await _company(db_session)
    # six near-identical filings, then a very different one
    for i in range(6):
        await _own(db_session, company, 10 + i, "Şube açılışı yapılmıştır.", i * 3, "ozel_durum")
    await _own(db_session, company, 20, "Konkordato talebinde bulunulmuştur.", 30, "ozel_durum")
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)

    settings = DriftSettings(fallback_threshold=2.0, min_history=5, sigma=2.0)
    await compute_drift(db_session, embedder.model_version, settings)
    flagged = (
        await db_session.scalars(select(DriftEvent).where(DriftEvent.flagged.is_(True)))
    ).all()
    assert len(flagged) == 1  # only the break from a stable history, despite the high fallback
    count = await db_session.scalar(select(func.count()).select_from(DriftEvent))
    assert count == 6


@pytest.mark.skipif(
    not os.environ.get("KAP_RUN_MODEL_TESTS"), reason="downloads the embedding model"
)
def test_real_model_separates_related_and_unrelated_text() -> None:
    from app.services.embedding_engine import SentenceTransformerEmbedder

    embedder = SentenceTransformerEmbedder()
    a = embedder.embed("Şirketimiz yeni şubesini Adıyaman'da faaliyete geçirmiştir.")
    b = embedder.embed("Şirketimizin Konya şubesi faaliyetlerine başlamıştır.")
    c = embedder.embed("Takas yükümlülüğünün yerine getirilmemesi nedeniyle temerrüt oluşmuştur.")
    assert len(a) == EMBEDDING_DIM

    def cosine(x: list[float], y: list[float]) -> float:
        return sum(i * j for i, j in zip(x, y, strict=True))

    assert cosine(a, b) > cosine(a, c)


@pytest.mark.db
async def test_prior_is_the_closest_earlier_filing_not_just_the_last(
    db_session: AsyncSession,
) -> None:
    company = await _company(db_session)
    branch = await _own(db_session, company, 1, "Şube açılışı yapılmıştır.", 0, "ozel_durum")
    await _own(db_session, company, 2, "Aylık sözleşme büyüklüğü açıklanmıştır.", 5, "ozel_durum")
    again = await _own(db_session, company, 3, "Şube açılışı yapılmıştır.", 10, "ozel_durum")
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)
    await compute_drift(db_session, embedder.model_version, DriftSettings())

    event = await db_session.scalar(select(DriftEvent).where(DriftEvent.disclosure_id == again.id))
    assert event is not None
    assert event.prior_disclosure_id == branch.id  # the same kind of filing, two filings back
    assert event.drift_score == pytest.approx(0.0, abs=1e-6)


@pytest.mark.db
async def test_no_flags_while_history_is_too_short(db_session: AsyncSession) -> None:
    company = await _company(db_session)
    await _own(db_session, company, 1, "Şube açılışı yapılmıştır.", 0, "ozel_durum")
    await _own(db_session, company, 2, "Konkordato talebinde bulunulmuştur.", 5, "ozel_durum")
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)
    await compute_drift(db_session, embedder.model_version, DriftSettings())
    assert await db_session.scalar(select(func.count()).where(DriftEvent.flagged.is_(True))) == 0


async def _events(session: AsyncSession) -> set[tuple[object, object, bool, float]]:
    rows = (await session.scalars(select(DriftEvent))).all()
    return {
        (e.disclosure_id, e.prior_disclosure_id, e.flagged, round(e.drift_score, 6)) for e in rows
    }


@pytest.mark.db
async def test_one_drift_event_per_disclosure_and_model(db_session: AsyncSession) -> None:
    from sqlalchemy.exc import IntegrityError

    company = await _company(db_session)
    a = await _own(db_session, company, 1, "Şube açılışı.", 0, "ozel_durum")
    b = await _own(db_session, company, 2, "Şube açılışı.", 1, "ozel_durum")
    c = await _own(db_session, company, 3, "Başka metin.", 2, "ozel_durum")
    common = {
        "company_id": company.id,
        "category": "ozel_durum",
        "model_version": "m",
        "drift_score": 0.1,
    }
    db_session.add(DriftEvent(disclosure_id=c.id, prior_disclosure_id=a.id, **common))
    await db_session.flush()
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            db_session.add(DriftEvent(disclosure_id=c.id, prior_disclosure_id=b.id, **common))
            await db_session.flush()


@pytest.mark.db
async def test_late_arriving_filing_gives_the_same_result_as_a_fresh_run(
    db_session: AsyncSession,
) -> None:
    company = await _company(db_session)
    texts = ["Şube açılışı yapılmıştır.", "Aylık satış rakamları.", "Genel müdür değişmiştir."]
    for i, text in enumerate(texts):
        await _own(db_session, company, 100 + i, text, i * 10, "ozel_durum")
    embedder = FakeEmbedder()
    await embed_pending(db_session, embedder)
    await compute_drift(db_session, embedder.model_version, DriftSettings())

    await _own(db_session, company, 99, "Genel müdür değişmiştir.", 5, "ozel_durum")
    await embed_pending(db_session, embedder)
    await compute_drift(db_session, embedder.model_version, DriftSettings())
    incremental = await _events(db_session)

    await db_session.execute(delete(DriftEvent))
    await compute_drift(db_session, embedder.model_version, DriftSettings())
    assert incremental == await _events(db_session)
