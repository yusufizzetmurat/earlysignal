"""Report period ends and SPK's report extensions, read from the stored texts."""

from __future__ import annotations

import calendar
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from app.models.db import REPORT_KINDS
from app.services.report_identity import ANNUAL

# bump when the notice reading changes; report_extensions rows carry it
EXTENSION_PARSER_VERSION = "spk-ek-sure-v1"

NOTICE_SUBJECT = "Finansal Rapor Ek Süre Taleplerine İlişkin SPK Değerlendirmesi"
FINANCIAL_REPORT_SUBJECT = "Finansal Rapor"
ACTIVITY_REPORT_SUBJECTS = ("Faaliyet Raporu (Konsolide)", "Faaliyet Raporu (Konsolide Olmayan)")
REPORT_SUBJECTS = (FINANCIAL_REPORT_SUBJECT, *ACTIVITY_REPORT_SUBJECTS)

FINANCIAL, ACTIVITY = REPORT_KINDS

# KAP's form sits at the top of the body; the balance sheet's column header is within the first few
# kilobytes on every stored report (average offset 870 characters)
BODY_HEAD = 20_000

_DATE = r"(\d{1,2})\.(\d{1,2})\.(\d{4})"
_CURRENT_PERIOD = re.compile(
    r"Cari\s+D[öo]nem(?:\s|<[^>]*>|&nbsp;|&#160;|:)*" + _DATE, re.IGNORECASE
)


def _date(day: str, month: str, year: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def period_end_from_body(raw_html: str | None) -> date | None:
    """The period end a financial report's own statements give: the date under "Cari Dönem" in KAP's
    form (the balance sheet's current period column). None when the body has no such header (a
    covering note, a body not stored)."""
    if not raw_html:
        return None
    found = _CURRENT_PERIOD.search(raw_html[:BODY_HEAD])
    return _date(*found.groups()) if found else None


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _add_months(year: int, month: int, months: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + months
    return total // 12, total % 12 + 1


def calendar_period_end(year: int, term: int) -> date:
    return _month_end(year, 3 * term)


def shift_of(year: int, term: int, period_end: date) -> int | None:
    if period_end != _month_end(period_end.year, period_end.month):
        return None
    label = calendar_period_end(year, term)
    return (period_end.year - label.year) * 12 + (period_end.month - label.month)


def label_period_end(year: int, term: int, shift: int) -> date:
    """The period end of a (year, term) label for a company whose fiscal months lie ``shift`` months
    after the calendar's."""
    y, m = _add_months(year, 3 * term, shift)
    return _month_end(y, m)


def fiscal_shift(shifts: Iterable[int | None]) -> int | None:
    """A company's fiscal shift from the shifts of its financial reports that have a body: the value
    more than half of them share. None without such a majority (no report with a body, or reports
    that disagree), so a label is never placed on a calendar the company's own reports do not
    support."""
    counted = Counter(s for s in shifts if s is not None)
    total = sum(counted.values())
    if not total:
        return None
    value, n = counted.most_common(1)[0]
    return value if n * 2 > total else None


def place_stated(stated: date, term: int, year: int | None, shift: int) -> date:
    """A notice's stated period end, on the company's own calendar when the notice also names the
    label ("31.12.2025 (6 Aylık)"; "31.03.2026 tarihli (2025 9 aylık)")."""
    years = [year] if year is not None else [stated.year - 1, stated.year]
    placed = min(
        (label_period_end(y, term, shift) for y in years), key=lambda d: abs((d - stated).days)
    )
    return placed if abs((placed - stated).days) <= MAX_LABEL_GAP_DAYS else stated


MAX_LABEL_GAP_DAYS = 62


def plausible_end(
    end: date,
    year: int | None,
    term: int | None,
    shifts: Iterable[int],
    published_day: date | None,
) -> bool:
    if published_day is not None and end > published_day:
        return False
    if year is None or term is None:
        return True
    return any(
        abs((end - label_period_end(year, term, s)).days) <= MAX_LABEL_GAP_DAYS for s in shifts
    )


_HEADER = re.compile(r"KAP['’]?a\s+bildirimi|ek\s+s[üu]re\s+verilmesi", re.IGNORECASE)
_RANGE = re.compile(_DATE + r"\s*[-–—]\s*" + _DATE)
_ANY_DATE = re.compile(_DATE)
_YEAR_OF_ACTIVITY = re.compile(r"\b(\d{4})\s+y[ıi]l[ıi]na\s+ait\s+faaliyet\s+rapor", re.IGNORECASE)
_ACTIVITY = re.compile(r"faaliyet\s+rapor", re.IGNORECASE)
# a label beside the period end: "(6 Aylık)", "(2025 9 aylık)", "(Yıllık)"
_LABEL = re.compile(r"\(\s*(?:(\d{4})\s+)?(?:([369])\s*ayl[ıi]k|y[ıi]ll[ıi]k)\s*\)", re.IGNORECASE)
# "- Name A.Ş. (31.12.2026 (dahil) tarihine kadar.)", with KAP's variants: no dash, no opening
# parenthesis, no space before "(dahil)", a single-digit day
_MENTION = re.compile(
    r"^\s*[-–•]?\s*(?P<name>.+?)\s*\(?\s*" + _DATE + r"\s*\(\s*dahil\s*\)\s*tarihine\s+kadar",
    re.IGNORECASE,
)
_TRAILING_PARENS = re.compile(r"\s*\([^()]*\)\s*$")
_DATIVE = re.compile(r"\s*['’]\s*(?:ne|na|ye|ya)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Period:
    """What a notice header says about the periods it extends: the period end dates it names, or (an
    activity report notice) the year whose annual report it is."""

    ends: tuple[date, ...] = ()
    annual_year: int | None = None
    kind: str = FINANCIAL
    # the label written beside a single period end ("(6 Aylık)"): term 1..4, year if given
    term: int | None = None
    label_year: int | None = None


@dataclass(frozen=True)
class Mention:
    name: str  # the company as the notice writes it
    extended_to: date  # the last day of the extension, inclusive ("(dahil)")
    period: Period


@dataclass
class NoticeParse:
    mentions: list[Mention] = field(default_factory=list)
    # lines that look like a company's extension but cannot be read: no header before them (no
    # period), or a header without a readable period
    unreadable: list[str] = field(default_factory=list)


def parse_header(line: str) -> Period | None:
    """The period(s) a notice header extends."""
    kind = ACTIVITY if _ACTIVITY.search(line) else FINANCIAL
    starts = {m.start() for m in _RANGE.finditer(line)}  # a range's first date is a start
    ends = []
    for m in _ANY_DATE.finditer(line):
        if m.start() in starts:
            continue
        found = _date(*m.groups())
        if found is not None and found not in ends:
            ends.append(found)
    label = _LABEL.search(line)
    if ends and label and len(ends) == 1:
        term = int(label.group(2)) // 3 if label.group(2) else ANNUAL
        year = int(label.group(1)) if label.group(1) else None
        return Period(tuple(ends), None, kind, term, year)
    if ends:
        return Period(tuple(ends), None, kind)
    activity_year = _YEAR_OF_ACTIVITY.search(line)
    if activity_year:
        return Period((), int(activity_year.group(1)), ACTIVITY)
    return None


def clean_name(name: str) -> str:
    """The company name of a mention without KAP's leftovers: a trailing parenthesis ("(12 Aylık
    Özel Hesap Dönemi)"), the dative suffix ("A.Ş.' ne"), stray punctuation."""
    name = name.strip().rstrip("(").strip()
    previous = None
    while previous != name:
        previous = name
        name = _TRAILING_PARENS.sub("", name).strip()
        name = _DATIVE.sub("", name).strip()
    return name.strip(" -–,;")


def parse_extension_notice(text: str | None) -> NoticeParse:
    """Every company the notice extends, with its periods and last day. A header line ("... tarihli
    finansal raporların KAP'a bildirimi ile ilgili olarak ek süre verilmesi ...") sets the period
    for the lines below it, until the next header."""
    parsed = NoticeParse()
    period: Period | None = None
    header_seen = False
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        mention = _MENTION.match(line)
        if mention is None and _HEADER.search(line):
            header_seen = True
            period = parse_header(line)
            if period is None:
                parsed.unreadable.append(line)
            continue
        if mention is None:
            continue
        extended_to = _date(mention.group(2), mention.group(3), mention.group(4))
        name = clean_name(mention.group("name"))
        if period is None or extended_to is None or not name:
            parsed.unreadable.append(line if header_seen else f"(no header) {line}")
            continue
        parsed.mentions.append(Mention(name, extended_to, period))
    return parsed


# the notices abbreviate and misspell what KAP's company list writes in full; compared only after
# name_key (case, Turkish letters, punctuation, "ve" already folded)
_WORD_FORMS = {
    "san": "sanayi",
    "sanayii": "sanayi",
    "tic": "ticaret",
    "tas": "turk a s",
}
_PHRASES = (
    ("turk t a s", "t a s"),
    ("anonim sirketi", "a s"),
    ("t a s", "turk a s"),
    ("turk anonim sirketi", "turk a s"),
)


def loose_key(key: str) -> str:
    """A name_key with the notices' abbreviations expanded ("San. ve Tic." for "Sanayi ve Ticaret",
    "ANONİM ŞİRKETİ" for "A.Ş.", "T.A.Ş." for "Türk A.Ş."). Applied to both sides of a
    comparison."""
    words = " ".join(_WORD_FORMS.get(w, w) for w in key.split())
    padded = f" {words} "
    for old, new in _PHRASES:
        padded = padded.replace(f" {old} ", f" {new} ")
    return " ".join(padded.split())
