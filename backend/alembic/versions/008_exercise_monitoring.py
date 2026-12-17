"""create exercise_types, exercise_sessions, and exercise_feedback tables

Revision ID: 008_exercise_monitoring
Revises: 007_recommendation_explanations
Create Date: 2026-12-14 20:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "008_exercise_monitoring"
down_revision: Union[str, None] = "007_recommendation_explanations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. exercise_types
    op.create_table(
        "exercise_types",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("name_vi", sa.String(length=150), nullable=False),
        sa.Column("name_en", sa.String(length=150), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False, server_default=sa.text("'light_aerobic'")),
        sa.Column("difficulty", sa.String(length=30), nullable=False, server_default=sa.text("'beginner'")),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "instructions",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("camera_guidance", sa.Text(), nullable=False),
        sa.Column(
            "safety_notes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("target_reps_default", sa.Integer(), nullable=False, server_default=sa.text("10")),
        sa.Column("estimated_kcal_per_min", sa.Float(), nullable=False, server_default=sa.text("3.5")),
        sa.Column(
            "angle_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("ix_exercise_types_code", "exercise_types", ["code"], unique=True)

    # 2. exercise_sessions
    op.create_table(
        "exercise_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "exercise_type_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exercise_types.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("input_mode", sa.String(length=20), nullable=False, server_default=sa.text("'webcam'")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_sec", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("rep_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("valid_rep_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("posture_score", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("low_visibility_ratio", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("stopped_reason", sa.String(length=50), nullable=False, server_default=sa.text("'completed'")),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("ix_exercise_sessions_user_id", "exercise_sessions", ["user_id"])
    op.create_index("ix_exercise_sessions_exercise_type_id", "exercise_sessions", ["exercise_type_id"])

    # 3. exercise_feedback
    op.create_table(
        "exercise_feedback",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=60), nullable=False),
        sa.Column("message_vi", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False, server_default=sa.text("'warning'")),
        sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("first_seen_sec", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index("ix_exercise_feedback_session_id", "exercise_feedback", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_exercise_feedback_session_id", table_name="exercise_feedback")
    op.drop_table("exercise_feedback")
    op.drop_index("ix_exercise_sessions_exercise_type_id", table_name="exercise_sessions")
    op.drop_index("ix_exercise_sessions_user_id", table_name="exercise_sessions")
    op.drop_table("exercise_sessions")
    op.drop_index("ix_exercise_types_code", table_name="exercise_types")
    op.drop_table("exercise_types")
