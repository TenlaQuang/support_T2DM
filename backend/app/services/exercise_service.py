import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models.exercise import ExerciseFeedback, ExerciseSession, ExerciseType
from app.models.glucose_record import GlucoseRecord
from app.models.health_profile import HealthProfile
from app.schemas.exercise import (
    ExerciseSafetyAlertItem,
    ExerciseSafetyCheckResponse,
    ExerciseSessionCreate,
    ExerciseSessionListResponse,
    ExerciseSessionResponse,
    ExerciseWeeklyStatsResponse,
)

EXERCISE_CLINICAL_DISCLAIMER = (
    "Phản hồi tư thế và bộ đếm nhịp từ MediaPipe Pose chỉ mang tính hỗ trợ kỹ thuật cho vận động nhẹ tại nhà, "
    "không thay thế đánh giá y khoa, bác sĩ nội tiết hoặc chuyên gia vật lý trị liệu. "
    "Hãy dừng tập ngay nếu thấy đau ngực, chóng mặt, khó thở hoặc nghi ngờ hạ đường huyết."
)

# 4 bài tập vận động nhẹ an toàn cho người trưởng thành đái tháo đường type 2 (tham chiếu ADA 2024 & WHO 2020)
DEFAULT_EXERCISES: List[Dict[str, Any]] = [
    {
        "code": "mini_squat",
        "name_vi": "Squat nông (Mini Squat)",
        "name_en": "Mini Squat / Chair Squat",
        "category": "lower_body",
        "difficulty": "beginner",
        "description": (
            "Bài tập tăng cường sức mạnh nhóm cơ đùi và mông ở biên độ nhẹ, hỗ trợ cải thiện độ nhạy insulin "
            "mà không gây áp lực quá lớn lên khớp gối hay tăng huyết áp đột ngột."
        ),
        "instructions": [
            "Đứng thẳng, hai chân rộng bằng vai, mũi chân hơi xoay ra ngoài (có thể đặt ghế phía sau để tựa an toàn).",
            "Hít vào, đẩy nhẹ hông ra sau và hạ gối nông (góc gối khoảng 115°–135°, không cần ngồi sâu hết cỡ).",
            "Giữ lưng thẳng tự nhiên, ngực mở, tránh để đầu gối đổ vào trong.",
            "Thở ra, đạp gót chân đứng thẳng trở về tư thế ban đầu để hoàn tất 1 nhịp.",
        ],
        "camera_guidance": (
            "Đặt camera ngang hông, cách người khoảng 2–2,5m, đứng nghiêng khoảng 45°–90° sao cho thấy rõ toàn thân từ vai đến cổ chân."
        ),
        "safety_notes": [
            "Không nín thở khi hạ hoặc đứng lên để tránh tăng áp lực nội nhãn và huyết áp (ADA 2024).",
            "Nếu có đau khớp gối hoặc thoái hóa khớp, chỉ hạ nông và dùng ghế tựa phía sau.",
            "Dừng ngay nếu thấy hoa mắt, chóng mặt hoặc run chân.",
        ],
        "target_reps_default": 10,
        "estimated_kcal_per_min": 4.2,
        "angle_config": {
            "primary_joint": "knee",
            "ready_angle_min": 160,
            "active_angle_max": 135,
            "shallow_warning_angle": 148,
            "max_trunk_lean_deg": 40,
            "min_visibility": 0.6,
        },
    },
    {
        "code": "calf_raise",
        "name_vi": "Nâng gót chân (Calf Raise)",
        "name_en": "Standing Calf Raise",
        "category": "lower_body",
        "difficulty": "beginner",
        "description": (
            "Bài tập nhẹ kích hoạt cơ bắp chân, cải thiện tuần hoàn máu chi dưới và thăng bằng; "
            "đặc biệt phù hợp để vận động ngắt quãng sau mỗi 30 phút ngồi lâu (ADA 2024)."
        ),
        "instructions": [
            "Đứng thẳng, hai chân rộng bằng hông, tay vịn nhẹ vào lưng ghế hoặc tường để giữ thăng bằng.",
            "Từ từ nhón gót chân lên cao nhất có thể trong biên độ thoải mái, giữ 1 giây ở đỉnh.",
            "Hạ gót chân chậm rãi trở về chạm sàn hoàn toàn để hoàn tất 1 nhịp.",
            "Giữ đầu gối thẳng tự nhiên, không gập gối khi nhón gót.",
        ],
        "camera_guidance": (
            "Đặt camera thấp hơn hông, cách khoảng 2–2,5m, góc ngang hoặc chếch 45° bảo đảm thấy rõ từ hông tới đầu gối, cổ chân và mũi chân."
        ),
        "safety_notes": [
            "Người có bệnh thần kinh ngoại biên (tê bì bàn chân) cần đi giày êm và bám chắc vào điểm tựa (K007).",
            "Tránh thực hiện nếu bàn chân đang có vết loét hở hoặc tổn thương cấp tính (K008).",
        ],
        "target_reps_default": 12,
        "estimated_kcal_per_min": 3.0,
        "angle_config": {
            "primary_metric": "ankle_lift_ratio",
            "lift_active_threshold": 0.028,
            "lift_ready_threshold": 0.012,
            "min_knee_angle": 152,
            "min_visibility": 0.6,
        },
    },
    {
        "code": "arm_raise",
        "name_vi": "Dang & Vươn tay (Arm Raise)",
        "name_en": "Standing Lateral / Overhead Arm Raise",
        "category": "upper_body",
        "difficulty": "beginner",
        "description": (
            "Bài tập vận động nhẹ phần thân trên giúp tăng linh hoạt khớp vai, giảm cứng cơ cổ vai gáy "
            "và duy trì nhịp vận động nhẹ nhàng không chịu tải trọng lên bàn chân."
        ),
        "instructions": [
            "Đứng (hoặc ngồi thẳng lưng trên ghế), hai tay thả lỏng dọc thân người.",
            "Hít vào, từ từ dang hai cánh tay lên ngang vai hoặc cao hơn vai (góc vai >= 85°), giữ khuỷu tay thẳng nhẹ.",
            "Giữ vai thư giãn, không nhún vai hoặc nghiêng thân sang một bên.",
            "Thở ra, hạ hai tay chậm rãi về dọc thân người để hoàn tất 1 nhịp.",
        ],
        "camera_guidance": (
            "Đứng chính diện trước camera, cách khoảng 1,8–2,2m, bảo đảm khi dang rộng và đưa tay lên cao hai cổ tay vẫn nằm trọn trong khung hình."
        ),
        "safety_notes": [
            "Không dùng tạ nặng; phù hợp cả cho người cần hạn chế chịu tải trọng bàn chân.",
            "Nếu có đau khớp vai, chỉ nâng tay ngang vai (khoảng 85°–95°).",
        ],
        "target_reps_default": 12,
        "estimated_kcal_per_min": 2.8,
        "angle_config": {
            "primary_joint": "shoulder",
            "ready_angle_max": 40,
            "active_angle_min": 85,
            "min_elbow_angle": 140,
            "max_shoulder_asymmetry_deg": 25,
            "min_visibility": 0.6,
        },
    },
    {
        "code": "marching_in_place",
        "name_vi": "Đi bộ nâng gối tại chỗ (Marching)",
        "name_en": "Marching in Place",
        "category": "aerobic",
        "difficulty": "beginner",
        "description": (
            "Bài tập aerobic cường độ nhẹ–vừa tại chỗ giúp nâng nhịp tim an toàn, hỗ trợ kiểm soát đường huyết sau ăn "
            "và dễ tích lũy vào mục tiêu 150 phút vận động/tuần theo khuyến nghị WHO."
        ),
        "instructions": [
            "Đứng thẳng, mắt nhìn thẳng, thả lỏng vai và đánh tay nhịp nhàng theo bước chân.",
            "Nâng đầu gối chân trái lên cao vừa phải (góc hông gập <= 145°), sau đó hạ chân nhẹ nhàng xuống sàn.",
            "Đổi sang nâng đầu gối chân phải tương tự; mỗi lần nâng–hạ hoàn chỉnh tính 1 nhịp.",
            "Duy trì nhịp thở đều, giữ lưng thẳng, không ngả người ra sau khi nâng gối.",
        ],
        "camera_guidance": (
            "Đứng chính diện hoặc chếch 30°–45° trước camera, cách khoảng 2–2,5m để nhìn rõ toàn thân từ vai đến mắt cá chân."
        ),
        "safety_notes": [
            "Đi giày thể thao êm, tập trên mặt sàn phẳng không trơn trượt.",
            "Người có bệnh thần kinh ngoại biên cần kiểm tra bàn chân trước và sau khi tập (K007).",
            "Dừng tập ngay nếu cảm thấy chóng mặt, đau ngực hoặc khó thở bất thường (K028).",
        ],
        "target_reps_default": 16,
        "estimated_kcal_per_min": 4.5,
        "angle_config": {
            "primary_joint": "hip",
            "ready_angle_min": 160,
            "active_angle_max": 145,
            "max_trunk_lean_deg": 25,
            "min_visibility": 0.6,
        },
    },
]


def seed_default_exercises_if_empty(db: Session) -> int:
    """Idempotently ensure the 4 standard T2DM exercises exist in exercise_types."""
    existing_codes = set(db.scalars(select(ExerciseType.code)).all())
    added = 0
    for item in DEFAULT_EXERCISES:
        if item["code"] not in existing_codes:
            db.add(ExerciseType(**item))
            added += 1
    if added > 0:
        db.commit()
    return added


def list_exercise_types(db: Session) -> List[ExerciseType]:
    seed_default_exercises_if_empty(db)
    stmt = (
        select(ExerciseType)
        .where(ExerciseType.is_active.is_(True))
        .order_by(ExerciseType.code.asc())
    )
    return list(db.scalars(stmt).all())


def evaluate_pre_exercise_safety(
    db: Session, user_id: uuid.UUID
) -> ExerciseSafetyCheckResponse:
    """Evaluate clinical pre-exercise safety notes grounded in K006-K008 & K028-K029."""
    profile = db.scalars(
        select(HealthProfile).where(HealthProfile.user_id == user_id)
    ).first()
    comorbidities = [
        c.lower().strip()
        for c in (getattr(profile, "comorbidities", None) or [])
        if isinstance(c, str)
    ]

    alerts: List[ExerciseSafetyAlertItem] = []
    can_proceed = True

    # Kiểm tra chỉ số đường huyết gần nhất trong 6 giờ qua (ADA 2024 Ch. 5 & 6)
    recent_cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    latest_glucose = db.scalars(
        select(GlucoseRecord)
        .where(
            GlucoseRecord.user_id == user_id,
            GlucoseRecord.measured_at >= recent_cutoff,
        )
        .order_by(GlucoseRecord.measured_at.desc())
        .limit(1)
    ).first()
    if latest_glucose is not None:
        raw_val = float(latest_glucose.glucose_value)
        mmol_val = raw_val if latest_glucose.unit == "mmol/L" else raw_val / 18.0182
        if mmol_val < 3.9:
            can_proceed = False
            alerts.append(
                ExerciseSafetyAlertItem(
                    code="HYPOGLYCEMIA_BLOCK",
                    level="critical",
                    title="Tạm dừng tập luyện — Đường huyết gần nhất thấp (< 3,9 mmol/L)",
                    detail=(
                        f"Chỉ số đường huyết gần nhất ghi nhận {raw_val:.1f} {latest_glucose.unit} "
                        f"(tương đương {mmol_val:.1f} mmol/L). Không nên vận động khi đang hạ đường huyết; "
                        "hãy áp dụng Quy tắc 15–15 (bổ sung 15g đường hấp thu nhanh và đo lại sau 15 phút) "
                        "cho đến khi đường huyết >= 3,9 mmol/L."
                    ),
                    source_ref="ADA 2024 Ch. 6 / M008 (K029)",
                )
            )
        elif mmol_val >= 13.9:
            can_proceed = False
            alerts.append(
                ExerciseSafetyAlertItem(
                    code="HYPERGLYCEMIA_PRECAUTION",
                    level="critical",
                    title="Tạm dừng tập luyện — Đường huyết gần nhất rất cao (>= 13,9 mmol/L)",
                    detail=(
                        f"Chỉ số đường huyết gần nhất ghi nhận {raw_val:.1f} {latest_glucose.unit} "
                        f"(tương đương {mmol_val:.1f} mmol/L). Khi đường huyết >= 13,9 mmol/L (250 mg/dL), "
                        "vận động có thể làm nặng thêm rối loạn chuyển hóa; hãy kiểm tra sức khỏe, uống đủ nước "
                        "và tham khảo ý kiến bác sĩ trước khi tập."
                    ),
                    source_ref="ADA 2024 Ch. 5 / QĐ 5481/QĐ-BYT (K028)",
                )
            )

    if any(tok in c for c in comorbidities for tok in ("hypertension", "tăng huyết áp", "tim mạch")):
        alerts.append(
            ExerciseSafetyAlertItem(
                code="HTN_BREATHING_PRECAUTION",
                level="warning",
                title="Lưu ý tăng huyết áp khi vận động",
                detail=(
                    "Hồ sơ ghi nhận tăng huyết áp: ưu tiên vận động nhịp nhàng cường độ nhẹ–vừa, "
                    "tuyệt đối không nín thở khi dùng sức (tránh nghiệm pháp Valsalva) và khởi động kỹ."
                ),
                source_ref="ADA 2024 Ch. 5 / QĐ 5481/QĐ-BYT (M007)",
            )
        )

    if any(tok in c for c in comorbidities for tok in ("ckd", "thận", "renal", "nephropathy")):
        alerts.append(
            ExerciseSafetyAlertItem(
                code="CKD_SUPERVISION_NOTE",
                level="warning",
                title="Lưu ý bệnh thận mạn (CKD)",
                detail=(
                    "Hồ sơ có ghi nhận bệnh thận mạn: chỉ nên thực hiện các bài tập vận động nhẹ nhàng "
                    "trong giới hạn đã được bác sĩ điều trị cho phép; dừng ngay khi mệt hoặc khó thở."
                ),
                source_ref="WHO 2020 Chronic Conditions (M005) / QĐ 5481/QĐ-BYT",
            )
        )

    if any(tok in c for c in comorbidities for tok in ("retinopathy", "võng mạc")):
        alerts.append(
            ExerciseSafetyAlertItem(
                code="RETINOPATHY_PRECAUTION",
                level="critical",
                title="Cảnh báo bệnh võng mạc đái tháo đường",
                detail=(
                    "Tránh hoàn toàn các bài tập kháng lực mạnh, cúi gập đầu sâu hoặc nín thở gắng sức; "
                    "cần được bác sĩ chuyên khoa mắt đánh giá trước khi tập."
                ),
                source_ref="ADA 2024 Section 5 & 12 (K006 / M002)",
            )
        )

    if any(tok in c for c in comorbidities for tok in ("neuropathy", "thần kinh ngoại biên")):
        alerts.append(
            ExerciseSafetyAlertItem(
                code="NEUROPATHY_FOOT_CARE",
                level="warning",
                title="Cảnh báo biến chứng thần kinh ngoại biên",
                detail=(
                    "Kiểm tra kỹ bàn chân trước và sau khi tập, đi giày êm vừa vặn; ưu tiên bài tập "
                    "không chịu tải trọng mạnh lên chân (như Dang/Vươn tay khi ngồi) nếu có tê bì bàn chân."
                ),
                source_ref="ADA 2024 Section 5 & 12 (K007–K008 / M002)",
            )
        )

    if not alerts:
        alerts.append(
            ExerciseSafetyAlertItem(
                code="LIGHT_EXERCISE_ELIGIBLE",
                level="info",
                title="Phù hợp với vận động nhẹ tại nhà",
                detail=(
                    "WHO và ADA khuyến nghị người trưởng thành mắc đái tháo đường type 2 duy trì "
                    "tối thiểu 150 phút vận động cường độ vừa mỗi tuần và đứng dậy vận động nhẹ mỗi 30 phút ngồi lâu."
                ),
                source_ref="WHO 2020 (M005) / ADA 2024 (M003)",
            )
        )

    return ExerciseSafetyCheckResponse(
        can_proceed_light_exercise=can_proceed,
        pre_exercise_checklist=[
            "Cơ thể tỉnh táo, không chóng mặt, không đau ngực hoặc khó thở bất thường.",
            "Không đang trong tình trạng hạ đường huyết (đường huyết >= 70 mg/dL hay 3,9 mmol/L nếu có đo trước tập).",
            "Không có vết loét hở hoặc đau cấp tính ở bàn chân; không gian tập phẳng, đủ ánh sáng và không trơn trượt.",
            "Đã chuẩn bị sẵn nước lọc và nguồn đường hấp thu nhanh (nếu đang dùng insulin hoặc sulfonylurea).",
        ],
        emergency_stop_signs=[
            "Đau thắt ngực, tức ngực hoặc đau lan lên vai, cổ, hàm (K028).",
            "Chóng mặt, hoa mắt, vã mồ hôi lạnh, run tay chân, tim đập nhanh bất thường (dấu hiệu hạ đường huyết — K029).",
            "Khó thở tăng dần, mất thăng bằng hoặc đau nhói khớp/cơ đột ngột.",
        ],
        hypoglycemia_guidance=(
            "Nếu xuất hiện triệu chứng hạ đường huyết hoặc đường huyết < 70 mg/dL (3,9 mmol/L): "
            "ngừng tập ngay, áp dụng quy tắc 15–15 (bổ sung 15g carbohydrate hấp thu nhanh như 1/2 ly nước trái cây "
            "hoặc 3–4 viên đường glucose, đo lại sau 15 phút) và liên hệ cơ sở y tế nếu không cải thiện (ADA 2024 Ch. 6 / M008)."
        ),
        profile_alerts=alerts,
        clinical_disclaimer=EXERCISE_CLINICAL_DISCLAIMER,
    )


def _to_session_response(session_obj: ExerciseSession) -> ExerciseSessionResponse:
    return ExerciseSessionResponse(
        id=session_obj.id,
        user_id=session_obj.user_id,
        exercise_type_id=session_obj.exercise_type_id,
        exercise_code=session_obj.exercise_type.code,
        exercise_name_vi=session_obj.exercise_type.name_vi,
        input_mode=session_obj.input_mode,
        started_at=session_obj.started_at,
        ended_at=session_obj.ended_at,
        duration_sec=session_obj.duration_sec,
        rep_count=session_obj.rep_count,
        valid_rep_count=session_obj.valid_rep_count,
        posture_score=round(float(session_obj.posture_score), 1),
        low_visibility_ratio=round(float(session_obj.low_visibility_ratio), 3),
        stopped_reason=session_obj.stopped_reason,
        notes=session_obj.notes,
        feedback_events=list(session_obj.feedback_events),
        created_at=session_obj.created_at,
    )


def create_exercise_session(
    db: Session,
    user_id: uuid.UUID,
    payload: ExerciseSessionCreate,
) -> ExerciseSessionResponse:
    seed_default_exercises_if_empty(db)

    ex_type: Optional[ExerciseType] = None
    if payload.exercise_type_id is not None:
        ex_type = db.get(ExerciseType, payload.exercise_type_id)
    elif payload.exercise_code:
        ex_type = db.scalars(
            select(ExerciseType).where(ExerciseType.code == payload.exercise_code.strip())
        ).first()

    if not ex_type:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài tập yêu cầu trong danh mục hệ thống.",
        )

    session_obj = ExerciseSession(
        user_id=user_id,
        exercise_type_id=ex_type.id,
        input_mode=payload.input_mode,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
        duration_sec=payload.duration_sec,
        rep_count=payload.rep_count,
        valid_rep_count=payload.valid_rep_count,
        posture_score=round(float(payload.posture_score), 1),
        low_visibility_ratio=round(float(payload.low_visibility_ratio), 3),
        stopped_reason=payload.stopped_reason,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(session_obj)
    db.flush()

    for fb in payload.feedback_events:
        db.add(
            ExerciseFeedback(
                session_id=session_obj.id,
                error_code=fb.error_code.strip(),
                message_vi=fb.message_vi.strip(),
                severity=fb.severity,
                occurrence_count=fb.occurrence_count,
                first_seen_sec=fb.first_seen_sec,
            )
        )

    db.commit()

    loaded = db.scalars(
        select(ExerciseSession)
        .options(
            joinedload(ExerciseSession.exercise_type),
            joinedload(ExerciseSession.feedback_events),
        )
        .where(ExerciseSession.id == session_obj.id)
    ).unique().one()

    return _to_session_response(loaded)


def list_exercise_sessions(
    db: Session,
    user_id: uuid.UUID,
    exercise_code: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> ExerciseSessionListResponse:
    base_stmt = select(ExerciseSession).where(ExerciseSession.user_id == user_id)
    if exercise_code:
        base_stmt = base_stmt.join(ExerciseType).where(
            ExerciseType.code == exercise_code.strip()
        )

    total = db.scalar(
        select(func.count()).select_from(base_stmt.subquery())
    ) or 0

    stmt = (
        base_stmt.options(
            joinedload(ExerciseSession.exercise_type),
            joinedload(ExerciseSession.feedback_events),
        )
        .order_by(ExerciseSession.started_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list(db.scalars(stmt).unique().all())

    return ExerciseSessionListResponse(
        items=[_to_session_response(r) for r in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def delete_exercise_session(
    db: Session, session_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    session_obj = db.get(ExerciseSession, session_id)
    if not session_obj:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy buổi tập '{session_id}'.",
        )
    if session_obj.user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền xóa buổi tập của người dùng khác.",
        )
    db.delete(session_obj)
    db.commit()


def get_exercise_stats(
    db: Session, user_id: uuid.UUID, days: int = 7
) -> ExerciseWeeklyStatsResponse:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(ExerciseSession)
        .options(joinedload(ExerciseSession.feedback_events))
        .where(
            ExerciseSession.user_id == user_id,
            ExerciseSession.started_at >= cutoff,
        )
    )
    sessions = list(db.scalars(stmt).unique().all())

    total_sessions = len(sessions)
    total_reps = sum(s.rep_count for s in sessions)
    total_valid_reps = sum(s.valid_rep_count for s in sessions)
    total_duration_sec = sum(s.duration_sec for s in sessions)
    total_duration_min = round(total_duration_sec / 60.0, 1)
    weekly_goal = 150
    goal_progress_pct = round(min(100.0, (total_duration_min / weekly_goal) * 100.0), 1)
    emergency_stops = sum(
        1 for s in sessions if s.stopped_reason == "emergency_safety_stop"
    )

    scored_sessions = [s.posture_score for s in sessions if s.rep_count > 0]
    avg_posture = (
        round(sum(scored_sessions) / len(scored_sessions), 1)
        if scored_sessions
        else None
    )

    error_agg: Dict[str, Dict[str, Any]] = {}
    for s in sessions:
        for fb in s.feedback_events:
            if fb.error_code not in error_agg:
                error_agg[fb.error_code] = {
                    "error_code": fb.error_code,
                    "message_vi": fb.message_vi,
                    "severity": fb.severity,
                    "count": 0,
                }
            error_agg[fb.error_code]["count"] += fb.occurrence_count

    most_common = sorted(
        error_agg.values(), key=lambda x: x["count"], reverse=True
    )[:5]

    return ExerciseWeeklyStatsResponse(
        days_window=days,
        total_sessions=total_sessions,
        total_reps=total_reps,
        total_valid_reps=total_valid_reps,
        total_duration_minutes=total_duration_min,
        weekly_goal_minutes=weekly_goal,
        goal_progress_pct=goal_progress_pct,
        avg_posture_score=avg_posture,
        emergency_stops_count=emergency_stops,
        most_common_errors=most_common,
    )
