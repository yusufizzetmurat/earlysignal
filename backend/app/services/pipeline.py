"""What runs after an import: link filings to companies, tag them, group them, score them."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Disclosure, DisclosureCompany
from app.services.company_matcher import company_matcher
from app.services.event_files import file_events
from app.services.event_radar import tag_disclosures
from app.services.keyword_scorer import KeywordScorer
from app.services.scoring import score_pending
from app.services.text_changes import compute_changes


async def link_filings(session: AsyncSession) -> int:
    """Link each filing to its filer and to the companies it names. Filings imported before
    their company are linked on the next run. Returns the number of new links."""
    matcher = await company_matcher(session)
    linked = set(
        await session.execute(select(DisclosureCompany.disclosure_id, DisclosureCompany.company_id))
    )
    links: list[dict[str, object]] = []
    filers: list[dict[str, object]] = []
    changed = set()
    rows = await session.execute(
        select(
            Disclosure.id,
            Disclosure.company_id,
            Disclosure.filer_name,
            Disclosure.filer_code,
            Disclosure.related_codes,
        )
    )
    for disclosure_id, known, name, code, related in rows.all():
        filer = known or matcher.filer(name, [code] if code else [])
        if filer != known:
            filers.append({"id": disclosure_id, "company_id": filer})
            changed.add(disclosure_id)
        for company_id in {filer, *(matcher.code(c) for c in related)} - {None}:
            if (disclosure_id, company_id) not in linked:
                links.append({"disclosure_id": disclosure_id, "company_id": company_id})
                changed.add(disclosure_id)
    if filers:
        await session.execute(update(Disclosure), filers)
    for start in range(0, len(links), 1000):
        await session.execute(
            insert(DisclosureCompany).values(links[start : start + 1000]).on_conflict_do_nothing()
        )
    if changed:  # event types depend on who filed and who is named
        await session.execute(
            update(Disclosure), [{"id": i, "events_version": None} for i in changed]
        )
    await session.flush()
    return len(links)


async def process(session: AsyncSession, report: Callable[[str], None] = lambda _: None) -> None:
    """Bring everything derived from the filings up to date. Safe to repeat."""
    report(f"{await link_filings(session)} links to companies added")
    report(f"{await tag_disclosures(session)} filings tagged")
    report(f"{await file_events(session)} companies regrouped into developments")
    scorer = KeywordScorer()
    report(f"{(await score_pending(session, scorer)).scored} filings scored")
    compared = 0
    while (stats := await compute_changes(session, scorer)).compared:
        compared += stats.compared
    report(f"{compared} reports compared with their predecessors")


async def update_drift(session: AsyncSession) -> tuple[int, int]:
    """Embed new filings and recompute semantic drift. Needs the ``ml`` extra."""
    from app.services.drift_engine import DriftSettings, compute_drift, embed_pending
    from app.services.embedding_engine import MODEL_VERSION, SentenceTransformerEmbedder

    embedded = await embed_pending(session, SentenceTransformerEmbedder())
    return embedded, await compute_drift(session, MODEL_VERSION, DriftSettings())
