import uuid
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import ensure_user_ownership, get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.nutrition import (
    DailyRecommendationsResponse,
    FoodSubstitutionRequest,
    MealRecommendationRequest,
    MealRecommendationResponse,
    RecommendationExplanationResponse,
    SafetyAlertsResponse,
)
from app.services import nutrition_service, user_service
from app.services.explanation_service import ExplanationService

router = APIRouter(prefix="/nutrition", tags=["nutrition"])


@router.post(
    "/recommend",
    response_model=MealRecommendationResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate Meal Recommendation",
    description=(
        "Generate a tailored meal recommendation for a Type 2 Diabetes patient based on "
        "their health profile, meal type, dietary preferences, and carbohydrate targets. "
        "Applies rule-based constraints, nutrient scoring, and Plate Method balancing."
    ),
)
def recommend_meal_endpoint(
    request: MealRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MealRecommendationResponse:
    ensure_user_ownership(current_user, request.user_id)
    # 1. Verify user exists
    user = user_service.get_user_by_id(db, request.user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with id '{request.user_id}' does not exist.",
        )

    return nutrition_service.generate_recommendation(db, request)


@router.get(
    "/recommendations/today",
    response_model=DailyRecommendationsResponse,
    summary="Get Daily Meal Recommendations",
    description="Return the latest recommendation per meal type for target_date (defaults to today) with daily summary totals.",
)
def get_today_recommendations_endpoint(
    target_date: Optional[date] = Query(
        None, description="Target date in YYYY-MM-DD format (defaults to today UTC)"
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DailyRecommendationsResponse:
    return nutrition_service.get_daily_recommendations(
        db=db, user_id=current_user.id, target_date=target_date
    )


@router.post(
    "/recommendations/{recommendation_id}/substitutions",
    response_model=MealRecommendationResponse,
    summary="Substitute Food Item in Recommendation",
    description="Replace a food item in an existing recommendation after ownership, allergy, and safety validation.",
)
def substitute_food_endpoint(
    recommendation_id: uuid.UUID,
    payload: FoodSubstitutionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MealRecommendationResponse:
    return nutrition_service.substitute_food_in_recommendation(
        db=db,
        recommendation_id=recommendation_id,
        current_user_id=current_user.id,
        payload=payload,
    )


@router.get(
    "/recommendations/{recommendation_id}/explanation",
    response_model=RecommendationExplanationResponse,
    summary="Get Explanation & Citations for Recommendation",
    description="Retrieve cached clinical explanation and verified citations for a meal recommendation, generating and persisting a snapshot on first access.",
)
def get_recommendation_explanation_endpoint(
    recommendation_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecommendationExplanationResponse:
    return ExplanationService.get_or_create_explanation(
        db=db,
        recommendation_id=recommendation_id,
        current_user_id=current_user.id,
    )


@router.get(
    "/recommendations/user/{user_id}",
    response_model=List[Dict[str, Any]],
    summary="Get User Meal Recommendation History",
    description="Retrieve past meal recommendation snapshots generated for a user.",
)
def get_user_recommendations_endpoint(
    user_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    ensure_user_ownership(current_user, user_id)
    # Verify user exists
    user = user_service.get_user_by_id(db, user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with id '{user_id}' does not exist.",
        )

    records = nutrition_service.get_recommendation_history(
        db, user_id=user_id, skip=skip, limit=limit
    )
    return [
        {
            "id": r.id,
            "meal_type": r.meal_type,
            "algorithm_version": r.algorithm_version,
            "generated_at": r.generated_at,
            "result": r.recommendation_result,
        }
        for r in records
    ]


@router.get(
    "/safety-alerts",
    response_model=SafetyAlertsResponse,
    summary="Get Clinical Safety Alerts",
    description="Evaluate active clinical safety alerts (missing fields, CKD block, hypertension sodium limit, BMI category) for the authenticated user.",
)
def get_nutrition_safety_alerts_endpoint(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SafetyAlertsResponse:
    return nutrition_service.evaluate_safety_alerts(db, current_user.id)

