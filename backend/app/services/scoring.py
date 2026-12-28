"""Score stored disclosures and persist axis scores plus per-sentence attributions."""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Disclosure, Score, SentenceScore
from app.services.keyword_scorer import KeywordScorer
from app.services.score_merger import merge

log = logging.getLogger(__name__)


@dataclass
class ScoringStats:
    scored: int = 0
    no_text: int = 0


async def score_pending(
    session: AsyncSession,
    scorer: KeywordScorer,
    disclosure_ids: Sequence[uuid.UUID] | None = None,
) -> ScoringStats:
    """Score every disclosure (or the given ones) that has text and no score yet for this scorer
    version. Scores are immutable per version: re-running adds nothing."""
    already = select(Score.disclosure_id).where(Score.scorer_version == scorer.version)
    query = select(Disclosure.id, Disclosure.parsed_text).where(
        Disclosure.parsed_text.is_not(None), Disclosure.id.not_in(already)
    )
    if disclosure_ids is not None:
        query = query.where(Disclosure.id.in_(disclosure_ids))

    stats = ScoringStats()
    for disclosure_id, text in (await session.execute(query)).all():
        result = scorer.score(text or "")
        if result is None:
            stats.no_text += 1
            continue
        axes = merge(result.axes)
        inserted = await session.scalar(
            insert(Score)
            .values(
                disclosure_id=disclosure_id,
                scorer_version=result.version,
                sentiment=axes.sentiment,
                sentiment_p=axes.sentiment_p,
                confidence=axes.confidence,
                confidence_p=axes.confidence_p,
                risk=axes.risk,
                risk_p=axes.risk_p,
                forward_guidance=axes.forward_guidance,
                forward_guidance_p=axes.forward_guidance_p,
            )
            .on_conflict_do_nothing()  # a parallel scorer got there first
            .returning(Score.id)
        )
        if inserted is None:
            continue
        session.add_all(
            SentenceScore(
                disclosure_id=disclosure_id,
                scorer_version=result.version,
                sentence_index=s.index,
                sentence_text=s.text,
                attribution_score=s.attribution,
            )
            for s in result.sentences
        )
        await session.flush()
        stats.scored += 1
    return stats
