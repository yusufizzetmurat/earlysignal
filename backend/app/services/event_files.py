"""Event files: the disclosures about one development at one company, as one unit."""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    ColumnElement,
    Text,
    and_,
    case,
    cast,
    delete,
    func,
    insert,
    or_,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany
from app.models.db import EventFile as EventFileRow
from app.services.event_radar import (
    ISTANBUL,
    RULES_PATH,
    TEXT_HEAD,
    Party,
    current_tags,
    event_types,
    families,
    rules_version,
)
from app.services.text_hygiene import fold

FILES_PATH = RULES_PATH.with_name("files.yaml")
# the grouping code's own version: a change to it recomputes every file, as a rules change
RESOLVER_VERSION = "v1"
RANK = {"high": 0, "medium": 1}
DEVELOPMENT_RELEVANCE = ("own", "about", None)  # a list or a routine notice is no development
RECURRING_RELEVANCE = ("own", "about", "routine", None)
ID_NAMESPACE = uuid.UUID("6f1c3e0a-34e5-4c5b-9a59-0d1f7e4b2a34")


class _FilesSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window_days: int
    link_days: int
    legal_forms: list[str]
    fillers: list[str]
    not_name: list[str]
    generic: list[str]
    authorities: list[str]
    own_side: list[str]
    cite_after_date: list[str]
    cite_between: list[str]
    cite_disclosure: list[str]
    intermediary_name_words: list[str]
    intermediary_before: list[str]
    intermediary_after: list[str]
    continuation: list[str]
    ownership_stake: list[str]
    leadership_exit: list[str]
    leadership_fill: list[str]
    market_share: list[str]
    reference_only: list[str]
    capital_kind_types: list[str]
    capital_kinds: dict[str, list[str]]
    disclosure_period: list[str]


def _plain(word: str) -> str:
    """Folded and without diacritics: the form in which names are compared."""
    decomposed = unicodedata.normalize("NFKD", fold(word))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@dataclass(frozen=True)
class _Rules:
    version: str
    window: timedelta
    link: timedelta
    legal_forms: frozenset[str]
    fillers: frozenset[str]
    not_name: frozenset[str]
    generic: frozenset[str]
    authorities: frozenset[str]  # keys, joined
    own_side: tuple[re.Pattern[str], ...]
    cite: re.Pattern[str]
    role_words: frozenset[str]
    role_before: tuple[re.Pattern[str], ...]
    role_after: tuple[re.Pattern[str], ...]
    continuation: tuple[re.Pattern[str], ...]
    stake: frozenset[str]
    exit: frozenset[str]
    fill: frozenset[str]
    market: frozenset[str]
    reference_only: frozenset[str]
    kind_types: frozenset[str]
    kinds: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...]
    period: frozenset[str]


def _words(xs: Iterable[str]) -> frozenset[str]:
    return frozenset(_plain(x) for x in xs)


def _pattern(p: str) -> re.Pattern[str]:
    return re.compile(p.replace("ı", "i"))


@cache
def _rules() -> _Rules:
    raw = FILES_PATH.read_bytes()
    spec = _FilesSpec.model_validate(yaml.safe_load(raw))
    digest = hashlib.sha256(raw).hexdigest()[:8]
    known = set(event_types())
    for key in (
        "ownership_stake",
        "leadership_exit",
        "leadership_fill",
        "market_share",
        "reference_only",
        "capital_kind_types",
        "disclosure_period",
    ):
        unknown = set(getattr(spec, key)) - known
        if unknown:
            raise ValueError(f"files.yaml {key}: unknown event types {sorted(unknown)}")
    after = "|".join(re.escape(fold(w)) for w in spec.cite_after_date)
    between = "|".join(re.escape(fold(w)) for w in spec.cite_between)
    disclosure = "|".join(fold(w).replace("ı", "i") for w in spec.cite_disclosure)
    cite = re.compile(
        rf"(?P<dates>{_DATE}(?:\s*(?:,|ve|ile)\s*{_DATE})*)\s+(?:{after})"
        rf"(?:\s+(?:{between})){{0,4}}\s+(?:{disclosure})(?!\w)",
    )
    return _Rules(
        version=f"files-{RESOLVER_VERSION}-{digest}",
        window=timedelta(days=spec.window_days),
        link=timedelta(days=spec.link_days),
        legal_forms=_words(spec.legal_forms),
        fillers=_words(spec.fillers),
        not_name=_words(spec.not_name),
        generic=_words(spec.generic),
        authorities=frozenset("".join(_plain(w) for w in a.split()) for a in spec.authorities),
        own_side=tuple(_pattern(rf"{fold(p)}\s*$") for p in spec.own_side),
        cite=cite,
        role_words=_words(spec.intermediary_name_words),
        role_before=tuple(
            _pattern(rf"{fold(p)}\w*\s*(?:\S+\s+){{0,2}}$") for p in spec.intermediary_before
        ),
        role_after=tuple(_pattern(rf"^\W*(?:\S+\s+)?{fold(p)}") for p in spec.intermediary_after),
        continuation=tuple(_pattern(fold(p)) for p in spec.continuation),
        stake=frozenset(spec.ownership_stake),
        exit=frozenset(spec.leadership_exit),
        fill=frozenset(spec.leadership_fill),
        market=frozenset(spec.market_share),
        reference_only=frozenset(spec.reference_only),
        kind_types=frozenset(spec.capital_kind_types),
        kinds=tuple(
            (kind, tuple(_pattern(fold(p)) for p in patterns))
            for kind, patterns in spec.capital_kinds.items()
        ),
        period=frozenset(spec.disclosure_period),
    )


def files_version() -> str:
    """What stored files were made with: the grouping rules and code, and the event rules."""
    return f"{_rules().version}+{rules_version()}"


def file_id(company_id: Any, anchor: Any) -> uuid.UUID:
    """A file's id, from its company and first disclosure: recomputing gives the same ids."""
    return uuid.uuid5(ID_NAMESPACE, f"{company_id}:{anchor}")


def primary_family(types: Iterable[str]) -> str | None:
    """The family of a link's most serious high or medium type (ties: the family order of
    events.yaml); None when it carries none (only recurring types, or nothing)."""
    tags = event_types()
    order = list(families())
    ranked = [
        (RANK[tags[t].severity], order.index(tags[t].family))
        for t in types
        if t in tags and tags[t].severity in RANK
    ]
    return order[min(ranked)[1]] if ranked else None


_MONTHS = {
    "ocak": 1, "subat": 2, "şubat": 2, "mart": 3, "nisan": 4, "mayis": 5, "mayıs": 5,
    "haziran": 6, "temmuz": 7, "agustos": 8, "ağustos": 8, "eylul": 9, "eylül": 9,
    "ekim": 10, "kasim": 11, "kasım": 11, "aralik": 12, "aralık": 12,
}  # fmt: skip
_MONTH_WORDS = "|".join(sorted({fold(m) for m in _MONTHS}, key=len, reverse=True))
_DATE = rf"(?:\d{{1,2}}[./]\d{{1,2}}[./]\d{{4}}|\d{{1,2}} (?:{_MONTH_WORDS}) \d{{4}})"
_ONE_DATE = re.compile(
    rf"(\d{{1,2}})[./](\d{{1,2}})[./](\d{{4}})|(\d{{1,2}}) ({_MONTH_WORDS}) (\d{{4}})"
)


def cited_dates(text: str | None) -> set[str]:
    """The dates (ISO) of earlier disclosures the text cites ("09.09.2026 tarihinde yapılan özel
    durum açıklamasında", "17.09.2026 ve 25.09.2026 tarihlerinde yapılan Özel Durum Açıklamaları",
    "31 Temmuz 2026 tarihli açıklamamız")."""
    out: set[str] = set()
    for m in _rules().cite.finditer(fold(text or "")):
        for d in _ONE_DATE.finditer(m.group("dates")):
            try:
                if d.group(1):
                    day = date(int(d.group(3)), int(d.group(2)), int(d.group(1)))
                else:
                    month = {fold(k): v for k, v in _MONTHS.items()}[d.group(5)]
                    day = date(int(d.group(6)), month, int(d.group(4)))
            except ValueError:
                continue
            out.add(day.isoformat())
    return out


_TOKEN = re.compile(r"[^\W_][\w.&-]*|'\w+|[,;:()\"“”/\n]")
_SUFFIX = re.compile(r"^(n?[iıuü]n|[yn]?[ea]|[dt][ea]n?|ne|na)$")
_SHARE = re.compile(r"^(pay|hisse)\w*$")
_GROUP = "grubu"
_NAME_MAX = 8


@dataclass(frozen=True)
class _Tok:
    raw: str
    word: str  # folded, without dots
    cap: bool
    legal: bool
    start: int = 0  # where it is in the text
    end: int = 0


def _tokens(text: str) -> list[_Tok]:
    rules = _rules()
    out = []
    for m in _TOKEN.finditer(text.replace("’", "'")):
        raw = m.group(0)
        if raw.startswith("'"):
            out.append(_Tok(raw, "'", False, False, m.start(), m.end()))
            continue
        parts = [p for p in fold(raw).split(".") if p]
        legal = (
            bool(parts)
            and all(_plain(p) in rules.legal_forms for p in parts[:-1])
            and (
                _plain(parts[-1]) in rules.legal_forms
                or (len(parts) > 1 and _SUFFIX.match(parts[-1]) is not None)
            )
        )
        word = "".join(parts)
        out.append(_Tok(raw, word, raw[:1].isupper(), legal, m.start(), m.end()))
    return out


def _name_before(tokens: list[_Tok], end: int, *, fillers: bool = True) -> list[_Tok]:
    """The capitalised words of a name ending just before ``end`` (a legal form, a share word or
    "Grubu"): back to the first word that is not part of a name; "ve" stays when capitalised words
    stand on both sides of it ("Örnek Turizm ve Ticaret")."""
    rules = _rules()
    words: list[_Tok] = []
    i = end - 1
    while i >= 0 and len(words) < _NAME_MAX:
        t = tokens[i]
        if t.legal or t.word in ("'",) or not t.word or not t.word[0].isalnum():
            break
        if t.cap or (
            fillers and _plain(t.word) in rules.fillers and i > 0 and tokens[i - 1].cap and words
        ):
            words.insert(0, t)
        else:
            break
        i -= 1
    # a name starts after the last word that describes rather than names
    start = 0
    for n, t in enumerate(words):
        if _plain(t.word) in rules.not_name:
            start = n + 1
    return words[start:]


def _key(words: list[_Tok]) -> tuple[str, ...]:
    rules = _rules()
    return tuple(
        w
        for w in (_plain(t.word) for t in words)
        if w and w not in rules.fillers and w not in rules.legal_forms
    )


@dataclass(frozen=True)
class _Own:
    prefixes: frozenset[str]  # the company's name, joined, cut at each word

    @classmethod
    def of(cls, company: Party) -> _Own:
        names = [company.name, *re.split(r"\s*-\s*", company.name)]
        prefixes = {_plain(company.ticker)}
        for name in names:
            key = _key([t for t in _tokens(name) if not t.legal])
            prefixes |= {"".join(key[: n + 1]) for n in range(len(key))}
        return cls(frozenset(prefixes))


def party_keys(text: str | None, company: Party, *, own: bool = False) -> set[str]:
    return _party_keys(text or "", _Own.of(company), own)


def _party_keys(text: str, own_name: _Own, own: bool) -> set[str]:
    rules = _rules()
    tokens = _tokens(text)
    found: set[str] = set()
    folded = fold(text)
    for i, t in enumerate(tokens):
        group = t.cap and _plain(t.word) == _GROUP
        if not (t.legal or group or (_SHARE.match(_plain(t.word)) and i > 0)):
            continue
        if t.legal and i > 0 and tokens[i - 1].legal:
            continue  # "Anonim Şirketi": the name ended at the first
        words = _name_before(tokens, i, fillers=t.legal)
        if not words or (not t.legal and not group and len(words) > 3):
            continue
        key = _key(words) + ((_GROUP,) if group else ())
        joined = "".join(key)
        if (
            not key
            or joined in rules.authorities
            or any(a in joined for a in rules.authorities if len(a) > 6)
            or all(w in rules.generic for w in key)
            or joined in own_name.prefixes
        ):
            continue
        if own and _after_own_side(folded, words[0].raw):
            continue
        if _in_a_role(text, key, words[0].start, t.end):
            continue
        found.add(" ".join(key))
    return found


def _in_a_role(text: str, key: tuple[str, ...], start: int, end: int) -> bool:
    """A broker, an auditor, a valuation firm, a rating agency or a law firm, by a word of its name
    or a cue right before or after it: named in many deals, a party to none."""
    rules = _rules()
    if any(w in rules.role_words for w in key):
        return True
    before = fold(text[max(0, start - 50) : start])
    after = fold(text[end : end + 40])
    return any(p.search(before) for p in rules.role_before) or any(
        p.search(after) for p in rules.role_after
    )


def _after_own_side(folded: str, first_word: str) -> bool:
    at = folded.find(fold(first_word))
    while at >= 0:
        if any(p.search(folded[max(0, at - 40) : at].rstrip()) for p in _rules().own_side):
            return True
        at = folded.find(fold(first_word), at + 1)
    return False


def _kin(a: str, b: str) -> bool:
    """Names that may be one company or one group ("Örnek Grubu", "Örnek Finans Holding"): never
    enough to join, only to keep a join from being ruled out."""
    return _same_party(a, b) or a.split()[0] == b.split()[0]


def _same_party(a: str, b: str) -> bool:
    """One company: the same key in any spacing, or a one-word short name ("Örneksan") and a longer
    name starting with it, unless the word is generic."""
    if a.replace(" ", "") == b.replace(" ", ""):
        return True
    short, long = (a, b) if len(a.split()) < len(b.split()) else (b, a)
    words = short.split()
    return (
        len(words) == 1
        and len(words[0]) >= 4
        and words[0] not in _rules().generic
        and long.split()[0] == words[0]
    )


@dataclass(frozen=True)
class FileItem:
    """A link as the grouping reads it."""

    key: Any  # the disclosure's id
    index: int  # its KAP index: the order of disclosures published at the same moment
    published_at: datetime
    types: tuple[str, ...]  # the event types on this company's page
    relevance: str | None
    own: bool  # the company filed it
    filer_name: str
    subject: str | None
    summary: str | None
    text: str  # the opening of its text (TEXT_HEAD characters are read)
    report_year: int | None = None
    report_term: str | None = None


@dataclass
class EventFile:
    anchor: Any  # the first item's key: with the company, the file's identity
    family: str
    recurring_type: str | None = None
    month: str | None = None  # Istanbul month, for recurring files
    previous: Any | None = None  # the anchor of the earlier file it continues
    items: list[Any] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)  # how each item joined
    # what later items are matched against (not stored)
    _parties: set[str] = field(default_factory=set, repr=False)
    _summary_parties: set[str] = field(default_factory=set, repr=False)
    _reference_only: bool = field(default=False, repr=False)
    _days: set[str] = field(default_factory=set, repr=False)
    _filers: set[str] = field(default_factory=set, repr=False)
    _subjects: set[str] = field(default_factory=set, repr=False)
    _types: set[str] = field(default_factory=set, repr=False)
    _latest: datetime | None = field(default=None, repr=False)
    _scope: str | None = field(default=None, repr=False)  # a share deal or a stake change


@dataclass(frozen=True)
class _Seen:
    item: FileItem
    family: str
    parties: frozenset[str]
    summary_parties: frozenset[str]  # the companies its summary names: what the deal is about
    cites: frozenset[str]
    reference_only: bool
    counterparty: bool  # filed by another company that is not an authority
    continues: bool
    subject: str | None
    day: str


def _is_authority(name: str) -> bool:
    joined = "".join(_key([t for t in _tokens(name) if not t.legal]))
    return any(joined.startswith(a) for a in _rules().authorities)


def _istanbul(moment: datetime) -> datetime:
    return moment.astimezone(ISTANBUL)


def _notable(item: FileItem) -> set[str]:
    """The item's high and medium types: what its family, scope and subject are read from (a
    recurring type beside them, such as a trade notice, says nothing of the story)."""
    tags = event_types()
    return {t for t in item.types if t in tags and tags[t].severity in RANK}


def _subject(item: FileItem, family: str, summary_parties: frozenset[str]) -> str | None:
    """The family's subject key, when the item has one: what makes two items one development without
    a name or a reference in common. "fill:" subjects join a file with that subject but do not give
    one (an appointment joins departures)."""
    rules = _rules()
    types = _notable(item)
    if family == "ownership":
        return "stake" if types <= rules.stake else None
    if family == "leadership":
        if not item.own or summary_parties:  # another company's board
            return None
        if types & rules.exit:
            return "board"
        return "fill:board" if types & rules.fill else None
    if family == "market":
        return "share" if types & rules.market else None
    if family == "capital":
        return _capital_kind(item) if types & rules.kind_types else None
    if family == "disclosure" and types & rules.period and item.report_year:
        return f"period:{item.report_year}:{item.report_term or ''}"
    return None


def _capital_kind(item: FileItem) -> str | None:
    """The kind of capital process: the first kind the subject and summary name, else the first the
    opening of the text names."""
    head = fold(f"{item.subject or ''} {item.summary or ''}")
    text = fold(item.text[:TEXT_HEAD])
    for where in (head, text):
        for kind, patterns in _rules().kinds:
            if any(p.search(where) for p in patterns):
                return f"kind:{kind}"
    return None


def _deal_scope(item: FileItem, family: str) -> str | None:
    if family != "ownership":
        return None
    return "stake" if _notable(item) <= _rules().stake else "deal"


def _see(item: FileItem, family: str, own_name: _Own) -> _Seen:
    head = item.text[:TEXT_HEAD]
    words = f"{item.summary or ''}\n{head}"
    summary_parties = frozenset(_party_keys(item.summary or "", own_name, item.own))
    return _Seen(
        item=item,
        family=family,
        parties=frozenset(_party_keys(words, own_name, item.own)),
        summary_parties=summary_parties,
        cites=frozenset(cited_dates(head)),
        reference_only=bool(_notable(item) & _rules().reference_only),
        counterparty=not item.own and not _is_authority(item.filer_name),
        continues=any(p.search(fold(head)) for p in _rules().continuation),
        subject=_subject(item, family, summary_parties),
        day=f"{_istanbul(item.published_at):%Y-%m-%d}",
    )


# a reference to a day on which several files have an item goes to the one whose summary names the
# same company, then to one whose texts do, then to the most recent
_STRENGTH = {
    "reference": 0,
    "reference:named": 1,
    "reference:unnamed": 2,
    "continuation": 3,
    "party": 4,
    "filer": 5,
    "subject": 6,
}
NAME_JOINS = ("party", "filer")  # joins by who is named or who filed: the weak point


def _match(seen: _Seen, f: EventFile, *, scope: str | None, citable: bool = True) -> str | None:
    """How the item continues the file, if it does. When in doubt, it does not: a summary naming
    another company or a subject of another kind rules a join out first, whatever else is shared; a
    citation decides only when the cited day is in this file alone (``citable``); an undated
    continuation needs a shared name or subject."""
    if _another_deal(seen, f, scope) or _subjects_conflict(seen, f):
        return None
    if citable and seen.cites & f._days:
        return _reference(seen, f)
    if seen.reference_only or f._reference_only:
        return None
    if _deal_scope(seen.item, seen.family) != scope:
        return None
    named = _named(seen, f)
    subject = seen.subject is not None and seen.subject.removeprefix("fill:") in f._subjects
    if seen.continues and seen.item.filer_name in f._filers and (named or subject):
        return "continuation"
    if named:
        return "party"
    if (
        scope == "deal"
        and seen.counterparty
        and seen.item.filer_name in f._filers
        and not (seen.summary_parties and not f._summary_parties)
    ):
        return "filer"  # the other side of the deal, filing about it again
    if subject:
        return "subject"
    return None


def _named(seen: _Seen, f: EventFile) -> bool:
    return any(_same_party(a, b) for a in seen.parties for b in f._parties)


def _subjects_conflict(seen: _Seen, f: EventFile) -> bool:
    return (
        seen.subject is not None
        and bool(f._subjects)
        and seen.subject.removeprefix("fill:") not in f._subjects
    )


def _reference(seen: _Seen, f: EventFile) -> str:
    """A reference to a day on which several files have an item goes first to the one whose summary
    names the same company, then to one whose texts do."""
    if seen.summary_parties and any(
        _same_party(a, b) for a in seen.summary_parties for b in f._summary_parties
    ):
        return "reference"
    if any(_same_party(a, b) for a in seen.parties for b in f._parties):
        return "reference:named"
    return "reference:unnamed"


def _another_deal(seen: _Seen, f: EventFile, scope: str | None) -> bool:
    """A share deal whose summary names a company that no summary in the file names, nor one of its
    group: another deal, whatever else they share."""
    return (
        scope == "deal"
        and bool(seen.summary_parties)
        and bool(f._summary_parties)
        and not any(_kin(a, b) for a in seen.summary_parties for b in f._summary_parties)
    )


def _continues(seen: _Seen, f: EventFile, scope: str | None, citable: bool) -> bool:
    """The new file continues an earlier one: the same evidence as a join, a shared name or an
    unambiguous citation; or, for a share deal, control of the company changing hands again while
    the earlier talks were still going."""
    how = _match(seen, f, scope=scope, citable=citable)
    if how in ("party", "filer") or (how or "").startswith("reference"):
        return True
    if how == "continuation" and _named(seen, f):
        return True
    return (
        "control_change" in seen.item.types
        and "control_change" in f._types
        and f._latest is not None
        and seen.item.published_at - f._latest <= _rules().window
    )


def group_files(company: Party, items: Iterable[FileItem]) -> list[EventFile]:
    """The company's files, ordered by their first item. Deterministic: the same items in any order
    give the same files; the files of the items up to any point are these files cut there."""
    rules = _rules()
    own_name = _Own.of(company)
    ordered = sorted(items, key=lambda i: (i.published_at, i.index, str(i.key)))
    files: list[EventFile] = []
    recurring: dict[tuple[str, str], EventFile] = {}
    order = list(event_types())
    for item in ordered:
        family = primary_family(item.types)
        if family is not None and item.relevance in DEVELOPMENT_RELEVANCE:
            seen = _see(item, family, own_name)
            scope = _deal_scope(item, family)
            open_ = [
                f
                for f in files
                if f.family == family
                and f.recurring_type is None
                and f._latest is not None
                and item.published_at - f._latest <= rules.window
            ]
            # a cited day with items in more than one open file does not decide
            citable = sum(bool(seen.cites & f._days) for f in open_) == 1
            candidates = [
                (_STRENGTH[how], -f._latest.timestamp(), files.index(f), f, how)
                for f in open_
                if f._latest is not None
                and (how := _match(seen, f, scope=_deal_scope_of(f), citable=citable)) is not None
            ]
            if candidates:
                *_, target, how = min(candidates, key=lambda c: c[:3])
                _add(target, seen, how.split(":")[0])
                continue
            linkable = [
                f
                for f in files
                if f.family == family
                and f.recurring_type is None
                and f._latest is not None
                and item.published_at - f._latest <= rules.link
            ]
            cited = sum(bool(seen.cites & f._days) for f in linkable) == 1
            earlier = [f for f in linkable if _continues(seen, f, _deal_scope_of(f), cited)]
            latest = max(earlier, key=lambda f: (f._latest, files.index(f)), default=None)
            new = EventFile(item.key, family, previous=latest.anchor if latest else None)
            new._scope = scope
            _add(new, seen, "anchor")
            files.append(new)
        elif item.relevance in RECURRING_RELEVANCE:
            kinds = [
                t for t in order if t in item.types and event_types()[t].severity == "recurring"
            ]
            if not kinds:
                continue
            month = f"{_istanbul(item.published_at):%Y-%m}"
            slot = (kinds[0], month)
            if slot not in recurring:
                tag = event_types()[kinds[0]]
                recurring[slot] = EventFile(item.key, tag.family, kinds[0], month)
                files.append(recurring[slot])
                recurring[slot].reasons.append("anchor")
            else:
                recurring[slot].reasons.append("month")
            recurring[slot].items.append(item.key)
            recurring[slot]._latest = item.published_at
    return files


def _deal_scope_of(f: EventFile) -> str | None:
    return f._scope


def _add(f: EventFile, seen: _Seen, how: str) -> None:
    f.items.append(seen.item.key)
    f.reasons.append(how)
    f._parties |= seen.parties
    f._summary_parties |= seen.summary_parties
    if how == "anchor":
        f._reference_only = seen.reference_only
    f._days.add(seen.day)
    f._filers.add(seen.item.filer_name)
    if seen.subject is not None and not seen.subject.startswith("fill:"):
        f._subjects.add(seen.subject)
    f._types |= set(seen.item.types)
    f._latest = seen.item.published_at


def _eligible(types: Sequence[str], relevance: str | None) -> tuple[str, str | None] | None:
    """(family, recurring type) of the file a link belongs in, or None for no file."""
    family = primary_family(types)
    if family is not None:
        return (family, None) if relevance in DEVELOPMENT_RELEVANCE else None
    if relevance not in RECURRING_RELEVANCE:
        return None
    tags = event_types()
    kinds = [t for t in tags if t in types and tags[t].severity == "recurring"]
    return (tags[kinds[0]].family, kinds[0]) if kinds else None


def stale_links() -> ColumnElement[bool]:
    """Links whose file is not current: made with other rules, or never made."""
    return and_(
        DisclosureCompany.files_version.is_distinct_from(files_version()),
        or_(
            func.cardinality(DisclosureCompany.event_types) > 0,
            DisclosureCompany.event_file_id.is_not(None),
        ),
    )


async def file_events(session: AsyncSession, *, commit_each_company: bool = False) -> int:
    """Store the files of every company with a link whose file is not current (new links, links
    tagged again, a rules change), each company whole. A company with a link still waiting for
    tagging is left for the next run."""
    dirty = sorted(
        await session.scalars(select(DisclosureCompany.company_id).where(stale_links()).distinct()),
        key=str,
    )
    filed = 0
    for company_id in dirty:
        filed += await _file_company(session, company_id)
        if commit_each_company:
            await session.commit()
    await session.flush()
    return filed


async def _file_company(session: AsyncSession, company_id: Any) -> int:
    version = files_version()
    tagged = f"{rules_version()}+"
    ticker, name = (
        await session.execute(
            select(Company.bist_ticker, Company.name_tr).where(Company.id == company_id)
        )
    ).one()
    # the company's links, locked in the order tagging writes them (no deadlock): a retag between
    # this read and the write waits, then marks the company stale again
    rows = (
        await session.execute(
            select(
                DisclosureCompany.disclosure_id,
                DisclosureCompany.event_types,
                DisclosureCompany.relevance,
                Disclosure.published_at,
                Disclosure.kap_disclosure_index,
                Disclosure.company_id,
                Disclosure.filer_name,
                Disclosure.subject,
                Disclosure.summary,
                func.left(Disclosure.parsed_text, TEXT_HEAD),
                Disclosure.report_year,
                Disclosure.report_term,
                Disclosure.events_version,
            )
            .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
            .where(
                DisclosureCompany.company_id == company_id,
                or_(
                    func.cardinality(DisclosureCompany.event_types) > 0,
                    DisclosureCompany.event_file_id.is_not(None),
                    DisclosureCompany.files_version.is_distinct_from(version),
                ),
            )
            .order_by(DisclosureCompany.disclosure_id)
            .with_for_update(of=DisclosureCompany)
        )
    ).all()
    if any(r.events_version is None or not r.events_version.startswith(tagged) for r in rows):
        return 0  # tagging has not caught up: file the company on the next run
    items = [
        FileItem(
            key=r.disclosure_id,
            index=r.kap_disclosure_index,
            published_at=r.published_at,
            types=tuple(r.event_types),
            relevance=r.relevance,
            own=r.company_id == company_id,
            filer_name=r.filer_name,
            subject=r.subject,
            summary=r.summary,
            text=r[9] or "",
            report_year=r.report_year,
            report_term=r.report_term,
        )
        for r in rows
        if r.event_types
    ]
    files = group_files(Party(ticker, name), items)
    await session.execute(delete(EventFileRow).where(EventFileRow.company_id == company_id))
    member: dict[Any, uuid.UUID] = {}
    if files:
        await session.execute(
            insert(EventFileRow),
            [
                {
                    "id": file_id(company_id, f.anchor),
                    "company_id": company_id,
                    "anchor_disclosure_id": f.anchor,
                    "family": f.family,
                    "recurring_type": f.recurring_type,
                    "month": f.month,
                    "previous_file_id": (
                        file_id(company_id, f.previous) if f.previous is not None else None
                    ),
                    "files_version": version,
                }
                for f in files  # first items in order: an earlier file is always inserted first
            ],
        )
        member = {key: file_id(company_id, f.anchor) for f in files for key in f.items}
    if rows:
        await session.execute(
            update(DisclosureCompany),
            [
                {
                    "disclosure_id": r.disclosure_id,
                    "company_id": company_id,
                    "event_file_id": member.get(r.disclosure_id),
                    "files_version": version,
                }
                for r in rows
            ],
        )
    return 1


def file_key() -> ColumnElement[str]:
    """A link's file as text, for counting developments in SQL (disclosure_companies joined): the
    stored file when current, else the link alone."""
    return case(
        (
            and_(
                DisclosureCompany.files_version == files_version(),
                DisclosureCompany.event_file_id.is_not(None),
            ),
            cast(DisclosureCompany.event_file_id, Text),
        ),
        else_=func.concat(
            cast(DisclosureCompany.company_id, Text),
            ":",
            cast(DisclosureCompany.disclosure_id, Text),
        ),
    )


@dataclass
class FileView:
    id: uuid.UUID
    family: str
    recurring_type: str | None
    month: str | None
    title: str | None  # the first item's own title (its summary, else its subject)
    filer_name: str  # who filed the first item: the title is in their words
    first_at: datetime
    latest_at: datetime
    disclosure_ids: list[Any]  # oldest first
    severity: str  # the highest among the items: high | medium | recurring
    notable: int  # items with a high or medium event about the company
    previous_id: uuid.UUID | None  # the earlier development it continues
    notable_at: list[datetime] = field(default_factory=list)  # when its notable items were

    @property
    def count(self) -> int:
        return len(self.disclosure_ids)


async def company_files(
    session: AsyncSession, company_id: Any, cutoff: datetime | None = None
) -> list[FileView]:
    version = files_version()
    query = (
        select(
            DisclosureCompany.disclosure_id,
            DisclosureCompany.event_types,
            DisclosureCompany.relevance,
            DisclosureCompany.event_file_id,
            DisclosureCompany.files_version,
            Disclosure.published_at,
            Disclosure.kap_disclosure_index,
            Disclosure.subject,
            Disclosure.summary,
            Disclosure.filer_name,
            EventFileRow.family,
            EventFileRow.recurring_type,
            EventFileRow.month,
            EventFileRow.previous_file_id,
        )
        .join(Disclosure, Disclosure.id == DisclosureCompany.disclosure_id)
        .outerjoin(EventFileRow, EventFileRow.id == DisclosureCompany.event_file_id)
        .where(
            DisclosureCompany.company_id == company_id,
            func.cardinality(DisclosureCompany.event_types) > 0,
            current_tags(),
        )
        .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
    )
    if cutoff is not None:
        query = query.where(Disclosure.published_at <= cutoff)
    views: dict[uuid.UUID, FileView] = {}
    for r in (await session.execute(query)).all():
        _view_add(views, r, company_id, version)
    for view in views.values():  # an earlier file is always visible; a later one may not be
        if view.previous_id is not None and view.previous_id not in views:
            view.previous_id = None
    return list(views.values())


def _view_add(views: dict[uuid.UUID, FileView], r: Any, company_id: Any, version: str) -> None:
    """Add one visible link to its file's view (a stored file when current, else a file of its own
    when it belongs in one)."""
    tags = event_types()
    if r.event_file_id is not None and r.files_version == version:
        fid, family, recurring, month, previous = (
            r.event_file_id,
            r.family,
            r.recurring_type,
            r.month,
            r.previous_file_id,
        )
    else:
        place = _eligible(r.event_types, r.relevance) if r.files_version != version else None
        if place is None:
            return
        fid, (family, recurring) = file_id(company_id, r.disclosure_id), place
        month = f"{_istanbul(r.published_at):%Y-%m}" if recurring else None
        previous = None
    view = views.get(fid)
    if view is None:
        view = views[fid] = FileView(
            id=fid,
            family=family,
            recurring_type=recurring,
            month=month,
            title=r.summary or r.subject,
            filer_name=r.filer_name,
            first_at=r.published_at,
            latest_at=r.published_at,
            disclosure_ids=[],
            severity="recurring",
            notable=0,
            previous_id=previous,
        )
    view.disclosure_ids.append(r.disclosure_id)
    view.latest_at = r.published_at
    severities = {tags[t].severity for t in r.event_types if t in tags}
    if "high" in severities:
        view.severity = "high"
    elif "medium" in severities and view.severity != "high":
        view.severity = "medium"
    if severities & {"high", "medium"} and r.relevance in DEVELOPMENT_RELEVANCE:
        view.notable += 1
        view.notable_at.append(r.published_at)


def developments_in(files: Iterable[FileView], start: datetime, end: datetime) -> int:
    """Files with a notable item in (start, end]: a file counts in every window in which it has one
    (the disclosure count beside it counts only that window's items)."""
    return sum(
        1 for f in files if f.recurring_type is None and any(start < t <= end for t in f.notable_at)
    )
