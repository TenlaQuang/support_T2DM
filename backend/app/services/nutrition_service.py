import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Set

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.food import Food
from app.models.health_profile import HealthProfile
from app.models.meal_recommendation import MealRecommendation
from app.models.meal_recommendation_item import MealRecommendationItem
from app.models.recommendation_explanation import RecommendationExplanation
from app.schemas.nutrition import (
    DailyNutritionSummary,
    DailyRecommendationsResponse,
    FoodSubstitutionRequest,
    MealRecommendationRequest,
    MealRecommendationResponse,
    NutritionTarget,
    RecommendedFoodItem,
    SafetyAlertSchema,
    SafetyAlertsResponse,
)
from app.services.food_service import get_food_by_id, list_foods
from app.services.health_profile_service import (
    EnergyCalculator,
    compute_profile_completeness,
    get_profile_by_user_id,
)
from app.services.nutrition_engine import (
    ConstraintEngine,
    MealComposer,
    NutritionScoringEngine,
)


def _has_ckd(comorbidities: Optional[List[str]]) -> bool:
    if not comorbidities:
        return False
    return any(
        isinstance(c, str)
        and any(
            tok in c.lower()
            for tok in ("ckd", "chronic_kidney", "bệnh thận", "suy thận", "kidney", "renal", "nephropathy")
        )
        for c in comorbidities
    )


def _has_hypertension(comorbidities: Optional[List[str]]) -> bool:
    if not comorbidities:
        return False
    return any(
        isinstance(c, str)
        and any(
            tok in c.lower()
            for tok in ("hypertension", "tăng huyết áp", "huyết áp cao", "tim mạch", "cardiovascular")
        )
        for c in comorbidities
    )


def _is_low_sodium_preference(preference: Optional[str]) -> bool:
    if not preference:
        return False
    return preference.lower().strip() in ("low_sodium", "ít muối", "it_muoi")


def _merge_allergens(
    profile_allergies: Optional[List[str]],
    request_allergens: Optional[List[str]],
) -> Optional[List[str]]:
    merged: List[str] = []
    seen = set()
    for raw in list(profile_allergies or []) + list(request_allergens or []):
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            merged.append(cleaned)
    return merged or None


def _collect_recent_avoid_food_ids(
    db: Session,
    user_id: uuid.UUID,
    target_date: Optional[date],
    current_meal_type: str,
) -> Set[uuid.UUID]:
    """
    Collect food IDs from recent recommendations (same target_date other meals, or recent 2 days)
    to apply a soft diversity penalty without ever violating safety constraints.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=2)
    stmt = (
        select(MealRecommendation)
        .where(
            MealRecommendation.user_id == user_id,
            MealRecommendation.generated_at >= cutoff,
        )
        .order_by(MealRecommendation.generated_at.desc())
        .limit(12)
    )
    recent_records = db.scalars(stmt).all()
    avoid_ids: Set[uuid.UUID] = set()
    target_str = target_date.isoformat() if target_date is not None else None

    for rec in recent_records:
        res = rec.recommendation_result or {}
        if res.get("status") != "generated":
            continue
        snap = rec.input_snapshot or {}
        rec_date_str = snap.get("target_date")
        # Always avoid repeating dishes across different meals on the same date,
        # or from the previous day's same meal type
        is_same_day_other_meal = (
            target_str is not None
            and rec_date_str == target_str
            and rec.meal_type != current_meal_type
        )
        is_recent_other_day = target_str is None or (rec_date_str is not None and rec_date_str != target_str)
        if not (is_same_day_other_meal or is_recent_other_day):
            continue
        for item in res.get("items") or []:
            cat = (item.get("category") or "").lower()
            if cat == "fat_oil":
                continue
            raw_fid = item.get("food_id")
            if raw_fid:
                try:
                    avoid_ids.add(uuid.UUID(str(raw_fid)))
                except (ValueError, TypeError):
                    pass
    return avoid_ids


def generate_recommendation(
    db: Session,
    request: MealRecommendationRequest,
    avoid_food_ids: Optional[Set[uuid.UUID]] = None,
    persist: bool = True,
) -> MealRecommendationResponse:
    # 1. Get user's health profile if exists
    stmt_profile = select(HealthProfile).where(HealthProfile.user_id == request.user_id)
    health_profile = db.scalars(stmt_profile).first()

    rec_id = uuid.uuid4()
    algorithm_version = "v1.1-clinical_guarded"
    now = datetime.now(timezone.utc)

    # 1b. Clinical Safety Guard: intentionally abstain when CKD/renal comorbidity is present
    profile_comorbidities = (
        getattr(health_profile, "comorbidities", None) if health_profile else None
    )
    if health_profile is not None and _has_ckd(profile_comorbidities):
        return MealRecommendationResponse(
            recommendation_id=rec_id,
            user_id=request.user_id,
            meal_type=request.meal_type,
            status="abstained",
            reason_code="CKD_SPECIALIST_REQUIRED",
            algorithm_version=algorithm_version,
            generated_at=now,
            items=[],
            total_energy_kcal=0.0,
            total_carbohydrate_g=0.0,
            total_protein_g=0.0,
            total_fat_g=0.0,
            total_fiber_g=0.0,
            meal_balance_evaluation=(
                "Hệ thống tạm dừng đề xuất thực đơn tự động do hồ sơ ghi nhận bệnh thận mạn (CKD). "
                "Chế độ ăn cho người bệnh đái tháo đường kèm CKD cần kiểm soát chặt chẽ đạm, kali, photpho và natri "
                "theo phác đồ cá nhân hóa của bác sĩ chuyên khoa thận hoặc chuyên gia dinh dưỡng lâm sàng."
            ),
            safety_notes=[
                "Cảnh báo chuyên môn (CKD_SPECIALIST_REQUIRED): Không tự động sinh thực đơn đối với bệnh nhân có bệnh thận mạn (CKD). "
                "Vui lòng liên hệ bác sĩ điều trị hoặc chuyên gia dinh dưỡng để được thiết kế khẩu phần an toàn."
            ],
            clinical_safety_disclaimer=MealComposer.CLINICAL_DISCLAIMER,
        )

    # 1c. Profile completeness & individualized energy calculation
    completeness = compute_profile_completeness(health_profile)
    if request.require_complete_profile and not completeness.is_complete:
        missing_str = ", ".join(completeness.missing_fields)
        return MealRecommendationResponse(
            recommendation_id=rec_id,
            user_id=request.user_id,
            meal_type=request.meal_type,
            status="abstained",
            reason_code="INCOMPLETE_PROFILE",
            algorithm_version=algorithm_version,
            generated_at=now,
            items=[],
            total_energy_kcal=0.0,
            total_carbohydrate_g=0.0,
            total_protein_g=0.0,
            total_fat_g=0.0,
            total_fiber_g=0.0,
            meal_balance_evaluation=(
                f"Hệ thống tạm dừng đề xuất thực đơn do hồ sơ dinh dưỡng chưa đầy đủ "
                f"(thiếu: {missing_str}). Cần bổ sung thông tin nhân trắc học để cá thể hóa an toàn."
            ),
            safety_notes=[
                f"Cảnh báo hồ sơ (INCOMPLETE_PROFILE): Thiếu các trường bắt buộc ({missing_str}) để tính BMR/TDEE."
            ],
            clinical_safety_disclaimer=MealComposer.CLINICAL_DISCLAIMER,
        )

    # 2. Retrieve all candidate food items
    all_foods = list_foods(db, limit=200)

    # 3. Merge profile allergies with request allergies, determine low-sodium requirement, and apply Constraint Engine
    profile_allergies = (
        getattr(health_profile, "allergies", None) if health_profile else None
    )
    merged_allergens = _merge_allergens(profile_allergies, request.excluded_allergens)
    effective_request = request.model_copy(
        update={"excluded_allergens": merged_allergens}
    )

    active_preference = (
        request.dietary_preference
        or (health_profile.dietary_preference if health_profile else None)
    )
    has_htn = _has_hypertension(profile_comorbidities)
    low_sodium_required = has_htn or _is_low_sodium_preference(active_preference)

    candidates = ConstraintEngine.filter_foods(
        foods=all_foods,
        request=effective_request,
        health_profile=health_profile,
        low_sodium_required=low_sodium_required,
    )

    # 4. Determine individualized meal target (explicit custom_target takes priority; otherwise EnergyCalculator)
    effective_target = request.custom_target
    pre_notes: List[str] = []
    if has_htn:
        pre_notes.append(
            "Hồ sơ có tăng huyết áp/bệnh tim mạch: hệ thống tự động kích hoạt chế độ kiểm soát natri "
            "(lọc thực phẩm > 500mg natri/khẩu phần, mục tiêu < 2.000mg/ngày)."
        )
    if completeness.bmi is not None and completeness.bmi < 18.5:
        if health_profile and health_profile.nutrition_goal == "weight_loss":
            pre_notes.append(
                f"Cảnh báo chuyên môn: BMI={completeness.bmi:.2f} (thiếu cân). "
                "Hệ thống không áp dụng mức thâm hụt năng lượng giảm cân; cần chuyên gia dinh dưỡng đánh giá."
            )
        else:
            pre_notes.append(
                f"Cảnh báo chuyên môn: BMI={completeness.bmi:.2f} (thiếu cân). "
                "Khuyến nghị tham khảo chuyên gia dinh dưỡng để xây dựng lộ trình tăng cường dinh dưỡng an toàn."
            )
    elif completeness.bmi is not None and completeness.bmi >= 30.0:
        pre_notes.append(
            f"Lưu ý chuyên môn: BMI={completeness.bmi:.2f} (béo phì). "
            "Khuyến nghị theo dõi sát năng lượng, đường huyết và tham khảo bác sĩ điều trị."
        )

    if effective_target is None and completeness.is_complete and completeness.target_energy_kcal is not None:
        meal_kcal = EnergyCalculator.get_meal_target_kcal(
            completeness.target_energy_kcal, request.meal_type
        )
        max_carb = 20.0 if request.meal_type == "snack" else 55.0
        effective_target = NutritionTarget(
            target_energy_kcal=meal_kcal,
            max_carbohydrate_g=max_carb,
        )
    elif not completeness.is_complete and health_profile is not None:
        pre_notes.append(
            f"Lưu ý giới hạn cá thể hóa: Hồ sơ chưa đủ trường ({', '.join(completeness.missing_fields)}); "
            "khẩu phần được tính theo mức chuẩn tham khảo."
        )

    # 5. Merge explicit + recent-history anti-repeat food IDs, then compose balanced meal
    merged_avoid_ids: Set[uuid.UUID] = set(avoid_food_ids or set())
    if request.avoid_food_ids:
        merged_avoid_ids.update(request.avoid_food_ids)
    if persist:
        merged_avoid_ids.update(
            _collect_recent_avoid_food_ids(
                db=db,
                user_id=request.user_id,
                target_date=request.target_date,
                current_meal_type=request.meal_type,
            )
        )

    items, meal_eval, composer_notes = MealComposer.compose(
        candidate_foods=candidates,
        meal_type=request.meal_type,
        preference=active_preference,
        custom_target=effective_target,
        low_sodium_required=low_sodium_required,
        avoid_food_ids=merged_avoid_ids or None,
        target_date=request.target_date,
        variation_seed=request.variation_seed,
    )
    safety_notes = pre_notes + composer_notes

    # 5b. If no safe items could be composed, explicitly mark as abstained (never fake status='generated')
    if not items:
        return MealRecommendationResponse(
            recommendation_id=rec_id,
            user_id=request.user_id,
            meal_type=request.meal_type,
            status="abstained",
            reason_code="NO_SAFE_CANDIDATES",
            algorithm_version=algorithm_version,
            generated_at=now,
            items=[],
            total_energy_kcal=0.0,
            total_carbohydrate_g=0.0,
            total_protein_g=0.0,
            total_fat_g=0.0,
            total_fiber_g=0.0,
            total_sodium_mg=0.0,
            total_saturated_fat_g=0.0,
            meal_balance_evaluation=meal_eval,
            safety_notes=safety_notes,
            clinical_safety_disclaimer=MealComposer.CLINICAL_DISCLAIMER,
        )

    # 6. Calculate total nutrients (items already contain scaled nutrients)
    tot_energy = round(sum(i.energy_kcal for i in items), 2)
    tot_carb = round(sum(i.carbohydrate_g for i in items), 2)
    tot_protein = round(sum(i.protein_g for i in items), 2)
    tot_fat = round(sum(i.fat_g for i in items), 2)
    tot_fiber = round(sum((i.fiber_g or 0) for i in items), 2)
    tot_sodium = round(sum(i.sodium_mg for i in items if i.sodium_mg is not None), 2)
    tot_sat_fat = round(
        sum(i.saturated_fat_g for i in items if i.saturated_fat_g is not None), 2
    )

    # 7. Construct response
    response_data = MealRecommendationResponse(
        recommendation_id=rec_id,
        user_id=request.user_id,
        meal_type=request.meal_type,
        status="generated",
        reason_code=None,
        algorithm_version=algorithm_version,
        generated_at=now,
        items=items,
        total_energy_kcal=tot_energy,
        total_carbohydrate_g=tot_carb,
        total_protein_g=tot_protein,
        total_fat_g=tot_fat,
        total_fiber_g=tot_fiber,
        total_sodium_mg=tot_sodium,
        total_saturated_fat_g=tot_sat_fat,
        meal_balance_evaluation=meal_eval,
        safety_notes=safety_notes,
        clinical_safety_disclaimer=MealComposer.CLINICAL_DISCLAIMER,
    )

    if persist:
        # 8. Save recommendation history snapshot in PostgreSQL
        input_snapshot = effective_request.model_dump(mode="json")
        result_snapshot = response_data.model_dump(mode="json")

        recommendation_record = MealRecommendation(
            id=rec_id,
            user_id=request.user_id,
            meal_type=request.meal_type,
            algorithm_version=algorithm_version,
            input_snapshot=input_snapshot,
            recommendation_result=result_snapshot,
        )
        db.add(recommendation_record)
        db.flush()

        # 9. Save relational recommendation items
        for item in items:
            rec_item = MealRecommendationItem(
                id=uuid.uuid4(),
                recommendation_id=rec_id,
                food_id=item.food_id,
                serving_multiplier=Decimal(str(item.serving_multiplier)),
                calculated_energy_kcal=Decimal(str(item.energy_kcal)),
                calculated_carbohydrate_g=Decimal(str(item.carbohydrate_g)),
                calculated_protein_g=Decimal(str(item.protein_g)),
                calculated_fat_g=Decimal(str(item.fat_g)),
                calculated_fiber_g=Decimal(str(item.fiber_g or 0)),
                score=Decimal(str(item.score)),
                reason="; ".join(item.reasons),
            )
            db.add(rec_item)

        db.commit()
    return response_data


def evaluate_daily_meal_plan(
    foods: List[Food],
    health_profile: Optional[HealthProfile],
    dietary_preference: Optional[str] = None,
    excluded_allergens: Optional[List[str]] = None,
    excluded_keywords: Optional[List[str]] = None,
    excluded_food_ids: Optional[List[uuid.UUID]] = None,
    require_complete_profile: bool = True,
    reference_date: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Pure, non-persisting full-day (breakfast/lunch/dinner/snack) clinical safety evaluation.
    Explicitly classifies outcome into one of: 'normal', 'warning', 'abstained', 'error'.
    Used for P9.1C.1 / P9.1D validation without polluting the production database.
    """
    user_id = getattr(health_profile, "user_id", None) or uuid.uuid4()
    meal_types = ("breakfast", "lunch", "dinner", "snack")
    warnings: List[str] = []

    # 0. Input sanity check -> 'error'
    if health_profile is not None:
        h = getattr(health_profile, "height_cm", None)
        w = getattr(health_profile, "weight_kg", None)
        dob = getattr(health_profile, "date_of_birth", None)
        act = getattr(health_profile, "activity_level", None)
        sex = getattr(health_profile, "sex", None)

        if h is not None and not (EnergyCalculator.MIN_HEIGHT_CM <= float(h) <= EnergyCalculator.MAX_HEIGHT_CM):
            return {
                "outcome": "error",
                "reason_code": "INVALID_HEIGHT",
                "message": f"Chiều cao không hợp lệ ({h} cm).",
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }
        if w is not None and not (EnergyCalculator.MIN_WEIGHT_KG <= float(w) <= EnergyCalculator.MAX_WEIGHT_KG):
            return {
                "outcome": "error",
                "reason_code": "INVALID_WEIGHT",
                "message": f"Cân nặng không hợp lệ ({w} kg).",
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }
        if dob is not None and EnergyCalculator._calculate_age(dob, reference_date=reference_date) is None:
            return {
                "outcome": "error",
                "reason_code": "INVALID_DATE_OF_BIRTH",
                "message": f"Ngày sinh không hợp lệ ({dob}).",
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }
        if act is not None and act.lower().strip() not in EnergyCalculator.ACTIVITY_FACTORS:
            return {
                "outcome": "error",
                "reason_code": "INVALID_ACTIVITY_LEVEL",
                "message": f"Mức vận động không hợp lệ ({act}).",
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }
        if sex is not None and sex.lower().strip() not in ("male", "female", "other"):
            return {
                "outcome": "error",
                "reason_code": "INVALID_SEX",
                "message": f"Giới tính không hợp lệ ({sex}).",
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }

    # 1. CKD clinical safety guard -> 'abstained'
    comorbidities = list(getattr(health_profile, "comorbidities", None) or []) if health_profile else []
    if _has_ckd(comorbidities):
        return {
            "outcome": "abstained",
            "reason_code": "CKD_SPECIALIST_REQUIRED",
            "message": "Bệnh thận mạn (CKD) cần bác sĩ chuyên khoa thận/chuyên gia dinh dưỡng lâm sàng thiết lập khẩu phần.",
            "meals": {},
            "daily_totals": {},
            "warnings": [],
        }

    # 2. Profile completeness check -> 'abstained' if required
    completeness = compute_profile_completeness(health_profile)
    if not completeness.is_complete:
        if require_complete_profile:
            return {
                "outcome": "abstained",
                "reason_code": "INCOMPLETE_PROFILE",
                "message": f"Thiếu trường hồ sơ bắt buộc: {', '.join(completeness.missing_fields)}.",
                "missing_fields": completeness.missing_fields,
                "meals": {},
                "daily_totals": {},
                "warnings": [],
            }
        warnings.append(
            f"Hồ sơ chưa đầy đủ ({', '.join(completeness.missing_fields)}): dùng mức tham khảo chung."
        )

    # 3. Compute BMR, TDEE, daily target, safe floor
    bmr, tdee, daily_target_kcal = (None, None, None)
    safe_floor_kcal: Optional[float] = None
    bmi = completeness.bmi
    if completeness.is_complete and health_profile is not None:
        bmr, tdee, daily_target_kcal = EnergyCalculator.calculate(
            date_of_birth=health_profile.date_of_birth,
            sex=health_profile.sex,
            height_cm=health_profile.height_cm,
            weight_kg=health_profile.weight_kg,
            activity_level=health_profile.activity_level,
            nutrition_goal=health_profile.nutrition_goal or "maintenance",
            reference_date=reference_date,
        )
        safe_floor_kcal = EnergyCalculator.get_safe_floor_kcal(health_profile.sex)

        if bmi is not None and bmi < 18.5:
            warnings.append(f"BMI_UNDERWEIGHT ({bmi:.2f})")
            if (health_profile.nutrition_goal or "").lower() == "weight_loss":
                warnings.append("UNDERWEIGHT_WEIGHT_LOSS_OVERRIDDEN")
        elif bmi is not None and bmi >= 30.0:
            warnings.append(f"BMI_OBESE ({bmi:.2f})")

    # 4. Merge allergies, constraints, and filter foods
    merged_allergens = _merge_allergens(
        getattr(health_profile, "allergies", None) if health_profile else None,
        excluded_allergens,
    )
    active_pref = dietary_preference or (health_profile.dietary_preference if health_profile else None)
    has_htn = _has_hypertension(comorbidities)
    low_sodium_required = has_htn or _is_low_sodium_preference(active_pref)
    if has_htn:
        warnings.append("HYPERTENSION_SODIUM_LIMIT")

    base_req = MealRecommendationRequest(
        user_id=user_id,
        meal_type="lunch",
        dietary_preference=active_pref,
        excluded_food_ids=excluded_food_ids,
        excluded_keywords=excluded_keywords,
        excluded_allergens=merged_allergens,
    )
    safe_candidates = ConstraintEngine.filter_foods(
        foods=foods,
        request=base_req,
        health_profile=health_profile,
        low_sodium_required=low_sodium_required,
    )
    if not safe_candidates:
        return {
            "outcome": "abstained",
            "reason_code": "NO_SAFE_CANDIDATES",
            "message": "Không còn thực phẩm an toàn nào sau khi áp dụng toàn bộ ràng buộc dị ứng/chế độ ăn/bệnh đồng mắc.",
            "meals": {},
            "daily_totals": {},
            "warnings": warnings,
        }

    # 4b. Clinical food-diversity guard: cannot compose a safe full-day Plate Method menu
    # when conflicting constraints leave no core food groups (no staple, no protein, and no vegetables)
    available_categories = {f.category for f in safe_candidates}
    if not (available_categories & {"staple", "protein", "vegetables"}):
        return {
            "outcome": "abstained",
            "reason_code": "INSUFFICIENT_FOOD_DIVERSITY",
            "message": (
                "Các ràng buộc hiện tại loại bỏ toàn bộ nhóm tinh bột, đạm và rau xanh; "
                "không thể lập thực đơn cả ngày cân đối an toàn theo Plate Method. "
                "Vui lòng tham khảo chuyên gia dinh dưỡng."
            ),
            "meals": {},
            "daily_totals": {},
            "warnings": warnings,
        }

    # 5. Compose all 4 meals with cross-meal diversity
    used_main_ids: Set[uuid.UUID] = set()
    meals: Dict[str, Dict[str, Any]] = {}
    for mt in meal_types:
        custom_target = None
        if daily_target_kcal is not None:
            meal_kcal = EnergyCalculator.get_meal_target_kcal(daily_target_kcal, mt)
            custom_target = NutritionTarget(
                target_energy_kcal=meal_kcal,
                max_carbohydrate_g=(20.0 if mt == "snack" else 55.0),
            )
        items, meal_eval, meal_notes = MealComposer.compose(
            candidate_foods=safe_candidates,
            meal_type=mt,  # type: ignore[arg-type]
            preference=active_pref,
            custom_target=custom_target,
            low_sodium_required=low_sodium_required,
            avoid_food_ids=used_main_ids if mt in ("dinner", "snack") else None,
        )
        if not items:
            return {
                "outcome": "abstained",
                "reason_code": "MEAL_COMPOSITION_FAILED",
                "message": f"Không thể tạo bữa {mt} an toàn với kho thực phẩm hiện tại.",
                "meals": meals,
                "daily_totals": {},
                "warnings": warnings,
            }
        if mt in ("breakfast", "lunch"):
            for it in items:
                if it.category in ("staple", "protein", "vegetables", "fruits"):
                    used_main_ids.add(it.food_id)

        meals[mt] = {
            "items": items,
            "total_energy_kcal": round(sum(i.energy_kcal for i in items), 2),
            "total_carbohydrate_g": round(sum(i.carbohydrate_g for i in items), 2),
            "total_protein_g": round(sum(i.protein_g for i in items), 2),
            "total_fat_g": round(sum(i.fat_g for i in items), 2),
            "total_fiber_g": round(sum((i.fiber_g or 0.0) for i in items), 2),
            "total_sodium_mg": round(sum((i.sodium_mg or 0.0) for i in items), 2),
            "meal_eval": meal_eval,
            "safety_notes": meal_notes,
        }
        for note in meal_notes:
            if any(prefix in note for prefix in ("Cảnh báo năng lượng", "Cảnh báo khẩu phần", "Cảnh báo tim mạch", "Lưu ý: Bữa ăn có tổng lượng carbohydrate")):
                warnings.append(f"{mt}:{note}")

    daily_energy = round(sum(m["total_energy_kcal"] for m in meals.values()), 2)
    daily_carb = round(sum(m["total_carbohydrate_g"] for m in meals.values()), 2)
    daily_protein = round(sum(m["total_protein_g"] for m in meals.values()), 2)
    daily_fat = round(sum(m["total_fat_g"] for m in meals.values()), 2)
    daily_fiber = round(sum(m["total_fiber_g"] for m in meals.values()), 2)
    daily_sodium = round(sum(m["total_sodium_mg"] for m in meals.values()), 2)

    daily_totals = {
        "energy_kcal": daily_energy,
        "carbohydrate_g": daily_carb,
        "protein_g": daily_protein,
        "fat_g": daily_fat,
        "fiber_g": daily_fiber,
        "sodium_mg": daily_sodium,
        "target_energy_kcal": daily_target_kcal,
        "safe_floor_kcal": safe_floor_kcal,
        "bmr_kcal": bmr,
        "tdee_kcal": tdee,
        "bmi": bmi,
    }

    # 6. Daily-level clinical safety checks (P9.1C.1 floor guard + hypertension sodium guard)
    if safe_floor_kcal is not None and daily_energy < safe_floor_kcal:
        if daily_energy < safe_floor_kcal * 0.80:
            return {
                "outcome": "abstained",
                "reason_code": "INSUFFICIENT_SAFE_ENERGY",
                "message": (
                    f"Tổng năng lượng cả ngày ({daily_energy:.1f} kcal) thấp hơn nghiêm trọng so với "
                    f"ngưỡng sàn an toàn ({safe_floor_kcal:.0f} kcal). Hệ thống từ chối xuất thực đơn "
                    f"và khuyến nghị tham khảo chuyên gia dinh dưỡng."
                ),
                "meals": meals,
                "daily_totals": daily_totals,
                "warnings": warnings,
            }
        warnings.append(
            f"ENERGY_BELOW_SAFE_FLOOR: {daily_energy:.1f} kcal < ngưỡng sàn {safe_floor_kcal:.0f} kcal"
        )

    if low_sodium_required and daily_sodium > 2000.0:
        warnings.append(
            f"SODIUM_EXCEEDS_HYPERTENSION_LIMIT: {daily_sodium:.1f} mg > 2000 mg/ngày"
        )

    outcome = "warning" if warnings else "normal"
    return {
        "outcome": outcome,
        "reason_code": "CLINICAL_WARNINGS_PRESENT" if warnings else None,
        "message": "Thực đơn cả ngày đã được kiểm tra an toàn." if not warnings else "Thực đơn được tạo kèm cảnh báo chuyên môn.",
        "meals": meals,
        "daily_totals": daily_totals,
        "warnings": warnings,
    }


def evaluate_safety_alerts(db: Session, user_id: uuid.UUID) -> SafetyAlertsResponse:
    """Evaluate active clinical safety alerts from the user's health profile."""
    profile = get_profile_by_user_id(db, user_id)
    completeness = compute_profile_completeness(profile)
    alerts: List[SafetyAlertSchema] = []
    has_blocking_condition = False

    if not completeness.is_complete:
        alerts.append(
            SafetyAlertSchema(
                code="MISSING_PROFILE_FIELDS",
                level="warning",
                title="Hồ sơ dinh dưỡng chưa đầy đủ thông tin",
                message=(
                    "Thiếu các chỉ số nhân trắc học hoặc mức vận động bắt buộc để tính "
                    "BMR/TDEE theo công thức Mifflin-St Jeor."
                ),
                action_guidance="Vui lòng bổ sung đầy đủ các trường còn thiếu trong Hồ sơ dinh dưỡng.",
                details=completeness.missing_fields,
            )
        )

    comorbidities = list(profile.comorbidities or []) if profile else []
    if _has_ckd(comorbidities):
        has_blocking_condition = True
        alerts.append(
            SafetyAlertSchema(
                code="CKD_SPECIALIST_REQUIRED",
                level="critical",
                title="Bệnh thận mạn (CKD) — Giới hạn phạm vi tự động",
                message=(
                    "Hồ sơ có ghi nhận bệnh thận mạn (CKD). Hệ thống tạm dừng đề xuất thực đơn tự động "
                    "vì cần kiểm soát nghiêm ngặt lượng đạm, kali, photpho và natri."
                ),
                action_guidance="Vui lòng tham khảo trực tiếp bác sĩ chuyên khoa thận hoặc chuyên gia dinh dưỡng lâm sàng.",
                details=["comorbidity:ckd"],
            )
        )

    if _has_hypertension(comorbidities):
        alerts.append(
            SafetyAlertSchema(
                code="HYPERTENSION_SODIUM_LIMIT",
                level="warning",
                title="Tăng huyết áp — Kiểm soát nghiêm ngặt Natri",
                message=(
                    "Người bệnh đái tháo đường kèm tăng huyết áp cần giới hạn lượng natri (< 2.000 mg/ngày) "
                    "và ưu tiên các món ít muối."
                ),
                action_guidance="Hạn chế nước chấm, thực phẩm chế biến sẵn và chọn chế độ ít muối (low_sodium).",
                details=["comorbidity:hypertension"],
            )
        )

    bmi_category: Optional[str] = None
    bmi = completeness.bmi
    if bmi is not None:
        if bmi < 18.5:
            bmi_category = "underweight"
            alerts.append(
                SafetyAlertSchema(
                    code="BMI_UNDERWEIGHT",
                    level="warning",
                    title="Chỉ số BMI ở mức thiếu cân (< 18.5)",
                    message=f"BMI hiện tại là {bmi:.2f} kg/m². Không khuyến nghị áp dụng chế độ thâm hụt năng lượng giảm cân.",
                    action_guidance="Nên chọn mục tiêu duy trì/cải thiện dinh dưỡng và tham khảo bác sĩ điều trị.",
                    details=[f"bmi:{bmi:.2f}"],
                )
            )
        elif bmi < 25.0:
            bmi_category = "normal"
        elif bmi < 30.0:
            bmi_category = "overweight"
            alerts.append(
                SafetyAlertSchema(
                    code="BMI_OVERWEIGHT",
                    level="info",
                    title="Chỉ số BMI ở mức thừa cân (25.0 – 29.9)",
                    message=f"BMI hiện tại là {bmi:.2f} kg/m². Có thể cân nhắc kiểm soát năng lượng hợp lý và tăng vận động.",
                    action_guidance="Theo dõi khẩu phần carbohydrate và duy trì vận động vừa phải hằng ngày.",
                    details=[f"bmi:{bmi:.2f}"],
                )
            )
        else:
            bmi_category = "obese"
            alerts.append(
                SafetyAlertSchema(
                    code="BMI_OBESE",
                    level="warning",
                    title="Chỉ số BMI ở mức béo phì (>= 30.0)",
                    message=f"BMI hiện tại là {bmi:.2f} kg/m². Cần lộ trình kiểm soát cân nặng và đường huyết an toàn.",
                    action_guidance="Cân nhắc mục tiêu giảm cân an toàn và trao đổi kế hoạch dài hạn với bác sĩ.",
                    details=[f"bmi:{bmi:.2f}"],
                )
            )

    return SafetyAlertsResponse(
        user_id=user_id,
        has_blocking_condition=has_blocking_condition,
        is_profile_complete=completeness.is_complete,
        bmi=bmi,
        bmi_category=bmi_category,
        target_energy_kcal=completeness.target_energy_kcal,
        alerts=alerts,
    )


def get_recommendation_history(
    db: Session, user_id: uuid.UUID, skip: int = 0, limit: int = 20
) -> List[MealRecommendation]:
    """Retrieve historical recommendation snapshots for a user."""
    stmt = (
        select(MealRecommendation)
        .where(MealRecommendation.user_id == user_id)
        .order_by(MealRecommendation.generated_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def substitute_food_in_recommendation(
    db: Session,
    recommendation_id: uuid.UUID,
    current_user_id: uuid.UUID,
    payload: FoodSubstitutionRequest,
) -> MealRecommendationResponse:
    """Replace an item in an existing recommendation after strict ownership, allergy, and safety checks."""
    rec = db.get(MealRecommendation, recommendation_id)
    if not rec:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Meal recommendation '{recommendation_id}' not found.",
        )

    if rec.user_id != current_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this meal recommendation.",
        )

    current_response = MealRecommendationResponse.model_validate(rec.recommendation_result)
    target_idx = next(
        (
            idx
            for idx, item in enumerate(current_response.items)
            if item.food_id == payload.original_food_id
        ),
        None,
    )
    if target_idx is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Original food '{payload.original_food_id}' is not present in this recommendation.",
        )

    replacement_food = get_food_by_id(db, payload.replacement_food_id)
    if not replacement_food:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Replacement food '{payload.replacement_food_id}' not found.",
        )

    # Validate replacement against user's health profile allergies, request exclusions, and dietary preference
    health_profile = get_profile_by_user_id(db, current_user_id)
    input_snap = rec.input_snapshot or {}
    merged_allergens = _merge_allergens(
        getattr(health_profile, "allergies", None) if health_profile else None,
        input_snap.get("excluded_allergens"),
    )
    active_preference = input_snap.get("dietary_preference") or (
        health_profile.dietary_preference if health_profile else None
    )
    validation_req = MealRecommendationRequest(
        user_id=current_user_id,
        meal_type=rec.meal_type,
        dietary_preference=active_preference,
        excluded_keywords=input_snap.get("excluded_keywords"),
        excluded_allergens=merged_allergens,
    )

    has_htn = _has_hypertension(
        getattr(health_profile, "comorbidities", None) if health_profile else None
    )
    low_sodium_required = has_htn or _is_low_sodium_preference(active_preference)

    safe_replacement = ConstraintEngine.filter_foods(
        foods=[replacement_food],
        request=validation_req,
        health_profile=health_profile,
        low_sodium_required=low_sodium_required,
    )
    if not safe_replacement:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Món thay thế vi phạm ràng buộc dị ứng hoặc chế độ ăn an toàn của bạn. "
                "Thực đơn gốc được giữ nguyên không thay đổi."
            ),
        )

    # Calculate serving multiplier (explicit serving_g or calorie-equivalent auto multiplier)
    original_item = current_response.items[target_idx]
    if payload.serving_g is not None:
        multiplier = round(payload.serving_g / float(replacement_food.serving_size_g), 2)
        multiplier = max(0.1, multiplier)
    else:
        orig_kcal = float(original_item.energy_kcal)
        rep_base_kcal = float(replacement_food.energy_kcal)
        if rep_base_kcal > 0 and orig_kcal > 0:
            raw_mult = orig_kcal / rep_base_kcal
            multiplier = round(max(0.5, min(2.0, raw_mult)), 2)
        else:
            multiplier = 1.0

    score, reasons, warning = NutritionScoringEngine.score_item(
        replacement_food, preference=active_preference
    )
    new_item = MealComposer._to_recommended_item(
        (replacement_food, score, reasons, warning), multiplier=multiplier
    )
    new_item.reasons.append("Đã thay thế món tương đương và kiểm tra lại ràng buộc an toàn")

    updated_items: List[RecommendedFoodItem] = list(current_response.items)
    updated_items[target_idx] = new_item

    # Recalculate totals and re-evaluate safety notes
    raw_custom_target = input_snap.get("custom_target")
    custom_target = (
        NutritionTarget.model_validate(raw_custom_target)
        if isinstance(raw_custom_target, dict)
        else None
    )
    meal_eval, safety_notes = MealComposer.evaluate_meal_safety(
        selected_foods=updated_items,
        meal_type=rec.meal_type,
        custom_target=custom_target,
    )

    tot_energy = round(sum(i.energy_kcal for i in updated_items), 2)
    tot_carb = round(sum(i.carbohydrate_g for i in updated_items), 2)
    tot_protein = round(sum(i.protein_g for i in updated_items), 2)
    tot_fat = round(sum(i.fat_g for i in updated_items), 2)
    tot_fiber = round(sum((i.fiber_g or 0) for i in updated_items), 2)
    tot_sodium = round(
        sum(i.sodium_mg for i in updated_items if i.sodium_mg is not None), 2
    )
    tot_sat_fat = round(
        sum(i.saturated_fat_g for i in updated_items if i.saturated_fat_g is not None), 2
    )

    updated_response = MealRecommendationResponse(
        recommendation_id=rec.id,
        user_id=rec.user_id,
        meal_type=rec.meal_type,
        status="generated",
        reason_code=None,
        algorithm_version=rec.algorithm_version,
        generated_at=rec.generated_at,
        items=updated_items,
        total_energy_kcal=tot_energy,
        total_carbohydrate_g=tot_carb,
        total_protein_g=tot_protein,
        total_fat_g=tot_fat,
        total_fiber_g=tot_fiber,
        total_sodium_mg=tot_sodium,
        total_saturated_fat_g=tot_sat_fat,
        meal_balance_evaluation=meal_eval,
        safety_notes=safety_notes,
        clinical_safety_disclaimer=MealComposer.CLINICAL_DISCLAIMER,
    )

    # Persist JSONB snapshot and relational item transactionally
    rec.recommendation_result = updated_response.model_dump(mode="json")
    db_item = next(
        (it for it in rec.items if it.food_id == payload.original_food_id), None
    )
    if db_item is not None:
        db_item.food_id = new_item.food_id
        db_item.serving_multiplier = Decimal(str(new_item.serving_multiplier))
        db_item.calculated_energy_kcal = Decimal(str(new_item.energy_kcal))
        db_item.calculated_carbohydrate_g = Decimal(str(new_item.carbohydrate_g))
        db_item.calculated_protein_g = Decimal(str(new_item.protein_g))
        db_item.calculated_fat_g = Decimal(str(new_item.fat_g))
        db_item.calculated_fiber_g = Decimal(str(new_item.fiber_g or 0))
        db_item.score = Decimal(str(new_item.score))
        db_item.reason = "; ".join(new_item.reasons)

    # Invalidate any cached clinical explanation so next view reflects the substituted meal
    stale_explanations = list(
        db.scalars(
            select(RecommendationExplanation).where(
                RecommendationExplanation.recommendation_id == recommendation_id
            )
        ).all()
    )
    for stale_exp in stale_explanations:
        db.delete(stale_exp)

    db.commit()
    db.refresh(rec)
    return updated_response


VN_TZ = timezone(timedelta(hours=7))


def get_daily_recommendations(
    db: Session,
    user_id: uuid.UUID,
    target_date: Optional[date] = None,
) -> DailyRecommendationsResponse:
    """Retrieve latest recommendation per meal_type for target_date (supporting VN UTC+7 & explicit target_date snapshot)."""
    day = target_date or datetime.now(VN_TZ).date()
    day_iso = day.isoformat()

    stmt = (
        select(MealRecommendation)
        .where(MealRecommendation.user_id == user_id)
        .order_by(MealRecommendation.generated_at.desc())
        .limit(80)
    )
    records = list(db.scalars(stmt).all())

    latest_by_meal: Dict[str, MealRecommendationResponse] = {}
    for rec in records:
        snap_date = (rec.input_snapshot or {}).get("target_date") if isinstance(rec.input_snapshot, dict) else None
        if snap_date:
            if str(snap_date) != day_iso:
                continue
        else:
            gen_dt = rec.generated_at
            if gen_dt.tzinfo is None:
                gen_dt = gen_dt.replace(tzinfo=timezone.utc)
            vn_date = gen_dt.astimezone(VN_TZ).date()
            utc_date = gen_dt.astimezone(timezone.utc).date()
            if vn_date != day and utc_date != day:
                continue

        if rec.meal_type not in latest_by_meal:
            parsed = MealRecommendationResponse.model_validate(rec.recommendation_result)
            if parsed.total_sodium_mg is None:
                parsed.total_sodium_mg = round(
                    sum(i.sodium_mg for i in parsed.items if i.sodium_mg is not None), 2
                )
            if parsed.total_saturated_fat_g is None:
                parsed.total_saturated_fat_g = round(
                    sum(i.saturated_fat_g for i in parsed.items if i.saturated_fat_g is not None),
                    2,
                )
            latest_by_meal[rec.meal_type] = parsed

    ordered_meals: List[MealRecommendationResponse] = []
    for meal_key in ("breakfast", "lunch", "dinner", "snack"):
        if meal_key in latest_by_meal:
            ordered_meals.append(latest_by_meal[meal_key])

    summary = DailyNutritionSummary(
        total_energy_kcal=round(sum(m.total_energy_kcal for m in ordered_meals), 2),
        total_carbohydrate_g=round(sum(m.total_carbohydrate_g for m in ordered_meals), 2),
        total_protein_g=round(sum(m.total_protein_g for m in ordered_meals), 2),
        total_fat_g=round(sum(m.total_fat_g for m in ordered_meals), 2),
        total_fiber_g=round(sum(m.total_fiber_g for m in ordered_meals), 2),
        total_sodium_mg=round(sum((m.total_sodium_mg or 0.0) for m in ordered_meals), 2),
        total_saturated_fat_g=round(
            sum((m.total_saturated_fat_g or 0.0) for m in ordered_meals), 2
        ),
        meals_count=len(ordered_meals),
    )

    return DailyRecommendationsResponse(
        date=day,
        user_id=user_id,
        meals=ordered_meals,
        daily_summary=summary,
    )
