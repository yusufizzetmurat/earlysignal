"""What a financial or activity report is: its reporting entity, its kind and its period."""

from __future__ import annotations

import re
from dataclasses import dataclass

# the order of a term within its year
TERMS = {"3 aylık": 1, "6 aylık": 2, "9 aylık": 3, "yıllık": 4}
TERM_LABEL = {1: "3 aylık", 2: "6 aylık", 3: "9 aylık", 4: "yıllık"}
ANNUAL = 4

CONSOLIDATED = "konsolide"
SOLO = "solo"
ENTITY_LABEL = {CONSOLIDATED: "konsolide", SOLO: "konsolide olmayan"}

FINANCIAL = "finansal"
ACTIVITY_ANNUAL = "faaliyet_yillik"
ACTIVITY_INTERIM = "faaliyet_ara"

# the subjects that are reports; a "Faaliyet Raporu Sorumluluk Beyanı", a "Finansal Rapor Ek Süre
# ... SPK Değerlendirmesi" or a "Finansal Rapor Bildirimi" is a statement about one
FINANCIAL_SUBJECT = "finansal rapor"
ACTIVITY_SUBJECTS = {
    "faaliyet raporu (konsolide)": CONSOLIDATED,
    "faaliyet raporu (konsolide olmayan)": SOLO,
}
REPORT_SUBJECT_NAMES = (
    "Finansal Rapor",
    "Faaliyet Raporu (Konsolide)",
    "Faaliyet Raporu (Konsolide Olmayan)",
)

# the form KAP shows above a financial report: "Finansal Tablo Niteliği: Konsolide"
_FORM_FIELD = re.compile(
    r"finansal\s+tablo\s+niteli[ğg]i(?:\s|<[^>]*>|&nbsp;|&#160;|:)*(konsolide\s+olmayan|konsolide)",
    re.IGNORECASE,
)
_SOLO_NAME = re.compile(r"\b(solo|konsolide\s*olmayan|bireysel)\b", re.IGNORECASE)
_CONSOLIDATED_NAME = re.compile(r"konsolide(?!\s*olmayan)|consolidated", re.IGNORECASE)


@dataclass(frozen=True)
class ReportIdentity:
    kind: str
    entity: str
    year: int
    term: int  # 1..4

    @property
    def period(self) -> tuple[int, int]:
        return self.year, self.term

    @property
    def label(self) -> str:
        """ "2026/6 aylık konsolide rapor", "2025 yıllık konsolide olmayan faaliyet raporu"."""
        name = "faaliyet raporu" if self.kind != FINANCIAL else "rapor"
        return f"{period_label(self.year, self.term)} {ENTITY_LABEL[self.entity]} {name}"


def term_order(term: str | None) -> int | None:
    return TERMS.get((term or "").strip().lower())


def period_label(year: int, term: int) -> str:
    return f"{year} yıllık" if term == ANNUAL else f"{year}/{TERM_LABEL[term]}"


def is_report_subject(subject: str | None) -> bool:
    return (subject or "").strip().lower() in (
        FINANCIAL_SUBJECT,
        *ACTIVITY_SUBJECTS,
    )


def report_kind(subject: str | None, term: int) -> str | None:
    name = (subject or "").strip().lower()
    if name == FINANCIAL_SUBJECT:
        return FINANCIAL
    if name in ACTIVITY_SUBJECTS:
        return ACTIVITY_ANNUAL if term == ANNUAL else ACTIVITY_INTERIM
    return None


def entity_from_text(subject: str | None, body: str | None, file_names: list[str]) -> str | None:
    """Konsolide or solo, from the subject (activity reports), else the form field of the body, else
    the attachments' file names. None when none of them says."""
    named = ACTIVITY_SUBJECTS.get((subject or "").strip().lower())
    if named:
        return named
    found = _FORM_FIELD.search(body or "")
    if found:
        return SOLO if "olmayan" in found.group(1).lower() else CONSOLIDATED
    names = " | ".join(file_names)
    solo, consolidated = _SOLO_NAME.search(names), _CONSOLIDATED_NAME.search(names)
    if solo and not consolidated:
        return SOLO
    if consolidated and not solo:
        return CONSOLIDATED
    return None


def identity_of(
    subject: str | None,
    year: int | None,
    term: str | None,
    body: str | None,
    file_names: list[str],
) -> ReportIdentity | None:
    order = term_order(term)
    if year is None or order is None:
        return None
    kind = report_kind(subject, order)
    entity = entity_from_text(subject, body, file_names)
    if kind is None or entity is None:
        return None
    return ReportIdentity(kind, entity, year, order)


def previous_period(identity: ReportIdentity) -> tuple[int, int]:
    """The period before this one, for the same kind. A financial report follows the previous term,
    the first term the year's annual report. An annual activity report is compared with annual ones
    only, an interim one with interim ones only: its Q1 follows the 9-month report of the year
    before."""
    year, term = identity.period
    if identity.kind == ACTIVITY_ANNUAL:
        return year - 1, ANNUAL
    if term > 1:
        return year, term - 1
    return year - 1, 3 if identity.kind == ACTIVITY_INTERIM else ANNUAL


def year_ago_period(identity: ReportIdentity) -> tuple[int, int]:
    return identity.year - 1, identity.term
