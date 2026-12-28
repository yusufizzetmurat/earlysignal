"""Public API response models. Field names describe language and data only (SPK: no advice-shaped
fields; the ResponseSanitiser is a backstop, not the design)."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, computed_field

from app.services.explain import type_texts


class CompanySummary(BaseModel):
    ticker: str
    name: str
    sector: str | None
    disclosure_count: int
    latest_disclosure_at: datetime | None


class CompanyList(BaseModel):
    items: list[CompanySummary]
    total: int  # matches before the limit


class CompanyDetail(CompanySummary):
    own_disclosure_count: int
    first_disclosure_at: datetime | None


class AxisScore(BaseModel):
    label: str
    probability: float


class AxisScores(BaseModel):
    scorer_version: str
    sentiment: AxisScore
    confidence: AxisScore
    risk: AxisScore
    forward_guidance: AxisScore


class Drift(BaseModel):
    """How far this own filing is from the closest earlier own filing in its category."""

    score: float  # cosine distance, 0 = says the same thing
    flagged: bool  # unusually far for this company's history
    prior_disclosure_id: uuid.UUID


class DriftDetail(Drift):
    prior_kap_disclosure_index: int
    prior_published_at: datetime
    prior_subject: str | None


class TimelineItem(BaseModel):
    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    category: str
    subject: str | None
    summary: str | None
    filer_name: str
    own_filing: bool
    source_url: str
    scores: AxisScores | None
    drift: Drift | None


class Timeline(BaseModel):
    ticker: str
    scorer_version: str
    items: list[TimelineItem]


class PhraseMatch(BaseModel):
    kind: Literal["risk", "positive", "hedge"]
    phrase: str
    weight: float


class SentenceAttribution(BaseModel):
    index: int
    text: str
    attribution: float  # > 0 toward risk/negative language, < 0 toward positive
    phrases: list[PhraseMatch]


class FlaggedSentence(BaseModel):
    text: str
    risk: float
    hedge: float


class TextChangeOut(BaseModel):
    """This filing against an earlier one of the same KAP subject, sentence by sentence."""

    comparison: Literal["previous", "year_ago"]
    compared_to_id: uuid.UUID
    compared_to_kap_disclosure_index: int
    compared_to_published_at: datetime
    compared_to_label: str | None = None  # "2026/6 aylık konsolide rapor"
    prose_sentences: int
    unchanged: int
    edited: int
    new_count: int
    removed_count: int
    new_share: float
    flagged_new: list[FlaggedSentence]  # new sentences with risk or uncertainty language
    highlights: list[str]  # new substantive sentences, those naming an action first


class DisclosureDetail(TimelineItem):
    kap_class: str | None
    drift: DriftDetail | None
    sentences: list[SentenceAttribution]
    changes: list[TextChangeOut]
    relevance: str  # own | about | listed | routine
    lead: str | None
    explain: str | None
    events: list["EventTagOut"]
    has_text: bool = True  # False: only the listing was imported
    # why a report with its text has no comparison (text_changes.change_note), else None
    change_note: (
        Literal["first", "missing", "waiting", "unread", "superseded", "unidentified", "language"]
        | None
    ) = None
    file: "EventFileRef | None" = None  # the development it is a step of


class EventStepRef(BaseModel):
    disclosure_id: uuid.UUID
    published_at: datetime
    title: str | None  # the filing's own one-line title, else its subject


class EventFileRef(BaseModel):
    file_id: uuid.UUID
    title: str | None  # the first disclosure's own title, in its filer's words
    filer_name: str
    count: int  # disclosures in it
    first_at: datetime
    latest_at: datetime
    position: int
    steps: list[EventStepRef]


class EventFileOut(BaseModel):
    """One development at one company: the disclosures about it, oldest first."""

    file_id: uuid.UUID
    family: str
    family_label: str
    title: str | None  # the first disclosure's own title, verbatim
    filer_name: str  # who wrote that title
    severity: Literal["high", "medium", "recurring"]  # the highest among its disclosures
    first_at: datetime
    latest_at: datetime
    count: int
    notable: int  # disclosures with a high or medium event about the company
    recurring_type: str | None  # recurring notices: one file per type and month
    recurring_label: str | None
    month: str | None  # YYYY-MM, Istanbul time
    previous_file_id: uuid.UUID | None  # the earlier development it continues
    disclosure_ids: list[uuid.UUID]  # oldest first


class EventTagOut(BaseModel):
    type: str
    label: str
    severity: Literal["high", "medium", "recurring"]
    family: str

    @computed_field  # type: ignore[prop-decorator]
    @property
    def meaning(self) -> str | None:
        """What this kind of event is, in one or two sentences."""
        text = type_texts().get(self.type)
        return text.meaning if text else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sentences_own(self) -> list[str] | None:
        """Ways to head a row about the company's own filing; the page picks one by id."""
        text = type_texts().get(self.type)
        return list(text.sentences_own) if text and text.sentences_own else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def sentences_other(self) -> list[str] | None:
        """Ways to head a row about another's filing; {filer} is filled by the page."""
        text = type_texts().get(self.type)
        return list(text.sentences_other) if text else None


class EventFamily(BaseModel):
    key: str
    label: str


class RadarItem(BaseModel):
    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    subject: str | None
    summary: str | None
    filer_name: str
    own_filing: bool
    relevance: str | None  # own | about | listed | routine
    lead: str | None  # the disclosure's own first substantive sentence
    explain: str | None  # what this kind of notice is, in plain terms
    events: list[EventTagOut]
    file_id: uuid.UUID | None = None  # the development it is a step of


class UnusualMonthOut(BaseModel):
    """A recurring event (circuit breakers, insider-trade notices) seen more often in a month than
    at almost every other company that month."""

    type: str
    label: str
    month: str  # YYYY-MM, Istanbul time
    count: int
    market_typical: float  # median among other companies with filings that month
    peer_count: int  # how many other companies the month was judged against

    @computed_field  # type: ignore[prop-decorator]
    @property
    def meaning(self) -> str | None:
        """What this kind of event is, in one or two sentences."""
        text = type_texts().get(self.type)
        return text.meaning if text else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def count_noun(self) -> str | None:
        """What one notice of this type is called in a sentence about its count."""
        text = type_texts().get(self.type)
        return text.count_noun if text else None


class Radar(BaseModel):
    ticker: str
    rules_version: str
    families: list[EventFamily]  # display order
    items: list[RadarItem]
    unusual: list[UnusualMonthOut]
    files: list[EventFileOut] = []  # developments, the latest first


class ChangeItem(BaseModel):
    """One own filing compared with the company's previous filing of the same subject."""

    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    subject: str
    comparison: Literal["previous", "year_ago"]
    label: str | None = None  # what this report is: "2026/6 aylık konsolide rapor"
    compared_to_published_at: datetime
    compared_to_label: str | None = None
    prose_sentences: int
    unchanged: int
    edited: int
    new_count: int
    removed_count: int
    new_share: float
    flagged_count: int
    highlights: list[str]


class PendingReport(BaseModel):
    disclosure_id: uuid.UUID
    published_at: datetime
    subject: str
    label: str | None = None
    note: Literal["first", "missing", "waiting", "unread", "unidentified"]


class ChangeList(BaseModel):
    ticker: str
    items: list[ChangeItem]  # oldest first
    pending: list[PendingReport] = []  # newest first


Relevance = Literal["own", "about", "listed", "routine"]


class DisclosureRow(BaseModel):
    """One disclosure as listed on a company page."""

    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    subject: str | None
    summary: str | None
    filer_name: str
    own_filing: bool
    relevance: Relevance
    lead: str | None
    explain: str | None
    events: list[EventTagOut]
    risk: AxisScore | None  # language: share of risk phrasing in the text
    source_url: str


class DisclosurePage(BaseModel):
    items: list[DisclosureRow]  # newest first
    total: int  # matching the filters
    page: int
    page_size: int
    counts: dict[str, int]  # per relevance, within the date range (for the filter)


class OverviewEvent(BaseModel):
    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime
    summary: str | None
    subject: str | None
    filer_name: str
    own_filing: bool
    labels: list[str]
    families: list[str]
    high: bool
    events: list["EventTagOut"]  # high and medium tags, with their severity
    lead: str | None
    explain: str | None
    file_id: uuid.UUID | None = None  # the development it is a step of


class OverviewFamily(BaseModel):
    """Developments of one family with a notable disclosure in each window."""

    key: str
    label: str
    recent: int  # last 90 days
    before: int  # the 12 months before that


class OverviewReport(BaseModel):
    subject: str
    disclosure_id: uuid.UUID
    published_at: datetime
    new_share: float
    new_count: int
    prose_sentences: int
    flagged_count: int
    previous_new_share: float | None
    compared_to_label: str | None = None
    highlights: list[str]  # new substantive sentences, those naming an action first


class Overview(BaseModel):
    """Facts for a company page's summary. Windows end at the latest visible disclosure."""

    ticker: str
    name: str
    anchor: datetime
    recent_from: datetime
    before_from: datetime
    covered_from: datetime  # later than before_from: the earlier window is partial
    recent_total: int  # distinct filings with a notable event in the last 90 days
    before_total: int  # the same, in the 12 months before
    # developments: files with a notable disclosure in the window; a file counts in each window it
    # has one in, beside the disclosures of that window only
    recent_files: int
    before_files: int
    families: list[OverviewFamily]
    latest_high: OverviewEvent | None
    latest_events: list[OverviewEvent]  # newest first
    main_event: OverviewEvent | None  # what the page leads with; None: nothing notable in 90 days
    list_from: datetime | None  # the earliest visible disclosure (the list reaches back to here)
    text_from: datetime | None  # every visible disclosure from here on has its text; earlier
    # ones have it only if they are reports or carry a notable event
    unusual: list[UnusualMonthOut]
    report: OverviewReport | None
    latest_files: list[EventFileOut] = []  # developments by their latest notable disclosure


class StatusSource(BaseModel):
    """The disclosure a line of the status card comes from."""

    role: Literal["measure", "report", "extension"]
    disclosure_id: uuid.UUID
    kap_disclosure_index: int
    published_at: datetime


class StatusLine(BaseModel):
    key: Literal["measure", "audit", "report", "developments"]
    label: str
    state: str
    text: str  # the line's value, built from fixed wording; "veri yok" when there is none
    sources: list[StatusSource]
    notes: list[str]


class CompanyStatus(BaseModel):
    ticker: str
    as_of: date
    lines: list[StatusLine]
