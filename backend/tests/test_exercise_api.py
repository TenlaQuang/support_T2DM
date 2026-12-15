import importlib.util
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _register_and_auth_headers(prefix: str = "exuser") -> tuple[str, dict]:
    email = f"{prefix}.{uuid.uuid4().hex[:8]}@example.com"
    password = "TestPassword#2026"
    r_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": f"Test {prefix}",
            "consent_accepted": True,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert r_login.status_code == 200, r_login.text
    data = r_login.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _cleanup_user(user_id: str, headers: dict) -> None:
    client.delete(f"/api/v1/users/{user_id}", headers=headers)


def test_exercise_types_catalog_seeds_four_safe_t2dm_exercises():
    uid, headers = _register_and_auth_headers("extypes")
    try:
        res = client.get("/api/v1/exercise/types", headers=headers)
        assert res.status_code == 200
        items = res.json()
        codes = {x["code"] for x in items}
        assert {"mini_squat", "calf_raise", "arm_raise", "marching_in_place"}.issubset(codes)
        for ex in items:
            assert ex["camera_guidance"]
            assert len(ex["instructions"]) >= 3
            assert ex["target_reps_default"] >= 8
    finally:
        _cleanup_user(uid, headers)


def test_exercise_pre_safety_check_reflects_comorbidities():
    uid, headers = _register_and_auth_headers("exsafety")
    try:
        r_hp = client.put(
            "/api/v1/health-profiles/me",
            headers=headers,
            json={
                "date_of_birth": "1972-04-10",
                "sex": "male",
                "height_cm": 168.0,
                "weight_kg": 72.0,
                "activity_level": "light",
                "comorbidities": ["hypertension", "retinopathy", "neuropathy"],
            },
        )
        assert r_hp.status_code == 200

        res = client.get("/api/v1/exercise/safety-check", headers=headers)
        assert res.status_code == 200
        body = res.json()
        alert_codes = {a["code"] for a in body["profile_alerts"]}
        assert "HTN_BREATHING_PRECAUTION" in alert_codes
        assert "RETINOPATHY_PRECAUTION" in alert_codes
        assert "NEUROPATHY_FOOT_CARE" in alert_codes
        assert len(body["pre_exercise_checklist"]) >= 4
        assert len(body["emergency_stop_signs"]) >= 3
        assert "15–15" in body["hypoglycemia_guidance"]
    finally:
        _cleanup_user(uid, headers)


def test_exercise_session_crud_stats_and_cross_user_isolation():
    uid1, headers1 = _register_and_auth_headers("exowner")
    uid2, headers2 = _register_and_auth_headers("exother")
    try:
        now = datetime.now(timezone.utc)
        payload = {
            "exercise_code": "mini_squat",
            "input_mode": "webcam",
            "started_at": (now - timedelta(minutes=8)).isoformat(),
            "ended_at": now.isoformat(),
            "duration_sec": 480,
            "rep_count": 12,
            "valid_rep_count": 10,
            "posture_score": 88.5,
            "low_visibility_ratio": 0.04,
            "stopped_reason": "completed",
            "notes": "Tập nhẹ nhàng sau bữa tối 30 phút.",
            "feedback_events": [
                {
                    "error_code": "TRUNK_LEAN_EXCESSIVE",
                    "message_vi": "Lưng đang nghiêng về trước quá nhiều.",
                    "severity": "warning",
                    "occurrence_count": 2,
                    "first_seen_sec": 42.5,
                }
            ],
        }
        r_create = client.post("/api/v1/exercise/sessions", json=payload, headers=headers1)
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()
        session_id = created["id"]
        assert created["exercise_code"] == "mini_squat"
        assert created["rep_count"] == 12
        assert created["valid_rep_count"] == 10
        assert len(created["feedback_events"]) == 1

        # List own sessions
        r_list = client.get("/api/v1/exercise/sessions", headers=headers1)
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 1

        # Weekly stats vs WHO 150 min/week
        r_stats = client.get("/api/v1/exercise/stats?days=7", headers=headers1)
        assert r_stats.status_code == 200
        st = r_stats.json()
        assert st["total_sessions"] == 1
        assert st["total_reps"] == 12
        assert st["total_duration_minutes"] == 8.0
        assert st["weekly_goal_minutes"] == 150
        assert st["most_common_errors"][0]["error_code"] == "TRUNK_LEAN_EXCESSIVE"

        # Cross-user deletion must return 403
        r_forbid = client.delete(f"/api/v1/exercise/sessions/{session_id}", headers=headers2)
        assert r_forbid.status_code == 403

        # Owner can delete
        r_del = client.delete(f"/api/v1/exercise/sessions/{session_id}", headers=headers1)
        assert r_del.status_code == 200
    finally:
        _cleanup_user(uid1, headers1)
        _cleanup_user(uid2, headers2)


def test_exercise_session_rejects_invalid_valid_rep_count():
    uid, headers = _register_and_auth_headers("exinvalid")
    try:
        now = datetime.now(timezone.utc)
        r = client.post(
            "/api/v1/exercise/sessions",
            headers=headers,
            json={
                "exercise_code": "arm_raise",
                "input_mode": "video_upload",
                "started_at": (now - timedelta(minutes=2)).isoformat(),
                "ended_at": now.isoformat(),
                "duration_sec": 120,
                "rep_count": 5,
                "valid_rep_count": 8,  # Invalid: > rep_count
                "posture_score": 90.0,
            },
        )
        assert r.status_code == 422
    finally:
        _cleanup_user(uid, headers)


def _load_pose_analyzer_module():
    import sys

    cv_path = Path(__file__).resolve().parents[2] / "computer-vision" / "pose_analyzer.py"
    spec = importlib.util.spec_from_file_location("pose_analyzer", cv_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pose_analyzer"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_pose_analyzer_mini_squat_counts_reps_and_pauses_on_low_visibility():
    mod = _load_pose_analyzer_module()
    LM = mod.LM
    Landmark = mod.Landmark

    def make_pose(knee_angle_mode: str, vis: float = 0.95, excessive_lean: bool = False):
        lms = [Landmark(0.5, 0.5, 0.0, vis) for _ in range(33)]
        # Upright standing vs flexed squat coordinates (side view)
        if knee_angle_mode == "standing":
            lms[LM["LEFT_SHOULDER"]] = Landmark(0.50, 0.25, 0.0, vis)
            lms[LM["LEFT_HIP"]] = Landmark(0.50, 0.50, 0.0, vis)
            lms[LM["LEFT_KNEE"]] = Landmark(0.50, 0.72, 0.0, vis)
            lms[LM["LEFT_ANKLE"]] = Landmark(0.50, 0.94, 0.0, vis)
        else:
            # Flexed knee (~115 deg)
            lms[LM["LEFT_SHOULDER"]] = Landmark(0.75 if excessive_lean else 0.53, 0.34, 0.0, vis)
            lms[LM["LEFT_HIP"]] = Landmark(0.45, 0.56, 0.0, vis)
            lms[LM["LEFT_KNEE"]] = Landmark(0.60, 0.72, 0.0, vis)
            lms[LM["LEFT_ANKLE"]] = Landmark(0.50, 0.94, 0.0, vis)
        return lms

    analyzer = mod.ExercisePoseAnalyzer("mini_squat")

    # Rep 1: clean squat
    r1 = analyzer.process_frame(make_pose("standing"))
    assert r1.phase == "ready"
    r2 = analyzer.process_frame(make_pose("squat"))
    assert r2.phase == "active"
    r3 = analyzer.process_frame(make_pose("standing"))
    assert r3.rep_count == 1
    assert r3.valid_rep_count == 1

    # Low visibility frame must pause and NEVER increment reps
    r_low = analyzer.process_frame(make_pose("squat", vis=0.2))
    assert r_low.is_low_visibility is True
    assert r_low.phase == "paused_low_visibility"
    assert r_low.rep_count == 1

    # Rep 2: squat with excessive forward trunk lean -> counted in rep_count, NOT valid_rep_count
    r4 = analyzer.process_frame(make_pose("squat", excessive_lean=True))
    assert "TRUNK_LEAN_EXCESSIVE" in r4.active_errors
    r5 = analyzer.process_frame(make_pose("standing"))
    assert r5.rep_count == 2
    assert r5.valid_rep_count == 1


def test_pose_analyzer_arm_raise_counts_reps_and_detects_asymmetry():
    mod = _load_pose_analyzer_module()
    LM = mod.LM
    Landmark = mod.Landmark

    def make_arm_pose(raised: bool, asymmetric: bool = False):
        lms = [Landmark(0.5, 0.5, 0.0, 0.95) for _ in range(33)]
        lms[LM["LEFT_SHOULDER"]] = Landmark(0.42, 0.30, 0.0, 0.95)
        lms[LM["RIGHT_SHOULDER"]] = Landmark(0.58, 0.30, 0.0, 0.95)
        lms[LM["LEFT_HIP"]] = Landmark(0.44, 0.60, 0.0, 0.95)
        lms[LM["RIGHT_HIP"]] = Landmark(0.56, 0.60, 0.0, 0.95)
        if not raised:
            lms[LM["LEFT_ELBOW"]] = Landmark(0.40, 0.50, 0.0, 0.95)
            lms[LM["RIGHT_ELBOW"]] = Landmark(0.60, 0.50, 0.0, 0.95)
        else:
            lms[LM["LEFT_ELBOW"]] = Landmark(0.22, 0.26, 0.0, 0.95)  # ~100 deg
            lms[LM["RIGHT_ELBOW"]] = (
                Landmark(0.66, 0.44, 0.0, 0.95) if asymmetric else Landmark(0.78, 0.26, 0.0, 0.95)
            )
        return lms

    analyzer = mod.ExercisePoseAnalyzer("arm_raise")
    analyzer.process_frame(make_arm_pose(False))
    r_up = analyzer.process_frame(make_arm_pose(True))
    assert r_up.phase == "active"
    r_down = analyzer.process_frame(make_arm_pose(False))
    assert r_down.rep_count == 1
    assert r_down.valid_rep_count == 1

    r_asym = analyzer.process_frame(make_arm_pose(True, asymmetric=True))
    assert "SHOULDER_ASYMMETRY" in r_asym.active_errors
