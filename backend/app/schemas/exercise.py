import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

InputModeType = Literal["webcam", "video_upload"]
StoppedReasonType = Literal["completed", "user_stopped", "emergency_safety_stop"]
FeedbackSeverityType = Literal["info", "warning", "critical"]


class ExerciseTypeResponse(BaseModel):
    id: uuid.UUID
    code: str
    name_vi: str
    name_en: str
    category: str
    difficulty: str
    description: str
    instructions: List[str]
    camera_guidance: str
    safety_notes: List[str]
    target_reps_default: int
    estimated_kcal_per_min: float
    angle_config: Dict[str, Any]
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class ExerciseSafetyAlertItem(BaseModel):
    code: str
    level: Literal["info", "warning", "critical"]
    title: str
    detail: str
    source_ref: str


class ExerciseSafetyCheckResponse(BaseModel):
    can_proceed_light_exercise: bool
    pre_exercise_checklist: List[str]
    emergency_stop_signs: List[str]
    hypoglycemia_guidance: str
    profile_alerts: List[ExerciseSafetyAlertItem]
    clinical_disclaimer: str


class ExerciseFeedbackCreate(BaseModel):
    error_code: str = Field(..., min_length=1, max_length=60)
    message_vi: str = Field(..., min_length=1, max_length=500)
    severity: FeedbackSeverityType = "warning"
    occurrence_count: int = Field(default=1, ge=1, le=10000)
    first_seen_sec: Optional[float] = Field(default=None, ge=0.0)


class ExerciseFeedbackResponse(BaseModel):
    id: uuid.UUID
    error_code: str
    message_vi: str
    severity: str
    occurrence_count: int
    first_seen_sec: Optional[float] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ExerciseSessionCreate(BaseModel):
    exercise_type_id: Optional[uuid.UUID] = None
    exercise_code: Optional[str] = Field(default=None, max_length=50)
    input_mode: InputModeType = "webcam"
    started_at: datetime
    ended_at: datetime
    duration_sec: int = Field(..., ge=0, le=14400)
    rep_count: int = Field(..., ge=0, le=5000)
    valid_rep_count: int = Field(..., ge=0, le=5000)
    posture_score: float = Field(..., ge=0.0, le=100.0)
    low_visibility_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    stopped_reason: StoppedReasonType = "completed"
    notes: Optional[str] = Field(default=None, max_length=1000)
    feedback_events: List[ExerciseFeedbackCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_session_consistency(self) -> "ExerciseSessionCreate":
        if self.exercise_type_id is None and not (self.exercise_code and self.exercise_code.strip()):
            raise ValueError("Phải cung cấp exercise_type_id hoặc exercise_code.")
        if self.ended_at < self.started_at:
            raise ValueError("ended_at không được nhỏ hơn started_at.")
        if self.valid_rep_count > self.rep_count:
            raise ValueError("valid_rep_count không được lớn hơn rep_count.")
        return self


class ExerciseSessionResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    exercise_type_id: uuid.UUID
    exercise_code: str
    exercise_name_vi: str
    input_mode: str
    started_at: datetime
    ended_at: datetime
    duration_sec: int
    rep_count: int
    valid_rep_count: int
    posture_score: float
    low_visibility_ratio: float
    stopped_reason: str
    notes: Optional[str] = None
    feedback_events: List[ExerciseFeedbackResponse] = Field(default_factory=list)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ExerciseSessionListResponse(BaseModel):
    items: List[ExerciseSessionResponse]
    total: int
    page: int
    page_size: int


class ExerciseWeeklyStatsResponse(BaseModel):
    days_window: int
    total_sessions: int
    total_reps: int
    total_valid_reps: int
    total_duration_minutes: float
    weekly_goal_minutes: int = 150
    goal_progress_pct: float
    avg_posture_score: Optional[float] = None
    emergency_stops_count: int
    most_common_errors: List[Dict[str, Any]]
