"""create recommendation_explanations and recommendation_citations tables

Revision ID: 007_recommendation_explanations
Revises: 006_meal_logs_and_weight
Create Date: 2026-11-28 18:42:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "007_recommendation_explanations"
down_revision: Union[str, None] = "006_meal_logs_and_weight"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. recommendation_explanations
    op.create_table(
        "recommendation_explanations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("meal_recommendations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "reasoning",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "generated_by",
            sa.String(length=50),
            nullable=False,
            server_default="nutrition_engine",
        ),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.UniqueConstraint(
            "recommendation_id", name="uq_recommendation_explanations_rec_id"
        ),
    )
    op.create_index(
        "ix_recommendation_explanations_recommendation_id",
        "recommendation_explanations",
        ["recommendation_id"],
    )

    # 2. recommendation_citations
    op.create_table(
        "recommendation_citations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "explanation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("recommendation_explanations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("citation_id", sa.String(length=50), nullable=False),
        sa.Column("source_id", sa.String(length=50), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("publisher", sa.String(length=200), nullable=True),
        sa.Column("published_year", sa.Integer(), nullable=True),
        sa.Column("source_url", sa.String(length=500), nullable=True),
    )
    op.create_index(
        "ix_recommendation_citations_explanation_id",
        "recommendation_citations",
        ["explanation_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recommendation_citations_explanation_id",
        table_name="recommendation_citations",
    )
    op.drop_table("recommendation_citations")

    op.drop_index(
        "ix_recommendation_explanations_recommendation_id",
        table_name="recommendation_explanations",
    )
    op.drop_table("recommendation_explanations")
