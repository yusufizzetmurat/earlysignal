from __future__ import annotations

import asyncio
import logging
import math
import statistics
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Disclosure, DriftEvent, Embedding
from app.services.embedding_engine import Embedder

log = logging.getLogger(__name__)

DRIFT_CATEGORIES = ("ozel_durum", "financial", "board", "capital")


@dataclass(frozen=True)
class DriftSettings:
    # no flags until the company has history: early filings look novel only because there is little
    # to compare them with
    fallback_threshold: float = math.inf
    min_history: int = 5
    sigma: float = 2.0
    margin: float = 0.02


async def embed_pending(session: AsyncSession, embedder: Embedder) -> int:
    """Embed every disclosure with text that has no vector for this model version."""
    done = select(Embedding.disclosure_id).where(Embedding.model_version == embedder.model_version)
    rows = (
        await session.execute(
            select(Disclosure.id, Disclosure.parsed_text)
            .where(
                Disclosure.parsed_text.is_not(None),
                Disclosure.id.not_in(done),
            )
            .order_by(Disclosure.id)  # a stable order keeps concurrent writers from deadlocking
        )
    ).all()
    for disclosure_id, parsed_text in rows:
        vector = await asyncio.to_thread(embedder.embed, parsed_text or "")
        await session.execute(
            insert(Embedding)
            .values(
                disclosure_id=disclosure_id, model_version=embedder.model_version, vector=vector
            )
            .on_conflict_do_nothing()
        )
    await session.flush()
    return len(rows)


async def compute_drift(session: AsyncSession, model_version: str, settings: DriftSettings) -> int:
    """Bring drift events up to date for this model version; returns the rows written."""
    rows = (
        await session.execute(
            select(Disclosure.id, Disclosure.company_id, Disclosure.category, Embedding.vector)
            .join(Embedding, Embedding.disclosure_id == Disclosure.id)
            .where(
                Embedding.model_version == model_version,
                Disclosure.company_id.is_not(None),
                Disclosure.category.in_(DRIFT_CATEGORIES),
            )
            .order_by(
                Disclosure.company_id,
                Disclosure.category,
                Disclosure.published_at,
                Disclosure.kap_disclosure_index,
            )
        )
    ).all()
    stored: dict[tuple[object, str], set[tuple[object, object, bool, float]]] = {}
    for event in await session.scalars(
        select(DriftEvent).where(DriftEvent.model_version == model_version)
    ):
        stored.setdefault((event.company_id, event.category), set()).add(_signature(event))

    expected: dict[tuple[object, str], list[dict[str, object]]] = {}
    earlier: dict[tuple[object, str], list[tuple[object, object]]] = {}
    history: dict[tuple[object, str], list[float]] = {}
    for disclosure_id, company_id, category, vector in rows:
        key = (company_id, category)
        candidates = earlier.setdefault(key, [])
        group = expected.setdefault(key, [])
        if not candidates:
            candidates.append((disclosure_id, vector))
            continue
        prior_id, distance = _closest(vector, candidates)
        candidates.append((disclosure_id, vector))
        past = history.setdefault(key, [])
        flagged = distance > _threshold(past, settings)
        past.append(distance)
        group.append(
            {
                "company_id": company_id,
                "category": category,
                "disclosure_id": disclosure_id,
                "prior_disclosure_id": prior_id,
                "model_version": model_version,
                "drift_score": distance,
                "flagged": flagged,
            }
        )

    written = 0
    for (group_company, group_category), group_events in expected.items():
        current = stored.get((group_company, group_category), set())
        if {_signature_of(e) for e in group_events} == current:
            continue
        await session.execute(
            delete(DriftEvent).where(
                DriftEvent.model_version == model_version,
                DriftEvent.company_id == group_company,
                DriftEvent.category == group_category,
            )
        )
        if group_events:
            await session.execute(insert(DriftEvent).values(group_events))
            written += len(group_events)
    await session.flush()
    return written


def _signature(event: DriftEvent) -> tuple[object, object, bool, float]:
    return (
        event.disclosure_id,
        event.prior_disclosure_id,
        event.flagged,
        round(event.drift_score, 9),
    )


def _signature_of(values: dict[str, object]) -> tuple[object, object, bool, float]:
    score = values["drift_score"]
    assert isinstance(score, float)
    return (
        values["disclosure_id"],
        values["prior_disclosure_id"],
        bool(values["flagged"]),
        round(score, 9),
    )


def _closest(vector: object, candidates: list[tuple[object, object]]) -> tuple[object, float]:
    """The earlier filing nearest to ``vector``; on a tie the most recent one wins."""
    best_id, best = candidates[0][0], _cosine_distance(vector, candidates[0][1])
    for candidate_id, candidate in candidates[1:]:
        distance = _cosine_distance(vector, candidate)
        if distance <= best:
            best_id, best = candidate_id, distance
    return best_id, best


def _threshold(past: list[float], settings: DriftSettings) -> float:
    if len(past) < settings.min_history:
        return settings.fallback_threshold
    mean = statistics.fmean(past)
    spread = statistics.pstdev(past)
    return mean + max(settings.sigma * spread, settings.margin)


def _cosine_distance(a: object, b: object) -> float:
    import numpy as np

    x = np.asarray(a, dtype=np.float64)
    y = np.asarray(b, dtype=np.float64)
    similarity = float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y)))
    return max(0.0, min(2.0, 1.0 - similarity))
