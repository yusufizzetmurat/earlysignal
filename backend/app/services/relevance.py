"""How a disclosure relates to a company on whose page it appears (event_rules/relevance.yaml)."""

from __future__ import annotations

import re
from functools import cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from app.services.event_radar import Party, acts_on_market
from app.services.explain import codes_in_text
from app.services.text_hygiene import fold

RULES_PATH = Path(__file__).resolve().parents[2] / "event_rules" / "relevance.yaml"
RELEVANCES = ("own", "about", "listed", "routine")
Relevance = Literal["own", "about", "listed", "routine"]
DEFAULT_VIEW: tuple[Relevance, ...] = ("own", "about")


class _Patterns(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: list[str] = []
    summary: list[str] = []


class _Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listed_above: int
    routine: _Patterns
    each: _Patterns = _Patterns()
    listed_text: list[str] = []


@cache
def _rules() -> tuple[
    int,
    tuple[re.Pattern[str], ...],
    tuple[re.Pattern[str], ...],
    tuple[re.Pattern[str], ...],
    tuple[re.Pattern[str], ...],
]:
    rules = _Rules.model_validate(yaml.safe_load(RULES_PATH.read_bytes()))

    def compile_all(patterns: list[str]) -> tuple[re.Pattern[str], ...]:
        for p in patterns:
            if any(c.isupper() for c in p):
                raise ValueError(f"relevance pattern {p!r} must be lowercase")
        return tuple(re.compile(p.replace("ı", "i")) for p in patterns)

    return (
        rules.listed_above,
        compile_all(rules.routine.subject),
        compile_all(rules.routine.summary),
        compile_all(rules.each.subject + rules.each.summary),
        compile_all(rules.listed_text),
    )


def related_codes(raw: str | None) -> list[str]:
    """KAP's comma-separated related stock codes, in order, without duplicates."""
    return list(dict.fromkeys(c.strip() for c in (raw or "").split(",") if c.strip()))


TEXT_HEAD = 1500  # characters of a notice the listed_text patterns read


def related_count(codes: list[str] | None, text: str | None, links: int) -> int:
    """How many companies a notice names: the largest of KAP's related codes, the codes listed in
    its text (trading-ban notices often come without related codes) and the links stored for it."""
    return max(len(codes or []), len(codes_in_text(text)), links)


def classify_relevance(
    subject: str | None,
    summary: str | None,
    *,
    own: bool,
    related_count: int,
    filed_by_company: bool,
    text: str | None = None,
    company: Party | None = None,
) -> str:
    """``filed_by_company``: the filer is a listed company. Only notices from KAP, the exchange, MKK
    or regulators become "listed": a company's filing that names several companies is a group deal,
    about each of them."""
    listed_above, routine_subject, routine_summary, each, listed_text = _rules()
    subject_f, summary_f = fold(subject or ""), fold(summary or "")
    if any(p.search(subject_f) for p in routine_subject) or any(
        p.search(summary_f) for p in routine_summary
    ):
        return "routine"
    if own:
        return "own"
    if company is not None and not filed_by_company and acts_on_market(company, text):
        return "about"
    head = fold((text or "")[:TEXT_HEAD])
    if not filed_by_company and any(p.search(head) for p in listed_text):
        return "listed"
    acts_on_each = any(p.search(subject_f) or p.search(summary_f) for p in each)
    if related_count > listed_above and not filed_by_company and not acts_on_each:
        return "listed"
    return "about"


def link_relevance(  # noqa: PLR0913
    subject: str | None,
    summary: str | None,
    text: str | None,
    *,
    company: Party,
    own: bool,
    filer_listed: bool,
    codes: list[str] | None,
    links: int,
) -> str:
    return classify_relevance(
        subject,
        summary,
        own=own,
        related_count=related_count(codes, text, links),
        filed_by_company=filer_listed,
        text=text,
        company=company,
    )
