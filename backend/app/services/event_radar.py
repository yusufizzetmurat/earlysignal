"""Event radar: what happened, from KAP's own disclosure subjects and summaries."""

from __future__ import annotations

import hashlib
import logging
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany
from app.services.text_hygiene import fold

log = logging.getLogger(__name__)

RULES_PATH = Path(__file__).resolve().parents[2] / "event_rules" / "events.yaml"
# relevance is written with the event types, per link: its rules are part of the version
RELEVANCE_PATH = RULES_PATH.with_name("relevance.yaml")
SEVERITIES = ("high", "medium", "recurring")
ISTANBUL = ZoneInfo("Europe/Istanbul")
TEXT_HEAD = 1500  # characters of a filing's text that text_also / unless_text read
UNUSUAL_MIN_COUNT = 3  # fewer than this in a month is never called unusual
MIN_PEERS = 20  # a month is judged against at least this many other covered companies
# the share deals decided per company (for_company); the version of that code is part of the rules
# version, so a change to it re-tags every disclosure
DEAL_TYPES = frozenset({"control_change", "acquisition", "asset_sale"})
RESOLVER_VERSION = "v1"


@dataclass(frozen=True)
class EventTag:
    type: str
    label: str
    severity: str
    family: str


@dataclass(frozen=True)
class _Rule:
    type: str
    label: str
    severity: str
    family: str
    subject: tuple[re.Pattern[str], ...]
    summary: tuple[re.Pattern[str], ...]
    supersedes: tuple[str, ...] = ()
    unless: tuple[re.Pattern[str], ...] = ()  # on subject and summary: the rule does not apply
    late: bool = False  # applies only to filings KAP flags as made after their deadline
    # on the filing's text, in addition to its subject or summary (auditor report headings)
    text: tuple[re.Pattern[str], ...] = ()
    # on the opening of the text (TEXT_HEAD): also applies / does not apply when one matches
    text_also: tuple[re.Pattern[str], ...] = ()
    text_also_subject: tuple[re.Pattern[str], ...] = ()  # text_also only under these subjects
    unless_text: tuple[re.Pattern[str], ...] = ()
    # on the opening of the text: text_also does not apply when one matches (the subject or the
    # summary may still)
    unless_text_also: tuple[re.Pattern[str], ...] = ()
    issuer_only: bool = False  # on the issuing company's page only (for_company)
    # spans of the subject or summary that are not the event ("Komite Yapılanması"): blanked before
    # `subject` and `summary` are read, so the rest of a title still counts
    mask: tuple[re.Pattern[str], ...] = ()

    def _masked(self, s: str) -> str:
        for p in self.mask:
            s = p.sub(" ", s)
        return s

    def named(self, subject: str, summary: str) -> bool:
        """The subject or the summary names the event (folded), whatever the text says."""
        subject, summary = self._masked(subject), self._masked(summary)
        return any(p.search(subject) for p in self.subject) or any(
            p.search(summary) for p in self.summary
        )

    def matches(self, subject: str, summary: str, late: bool = False, text: str = "") -> bool:
        if self.late and not late:
            return False
        if self.text and not any(p.search(text) or p.search(summary) for p in self.text):
            return False
        head = self._masked(text[:TEXT_HEAD])
        if any(p.search(subject) or p.search(summary) for p in self.unless):
            return False
        if any(p.search(head) for p in self.unless_text):
            return False
        if (
            any(p.search(head) for p in self.text_also)
            and (
                not self.text_also_subject or any(p.search(subject) for p in self.text_also_subject)
            )
            and not any(p.search(head) for p in self.unless_text_also)
        ):
            return True
        if self.late and not (self.subject or self.summary):
            return True
        return self.named(subject, summary)


class _RuleSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    family: str
    severity: str
    subject: list[str] = []
    summary: list[str] = []
    supersedes: list[str] = []
    unless: list[str] = []
    late: bool = False
    text: list[str] = []
    text_also: list[str] = []
    text_also_subject: list[str] = []
    unless_text: list[str] = []
    unless_text_also: list[str] = []
    mask: list[str] = []
    per_company: bool = False  # assigned by for_company, not by patterns
    issuer_only: bool = False  # the issuing company's event: decided per company


class _OwnershipSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    no_event: list[str]
    shares: list[str]
    business: list[str]
    buy_subject: list[str]
    sell_subject: list[str]
    sell: list[str]
    buy: list[str]
    transfer: list[str]
    own_shares: list[str]
    own_shares_summary: list[str]
    parent_shares: list[str]
    group_party: list[str]
    group_named: list[str]
    third_party_buyer: list[str]
    ours: list[str]
    not_buyers: list[str]
    we_buy: list[str]
    target_group: list[str]
    holder: list[str]
    legal_forms: list[str]
    name_fillers: list[str]
    generic_first_words: list[str]


class _IssuerSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    words: list[str]
    buyer_words: list[str]
    aliases: list[str]
    not_tickers: list[str]
    subsidiary: list[str]
    intermediaries: list[str]


class _MarketMeasureSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    cue: list[str]


class _LeaseIssuerSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: list[str]
    replaces: str
    type: str


class _LenderSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: list[str]
    type: str
    loan: list[str]
    own: list[str]


class _ParticipationSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    cue: list[str]


class _WarrantSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str
    title: list[str]
    codes: list[str]
    issuers: list[str]


class _RulesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ignore_subject: list[str] = []
    ignore_summary: list[str] = []
    families: dict[str, str]
    types: dict[str, _RuleSpec]
    ownership: _OwnershipSpec
    issuer: _IssuerSpec
    market_measure: _MarketMeasureSpec
    lease_issuer: _LeaseIssuerSpec
    lender: _LenderSpec
    participation: _ParticipationSpec
    warrants: _WarrantSpec


Patterns = tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class _Ownership:
    no_event: Patterns
    shares: Patterns
    business: Patterns
    buy_subject: Patterns
    sell_subject: Patterns
    sell: Patterns
    buy: Patterns
    transfer: Patterns
    own_shares: Patterns
    own_shares_summary: Patterns
    parent_shares: Patterns
    group_party: Patterns
    group_named: Patterns
    third_party_buyer: Patterns
    ours: Patterns
    not_buyers: Patterns
    we_buy: Patterns
    target_group: Patterns
    holder: Patterns
    legal_forms: frozenset[str]
    name_fillers: frozenset[str]
    generic_first_words: frozenset[str]


@dataclass(frozen=True)
class _PerCompany:
    issuer_words: tuple[str, ...]
    buyer_words: tuple[str, ...]
    aliases: frozenset[str]
    not_tickers: frozenset[str]
    subsidiary: Patterns  # the filer's subsidiary or affiliate, named as such
    intermediaries: Patterns  # filer names that make it an intermediary (a broker)
    measure: _Rule  # the type a market measure carries, as its rule
    cue: Patterns
    lease_name: Patterns
    lease_replaces: str
    lease: _Rule  # what it is there
    lender_name: Patterns  # a bank's name
    lender: _Rule  # the type a loan's restructuring is not on the lender's page
    lender_loan: Patterns  # a loan restructured: the borrower's, not the lender's
    lender_own: Patterns  # the title marks the loan as the bank's own borrowing
    participation: _Rule  # the type that is not the filer's when it joins another's raise
    participation_cue: Patterns  # the title says the filer joins (or not) a raise
    warrant: _Rule  # the type a trade cancellation in warrants is not
    warrant_title: Patterns  # a trade cancellation
    warrant_codes: frozenset[str]
    warrant_issuers: frozenset[str]


def _compile(event_type: str, pattern: str) -> re.Pattern[str]:
    r"""Patterns are written in lowercase. Text is folded (Turkish lowercase, ı to i) before
    matching; a pattern gets only the ı to i fold, since lowercasing it would turn escapes like \S
    into \s."""
    if any(c.isupper() for c in pattern):
        raise ValueError(f"event type {event_type}: pattern {pattern!r} must be lowercase")
    try:
        return re.compile(pattern.replace("ı", "i"))
    except re.error as exc:
        raise ValueError(f"event type {event_type}: invalid pattern {pattern!r}: {exc}") from exc


@cache
def _load(
    path: Path = RULES_PATH,
) -> tuple[
    str,
    tuple[_Rule, ...],
    tuple[str, ...],
    dict[str, str],
    tuple[str, ...],
    _Ownership,
    _PerCompany,
]:
    raw = path.read_bytes()
    spec = _RulesFile.model_validate(yaml.safe_load(raw))
    rules = []
    for name, rule in spec.types.items():
        if rule.family not in spec.families:
            raise ValueError(f"event type {name}: unknown family {rule.family!r}")
        if rule.severity not in SEVERITIES:
            raise ValueError(f"event type {name}: unknown severity {rule.severity!r}")
        if not (rule.subject or rule.summary or rule.late or rule.text_also or rule.per_company):
            raise ValueError(f"event type {name}: no subject or summary patterns")
        unknown = set(rule.supersedes) - set(spec.types)
        if unknown:
            raise ValueError(f"event type {name}: supersedes unknown types {sorted(unknown)}")
        rules.append(
            _Rule(
                type=name,
                label=rule.label,
                severity=rule.severity,
                family=rule.family,
                subject=tuple(_compile(name, p) for p in rule.subject),
                summary=tuple(_compile(name, p) for p in rule.summary),
                supersedes=tuple(rule.supersedes),
                unless=tuple(_compile(name, p) for p in rule.unless),
                late=rule.late,
                text=tuple(_compile(name, p) for p in rule.text),
                text_also=tuple(_compile(name, p) for p in rule.text_also),
                text_also_subject=tuple(_compile(name, p) for p in rule.text_also_subject),
                unless_text=tuple(_compile(name, p) for p in rule.unless_text),
                unless_text_also=tuple(_compile(name, p) for p in rule.unless_text_also),
                issuer_only=rule.issuer_only,
                mask=tuple(_compile(name, p) for p in rule.mask),
            )
        )
    ignore = tuple(fold(x) for x in spec.ignore_subject)
    ignore_summary = tuple(fold(x) for x in spec.ignore_summary)
    digest = hashlib.sha256(raw + RELEVANCE_PATH.read_bytes()).hexdigest()[:8]
    version = f"events-{RESOLVER_VERSION}-{digest}"
    o = spec.ownership
    words = {"legal_forms", "name_fillers", "generic_first_words"}
    ownership = _Ownership(
        **{
            key: tuple(_compile(f"ownership.{key}", p) for p in patterns)
            for key, patterns in o.model_dump().items()
            if key not in words
        },
        legal_forms=frozenset(fold(w) for w in o.legal_forms),
        name_fillers=frozenset(fold(w) for w in o.name_fillers),
        generic_first_words=frozenset(fold(w) for w in o.generic_first_words),
    )
    by_type = {r.type: r for r in rules}
    _check_per_company_types(spec, by_type)
    lease, lender = spec.lease_issuer, spec.lender
    participation, warrants = spec.participation, spec.warrants
    per_company = _PerCompany(
        issuer_words=tuple(fold(w) for w in spec.issuer.words),
        buyer_words=tuple(fold(w) for w in spec.issuer.buyer_words),
        aliases=frozenset(fold(w) for w in spec.issuer.aliases),
        not_tickers=frozenset(fold(w) for w in spec.issuer.not_tickers),
        subsidiary=tuple(_compile("issuer.subsidiary", p) for p in spec.issuer.subsidiary),
        intermediaries=tuple(
            _compile("issuer.intermediaries", p) for p in spec.issuer.intermediaries
        ),
        measure=by_type[spec.market_measure.type],
        cue=tuple(_compile("market_measure.cue", p) for p in spec.market_measure.cue),
        lease_name=tuple(_compile("lease_issuer.name", p) for p in lease.name),
        lease_replaces=lease.replaces,
        lease=by_type[lease.type],
        lender_name=tuple(_compile("lender.name", p) for p in lender.name),
        lender=by_type[lender.type],
        lender_loan=tuple(_compile("lender.loan", p) for p in lender.loan),
        lender_own=tuple(_compile("lender.own", p) for p in lender.own),
        participation=by_type[participation.type],
        participation_cue=tuple(_compile("participation.cue", p) for p in participation.cue),
        warrant=by_type[warrants.type],
        warrant_title=tuple(_compile("warrants.title", p) for p in warrants.title),
        warrant_codes=frozenset(fold(c) for c in warrants.codes),
        warrant_issuers=frozenset(fold(c) for c in warrants.issuers),
    )
    return (
        version,
        tuple(rules),
        ignore,
        dict(spec.families),
        ignore_summary,
        ownership,
        per_company,
    )


def _check_per_company_types(spec: _RulesFile, by_type: dict[str, _Rule]) -> None:
    """Each per-company section names event types the rules define."""
    named = (
        ("market_measure", spec.market_measure.type),
        ("lease_issuer", spec.lease_issuer.replaces),
        ("lease_issuer", spec.lease_issuer.type),
        ("lender", spec.lender.type),
        ("participation", spec.participation.type),
        ("warrants", spec.warrants.type),
    )
    for key, value in named:
        if value not in by_type:
            raise ValueError(f"{key}: unknown type {value!r}")


def stored_version() -> str:
    """What stored tags and context were made with: the event rules and the explainers."""
    from app.services import explain  # explain -> text_changes; imported here to stay light

    return f"{rules_version()}+{explain.version()}"


def rules_version() -> str:
    return _load()[0]


def event_types() -> dict[str, EventTag]:
    return {r.type: EventTag(r.type, r.label, r.severity, r.family) for r in _load()[1]}


def families() -> dict[str, str]:
    """Family key -> label, in display order."""
    return _load()[3]


def classify(
    subject: str | None, summary: str | None, late: bool = False, text: str | None = None
) -> list[EventTag]:
    """``late``: KAP flags the filing as made after its legal deadline. ``text``: the filing's text,
    for rules that read it (auditor report headings); without it those rules do not apply."""
    subject_l, summary_l = fold(subject or ""), fold(summary or "")
    if any(ignored in subject_l for ignored in _load()[2]) or any(
        ignored in summary_l for ignored in _load()[4]
    ):
        return []
    text_l = fold(text) if text else ""
    matched = [rule for rule in _load()[1] if rule.matches(subject_l, summary_l, late, text_l)]
    dropped = {name for rule in matched for name in rule.supersedes}
    return [
        EventTag(rule.type, rule.label, rule.severity, rule.family)
        for rule in matched
        if rule.type not in dropped
    ]


@dataclass(frozen=True)
class Party:
    """A company on whose page a disclosure appears."""

    ticker: str
    name: str


_TOKEN = re.compile(r"[\w']+|,")
_COMPANY = "<co>"  # a legal form (A.Ş., T.A.Ş.): the end of a company's name
_WINDOW = 30  # tokens after a company's name in which its part in the deal is told
_NAME_MAX = 6  # words of another company's name in a list ("X, Y ve Z A.Ş. payları")
_DATIVE = frozenset({"'ye", "'e", "'ya", "'a"})
_GENITIVE = frozenset({"'nin", "'in", "'un", "'ün", "'nun", "'nün", "nin", "in"})
_LOCATIVE = re.compile(r"^'?(d|t)(e|a)(ki)?$")  # 'de, 'teki: a stake held in the company
_DEAL_WORD = re.compile(r"^(pay|hisse|satin|satiş|devral|devr|devir|edin)")
_BUYER = "tarafindan"


def _words(text: str, o: _Ownership) -> tuple[list[str], list[bool]]:
    """Folded words, commas and "ve", with each run of legal-form words as one <co> marker; and for
    each word whether the text capitalises it (a proper name, in running text)."""
    words: list[str] = []
    caps: list[bool] = []
    for raw in _TOKEN.findall(text.replace("’", "'").replace("'", " '")):
        w = fold(raw)
        if w in o.name_fillers or w == "'":
            continue
        if w in o.legal_forms:
            if words and words[-1] == _COMPANY:
                continue
            w = _COMPANY
        words.append(w)
        caps.append(raw[:1].isupper())
    return words, caps


def _tokens(text: str, o: _Ownership) -> list[str]:
    return _words(text, o)[0]


def _found(patterns: Patterns, *texts: str) -> bool:
    return any(p.search(t) for p in patterns for t in texts)


def _plain(tokens: list[str]) -> list[str]:
    return [w for w in tokens if w not in (_COMPANY, ",", "ve")]


@dataclass(frozen=True)
class _Name:
    words: frozenset[str]
    keys: tuple[tuple[str, ...], ...]

    @classmethod
    def of(cls, name: str, o: _Ownership) -> _Name:
        folded = fold(name)
        parts = [folded, *(re.split(r"\s*-\s*", folded) if "-" in folded else [])]
        keys = [tuple(_plain(_tokens(part, o))[:3]) for part in parts]
        words = frozenset(_plain(_tokens(folded, o)))
        return cls(words, tuple(dict.fromkeys(k for k in keys if k)))

    def first(self) -> str | None:
        return self.keys[0][0] if self.keys else None

    def ends(self, tokens: list[str]) -> list[int]:
        """Where each mention of the name in ``tokens`` ends ("ve" may sit inside it)."""
        found = []
        for key in self.keys:
            for i in range(len(tokens)):
                j = i
                for n, word in enumerate(key):
                    while n and j < len(tokens) and tokens[j] == "ve":
                        j += 1
                    if j >= len(tokens) or tokens[j] != word:
                        break
                    j += 1
                else:
                    found.append(j)
        return sorted(found)

    def found_in(self, tokens: list[str]) -> bool:
        return bool(self.ends(tokens))


def _role(text: str, o: _Ownership, name: _Name) -> str | None:
    tokens, caps = _words(text, o)
    for end in name.ends(tokens):
        i = end
        while i < len(tokens) and (tokens[i] in name.words or tokens[i] == _COMPANY):
            i += 1  # the rest of the name, its legal form, an alias in brackets
        stop = min(len(tokens), end + _WINDOW)
        if i < stop and (role := _part(tokens[i:stop], caps[i:stop], name)):
            return role
    return None


def _other_name(rest: list[str], i: int) -> int | None:
    """The index after another company's name starting at ``i`` (in a list of companies), or None
    when no name is there."""
    n = 0
    while i < len(rest) and n < _NAME_MAX:
        w = rest[i]
        if w == _COMPANY:
            return i + 1
        if w in (",", "ve", _BUYER) or w in _GENITIVE or w in _DATIVE or _DEAL_WORD.match(w):
            break
        i, n = i + 1, n + 1
    return i if n else None


def _part(rest: list[str], caps: list[bool], name: _Name) -> str | None:
    w = rest[0]
    if w in _DATIVE:  # "X'e ait paylar"
        return "seller" if rest[1:2] == ["ait"] else None
    if w == _BUYER:
        return "buyer"
    if _LOCATIVE.match(w):  # "X'de pay edinmesi", "X'teki payı"
        return "mover"
    i = 0
    while w in (",", "ve"):  # "X A.Ş., Y A.Ş. ve Z A.Ş.'nin payları": each one's shares
        nxt = _other_name(rest, i + 1)
        if nxt is None or nxt >= len(rest):
            return None
        i, w = nxt, rest[nxt]
    if w in _GENITIVE:
        if "sahip" in rest[i + 1 : i + 4] and i == 0:  # "X'in sahip olduğu paylar"
            return "seller"
        return _after_genitive(rest, caps, i + 1, name)
    return "mover" if _DEAL_WORD.match(w) else None


def _after_genitive(rest: list[str], caps: list[bool], i: int, name: _Name) -> str | None:
    """ "X'in … payları": X's own shares unless another name stands before the share word."""
    for j in range(i, min(len(rest), i + _NAME_MAX + 2)):
        word = rest[j]
        if _DEAL_WORD.match(word):
            return "mover"
        if word in (_COMPANY, ",", "ve", _BUYER) or (caps[j] and word not in name.words):
            return None  # another company's shares, or not plain
    return None


def _named_group(o: _Ownership, *texts: str) -> str | None:
    for text in texts:
        for p in o.group_named:
            if m := p.search(text):
                return m.group(1)
    return None


def _third_party_buyer(o: _Ownership, text: str, party: _Name) -> str | None:
    """The first buyer the text names ("X tarafından … devralınması"), when it is not the filer's
    side (not "Şirketimiz", a subsidiary of ours, the filer by name, or an authority): the words
    from "tarafından" to the verb, else None."""
    found = [m for p in o.third_party_buyer if (m := p.search(text))]
    if not found:
        return None
    m = min(found, key=lambda x: x.start())
    before = text[max(0, m.start() - 80) : m.start()]
    ours = (
        _found(o.ours, before)
        or party.found_in(_tokens(before, o))
        or _found(o.not_buyers, before[-40:])
        or _found(o.we_buy, m.group(0))
    )
    return None if ours else m.group(0)


_US_BOUGHT = re.compile(r"şirketimiz(?![\w'])")  # "… tarafından, başta Şirketimiz … satın alma"


def _direction(o: _Ownership, text: str) -> str | None:
    if _found(o.sell, text):
        return "asset_sale"
    if _found(o.buy, text):
        return "acquisition"
    if _found(o.transfer, text):
        return "asset_sale"
    return None


@dataclass(frozen=True)
class _Texts:
    subject: str  # folded
    summary: str  # folded
    head: str  # folded: the opening of the text (TEXT_HEAD)
    raw_summary: str  # as written, for the words around company names
    raw_head: str


def _filer_deal(
    o: _Ownership, party: _Name, filer_first: str | None, tags: set[str], texts: _Texts
) -> str | None:
    """The deal on the filer's own page."""
    subject, summary, head = texts.subject, texts.summary, texts.head
    # KAP's acquisition and sale forms are the filer's own purchase or sale
    if _found(o.buy_subject, subject):
        return "acquisition"
    if _found(o.sell_subject, subject):
        return "asset_sale"
    if (
        _found(o.own_shares, summary, head)
        or _found(o.own_shares_summary, summary)
        or _found(o.parent_shares, summary, head)
        or _role(texts.raw_summary, o, party) == "mover"
    ):
        return "holder_trade" if _found(o.holder, summary, head) else "control_change"
    if _found(o.group_party, summary, head) or (
        filer_first is not None and _named_group(o, summary, head) == filer_first
    ):
        return "group_deal"
    for text, raw in ((summary, texts.raw_summary), (head, texts.raw_head)):
        if (span := _third_party_buyer(o, text, party)) is not None:
            # someone else buys: our shares, or not our deal
            ours = (
                _role(raw, o, party) == "mover"
                or " ait pay" in summary
                or bool(_US_BOUGHT.search(span))
            )
            return "control_change" if ours else None
    if not _found(o.shares, summary, head) and not _found(o.business, summary, head):
        return None
    for text in (summary, head):
        if found := _direction(o, text):
            return found
    return next((t for t in ("acquisition", "asset_sale") if t in tags), None)


def _other_deal(
    o: _Ownership, party: _Name, filer_first: str | None, filer_listed: bool, texts: _Texts
) -> str | None:
    """The deal on the page of a company the filing names but did not file."""
    summary, head = texts.summary, texts.head
    role = _role(texts.raw_summary, o, party) or _role(texts.raw_head, o, party)
    if role == "mover":
        return "holder_trade" if _found(o.holder, summary, head) else "control_change"
    if not filer_listed:
        return None
    shares = _found(o.shares, summary, head)
    first = party.first()
    first = first if first not in o.generic_first_words else None
    if shares:
        if role == "seller":
            return "asset_sale"
        group = _named_group(o, summary, head)
        if first is not None and first == group:
            return "group_deal"
        if _found(o.target_group, summary, head) and first not in (group, filer_first):
            return "control_change"
    # a company of the filer's group, which the filing gives no part in its deal
    if (
        first is not None
        and first == filer_first
        and role is None
        and (shares or _found(o.business, summary, head))
    ):
        return "group_deal"
    return None


def _name_end(tokens: list[str], i: int, name: _Name) -> int:
    """Past the rest of a mention of the name that ends its key at ``i`` ("Sanayi ve Ticaret": a
    "ve" inside the name too)."""
    while i < len(tokens) and (
        tokens[i] in name.words
        or (tokens[i] == "ve" and i + 1 < len(tokens) and tokens[i + 1] in name.words)
    ):
        i += 1
    return i


_TICKER = re.compile(r"\b([A-ZÇĞİÖŞÜ]{4,6})\b(?=\s*[-–]|\s+[Pp]ay)")


@dataclass(frozen=True)
class _Issuers:
    """What a text says about whose shares a raise or a buyback concerns."""

    me: bool = False
    others: tuple[tuple[str, ...], ...] = ()
    related_ticker: bool = False  # another company KAP relates to the notice, by ticker


def _issuers_in(
    raw: str, party: Party, name: _Name, pc: _PerCompany, related: frozenset[str]
) -> _Issuers:
    o = _load()[5]
    tokens, caps = _words(raw, o)
    ours = {_name_end(tokens, end, name) for end in name.ends(tokens)}
    me = False
    others = []
    for k in (k for k, word in enumerate(tokens) if word == _COMPANY):
        if not _issuer_word_after(tokens, k, pc):
            continue
        if k in ours:
            me = True
        elif (start := _name_start(tokens, caps, k)) < k:
            others.append(tuple(tokens[start:k]))
    # a ticker counts only when KAP relates the notice to that company: a capitalised word before a
    # dash ("BEYANI - …") is not one
    codes = {m.group(1) for m in _TICKER.finditer(raw)}
    related_ticker = any(
        c != party.ticker and c in related and fold(c) not in pc.not_tickers for c in codes
    )
    return _Issuers(me or party.ticker in codes, tuple(others), related_ticker)


def _issuer_word_after(tokens: list[str], k: int, pc: _PerCompany) -> bool:
    j = k + 1
    while j < len(tokens) and (tokens[j] in _GENITIVE or tokens[j] in pc.aliases):
        j += 1
    if j >= len(tokens) or not tokens[j].startswith(pc.issuer_words):
        return False
    buyer = (
        j + 1 < len(tokens)
        and tokens[j].startswith("pay")
        and tokens[j + 1].startswith(pc.buyer_words)
    )
    return not buyer


def _name_start(tokens: list[str], caps: list[bool], k: int) -> int:
    """Back from a legal form at ``k`` over the name's capitalised words ("San. ve Tic.": a "ve"
    between them too)."""
    start = k
    while start > 0 and k - start < _NAME_MAX + 4:
        inner_ve = tokens[start - 1] == "ve" and start > 1 and caps[start - 2]
        if not (caps[start - 1] or inner_ve):
            break
        start -= 1
    return start


def _marked_as_ours(names: tuple[tuple[str, ...], ...], pc: _PerCompany, *raws: str) -> bool:
    o = _load()[5]
    for raw in raws:
        tokens = _tokens(raw, o)
        for words in names:
            key = words[:2]
            for i in range(len(tokens) - len(key) + 1):
                if tuple(tokens[i : i + len(key)]) != key:
                    continue
                window = " ".join(tokens[max(0, i - 4) : i + len(words) + 8])
                if any(p.search(window) for p in pc.subsidiary):
                    return True
    return False


def _issuer_keeps(  # noqa: PLR0913
    party: Party,
    name: _Name,
    pc: _PerCompany,
    *,
    own: bool,
    filer_name: str,
    filer_listed: bool,
    texts: _Texts,
    related: frozenset[str],
) -> bool:
    summary = _issuers_in(texts.raw_summary, party, name, pc, related)
    if own:
        if summary.me:
            return True
        head = _issuers_in(texts.raw_head, party, name, pc, related)
        if summary.related_ticker or (head.related_ticker and not head.me):
            return False
        if _marked_as_ours(summary.others + head.others, pc, texts.raw_summary, texts.raw_head):
            return False
        intermediary = any(p.search(fold(filer_name)) for p in pc.intermediaries)
        return not (summary.others and intermediary)
    found = [summary]
    if not filer_listed:
        found.append(_issuers_in(texts.raw_head, party, name, pc, related))
    for f in found:
        if f.me or f.others or f.related_ticker:
            return f.me
    return not filer_listed


def acts_on_market(company: Party, text: str | None) -> bool:
    """A measure on persons over trading in the company's shares: the company's name or ticker
    stands right before the cue ("X A.Ş. (XXXX) pay piyasasında gerçekleştirilen işlemlerde
    sorumluluğu bulunan …")."""
    if not text:
        return False
    o, pc = _load()[5], _load()[6]
    head = fold(text[:TEXT_HEAD])
    name = _Name.of(company.name, o)
    ticker = fold(company.ticker)
    for cue in pc.cue:
        for m in cue.finditer(head):
            tokens = _tokens(head[max(0, m.start() - 160) : m.start()], o)
            if tokens and tokens[-1] == ticker:
                return True
            for end in name.ends(tokens):
                i = _name_end(tokens, end, name)
                while i < len(tokens) and tokens[i] in (_COMPANY, ticker):
                    i += 1
                if i == len(tokens):
                    return True
    return False


def for_company(  # noqa: PLR0913
    tags: list[EventTag],
    company: Party,
    *,
    own: bool,
    filer_name: str,
    filer_listed: bool,
    subject: str | None,
    summary: str | None,
    text: str | None,
    related: Collection[str] = (),
) -> list[EventTag]:
    """The disclosure's event types on one company's page."""
    rules, o, pc = _load()[1], _load()[5], _load()[6]
    raw_summary, raw_head = summary or "", (text or "")[:TEXT_HEAD]
    subject_f, summary_f, head = fold(subject or ""), fold(raw_summary), fold(raw_head)
    out = list(tags)
    found = {t.type for t in out}
    measure = pc.measure
    if (
        measure.type not in found
        and measure.named(subject_f, summary_f)
        and acts_on_market(company, text)
    ):
        out.append(EventTag(measure.type, measure.label, measure.severity, measure.family))
    issuer_only = {r.type for r in rules if r.issuer_only} & found
    if issuer_only:
        texts = _Texts(subject_f, summary_f, head, raw_summary, raw_head)
        name = _Name.of(company.name, o)
        keeps = _issuer_keeps(
            company,
            name,
            pc,
            own=own,
            filer_name=filer_name,
            filer_listed=filer_listed,
            texts=texts,
            related=frozenset(related),
        )
        if not keeps:
            out = [t for t in out if t.type not in issuer_only]
    if found & DEAL_TYPES:
        out = _with_deal(
            out, company, own, filer_name, filer_listed, subject_f, raw_summary, raw_head
        )
    if pc.lease_replaces in found and _found(pc.lease_name, fold(company.name)):
        lease = pc.lease
        out = [t for t in out if t.type not in (pc.lease_replaces, lease.type)]
        out.append(EventTag(lease.type, lease.label, lease.severity, lease.family))
    if (
        pc.lender.type in found
        and _found(pc.lender_name, fold(company.name))
        and not _found(pc.lender_own, subject_f, summary_f)
    ):
        subject_r, summary_r = subject_f, summary_f
        for p in pc.lender_loan:
            subject_r, summary_r = p.sub(" ", subject_r), p.sub(" ", summary_r)
        if not pc.lender.matches(subject_r, summary_r, text=fold(text) if text else ""):
            out = [t for t in out if t.type != pc.lender.type]
    others = _others(pc, found, own=own, text=text, texts=(subject_f, summary_f), related=related)
    out = [t for t in out if t.type not in others]
    order = list(event_types())
    return sorted(out, key=lambda t: order.index(t.type))


def _others(
    pc: _PerCompany,
    found: set[str],
    *,
    own: bool,
    text: str | None,
    texts: tuple[str, str],
    related: Collection[str],
) -> set[str]:
    """Types that are another company's, or another instrument's, on this page: the filer joining
    another company's raise; trades cancelled in a broker's warrants."""
    subject_f, summary_f = texts
    out = set()
    if pc.participation.type in found and own and _found(pc.participation_cue, summary_f):
        out.add(pc.participation.type)
    if pc.warrant.type in found and not text and _only_warrants(pc, subject_f, summary_f, related):
        out.add(pc.warrant.type)
    return out


def _only_warrants(
    pc: _PerCompany, subject_f: str, summary_f: str, related: Collection[str]
) -> bool:
    codes = {fold(c) for c in related}
    return (
        _found(pc.warrant_title, subject_f, summary_f)
        and bool(codes & pc.warrant_codes)
        and codes <= pc.warrant_codes | pc.warrant_issuers
    )


def _with_deal(  # noqa: PLR0913
    tags: list[EventTag],
    company: Party,
    own: bool,
    filer_name: str,
    filer_listed: bool,
    subject_f: str,
    raw_summary: str,
    raw_head: str,
) -> list[EventTag]:
    """``tags`` with the share deal decided for the company in place of classify's."""
    o = _load()[5]
    kept = [t for t in tags if t.type not in DEAL_TYPES]
    summary_f, head = fold(raw_summary), fold(raw_head)
    if _found(o.no_event, summary_f, head):
        return kept
    if len(company.ticker) > 3:
        by_ticker = re.compile(rf"\b{re.escape(company.ticker)}\b")
        raw_summary = by_ticker.sub(company.name, raw_summary)
        raw_head = by_ticker.sub(company.name, raw_head)
        summary_f, head = fold(raw_summary), fold(raw_head)
    party = _Name.of(company.name, o)
    filer_first = _Name.of(filer_name, o).first()
    filer_first = filer_first if filer_first not in o.generic_first_words else None
    texts = _Texts(subject_f, summary_f, head, raw_summary, raw_head)
    found = {t.type for t in tags}
    deal = (
        _filer_deal(o, party, filer_first, found, texts)
        if own
        else _other_deal(o, party, filer_first, filer_listed, texts)
    )
    if deal is None or deal in {t.type for t in kept}:
        return kept
    return [*kept, event_types()[deal]]


@dataclass(frozen=True)
class UnusualMonth:
    month: str
    count: int
    market_typical: float  # median count among the other companies that month
    market_p90: float
    peer_count: int


def unusual_months(
    company: dict[str, int], market: dict[str, list[int]]
) -> dict[str, UnusualMonth]:
    """Months in which the company's count is at least UNUSUAL_MIN_COUNT and above the 90th
    percentile of the other companies' counts for the same month (so a month busy for everyone is
    not unusual for one company)."""
    result: dict[str, UnusualMonth] = {}
    for month, count in company.items():
        peers = sorted(market.get(month) or [])
        if len(peers) < MIN_PEERS:  # too few companies to say what is normal
            continue
        p90 = peers[min(len(peers) - 1, int(0.9 * len(peers)))]
        if count >= UNUSUAL_MIN_COUNT and count > p90:
            result[month] = UnusualMonth(month, count, statistics.median(peers), p90, len(peers))
    return result


ABOUT = ("own", "about")  # the relevances under which an event is about the company


def types_of(*severities: str) -> list[str]:
    return [t for t, tag in event_types().items() if tag.severity in severities]


def current_tags() -> ColumnElement[bool]:
    """Disclosures tagged with the current event rules: the rules half of the stored version, so
    editing explanation texts does not hide rows while they are tagged again."""
    return Disclosure.events_version.startswith(f"{rules_version()}+")


def about_company() -> ColumnElement[bool]:
    """The link is the company's own filing or another's about it, never a list or a routine notice;
    a link not assigned yet counts as about."""
    return or_(DisclosureCompany.relevance.in_(ABOUT), DisclosureCompany.relevance.is_(None))


def notable_about(severities: tuple[str, ...] = ("high", "medium")) -> ColumnElement[bool]:
    """An event of these severities on the company's page (disclosure_companies joined): the one
    rule the pages, the feed and the event study count by."""
    return and_(
        DisclosureCompany.event_types.overlap(types_of(*severities)),
        current_tags(),
        about_company(),
    )


async def covered_by_month(session: AsyncSession, month: Any, *where: Any) -> dict[str, set[Any]]:
    covered: dict[str, set[Any]] = defaultdict(set)
    for m, c in (
        await session.execute(
            select(month, Disclosure.company_id)
            .join(
                DisclosureCompany,
                and_(
                    DisclosureCompany.disclosure_id == Disclosure.id,
                    DisclosureCompany.company_id == Disclosure.company_id,
                ),
            )
            .where(*where)
            .distinct()
        )
    ).all():
        covered[m].add(c)
    return covered


TEXT_DEPENDENT_TYPES = frozenset(
    {
        "acquisition",
        "asset_sale",
        "clarification",
        "control_change",
        "group_deal",
        "holder_trade",
        "leadership_change",
        "leadership_exit",
    }
)


@dataclass(frozen=True)
class RadarEvent:
    disclosure_id: Any
    kap_disclosure_index: int
    published_at: datetime
    subject: str | None
    summary: str | None
    filer_name: str
    own_filing: bool
    tags: tuple[EventTag, ...]
    relevance: str | None = None  # own | about | listed | routine (NULL: not assigned)
    lead: str | None = None  # the disclosure's own first substantive sentence
    explain: str | None = None  # what this kind of notice is


@dataclass(frozen=True)
class CompanyRadar:
    rules_version: str
    events: list[RadarEvent]  # disclosures with at least one event tag, oldest first
    unusual: dict[str, dict[str, UnusualMonth]]  # recurring type -> month -> details


PAGE = 500


async def tag_disclosures(session: AsyncSession) -> int:
    """Tag every disclosure that is untagged or was tagged with older rules, together with each
    link's event types and relevance. Returns how many were tagged."""
    version = stored_version()
    stale = or_(Disclosure.events_version.is_(None), Disclosure.events_version != version)
    tagged = 0
    while True:
        page = select(Disclosure).where(stale).order_by(Disclosure.id).limit(PAGE)
        disclosures = list((await session.scalars(page)).all())
        if not disclosures:
            return tagged
        await _tag_page(session, disclosures, version)
        await session.flush()
        tagged += len(disclosures)


async def _tag_page(session: AsyncSession, disclosures: list[Disclosure], version: str) -> None:
    from app.services.explain import codes_in_text, explain, lead_sentence
    from app.services.relevance import link_relevance
    from app.services.report_season import fill_report_fields

    order = list(event_types())
    ids = [d.id for d in disclosures]
    linked: dict[Any, list[tuple[Any, Party]]] = defaultdict(list)
    for d_id, c_id, ticker, name in (
        await session.execute(
            select(
                DisclosureCompany.disclosure_id,
                DisclosureCompany.company_id,
                Company.bist_ticker,
                Company.name_tr,
            )
            .join(Company, Company.id == DisclosureCompany.company_id)
            .where(DisclosureCompany.disclosure_id.in_(ids))
        )
    ).all():
        linked[d_id].append((c_id, Party(ticker, name)))

    link_rows = []
    for d in disclosures:
        tags = classify(d.subject, d.summary, d.is_late, d.parsed_text)
        parties = linked[d.id]
        union = set() if parties else {t.type for t in tags}
        for company_id, party in parties:
            own = company_id == d.company_id
            types = [
                t.type
                for t in for_company(
                    tags,
                    party,
                    own=own,
                    filer_name=d.filer_name,
                    filer_listed=d.company_id is not None,
                    subject=d.subject,
                    summary=d.summary,
                    text=d.parsed_text,
                    related=d.related_codes or (),
                )
            ]
            union.update(types)
            link_rows.append(
                {
                    "disclosure_id": d.id,
                    "company_id": company_id,
                    "event_types": types,
                    "relevance": link_relevance(
                        d.subject,
                        d.summary,
                        d.parsed_text,
                        company=party,
                        own=own,
                        filer_listed=d.company_id is not None,
                        codes=d.related_codes,
                        links=len(parties),
                    ),
                    "files_version": None,
                }
            )
        d.event_types = [t for t in order if t in union]
        d.lead = lead_sentence(d.parsed_text, d.summary or d.subject)
        d.explain = explain(
            d.subject,
            d.summary,
            related_count=max(len(d.related_codes or []), len(codes_in_text(d.parsed_text))),
            text=d.parsed_text,
        )
        d.events_version = version
    if link_rows:
        await session.execute(update(DisclosureCompany), link_rows)
    await session.flush()
    await fill_report_fields(session, ids)


async def company_radar(
    session: AsyncSession,
    company_id: Any,
    cutoff: datetime | None = None,
    *,
    with_market: bool = True,
) -> CompanyRadar:
    """Events about one company, and the months in which a recurring event was unusual for it
    against the other companies that filed that month. ``cutoff`` hides later disclosures."""
    tags = event_types()
    version = stored_version()
    visible = [Disclosure.published_at <= cutoff] if cutoff is not None else []
    ticker, name = (
        await session.execute(
            select(Company.bist_ticker, Company.name_tr).where(Company.id == company_id)
        )
    ).one()
    party = Party(ticker, name)

    rows = (
        await session.execute(
            select(
                Disclosure.id,
                Disclosure.kap_disclosure_index,
                Disclosure.published_at,
                Disclosure.subject,
                Disclosure.summary,
                Disclosure.filer_name,
                Disclosure.company_id,
                DisclosureCompany.event_types,  # the types on this company's page
                Disclosure.events_version,
                DisclosureCompany.relevance,
                Disclosure.lead,
                Disclosure.explain,
                Disclosure.is_late,
                Disclosure.related_codes,
                # rows not tagged with the current rules are classified in memory
                case((Disclosure.events_version == version, None), else_=Disclosure.parsed_text),
            )
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .where(
                DisclosureCompany.company_id == company_id,
                or_(
                    func.cardinality(DisclosureCompany.event_types) > 0,
                    Disclosure.events_version.is_(None),
                    Disclosure.events_version != version,
                ),
                *visible,
            )
            .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
        )
    ).all()
    events = []
    for (
        d_id,
        index,
        published,
        subject,
        summary,
        filer,
        filer_id,
        types,
        tagged,
        rel,
        lead,
        why,
        late,
        codes,
        text,
    ) in rows:
        event_tags = (
            tuple(tags[t] for t in types if t in tags)
            if tagged == version
            else tuple(
                for_company(
                    classify(subject, summary, late, text),
                    party,
                    own=filer_id == company_id,
                    filer_name=filer,
                    filer_listed=filer_id is not None,
                    subject=subject,
                    summary=summary,
                    text=text,
                    related=codes or (),
                )
            )
        )
        if event_tags:
            events.append(
                RadarEvent(
                    d_id,
                    index,
                    published,
                    subject,
                    summary,
                    filer,
                    filer_id == company_id,
                    event_tags,
                    rel,
                    lead,
                    why,
                )
            )

    if not with_market:  # the caller needs no unusual months: skip the market scans
        return CompanyRadar(version, events, {})

    month = func.to_char(func.timezone("Europe/Istanbul", Disclosure.published_at), "YYYY-MM")
    covered = await covered_by_month(session, month, *visible)

    unusual: dict[str, dict[str, UnusualMonth]] = {}
    for event_type in (t for t, tag in tags.items() if tag.severity == "recurring"):
        counts: dict[str, Counter[Any]] = defaultdict(Counter)
        for m, c, n in (
            await session.execute(
                select(month, DisclosureCompany.company_id, func.count())
                .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
                .where(DisclosureCompany.event_types.contains([event_type]), *visible)
                .group_by(month, DisclosureCompany.company_id)
            )
        ).all():
            counts[m][c] = n
        own = {m: c[company_id] for m, c in counts.items() if c[company_id]}
        market = {  # every other covered company that month, zeros included
            m: [counts[m][c] for c in covered[m] if c != company_id] for m in own
        }
        found = unusual_months(own, market)
        if found:
            unusual[event_type] = found
    return CompanyRadar(rules_version(), events, unusual)
