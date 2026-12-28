"""Initial schema."""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "companies",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("bist_ticker", sa.Text(), nullable=False),
        sa.Column("kap_id", sa.Text(), nullable=True),
        sa.Column("name_tr", sa.Text(), nullable=False),
        sa.Column("sector", sa.Text(), nullable=True),
        sa.Column(
            "kap_codes", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bist_ticker"),
        sa.UniqueConstraint("kap_id"),
    )
    op.create_table(
        "daily_prices",
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=True),
        sa.Column("adj_close", sa.Float(), nullable=True),
        sa.PrimaryKeyConstraint("ticker", "day"),
    )
    op.create_table(
        "disclosures",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("kap_disclosure_index", sa.BigInteger(), nullable=False),
        sa.Column("filer_name", sa.Text(), nullable=False),
        sa.Column("filer_code", sa.Text(), nullable=True),
        sa.Column("kap_class", sa.Text(), nullable=True),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("parsed_text", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "ingested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "related_codes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("report_year", sa.Integer(), nullable=True),
        sa.Column("report_term", sa.Text(), nullable=True),
        sa.Column("is_late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("report_period_end", sa.Date(), nullable=True),
        sa.Column(
            "event_types",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("events_version", sa.Text(), nullable=True),
        sa.Column("lead", sa.Text(), nullable=True),
        sa.Column("explain", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "category IN ('ozel_durum', 'financial', 'board', 'capital', 'other')",
            name="ck_disclosures_category",
        ),
        sa.CheckConstraint("kap_disclosure_index > 0", name="ck_disclosures_index_positive"),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kap_disclosure_index"),
    )
    op.create_index(op.f("ix_disclosures_company_id"), "disclosures", ["company_id"], unique=False)
    op.create_index(
        "ix_disclosures_event_types",
        "disclosures",
        ["event_types"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_disclosures_financial_period_end",
        "disclosures",
        ["report_period_end"],
        unique=False,
        postgresql_where=sa.text("subject = 'Finansal Rapor'"),
    )
    op.create_index(
        op.f("ix_disclosures_published_at"), "disclosures", ["published_at"], unique=False
    )
    op.create_table(
        "disclosure_attachments",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('extracted', 'empty', 'skipped', 'failed')",
            name="ck_disclosure_attachments_status",
        ),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("disclosure_id", "position"),
    )
    op.create_index(
        op.f("ix_disclosure_attachments_disclosure_id"),
        "disclosure_attachments",
        ["disclosure_id"],
        unique=False,
    )
    op.create_table(
        "drift_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("prior_disclosure_id", sa.UUID(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("drift_score", sa.Float(), nullable=False),
        sa.Column("flagged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "category IN ('ozel_durum', 'financial', 'board', 'capital', 'other')",
            name="ck_drift_events_category",
        ),
        sa.CheckConstraint("disclosure_id <> prior_disclosure_id", name="ck_drift_events_distinct"),
        sa.CheckConstraint("drift_score BETWEEN 0 AND 2", name="ck_drift_events_score_range"),
        sa.CheckConstraint(
            "length(btrim(model_version)) > 0", name="ck_drift_events_model_version"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["prior_disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "disclosure_id", "model_version", name="uq_drift_events_disclosure_model"
        ),
    )
    op.create_index(
        op.f("ix_drift_events_company_id"), "drift_events", ["company_id"], unique=False
    )
    op.create_index(
        op.f("ix_drift_events_disclosure_id"), "drift_events", ["disclosure_id"], unique=False
    )
    op.create_index(
        op.f("ix_drift_events_prior_disclosure_id"),
        "drift_events",
        ["prior_disclosure_id"],
        unique=False,
    )
    op.create_table(
        "embeddings",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("vector", pgvector.sqlalchemy.vector.VECTOR(dim=768), nullable=False),
        sa.CheckConstraint("length(btrim(model_version)) > 0", name="ck_embeddings_model_version"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("disclosure_id", "model_version"),
    )
    op.create_index(
        op.f("ix_embeddings_disclosure_id"), "embeddings", ["disclosure_id"], unique=False
    )
    op.create_index(
        "ix_embeddings_vector_hnsw",
        "embeddings",
        ["vector"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"vector": "vector_cosine_ops"},
    )
    op.create_table(
        "event_files",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("anchor_disclosure_id", sa.UUID(), nullable=False),
        sa.Column("family", sa.Text(), nullable=False),
        sa.Column("recurring_type", sa.Text(), nullable=True),
        sa.Column("month", sa.Text(), nullable=True),
        sa.Column("previous_file_id", sa.UUID(), nullable=True),
        sa.Column("files_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(recurring_type IS NULL) = (month IS NULL)", name="ck_event_files_recurring_month"
        ),
        sa.ForeignKeyConstraint(["anchor_disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["previous_file_id"], ["event_files.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id", "anchor_disclosure_id", name="uq_event_files_company_anchor"
        ),
    )
    op.create_index(
        op.f("ix_event_files_anchor_disclosure_id"),
        "event_files",
        ["anchor_disclosure_id"],
        unique=False,
    )
    op.create_index(op.f("ix_event_files_company_id"), "event_files", ["company_id"], unique=False)
    op.create_index(
        op.f("ix_event_files_previous_file_id"), "event_files", ["previous_file_id"], unique=False
    )
    op.create_table(
        "report_extensions",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("report_kind", sa.Text(), nullable=False),
        sa.Column("extended_to", sa.Date(), nullable=False),
        sa.Column("name_in_notice", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "report_kind IN ('financial', 'activity')", name="ck_report_extensions_report_kind"
        ),
        sa.CheckConstraint(
            "length(btrim(name_in_notice)) > 0", name="ck_report_extensions_name_in_notice"
        ),
        sa.CheckConstraint(
            "length(btrim(parser_version)) > 0", name="ck_report_extensions_parser_version"
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "disclosure_id",
            "company_id",
            "period_end",
            "report_kind",
            name="uq_report_extensions_notice_company_period",
        ),
    )
    op.create_index(
        "ix_report_extensions_company_period",
        "report_extensions",
        ["company_id", "period_end"],
        unique=False,
    )
    op.create_index(
        "ix_report_extensions_period_end", "report_extensions", ["period_end"], unique=False
    )
    op.create_table(
        "scores",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("scorer_version", sa.Text(), nullable=False),
        sa.Column("sentiment", sa.Text(), nullable=True),
        sa.Column("sentiment_p", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Text(), nullable=True),
        sa.Column("confidence_p", sa.Float(), nullable=True),
        sa.Column("risk", sa.Text(), nullable=True),
        sa.Column("risk_p", sa.Float(), nullable=True),
        sa.Column("forward_guidance", sa.Text(), nullable=True),
        sa.Column("forward_guidance_p", sa.Float(), nullable=True),
        sa.Column(
            "scored_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("confidence IN ('high', 'medium', 'low')", name="ck_scores_confidence"),
        sa.CheckConstraint(
            "forward_guidance IN ('quantified', 'vague', 'absent')",
            name="ck_scores_forward_guidance",
        ),
        sa.CheckConstraint("risk IN ('high', 'medium', 'low')", name="ck_scores_risk"),
        sa.CheckConstraint(
            "sentiment IN ('positive', 'neutral', 'negative')", name="ck_scores_sentiment"
        ),
        sa.CheckConstraint(
            "(confidence IS NULL) = (confidence_p IS NULL)", name="ck_scores_confidence_p_paired"
        ),
        sa.CheckConstraint(
            "(forward_guidance IS NULL) = (forward_guidance_p IS NULL)",
            name="ck_scores_forward_guidance_p_paired",
        ),
        sa.CheckConstraint("(risk IS NULL) = (risk_p IS NULL)", name="ck_scores_risk_p_paired"),
        sa.CheckConstraint(
            "(sentiment IS NULL) = (sentiment_p IS NULL)", name="ck_scores_sentiment_p_paired"
        ),
        sa.CheckConstraint("confidence_p BETWEEN 0 AND 1", name="ck_scores_confidence_p_range"),
        sa.CheckConstraint(
            "forward_guidance_p BETWEEN 0 AND 1", name="ck_scores_forward_guidance_p_range"
        ),
        sa.CheckConstraint("length(btrim(scorer_version)) > 0", name="ck_scores_scorer_version"),
        sa.CheckConstraint("risk_p BETWEEN 0 AND 1", name="ck_scores_risk_p_range"),
        sa.CheckConstraint("sentiment_p BETWEEN 0 AND 1", name="ck_scores_sentiment_p_range"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("disclosure_id", "scorer_version"),
    )
    op.create_index(op.f("ix_scores_disclosure_id"), "scores", ["disclosure_id"], unique=False)
    op.create_table(
        "text_changes",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("compared_to", sa.UUID(), nullable=True),
        sa.Column("comparison", sa.Text(), nullable=False),
        sa.Column("method_version", sa.Text(), nullable=False),
        sa.Column("prose_sentences", sa.Integer(), nullable=False),
        sa.Column("unchanged", sa.Integer(), nullable=False),
        sa.Column("edited", sa.Integer(), nullable=False),
        sa.Column("new_count", sa.Integer(), nullable=False),
        sa.Column("removed_count", sa.Integer(), nullable=False),
        sa.Column("new_share", sa.Float(), nullable=False),
        sa.Column("removed_share", sa.Float(), nullable=False),
        sa.Column("flagged_new", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("flagged_count", sa.Integer(), nullable=False),
        sa.Column(
            "highlights",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column(
            "computed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "comparison IN ('previous', 'year_ago')", name="ck_text_changes_comparison"
        ),
        sa.ForeignKeyConstraint(["compared_to"], ["disclosures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("disclosure_id", "comparison", "method_version"),
    )
    op.create_index(
        op.f("ix_text_changes_compared_to"), "text_changes", ["compared_to"], unique=False
    )
    op.create_index(
        op.f("ix_text_changes_disclosure_id"), "text_changes", ["disclosure_id"], unique=False
    )
    op.create_table(
        "disclosure_companies",
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("company_id", sa.UUID(), nullable=False),
        sa.Column("relevance", sa.Text(), nullable=True),
        sa.Column(
            "event_types",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("event_file_id", sa.UUID(), nullable=True),
        sa.Column("files_version", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "relevance IN ('own', 'about', 'listed', 'routine')",
            name="ck_disclosure_companies_relevance",
        ),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["event_file_id"], ["event_files.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("disclosure_id", "company_id"),
    )
    op.create_index(
        "ix_disclosure_companies_company_file",
        "disclosure_companies",
        ["company_id", "event_file_id"],
        unique=False,
    )
    op.create_index(
        "ix_disclosure_companies_company_id", "disclosure_companies", ["company_id"], unique=False
    )
    op.create_index(
        "ix_disclosure_companies_company_relevance",
        "disclosure_companies",
        ["company_id", "relevance"],
        unique=False,
    )
    op.create_index(
        "ix_disclosure_companies_event_types",
        "disclosure_companies",
        ["event_types"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "sentence_scores",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("disclosure_id", sa.UUID(), nullable=False),
        sa.Column("scorer_version", sa.Text(), nullable=False),
        sa.Column("sentence_index", sa.Integer(), nullable=False),
        sa.Column("sentence_text", sa.Text(), nullable=False),
        sa.Column("attribution_score", sa.Float(), nullable=False),
        sa.CheckConstraint("length(btrim(sentence_text)) > 0", name="ck_sentence_scores_text"),
        sa.CheckConstraint("sentence_index >= 0", name="ck_sentence_scores_index"),
        sa.ForeignKeyConstraint(
            ["disclosure_id", "scorer_version"],
            ["scores.disclosure_id", "scores.scorer_version"],
            name="fk_sentence_scores_score",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosures.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("disclosure_id", "scorer_version", "sentence_index"),
    )
    op.create_index(
        op.f("ix_sentence_scores_disclosure_id"), "sentence_scores", ["disclosure_id"], unique=False
    )


def downgrade() -> None:
    op.drop_table("sentence_scores")
    op.drop_table("disclosure_companies")
    op.drop_table("text_changes")
    op.drop_table("scores")
    op.drop_table("report_extensions")
    op.drop_table("event_files")
    op.drop_table("embeddings")
    op.drop_table("drift_events")
    op.drop_table("disclosure_attachments")
    op.drop_table("disclosures")
    op.drop_table("daily_prices")
    op.drop_table("companies")
