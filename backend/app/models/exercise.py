import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class ExerciseType(Base):
    __tablename__ = "exercise_types"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name_vi: Mapped[str] = mapped_column(String(150), nullable=False)
    name_en: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="light_aerobic")
    difficulty: Mapped[str] = mapped_column(String(30), nullable=False, default="beginner")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    instructions: Mapped[List[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    camera_guidance: Mapped[str] = mapped_column(Text, nullable=False)
    safety_notes: Mapped[List[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    target_reps_default: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    estimated_kcal_per_min: Mapped[float] = mapped_column(Float, nullable=False, default=3.5)
    angle_config: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    sessions: Mapped[List["ExerciseSession"]] = relationship(
        "ExerciseSession", back_populates="exercise_type"
    )


class ExerciseSession(Base):
    __tablename__ = "exercise_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    exercise_type_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exercise_types.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    input_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="webcam")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rep_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_rep_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    posture_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    low_visibility_ratio: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stopped_reason: Mapped[str] = mapped_column(
        String(50), nullable=False, default="completed"
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    user: Mapped["User"] = relationship("User", back_populates="exercise_sessions")
    exercise_type: Mapped["ExerciseType"] = relationship(
        "ExerciseType", back_populates="sessions"
    )
    feedback_events: Mapped[List["ExerciseFeedback"]] = relationship(
        "ExerciseFeedback",
        back_populates="session",
        cascade="all, delete-orphan",
    )


class ExerciseFeedback(Base):
    __tablename__ = "exercise_feedback"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("exercise_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    error_code: Mapped[str] = mapped_column(String(60), nullable=False)
    message_vi: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="warning")
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_seen_sec: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )

    session: Mapped["ExerciseSession"] = relationship(
        "ExerciseSession", back_populates="feedback_events"
    )
