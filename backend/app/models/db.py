"""ORM models."""

import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 768

CATEGORIES = ("ozel_durum", "financial", "board", "capital", "other")


def _one_of(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    allowed = ", ".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


def _not_blank(column: str, name: str) -> CheckConstraint:
    return CheckConstraint(f"length(btrim({column})) > 0", name=name)


def _label_with_probability(
    label: str, values: tuple[str, ...], table: str
) -> tuple[CheckConstraint, ...]:
    return (
        _one_of(label, values, f"ck_{table}_{label}"),
        CheckConstraint(f"{label}_p BETWEEN 0 AND 1", name=f"ck_{table}_{label}_p_range"),
        CheckConstraint(
            f"({label} IS NULL) = ({label}_p IS NULL)", name=f"ck_{table}_{label}_p_paired"
        ),
    )


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _fk(target: str, *, ondelete: str | None = None, nullable: bool = False) -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete), nullable=nullable, index=True
    )


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = _pk()
    bist_ticker: Mapped[str] = mapped_column(Text, unique=True)
    kap_id: Mapped[str | None] = mapped_column(Text, unique=True)  # KAP mkkMemberOid
    name_tr: Mapped[str] = mapped_column(Text)
    sector: Mapped[str | None] = mapped_column(Text)
    # every share code of the company
    kap_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    created_at: Mapped[datetime] = _created_at()


class Disclosure(Base):
    __tablename__ = "disclosures"

    id: Mapped[uuid.UUID] = _pk()
    company_id: Mapped[uuid.UUID | None] = _fk("companies.id", nullable=True)  # filer
    kap_disclosure_index: Mapped[int] = mapped_column(BigInteger, unique=True)  # public id
    filer_name: Mapped[str] = mapped_column(Text)
    filer_code: Mapped[str | None] = mapped_column(Text)
    kap_class: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)  # ozel_durum | financial | board | capital | other
    subject: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    raw_text: Mapped[str | None] = mapped_column(Text)  # body HTML as delivered by KAP
    parsed_text: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    ingested_at: Mapped[datetime] = _created_at()
    related_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    # the period a report covers, and KAP's flag for a filing made after its deadline
    report_year: Mapped[int | None] = mapped_column(Integer)
    report_term: Mapped[str | None] = mapped_column(Text)
    is_late: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # the day a report's period ends; NULL for anything else
    report_period_end: Mapped[date | None] = mapped_column(Date)
    # the union of the event types on its companies' pages (event_rules/events.yaml)
    event_types: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    events_version: Mapped[str | None] = mapped_column(Text)
    # the first substantive sentence, and what this kind of notice is
    lead: Mapped[str | None] = mapped_column(Text)
    explain: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        _one_of("category", CATEGORIES, "ck_disclosures_category"),
        CheckConstraint("kap_disclosure_index > 0", name="ck_disclosures_index_positive"),
        Index("ix_disclosures_event_types", "event_types", postgresql_using="gin"),
        Index(
            "ix_disclosures_financial_period_end",
            "report_period_end",
            postgresql_where=text("subject = 'Finansal Rapor'"),
        ),
    )

    @property
    def source_url(self) -> str:
        return f"https://www.kap.org.tr/tr/Bildirim/{self.kap_disclosure_index}"


ATTACHMENT_STATUSES = ("extracted", "empty", "skipped", "failed")


class DisclosureAttachment(Base):
    """A file attached to a disclosure. ``empty`` is a PDF without a text layer; ``skipped`` is not
    a PDF or too large."""

    __tablename__ = "disclosure_attachments"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    file_name: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("disclosure_id", "position"),
        _one_of("status", ATTACHMENT_STATUSES, "ck_disclosure_attachments_status"),
    )


class DailyPrice(Base):
    """End-of-day prices of a share or an index (XU100)."""

    __tablename__ = "daily_prices"

    ticker: Mapped[str] = mapped_column(Text, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float | None] = mapped_column(Float)
    # adjusted for dividends too; ``close`` is adjusted for splits only
    adj_close: Mapped[float | None] = mapped_column(Float)


REPORT_KINDS = ("financial", "activity")  # report_extensions.report_kind


class ReportExtension(Base):
    """Extra time SPK granted a company for a report, as one notice states it. The latest notice for
    a period holds; ``extended_to`` is inclusive."""

    __tablename__ = "report_extensions"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("disclosures.id", ondelete="CASCADE")
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE")
    )
    period_end: Mapped[date] = mapped_column(Date)
    report_kind: Mapped[str] = mapped_column(Text)
    extended_to: Mapped[date] = mapped_column(Date)
    name_in_notice: Mapped[str] = mapped_column(Text)  # the company as the notice writes it
    parser_version: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        _one_of("report_kind", REPORT_KINDS, "ck_report_extensions_report_kind"),
        _not_blank("name_in_notice", "ck_report_extensions_name_in_notice"),
        _not_blank("parser_version", "ck_report_extensions_parser_version"),
        UniqueConstraint(
            "disclosure_id",
            "company_id",
            "period_end",
            "report_kind",
            name="uq_report_extensions_notice_company_period",
        ),
        Index("ix_report_extensions_company_period", "company_id", "period_end"),
        Index("ix_report_extensions_period_end", "period_end"),
    )


class TextChange(Base):
    """A report compared with the previous one, or with the one a year earlier. ``compared_to`` is
    NULL when there is no earlier report of that kind."""

    __tablename__ = "text_changes"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    compared_to: Mapped[uuid.UUID | None] = _fk("disclosures.id", ondelete="CASCADE", nullable=True)
    comparison: Mapped[str] = mapped_column(Text)
    method_version: Mapped[str] = mapped_column(Text)
    prose_sentences: Mapped[int] = mapped_column(Integer)
    unchanged: Mapped[int] = mapped_column(Integer)
    edited: Mapped[int] = mapped_column(Integer)
    new_count: Mapped[int] = mapped_column(Integer)
    removed_count: Mapped[int] = mapped_column(Integer)
    new_share: Mapped[float] = mapped_column(Float)
    removed_share: Mapped[float] = mapped_column(Float)
    # new sentences with risk or uncertainty language: [{"text", "risk", "hedge"}]
    flagged_new: Mapped[list[dict[str, object]]] = mapped_column(JSONB)
    flagged_count: Mapped[int] = mapped_column(Integer)
    highlights: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))
    computed_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        UniqueConstraint("disclosure_id", "comparison", "method_version"),
        _one_of("comparison", ("previous", "year_ago"), "ck_text_changes_comparison"),
    )


class DisclosureCompany(Base):
    __tablename__ = "disclosure_companies"

    disclosure_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("disclosures.id", ondelete="CASCADE"), primary_key=True
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )

    # own | about | listed | routine; NULL until assigned
    relevance: Mapped[str | None] = mapped_column(Text)
    # a share deal is an acquisition for the buyer and a control change for the target
    event_types: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    event_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("event_files.id", ondelete="SET NULL")
    )
    files_version: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_disclosure_companies_company_id", "company_id"),
        Index("ix_disclosure_companies_company_file", "company_id", "event_file_id"),
        Index("ix_disclosure_companies_event_types", "event_types", postgresql_using="gin"),
        Index("ix_disclosure_companies_company_relevance", "company_id", "relevance"),
        _one_of(
            "relevance", ("own", "about", "listed", "routine"), "ck_disclosure_companies_relevance"
        ),
    )


class EventFile(Base):
    """One development at one company: the disclosures about it link here. Counts, dates and
    severity are not stored, since they depend on the day the archive is read at."""

    __tablename__ = "event_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    company_id: Mapped[uuid.UUID] = _fk("companies.id", ondelete="CASCADE")
    anchor_disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    family: Mapped[str] = mapped_column(Text)
    recurring_type: Mapped[str | None] = mapped_column(Text)  # recurring notices, by month
    month: Mapped[str | None] = mapped_column(Text)  # YYYY-MM, Istanbul
    previous_file_id: Mapped[uuid.UUID | None] = _fk(
        "event_files.id", ondelete="SET NULL", nullable=True
    )
    files_version: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        UniqueConstraint(
            "company_id", "anchor_disclosure_id", name="uq_event_files_company_anchor"
        ),
        CheckConstraint(
            "(recurring_type IS NULL) = (month IS NULL)", name="ck_event_files_recurring_month"
        ),
    )


class Score(Base):
    __tablename__ = "scores"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    scorer_version: Mapped[str] = mapped_column(Text)
    sentiment: Mapped[str | None] = mapped_column(Text)  # positive | neutral | negative
    sentiment_p: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[str | None] = mapped_column(Text)  # high | medium | low
    confidence_p: Mapped[float | None] = mapped_column(Float)
    risk: Mapped[str | None] = mapped_column(Text)  # high | medium | low
    risk_p: Mapped[float | None] = mapped_column(Float)
    forward_guidance: Mapped[str | None] = mapped_column(Text)  # quantified | vague | absent
    forward_guidance_p: Mapped[float | None] = mapped_column(Float)
    scored_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        UniqueConstraint("disclosure_id", "scorer_version"),
        _not_blank("scorer_version", "ck_scores_scorer_version"),
        *_label_with_probability("sentiment", ("positive", "neutral", "negative"), "scores"),
        *_label_with_probability("confidence", ("high", "medium", "low"), "scores"),
        *_label_with_probability("risk", ("high", "medium", "low"), "scores"),
        *_label_with_probability("forward_guidance", ("quantified", "vague", "absent"), "scores"),
    )


class SentenceScore(Base):
    __tablename__ = "sentence_scores"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    scorer_version: Mapped[str] = mapped_column(Text)
    sentence_index: Mapped[int] = mapped_column(Integer)
    sentence_text: Mapped[str] = mapped_column(Text)
    attribution_score: Mapped[float] = mapped_column(Float)

    __table_args__ = (
        UniqueConstraint("disclosure_id", "scorer_version", "sentence_index"),
        ForeignKeyConstraint(
            ["disclosure_id", "scorer_version"],
            ["scores.disclosure_id", "scores.scorer_version"],
            ondelete="CASCADE",
            name="fk_sentence_scores_score",
        ),
        CheckConstraint("sentence_index >= 0", name="ck_sentence_scores_index"),
        _not_blank("sentence_text", "ck_sentence_scores_text"),
    )


class Embedding(Base):
    __tablename__ = "embeddings"

    id: Mapped[uuid.UUID] = _pk()
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    model_version: Mapped[str] = mapped_column(Text)
    vector: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))

    __table_args__ = (
        UniqueConstraint("disclosure_id", "model_version"),
        _not_blank("model_version", "ck_embeddings_model_version"),
        Index(
            "ix_embeddings_vector_hnsw",
            "vector",
            postgresql_using="hnsw",
            postgresql_ops={"vector": "vector_cosine_ops"},
        ),
    )


class DriftEvent(Base):
    __tablename__ = "drift_events"

    id: Mapped[uuid.UUID] = _pk()
    company_id: Mapped[uuid.UUID] = _fk("companies.id", ondelete="CASCADE")
    category: Mapped[str] = mapped_column(Text)
    disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    prior_disclosure_id: Mapped[uuid.UUID] = _fk("disclosures.id", ondelete="CASCADE")
    model_version: Mapped[str] = mapped_column(Text)  # embedding model the distance came from
    drift_score: Mapped[float] = mapped_column(Float)  # cosine distance
    flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()

    __table_args__ = (
        UniqueConstraint(
            "disclosure_id", "model_version", name="uq_drift_events_disclosure_model"
        ),  # one prior per filing and model
        _one_of("category", CATEGORIES, "ck_drift_events_category"),
        CheckConstraint("disclosure_id <> prior_disclosure_id", name="ck_drift_events_distinct"),
        CheckConstraint("drift_score BETWEEN 0 AND 2", name="ck_drift_events_score_range"),
        _not_blank("model_version", "ck_drift_events_model_version"),
    )
