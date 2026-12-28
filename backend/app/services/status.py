"""The status card on a company's page: five facts, each stated with its source."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, DisclosureCompany
from app.services.event_files import file_key
from app.services.event_radar import (
    about_company,
    current_tags,
    event_types,
    notable_about,
    rules_version,
)
from app.services.explain import VBTS_RUNGS, vbts_step
from app.services.kap_client import ISTANBUL
from app.services.report_identity import period_label, term_order
from app.services.text_hygiene import fold, split_sentences

NO_DATA = "Veri yok"
LOOKBACK = timedelta(days=120)  # VBTS spans seen are about a month; this is far beyond
DEVELOPMENTS_WINDOW = timedelta(days=365)
READ_CHARS = 1500  # a measure notice states rung, codes and dates in its first sentence

_MONTHS = [
    "Ocak",
    "Şubat",
    "Mart",
    "Nisan",
    "Mayıs",
    "Haziran",
    "Temmuz",
    "Ağustos",
    "Eylül",
    "Ekim",
    "Kasım",
    "Aralık",
]

AUDIT_HEADING = r"(görüşün|sonucun) dayanağı"
_OPINION_HEADING = r"görüşün dayanağı"
_MODIFIED = ("audit_disclaimer", "audit_qualified")


def _loose(pattern: str) -> str:
    """The pattern for Postgres ``~*``, which does not know that Turkish İ/I/ı/i and Ş/ş are cases
    of each other: every such letter becomes a class of both."""
    classes = {"ı": "ıiIİ", "i": "ıiIİ", "ş": "şŞ", "ğ": "ğĞ", "ç": "çÇ", "ö": "öÖ", "ü": "üÜ"}
    return "".join(f"[{classes[c]}]" if c in classes else c for c in pattern)


_VIA = r"(sınırlı denetimimize|görüşümüze) göre"  # a modified conclusion is labelled, then given
_QUALIFIED = _loose(
    r"(şartlı|koşullu|sınırlı olumlu) (görüşün|sonucun) dayanağı"
    rf"|(şartlı|koşullu|sınırlı olumlu) (görüş|sonuç) {_VIA}"
)
_ADVERSE = _loose(
    r"(görüş|sonuç) bildirmekten kaçınmanın dayanağı|olumsuz (görüşün|sonucun) dayanağı"
    rf"|olumsuz (görüş|sonuç) {_VIA}"
)
_ODD = _loose(r"(kabul edilemez|çekimser|reddedici) (görüş|sonuç)")  # modified, not nameable
_CONCLUSION = (_loose(r"sınırlı denetimimize göre"), _loose(r"dikkatimizi çek|rastlanmam"))
_UNREVIEWED = _loose(
    r"denetimden geçmemi"
)  # a cover or a column header: "Bağımsız Denetimden Geçmemiş"
UNREVIEWED_READ = 8000  # characters: the filing's own opening, not a note far in

_MEASURE_DATES = re.compile(
    r"(\d{2})/(\d{2})/(\d{4}) tarihli işlemlerden.*?(\d{2})/(\d{2})/(\d{4}) tarihli"
)
_ANY_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_LIFTED = re.compile(r"kaldırıl|sona er|sonlandır".replace("ı", "i"))


_UNTIL = ["Ocak'a", "Şubat'a", "Mart'a", "Nisan'a", "Mayıs'a", "Haziran'a", "Temmuz'a",
          "Ağustos'a", "Eylül'e", "Ekim'e", "Kasım'a", "Aralık'a"]  # fmt: skip
_ON = ["Ocak'ta", "Şubat'ta", "Mart'ta", "Nisan'da", "Mayıs'ta", "Haziran'da", "Temmuz'da",
       "Ağustos'ta", "Eylül'de", "Ekim'de", "Kasım'da", "Aralık'ta"]  # fmt: skip


def _as_date(day: date | datetime) -> date:
    return day.astimezone(ISTANBUL).date() if isinstance(day, datetime) else day


def until(day: date | datetime, today: date) -> str:
    """ "14 Ocak'a kadar"; "14 Ocak 2027 tarihine kadar" in another year."""
    d = _as_date(day)
    if d.year == today.year:
        return f"{d.day} {_UNTIL[d.month - 1]} kadar"
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year} tarihine kadar"


def on_day(day: date | datetime, today: date) -> str:
    """ "3 Aralık'ta"; "3 Aralık 2025 tarihinde" in another year."""
    d = _as_date(day)
    if d.year == today.year:
        return f"{d.day} {_ON[d.month - 1]}"
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year} tarihinde"


@dataclass(frozen=True)
class Source:
    role: str  # measure | report | extension
    disclosure_id: Any
    kap_disclosure_index: int
    published_at: datetime


@dataclass(frozen=True)
class Line:
    key: str
    label: str
    state: str
    text: str
    sources: tuple[Source, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Status:
    as_of: date
    lines: list[Line] = field(default_factory=list)


def _line(key: str, label: str, state: str, text: str, *sources: Source, notes: Any = ()) -> Line:
    return Line(key, label, state, text, tuple(sources), tuple(notes))


@dataclass(frozen=True)
class _Notice:
    source: Source
    kind: str  # the measure's name
    start: date
    end: date


def _first_sentence(text: str) -> str:
    return next(iter(split_sentences(text)), "")


def _day(d: str, m: str, y: str) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def measure_kind(sentence: str) -> str | None:
    """The VBTS measure a notice's first sentence states: its rung, read by the one function that
    knows the exchange's ladder (explain.vbts_step)."""
    step = vbts_step(sentence)
    return VBTS_RUNGS[step[0]] if step else None


def parse_measure(ticker: str, text: str, source: Source) -> tuple[_Notice | None, date | None]:
    """(measure, lift date): what a notice's first sentence says about this company's code. Neither
    when it does not name the code."""
    first = _first_sentence(text)
    if not re.search(rf"\b{re.escape(ticker)}\.E\b", first):
        return None, None
    f = fold(first)
    if "volatilite bazli tedbir" in f and _LIFTED.search(f):
        found = _ANY_DATE.search(first)
        on = _day(*found.groups()) if found else None
        return None, on or source.published_at.astimezone(ISTANBUL).date()
    kind = measure_kind(first)
    dates = _MEASURE_DATES.search(first)
    if kind is None or dates is None:
        return None, None
    start = _day(*dates.groups()[:3])
    end = _day(*dates.groups()[3:])
    if start is None or end is None or end < start:
        return None, None
    return _Notice(source, kind, start, end), None


def _measure_text(n: _Notice, state: str, today: date) -> str:
    kind = n.kind[0].lower() + n.kind[1:]
    if state == "in_force":
        return f"{n.kind}, {until(n.end, today)}"
    if state == "upcoming":
        return f"Yürürlükte tedbir yok. {n.kind}, {on_day(n.start, today)} başlayacak"
    return f"Yürürlükte tedbir yok. Son tedbir: {kind}, {until(n.end, today)} sürdü"


async def _coverage_from(session: AsyncSession) -> datetime | None:
    return await session.scalar(select(func.min(Disclosure.published_at)))


async def measure_line(
    session: AsyncSession,
    company_id: Any,
    ticker: str,
    upto: datetime,
    as_of: date,
) -> Line:
    label = "Borsa tedbiri"
    window_start = upto - LOOKBACK
    stale = or_(Disclosure.events_version.is_(None), ~current_tags())
    rows = (
        await session.execute(
            select(
                Disclosure.id,
                Disclosure.kap_disclosure_index,
                Disclosure.published_at,
                func.left(Disclosure.parsed_text, READ_CHARS),
            )
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .where(
                DisclosureCompany.company_id == company_id,
                Disclosure.published_at > window_start,
                Disclosure.published_at <= upto,
                or_(
                    # tagged with the current rules as a measure about the company, or not tagged
                    # with them yet (it may be one: it cannot be called absent)
                    DisclosureCompany.event_types.contains(["exchange_measure"])
                    & current_tags()
                    & about_company(),
                    stale,
                ),
            )
            .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
        )
    ).all()
    measures: list[_Notice] = []
    lifts: list[tuple[datetime, date]] = []
    unreadable: list[datetime] = []  # candidates whose text is not stored
    for d_id, index, published, text in rows:
        if not text:
            unreadable.append(published)
            continue
        found, lifted = parse_measure(ticker, text, Source("measure", d_id, index, published))
        if found:
            measures.append(found)
        if lifted:
            lifts.append((published, lifted))

    state, notice, notes = decide_measure(measures, lifts, unreadable, as_of)
    if notice is not None:
        text = _measure_text(notice, state, as_of)
        return _line("measure", label, state, text, notice.source, notes=notes)
    if state == "none":
        start = await _coverage_from(session)
        if start is not None and start <= window_start:
            return _line("measure", label, "none", "Yürürlükte tedbir yok")
    return _line("measure", label, "no_data", NO_DATA, notes=notes)


def decide_measure(
    measures: list[_Notice],
    lifts: list[tuple[datetime, date]],
    unreadable: list[datetime],
    as_of: date,
) -> tuple[str, _Notice | None, list[str]]:
    """(state, the measure it is about, notes). A later lift notice ends a measure on its date; the
    latest start wins among those in force; a candidate whose text is not stored could hide a
    measure, so without a measure in force it leaves nothing to say."""
    ended = [
        _Notice(
            n.source,
            n.kind,
            n.start,
            min([n.end, *(on for at, on in lifts if at > n.source.published_at and on >= n.start)]),
        )
        for n in measures
    ]
    live = [n for n in ended if n.start <= as_of <= n.end]
    if live:
        n = max(live, key=lambda m: (m.start, m.source.published_at))
        later = any(u > n.source.published_at for u in unreadable)
        return "in_force", n, ["Daha yeni bir duyurunun metni okunamadı."] if later else []
    last_read = max((n.source.published_at for n in measures), default=None)
    if any(last_read is None or u > last_read for u in unreadable):
        return "no_data", None, ["Metni okunamayan bir duyuru var."]
    upcoming = [n for n in ended if n.start > as_of]
    if upcoming:
        return "upcoming", min(upcoming, key=lambda m: (m.start, m.source.published_at)), []
    past = [n for n in ended if n.start <= as_of]
    if past:
        return "ended", max(past, key=lambda m: (m.end, m.source.published_at)), []
    return "none", None, []


@dataclass(frozen=True)
class _Report:
    source: Source
    year: int
    term: int
    is_late: bool
    has_text: bool
    tags_current: bool
    types: frozenset[str]

    @property
    def period(self) -> tuple[int, int]:
        return self.year, self.term


async def _reports(session: AsyncSession, company_id: Any, upto: datetime) -> list[_Report]:
    """The company's own financial reports with a period, oldest first."""
    prefix = f"{rules_version()}+"
    rows = (
        await session.execute(
            select(
                Disclosure.id,
                Disclosure.kap_disclosure_index,
                Disclosure.published_at,
                Disclosure.report_year,
                Disclosure.report_term,
                Disclosure.is_late,
                Disclosure.parsed_text.is_not(None),
                Disclosure.events_version,
                DisclosureCompany.event_types,
            )
            .join(
                DisclosureCompany,
                (DisclosureCompany.disclosure_id == Disclosure.id)
                & (DisclosureCompany.company_id == company_id),
            )
            .where(
                Disclosure.company_id == company_id,
                Disclosure.subject.ilike("Finansal Rapor%"),
                Disclosure.report_year.is_not(None),
                Disclosure.published_at <= upto,
            )
            .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
        )
    ).all()
    out = []
    for d_id, index, published, year, term, late, text, version, types in rows:
        order = term_order(term)
        if order is None:
            continue
        out.append(
            _Report(
                Source("report", d_id, index, published),
                year or 0,
                order,
                bool(late),
                bool(text),
                bool(version and version.startswith(prefix)),
                frozenset(types or ()),
            )
        )
    return out


@dataclass(frozen=True)
class _Text:
    """What one report's text says about its auditor (tested in the database: the texts are large
    and never leave it)."""

    opinion: bool  # an annual "Görüşün Dayanağı"
    qualified: bool
    adverse: bool
    odd: bool
    conclusion: bool
    unreviewed: bool

    @property
    def clean(self) -> bool:
        return self.opinion or self.conclusion


async def _auditor_texts(session: AsyncSession, ids: list[Any]) -> dict[Any, _Text]:
    text = Disclosure.parsed_text
    rows = await session.execute(
        select(
            Disclosure.id,
            text.op("~*")(_loose(_OPINION_HEADING)),
            text.op("~*")(_QUALIFIED),
            text.op("~*")(_ADVERSE),
            text.op("~*")(_ODD),
            and_(text.op("~*")(_CONCLUSION[0]), text.op("~*")(_CONCLUSION[1])),
            func.left(text, UNREVIEWED_READ).op("~*")(_UNREVIEWED),
        ).where(Disclosure.id.in_(ids))
    )
    out = {}
    for i, opinion, qualified, adverse, odd, conclusion, unreviewed in rows:
        out[i] = _Text(
            opinion=bool(opinion),
            qualified=bool(qualified),
            adverse=bool(adverse),
            odd=bool(odd),
            conclusion=bool(conclusion),
            unreviewed=bool(unreviewed),
        )
    return out


def _going_concern(text: str, rows: list[_Report], labels: dict[str, Any]) -> str:
    if any("going_concern" in r.types for r in rows):
        return f"{text}. {labels['going_concern']}"
    return text


def _modified(
    rows: list[_Report], texts: list[_Text], tagged: list[_Report]
) -> tuple[str, list[_Report]] | None:
    """(the event type, the reports) of a modified opinion: the tag when there is one, else the
    wording in the text (the rules name only some wordings)."""
    for kind in _MODIFIED:
        hit = [r for r in tagged if kind in r.types]
        if hit:
            return kind, tagged
    for kind, flag in (("audit_disclaimer", "adverse"), ("audit_qualified", "qualified")):
        hit = [r for r, t in zip(rows, texts, strict=True) if getattr(t, flag)]
        if hit:
            return kind, hit
    return None


async def audit_line(session: AsyncSession, reports: list[_Report]) -> Line:
    label = "Denetçi görüşü"
    labels = {t: tag.label for t, tag in event_types().items()}
    periods = sorted({r.period for r in reports}, reverse=True)
    latest = periods[0] if periods else None
    unreviewed: tuple[tuple[int, int], _Report] | None = None  # the latest such, if no verdict
    for period in periods[:4]:  # the latest few periods are enough: older is not "current"
        rows = [r for r in reports if r.period == period and r.has_text]
        if not rows:
            continue
        name = period_label(*period)
        tagged = [r for r in rows if r.tags_current and r.types & set(_MODIFIED)]
        if not tagged and not all(r.tags_current for r in rows):
            continue  # not tagged with the current rules: never called clean
        found = await _auditor_texts(session, [r.source.disclosure_id for r in rows])
        texts = [found[r.source.disclosure_id] for r in rows]
        modified = _modified(rows, texts, tagged)
        if modified is not None:
            kind, hit = modified
            text = _going_concern(f"{labels[kind]} ({name})", hit, labels)
            return _line(
                "audit", label, "read", text, hit[0].source, notes=_unread_note(latest, period)
            )  # fmt: skip
        if any(t.odd for t in texts):  # modified in a way that cannot be named: no verdict
            return _line(
                "audit", label, "no_data", NO_DATA,
                notes=[f"{name} raporunun denetçi bölümünden sonuç çıkarılamadı."],
            )  # fmt: skip
        if all(t.clean for t in texts):
            if all(t.opinion for t in texts):
                text = f"Olumlu görüş ({name})"
            else:
                text = f"Denetçi dikkat çeken bir şey bildirmedi ({name})"
            return _line(
                "audit", label, "read", _going_concern(text, rows, labels), rows[0].source,
                notes=_unread_note(latest, period, unreviewed and unreviewed[0]),
            )  # fmt: skip
        if unreviewed is None and all(t.unreviewed and not t.clean for t in texts):
            unreviewed = (period, rows[0])
    if unreviewed is not None:
        period, row = unreviewed
        text = f"Bağımsız denetimden geçmemiş ({period_label(*period)})"
        return _line("audit", label, "read", text, row.source)
    return _line("audit", label, "no_data", NO_DATA)


def _unread_note(
    latest: tuple[int, int] | None,
    read: tuple[int, int],
    unreviewed: tuple[int, int] | None = None,
) -> list[str]:
    if latest is None or latest == read:
        return []
    if unreviewed == latest:
        return [f"{period_label(*latest)} raporu bağımsız denetimden geçmemiş."]
    return [f"{period_label(*latest)} raporunun denetçi bölümü okunamadı."]


async def report_line(
    session: AsyncSession,
    company_id: Any,
    reports: list[_Report],
    upto: datetime,
    today: date,
) -> Line:
    label = "Son rapor"
    last = max((r.period for r in reports), default=None)
    first = (
        min((r for r in reports if r.period == last), key=lambda r: r.source.published_at)
        if last
        else None
    )
    after = first.source.published_at if first else None
    ext = (
        await session.execute(
            select(Disclosure.id, Disclosure.kap_disclosure_index, Disclosure.published_at)
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .where(
                DisclosureCompany.company_id == company_id,
                DisclosureCompany.event_types.contains(["late_filing"]),
                current_tags(),
                about_company(),
                Disclosure.published_at <= upto,
                *([Disclosure.published_at > after] if after else []),
            )
            .order_by(Disclosure.published_at.desc(), Disclosure.kap_disclosure_index.desc())
            .limit(1)
        )
    ).first()
    extension = Source("extension", *ext) if ext else None
    parts: list[str] = []
    sources: list[Source] = []
    if first and last:
        when = on_day(first.source.published_at, today)
        parts.append(f"{period_label(*last)} rapor {when} çıktı.")
        if first.is_late:
            parts.append("KAP, süresinden sonra yayımlandığını işaretlemiş.")
        sources.append(first.source)
    if extension:
        parts.append(f"Ek süre duyurusu {on_day(extension.published_at, today)} yapılmış.")
        sources.append(extension)
    if not parts:
        return _line("report", label, "no_data", NO_DATA)
    return _line("report", label, "read", " ".join(parts), *sources)


async def developments(
    session: AsyncSession,
    company_id: Any,
    upto: datetime,
    coverage: datetime | None,
    today: date,
) -> Line:
    """Developments of the last 12 months, with those disclosures beside them, by the rule every
    page counts by."""
    label = "Gelişmeler"
    start = upto - DEVELOPMENTS_WINDOW
    files, count = (
        await session.execute(
            select(func.count(func.distinct(file_key())), func.count())
            .select_from(Disclosure)
            .join(DisclosureCompany, DisclosureCompany.disclosure_id == Disclosure.id)
            .where(
                DisclosureCompany.company_id == company_id,
                notable_about(),
                Disclosure.published_at > start,
                Disclosure.published_at <= upto,
            )
        )
    ).one()
    complete = coverage is not None and coverage <= start
    notes = [] if complete or coverage is None else [f"Kayıt {on_day(coverage, today)} başlıyor."]
    if count:
        return _line(
            "developments",
            label,
            "counted",
            f"Son 12 ayda {files} gelişme, {count} açıklama",
            notes=notes,
        )
    if complete:
        return _line("developments", label, "counted", "Son 12 ayda kayda değer bir şey yok")
    return _line("developments", label, "no_data", NO_DATA, notes=notes)


async def company_status(session: AsyncSession, company_id: Any, upto: datetime) -> Status:
    """The card as of ``upto``: later notices do not exist for it."""
    as_of = upto.astimezone(ISTANBUL).date()
    ticker = await session.scalar(select(Company.bist_ticker).where(Company.id == company_id))
    assert ticker is not None
    reports = await _reports(session, company_id, upto)
    coverage = await _coverage_from(session)
    lines = [
        await measure_line(session, company_id, ticker, upto, as_of),
        await audit_line(session, reports),
        await report_line(session, company_id, reports, upto, as_of),
        await developments(session, company_id, upto, coverage, as_of),
    ]
    return Status(as_of, lines)
