"""Report season data: report period ends, SPK extensions, and what the page reads."""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from difflib import SequenceMatcher
from typing import Any, cast

from sqlalchemy import Table, bindparam, delete, func, insert, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.db import Company, Disclosure, ReportExtension
from app.services.company_matcher import Matcher, company_matcher, istanbul_day, name_key
from app.services.report_identity import term_order
from app.services.report_periods import (
    ACTIVITY,
    BODY_HEAD,
    EXTENSION_PARSER_VERSION,
    FINANCIAL,
    FINANCIAL_REPORT_SUBJECT,
    NOTICE_SUBJECT,
    REPORT_SUBJECTS,
    Mention,
    fiscal_shift,
    label_period_end,
    loose_key,
    parse_extension_notice,
    period_end_from_body,
    place_stated,
    plausible_end,
    shift_of,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Report:
    id: Any
    subject: str
    year: int | None
    term: int | None
    body_end: date | None  # what a financial report's statements say
    stored: date | None
    published_day: date | None = None  # Istanbul day it was published on KAP
    company_id: Any = None


@dataclass
class Calendar:
    """What a company's financial reports with a body say about its periods: the period ends each
    label's plausible bodies give, the company's fiscal shift, and the shifts a period end may lie
    on (report_periods.plausible_end)."""

    by_label: dict[tuple[int, int], set[date]] = field(default_factory=dict)
    shift: int | None = None
    shifts: frozenset[int] = frozenset({0})

    def plausible(self, end: date, year: int | None, term: int | None, day: date | None) -> bool:
        return plausible_end(end, year, term, self.shifts, day)

    def place(self, year: int | None, term: int | None, day: date | None = None) -> date | None:
        """The period end of a label for a report (or notice) published on ``day``: the one its
        financial reports give, else the label on the company's fiscal shift; never a period end
        after ``day``."""
        if year is None or term is None:
            return None
        ends = [e for e in self.by_label.get((year, term), ()) if day is None or e <= day]
        if ends:
            return max(ends)
        if self.shift is None:
            return None
        end = label_period_end(year, term, self.shift)
        return end if day is None or end <= day else None


def company_calendar(reports: Iterable[_Report]) -> Calendar:
    bodies = [
        r
        for r in reports
        if r.subject == FINANCIAL_REPORT_SUBJECT
        and r.body_end is not None
        and r.year is not None
        and r.term is not None
        and (r.published_day is None or r.body_end <= r.published_day)
    ]
    measured = [
        shift_of(cast(int, r.year), cast(int, r.term), cast(date, r.body_end)) for r in bodies
    ]
    shift = fiscal_shift(measured)
    counted = Counter(s for s in measured if s is not None)
    shifts = {0, *(s for s, n in counted.items() if n >= 2)}
    if shift is not None:
        shifts.add(shift)
    calendar = Calendar(shift=shift, shifts=frozenset(shifts))
    for r in bodies:
        if calendar.plausible(cast(date, r.body_end), r.year, r.term, r.published_day):
            calendar.by_label.setdefault((cast(int, r.year), cast(int, r.term)), set()).add(
                cast(date, r.body_end)
            )
    return calendar


def body_accepted(report: _Report, calendar: Calendar) -> bool:
    return (
        report.subject == FINANCIAL_REPORT_SUBJECT
        and report.body_end is not None
        and calendar.plausible(report.body_end, report.year, report.term, report.published_day)
    )


def period_end_of(report: _Report, calendar: Calendar) -> date | None:
    """A financial report's own body date if plausible; else its label on the company's calendar
    (never after the report's publication); else None."""
    if body_accepted(report, calendar):
        return report.body_end
    return calendar.place(report.year, report.term, report.published_day)


async def _company_reports(session: AsyncSession, company_ids: Sequence[Any]) -> list[_Report]:
    head = func.substr(Disclosure.raw_text, 1, BODY_HEAD)
    rows = (
        await session.execute(
            select(
                Disclosure.id,
                Disclosure.company_id,
                Disclosure.subject,
                Disclosure.report_year,
                Disclosure.report_term,
                head,
                Disclosure.report_period_end,
                Disclosure.published_at,
            ).where(
                Disclosure.company_id.in_(list(company_ids)),
                Disclosure.subject.in_(REPORT_SUBJECTS),
            )
        )
    ).all()
    return [
        _Report(
            d_id,
            subject,
            year,
            term_order(term),
            period_end_from_body(head) if subject == FINANCIAL_REPORT_SUBJECT else None,
            stored,
            istanbul_day(published),
            company_id=c_id,
        )
        for d_id, c_id, subject, year, term, head, stored, published in rows
    ]


@dataclass
class PlaceStats:
    reports: int = 0  # report rows read
    placed: int = 0  # with a period end after the run
    changed: int = 0  # written: a new value, or NULL to a value
    cleared: int = 0  # of the changed, a value that became NULL
    from_body: int = 0
    from_label: int = 0
    body_rejected: int = 0  # a body date set aside as implausible (plausible_end)
    unplaced: list[Any] = field(default_factory=list)  # report ids left NULL


async def place_reports(
    session: AsyncSession,
    company_ids: Iterable[Any],
    *,
    only: set[Any] | None = None,
    write: bool = True,
) -> PlaceStats:
    """Give the companies' reports their period end, reading all their reports for the calendar.
    ``only``: write only these rows; None: every report row of the companies."""
    stats = PlaceStats()
    ids = sorted(set(company_ids), key=str)
    if not ids:
        return stats
    by_company: dict[Any, list[_Report]] = defaultdict(list)
    for report in await _company_reports(session, ids):
        by_company[report.company_id].append(report)
    changes: list[dict[str, Any]] = []
    for reports in by_company.values():
        calendar = company_calendar(reports)
        for r in reports:
            if only is not None and r.id not in only:
                continue
            stats.reports += 1
            value = period_end_of(r, calendar)
            is_body = body_accepted(r, calendar)
            stats.body_rejected += (
                r.subject == FINANCIAL_REPORT_SUBJECT and r.body_end is not None and not is_body
            )
            if value is None:
                stats.unplaced.append(r.id)
            else:
                stats.placed += 1
                stats.from_body += is_body
                stats.from_label += not is_body
            if value != r.stored:
                stats.changed += 1
                stats.cleared += value is None
                changes.append({"d_id": r.id, "end": value})
    if write and changes:
        changes.sort(key=lambda c: str(c["d_id"]))  # the taggers' lock order
        await session.execute(_PLACE, changes)
    return stats


_TABLE = cast(Table, Disclosure.__table__)
_PLACE = (
    update(_TABLE)
    .where(_TABLE.c.id == bindparam("d_id"))
    .values(report_period_end=bindparam("end"))
)


@dataclass
class Names:
    """Loose keys of the companies' titles, for the notices' abbreviated names."""

    by_loose: dict[str, set[Any]] = field(default_factory=dict)
    key_of: dict[Any, str] = field(default_factory=dict)

    @classmethod
    def of(cls, matcher: Matcher) -> Names:
        names = cls()
        for key, company_id in matcher.by_name.items():
            loose = loose_key(key)
            names.by_loose.setdefault(loose, set()).add(company_id)
            names.key_of[company_id] = loose
        return names


@dataclass(frozen=True)
class Match:
    company_id: Any
    how: str  # exact | loose | codes


def match_company(
    name: str, related: Sequence[str], matcher: Matcher, names: Names
) -> Match | None:
    """The company a notice names: by its exact title; else by the one title that equals it once
    abbreviations are expanded; else, among the companies related to the notice, by the one title
    that is nearly the same and clearly ahead of the next."""
    found = matcher.name(name)
    if found is not None:
        return Match(found, "exact")
    loose = loose_key(name_key(name))
    candidates = names.by_loose.get(loose, set())
    if len(candidates) == 1:
        return Match(next(iter(candidates)), "loose")
    related_ids = {matcher.code(c) for c in related} - {None}
    scored = sorted(
        (
            (SequenceMatcher(None, loose, names.key_of.get(c, "")).ratio(), str(c), c)
            for c in related_ids
        ),
        reverse=True,
    )
    if scored and scored[0][0] >= NEAR and (len(scored) == 1 or scored[0][0] - scored[1][0] >= GAP):
        return Match(scored[0][2], "codes")
    return None


# a notice's misspelt name against the titles of the companies KAP related to it
NEAR = 0.9  # similarity at least this
GAP = 0.1  # and this much ahead of the next company of the notice


@dataclass
class ExtensionStats:
    notices: int = 0
    mentions: int = 0
    matched: int = 0
    rows: int = 0  # report_extensions rows the notices give
    notices_changed: int = 0  # notices whose stored rows differ (rewritten unless dry run)
    how: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    unmatched: list[tuple[int, str]] = field(default_factory=list)  # (KAP index, name)
    unreadable: list[tuple[int, str]] = field(default_factory=list)  # (KAP index, line)
    unplaced: list[tuple[int, str]] = field(default_factory=list)  # annual year, no calendar


@dataclass(frozen=True)
class _Notice:
    id: Any
    index: int
    published: datetime
    text: str | None
    related: list[str]


async def _calendars(session: AsyncSession, company_ids: Iterable[Any]) -> dict[Any, Calendar]:
    by_company: dict[Any, list[_Report]] = defaultdict(list)
    for report in await _company_reports(session, sorted(set(company_ids), key=str)):
        by_company[report.company_id].append(report)
    return {c: company_calendar(r) for c, r in by_company.items()}


def _periods(mention: Mention, calendar: Calendar | None, day: date | None) -> list[date]:
    """The period ends a mention is for. What the notice states is kept as stated (only moved onto
    the company's calendar when the notice also names the label); an activity report's year is
    placed on the company's calendar as of the notice's day."""
    p = mention.period
    if p.ends and p.term is not None and calendar is not None and calendar.shift is not None:
        return [place_stated(p.ends[0], p.term, p.label_year, calendar.shift)]
    if p.ends:
        return list(p.ends)
    if mention.period.annual_year is not None and calendar is not None:
        placed = calendar.place(mention.period.annual_year, 4, day)
        return [placed] if placed is not None else []
    return []


def _match_all(
    notices: Sequence[_Notice], matcher: Matcher, stats: ExtensionStats
) -> list[tuple[_Notice, Mention, Any]]:
    names = Names.of(matcher)
    found: list[tuple[_Notice, Mention, Any]] = []
    for n in notices:
        stats.notices += 1
        parsed = parse_extension_notice(n.text)
        stats.unreadable += [(n.index, line) for line in parsed.unreadable]
        for m in parsed.mentions:
            stats.mentions += 1
            match = match_company(m.name, n.related, matcher, names)
            if match is None:
                stats.unmatched.append((n.index, m.name))
                continue
            stats.matched += 1
            stats.how[match.how] += 1
            found.append((n, m, match.company_id))
    return found


def _extension_rows(
    found: Sequence[tuple[_Notice, Mention, Any]],
    calendars: dict[Any, Calendar],
    stats: ExtensionStats,
) -> list[dict[str, Any]]:
    rows: dict[tuple[Any, Any, date, str], dict[str, Any]] = {}
    for n, m, company_id in found:
        periods = _periods(m, calendars.get(company_id), istanbul_day(n.published))
        if not periods:
            stats.unplaced.append((n.index, m.name))
        for end in periods:
            key = (n.id, company_id, end, m.period.kind)
            previous = rows.get(key)
            if previous is None or previous["extended_to"] < m.extended_to:
                rows[key] = {
                    "disclosure_id": n.id,
                    "company_id": company_id,
                    "period_end": end,
                    "report_kind": m.period.kind,
                    "extended_to": m.extended_to,
                    "name_in_notice": m.name,
                    "parser_version": EXTENSION_PARSER_VERSION,
                }
    return list(rows.values())


async def store_extensions(
    session: AsyncSession,
    notices: Sequence[_Notice],
    *,
    matcher: Matcher | None = None,
    write: bool = True,
) -> ExtensionStats:
    """Read the notices and replace their rows in report_extensions (one per notice, company, period
    end and kind; a name repeated in one notice keeps its latest date)."""
    stats = ExtensionStats()
    if not notices:
        return stats
    found = _match_all(notices, matcher or await company_matcher(session), stats)
    annual = {c for _, m, c in found if m.period.annual_year is not None or m.period.term}
    rows = _extension_rows(found, await _calendars(session, annual), stats)
    stats.rows = len(rows)
    changed = await _changed_notices(session, notices, rows)
    stats.notices_changed = len(changed)
    if write and changed:
        await session.execute(
            delete(ReportExtension).where(ReportExtension.disclosure_id.in_(changed))
        )
        new = [r for r in rows if r["disclosure_id"] in changed]
        if new:
            await session.execute(insert(ReportExtension), new)
    return stats


_ROW_FIELDS = (
    "company_id",
    "period_end",
    "report_kind",
    "extended_to",
    "name_in_notice",
    "parser_version",
)


async def _changed_notices(
    session: AsyncSession, notices: Sequence[_Notice], rows: Sequence[dict[str, Any]]
) -> set[Any]:
    """The notices whose stored rows differ from ``rows``: only those are rewritten, so a second
    run writes nothing."""
    ids = [n.id for n in notices]
    stored: dict[Any, set[tuple[Any, ...]]] = {i: set() for i in ids}
    for row in (
        await session.execute(
            select(
                ReportExtension.disclosure_id, *(getattr(ReportExtension, f) for f in _ROW_FIELDS)
            ).where(ReportExtension.disclosure_id.in_(ids))
        )
    ).all():
        stored[row[0]].add(tuple(row[1:]))
    wanted: dict[Any, set[tuple[Any, ...]]] = {i: set() for i in ids}
    for r in rows:
        wanted[r["disclosure_id"]].add(tuple(r[f] for f in _ROW_FIELDS))
    return {i for i in ids if stored[i] != wanted[i]}


def notices_query() -> Any:
    return select(
        Disclosure.id,
        Disclosure.kap_disclosure_index,
        Disclosure.published_at,
        Disclosure.parsed_text,
        Disclosure.related_codes,
    ).where(Disclosure.subject == NOTICE_SUBJECT)


async def read_notices(session: AsyncSession, ids: Sequence[Any] | None = None) -> list[_Notice]:
    query = notices_query().order_by(Disclosure.kap_disclosure_index)
    if ids is not None:
        query = query.where(Disclosure.id.in_(list(ids)))
    return [
        _Notice(d_id, index, published, text, list(codes or []))
        for d_id, index, published, text, codes in (await session.execute(query)).all()
    ]


async def fill_report_fields(session: AsyncSession, ids: Sequence[Any]) -> None:
    """Place the reports among ``ids`` and read the extension notices among them."""
    if not ids:
        return
    rows = (
        await session.execute(
            select(Disclosure.id, Disclosure.subject, Disclosure.company_id).where(
                Disclosure.id.in_(list(ids)),
                Disclosure.subject.in_((*REPORT_SUBJECTS, NOTICE_SUBJECT)),
            )
        )
    ).all()
    reports = {d_id: c_id for d_id, subject, c_id in rows if subject in REPORT_SUBJECTS and c_id}
    notices = [d_id for d_id, subject, _ in rows if subject == NOTICE_SUBJECT]
    if reports:
        await place_reports(session, set(reports.values()), only=set(reports))
    if notices:
        await store_extensions(session, await read_notices(session, notices))


@dataclass(frozen=True)
class Filing:
    """A company's first financial report for a period end, as of the cutoff."""

    company_id: Any
    ticker: str
    name: str
    period_end: date
    filed_at: datetime  # when the first report of the period was published on KAP
    disclosure_index: int  # that report's KAP index
    kap_late: bool  # KAP marked a report of this period "süresinden sonra" (isLate)


@dataclass(frozen=True)
class Extension:
    """The extension SPK granted a company for a period, by its latest notice as of the cutoff."""

    period_end: date
    extended_to: date  # the new last day, inclusive, as the notice writes it
    notice_published_at: datetime
    notice_index: int
    report_kind: str


@dataclass(frozen=True)
class CompanyPeriod:
    company_id: Any
    period_end: date
    filing: Filing | None  # None: no report for the period as of the cutoff
    extension: Extension | None  # None: no SPK notice for the period as of the cutoff
    year_before: Filing | None  # the same period end a year earlier


@dataclass(frozen=True)
class NotYetFiled:
    company_id: Any
    ticker: str
    name: str
    year_before: Filing
    extension: Extension | None


def year_before(period_end: date) -> date:
    try:
        return period_end.replace(year=period_end.year - 1)
    except ValueError:
        return period_end.replace(year=period_end.year - 1, day=28)


def _visible(cutoff: datetime | None) -> Any:
    return Disclosure.published_at <= cutoff if cutoff is not None else true()


class PeriodNotOver(ValueError):
    """A period end later than the as-of day: no report can be due for it yet, and every company
    would read as not filed."""


def as_of_day(cutoff: datetime | None) -> date:
    """The Istanbul day the reading is as of: the cutoff's, or today's in real time."""
    return cast(date, istanbul_day(cutoff if cutoff is not None else datetime.now(UTC)))


def _require_over(period_end: date, cutoff: datetime | None) -> None:
    if period_end > as_of_day(cutoff):
        raise PeriodNotOver(f"period end {period_end} is after {as_of_day(cutoff)}")


async def period_filings(
    session: AsyncSession,
    period_end: date,
    *,
    cutoff: datetime | None,
    company_ids: Sequence[Any] | None = None,
) -> list[Filing]:
    """Every listed company's first financial report for the period end, by date and ticker (one
    query; a period has at most about 1,500 report rows: banks file two)."""
    _require_over(period_end, cutoff)
    query = (
        select(
            Company.id,
            Company.bist_ticker,
            Company.name_tr,
            Disclosure.published_at,
            Disclosure.kap_disclosure_index,
            Disclosure.is_late,
        )
        .join(Company, Company.id == Disclosure.company_id)
        .where(
            Disclosure.subject == FINANCIAL_REPORT_SUBJECT,
            Disclosure.report_period_end == period_end,
            _visible(cutoff),
        )
        .order_by(Company.id, Disclosure.published_at, Disclosure.kap_disclosure_index)
    )
    if company_ids is not None:
        query = query.where(Company.id.in_(list(company_ids)))
    first: dict[Any, Filing] = {}
    late: set[Any] = set()
    for c_id, ticker, name, published, index, is_late in (await session.execute(query)).all():
        if c_id not in first:
            first[c_id] = Filing(c_id, ticker, name, period_end, published, int(index), False)
        if is_late:
            late.add(c_id)
    filings = [replace(f, kap_late=f.company_id in late) for f in first.values()]
    return sorted(filings, key=lambda f: (f.filed_at, f.ticker))


async def period_extensions(
    session: AsyncSession,
    period_end: date,
    *,
    cutoff: datetime | None,
    company_ids: Sequence[Any] | None = None,
    report_kind: str = FINANCIAL,
) -> dict[Any, Extension]:
    """Each listed company's extension for the period: its latest notice as of the cutoff (the last
    notice holds; a later date in the same notice wins a tie)."""
    _require_over(period_end, cutoff)
    query = (
        select(
            ReportExtension.company_id,
            ReportExtension.extended_to,
            Disclosure.published_at,
            Disclosure.kap_disclosure_index,
        )
        .join(Disclosure, Disclosure.id == ReportExtension.disclosure_id)
        .join(Company, Company.id == ReportExtension.company_id)
        .where(
            ReportExtension.period_end == period_end,
            ReportExtension.report_kind == report_kind,
            _visible(cutoff),
        )
        .order_by(
            ReportExtension.company_id,
            Disclosure.published_at,
            Disclosure.kap_disclosure_index,
            ReportExtension.extended_to,
        )
    )
    if company_ids is not None:
        query = query.where(ReportExtension.company_id.in_(list(company_ids)))
    latest: dict[Any, Extension] = {}
    for c_id, extended_to, published, index in (await session.execute(query)).all():
        latest[c_id] = Extension(period_end, extended_to, published, int(index), report_kind)
    return latest


@dataclass(frozen=True)
class ExtensionOutcome:
    """An extension against the report it was for."""

    company_id: Any
    period_end: date
    report_kind: str
    extended_to: date
    first_notice_at: datetime  # the first notice of an extension for this period
    # Istanbul day of the first report of the kind published on or after the first notice (a
    # re-filing counts), as of the cutoff; None when there is none
    first_report_day: date | None
    outcome: str


async def extension_outcomes(
    session: AsyncSession, *, cutoff: datetime | None
) -> list[ExtensionOutcome]:
    """Every listed company-period (and kind) with an extension, its latest last day, and the report
    that answered it: the first one published once the first notice was out."""
    latest: dict[tuple[Any, date, str], date] = {}
    noticed: dict[tuple[Any, date, str], datetime] = {}
    for c_id, end, kind, extended_to, published in (
        await session.execute(
            select(
                ReportExtension.company_id,
                ReportExtension.period_end,
                ReportExtension.report_kind,
                ReportExtension.extended_to,
                Disclosure.published_at,
            )
            .join(Disclosure, Disclosure.id == ReportExtension.disclosure_id)
            .join(Company, Company.id == ReportExtension.company_id)
            .where(_visible(cutoff))
            .order_by(Disclosure.published_at, Disclosure.kap_disclosure_index)
        )
    ).all():
        latest[(c_id, end, kind)] = extended_to
        noticed.setdefault((c_id, end, kind), published)
    if not latest:
        return []
    reports: dict[tuple[Any, date, str], list[datetime]] = defaultdict(list)
    for r_company, r_end, subject, published in (
        await session.execute(
            select(
                Disclosure.company_id,
                Disclosure.report_period_end,
                Disclosure.subject,
                Disclosure.published_at,
            ).where(
                Disclosure.company_id.in_({c for c, _, _ in latest}),
                Disclosure.subject.in_(REPORT_SUBJECTS),
                Disclosure.report_period_end.is_not(None),
                _visible(cutoff),
            )
        )
    ).all():
        if r_end is None:
            continue
        kind = FINANCIAL if subject == FINANCIAL_REPORT_SUBJECT else ACTIVITY
        reports[(r_company, r_end, kind)].append(published)
    out = []
    for key, extended_to in latest.items():
        c_id, end, kind = key
        since = noticed[key]
        answered = min((p for p in reports.get(key, ()) if p >= since), default=None)
        day = istanbul_day(answered)
        if day is not None:
            outcome = "on_or_before" if day <= extended_to else "after"
        else:
            outcome = "before_notice" if reports.get(key) else "none"
        out.append(ExtensionOutcome(c_id, end, kind, extended_to, since, day, outcome))
    return out


async def company_period(
    session: AsyncSession, company_id: Any, period_end: date, *, cutoff: datetime | None
) -> CompanyPeriod:
    """A listed company's report for a period end, its extension and the same period a year earlier,
    as of the cutoff. None for a company that is not listed. Raises PeriodNotOver for a period end
    after the as-of day."""
    _require_over(period_end, cutoff)
    now = await period_filings(session, period_end, cutoff=cutoff, company_ids=[company_id])
    before = await period_filings(
        session, year_before(period_end), cutoff=cutoff, company_ids=[company_id]
    )
    ext = await period_extensions(session, period_end, cutoff=cutoff, company_ids=[company_id])
    return CompanyPeriod(
        company_id,
        period_end,
        now[0] if now else None,
        ext.get(company_id),
        before[0] if before else None,
    )


async def not_yet_filed(
    session: AsyncSession, period_end: date, *, cutoff: datetime | None
) -> list[NotYetFiled]:
    """Listed companies that filed a financial report for the same period end a year earlier and
    have none for this one, as of the cutoff; with their extension if a notice gave one."""
    _require_over(period_end, cutoff)
    before = await period_filings(session, year_before(period_end), cutoff=cutoff)
    filed = {
        c_id
        for (c_id,) in (
            await session.execute(
                select(Disclosure.company_id).where(
                    Disclosure.subject == FINANCIAL_REPORT_SUBJECT,
                    Disclosure.report_period_end == period_end,
                    Disclosure.company_id.in_([f.company_id for f in before]),
                    _visible(cutoff),
                )
            )
        ).all()
    }
    missing = [f for f in before if f.company_id not in filed]
    extensions = await period_extensions(
        session, period_end, cutoff=cutoff, company_ids=[f.company_id for f in missing]
    )
    return sorted(
        (
            NotYetFiled(f.company_id, f.ticker, f.name, f, extensions.get(f.company_id))
            for f in missing
        ),
        key=lambda n: n.ticker,
    )


__all__ = [
    "ACTIVITY",
    "FINANCIAL",
    "CompanyPeriod",
    "Extension",
    "Filing",
    "NotYetFiled",
    "company_period",
    "fill_report_fields",
    "not_yet_filed",
    "period_extensions",
    "period_filings",
    "place_reports",
    "store_extensions",
]
