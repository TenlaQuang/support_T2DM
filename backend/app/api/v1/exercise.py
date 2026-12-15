import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.exercise import (
    ExerciseSafetyCheckResponse,
    ExerciseSessionCreate,
    ExerciseSessionListResponse,
    ExerciseSessionResponse,
    ExerciseTypeResponse,
    ExerciseWeeklyStatsResponse,
)
from app.services import exercise_service

router = APIRouter(prefix="/exercise", tags=["exercise-monitoring"])


@router.get(
    "/types",
    response_model=List[ExerciseTypeResponse],
    summary="List Safe T2DM Exercise Types",
    description="Return the catalog of verified light exercises for Type 2 Diabetes with angle thresholds and camera guidance.",
)
def list_exercise_types_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[ExerciseTypeResponse]:
    _ = current_user
    return exercise_service.list_exercise_types(db)


@router.get(
    "/safety-check",
    response_model=ExerciseSafetyCheckResponse,
    summary="Pre-Exercise Clinical Safety Check",
    description="Evaluate user health profile comorbidities and return pre-exercise checklist and emergency stop guidelines (K006-K008, K028-K029).",
)
def pre_exercise_safety_check_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExerciseSafetyCheckResponse:
    return exercise_service.evaluate_pre_exercise_safety(db, current_user.id)


@router.post(
    "/sessions",
    response_model=ExerciseSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save Exercise Session Summary",
    description="Persist an exercise monitoring session summary and posture feedback events (no video is stored).",
)
def create_exercise_session_endpoint(
    payload: ExerciseSessionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExerciseSessionResponse:
    return exercise_service.create_exercise_session(db, current_user.id, payload)


@router.get(
    "/sessions",
    response_model=ExerciseSessionListResponse,
    summary="List User Exercise Sessions",
    description="Retrieve authenticated user's exercise monitoring history ordered newest first.",
)
def list_exercise_sessions_endpoint(
    exercise_code: Optional[str] = Query(None, description="Optional exercise code filter"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExerciseSessionListResponse:
    return exercise_service.list_exercise_sessions(
        db=db,
        user_id=current_user.id,
        exercise_code=exercise_code,
        page=page,
        page_size=page_size,
    )


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete Exercise Session",
    description="Delete an exercise session belonging to the authenticated user.",
)
def delete_exercise_session_endpoint(
    session_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    exercise_service.delete_exercise_session(db, session_id, current_user.id)
    return {"message": "Exercise session deleted successfully", "session_id": str(session_id)}


@router.get(
    "/stats",
    response_model=ExerciseWeeklyStatsResponse,
    summary="Get Weekly Exercise Statistics",
    description="Aggregate total active minutes vs WHO 150 min/week target, rep counts, average posture score, and common feedback errors.",
)
def get_exercise_stats_endpoint(
    days: int = Query(7, ge=1, le=90),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ExerciseWeeklyStatsResponse:
    return exercise_service.get_exercise_stats(db, current_user.id, days=days)
