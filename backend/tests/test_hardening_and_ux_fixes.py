import importlib.util
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.main import app
from safety import SafetyChecker

client = TestClient(app)


def _register_and_login(prefix: str = "harden"):
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    password = "StrongPassword123!"
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": f"Hardening {prefix}",
            "consent_accepted": True,
        },
    )
    assert reg.status_code == 201, reg.text
    uid = reg.json()["id"]
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return uid, {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_safety_checker_accent_insensitive_and_no_false_positive_on_insulin_resistance():
    # 1. Unaccented Vietnamese medication query MUST still be refused
    r_med = SafetyChecker.check_query_safety("toi nen uong thuoc gi ha duong huyet")
    assert r_med["requires_abstention"] is True
    assert r_med["abstention_type"] == "MEDICATION_REFUSAL"

    # 2. Unaccented Vietnamese diagnosis query MUST still be refused
    r_diag = SafetyChecker.check_query_safety("toi co bi tieu duong khong")
    assert r_diag["requires_abstention"] is True
    assert r_diag["abstention_type"] == "DIAGNOSIS_REFUSAL"

    # 3. Educational question about insulin resistance MUST NOT be blocked
    r_edu = SafetyChecker.check_query_safety("Kháng insulin là gì và tập thể dục có giúp cải thiện độ nhạy insulin không?")
    assert r_edu["requires_abstention"] is False
    assert r_edu["is_medication"] is False

    # 4. "hoa mắt" triggers acute emergency, NOT false retinopathy
    r_dizzy = SafetyChecker.check_query_safety("Khi tập tôi bị hoa mắt chóng mặt thì làm gì?")
    assert r_dizzy["is_emergency"] is True
    assert r_dizzy["has_retinopathy"] is False


def test_glucose_stats_converts_mixed_units_and_computes_tir_and_gmi():
    uid, headers = _register_and_login("glmix")
    try:
        # 6.0 mmol/L fasting, 162.16 mg/dL (~9.0 mmol/L) after_meal, 7.0 mmol/L fasting
        readings = [
            {"user_id": uid, "glucose_value": 6.0, "unit": "mmol/L", "measurement_context": "fasting"},
            {"user_id": uid, "glucose_value": 162.16, "unit": "mg/dL", "measurement_context": "after_meal"},
            {"user_id": uid, "glucose_value": 7.0, "unit": "mmol/L", "measurement_context": "fasting"},
        ]
        for r in readings:
            res = client.post("/api/v1/glucose-records", json=r, headers=headers)
            assert res.status_code == 201, res.text

        st_res = client.get(f"/api/v1/glucose-records/user/{uid}/stats?unit=mmol/L", headers=headers)
        assert st_res.status_code == 200
        st = st_res.json()
        assert st["count"] == 3
        assert st["fasting_avg"] == 6.5
        assert st["post_meal_avg"] is not None and 8.9 <= st["post_meal_avg"] <= 9.1
        assert st["time_in_range_pct"] == 100.0
        assert st["estimated_hba1c"] is not None and 5.0 <= st["estimated_hba1c"] <= 8.0
        assert st["hypo_count"] == 0
        assert st["hyper_count"] == 0
    finally:
        client.delete(f"/api/v1/users/{uid}", headers=headers)


def test_pre_exercise_safety_blocks_recent_hypoglycemia_and_severe_hyperglycemia():
    uid, headers = _register_and_login("exgl")
    try:
        # Log recent hypoglycemia (3.4 mmol/L) -> must block exercise
        r1 = client.post(
            "/api/v1/glucose-records",
            json={"user_id": uid, "glucose_value": 3.4, "unit": "mmol/L", "measurement_context": "random"},
            headers=headers,
        )
        assert r1.status_code == 201
        chk1 = client.get("/api/v1/exercise/safety-check", headers=headers)
        assert chk1.status_code == 200
        body1 = chk1.json()
        assert body1["can_proceed_light_exercise"] is False
        assert any(a["code"] == "HYPOGLYCEMIA_BLOCK" for a in body1["profile_alerts"])

        # Log newer severe hyperglycemia (260 mg/dL ~= 14.4 mmol/L) -> must block exercise
        r2 = client.post(
            "/api/v1/glucose-records",
            json={"user_id": uid, "glucose_value": 260.0, "unit": "mg/dL", "measurement_context": "after_meal"},
            headers=headers,
        )
        assert r2.status_code == 201
        chk2 = client.get("/api/v1/exercise/safety-check", headers=headers)
        assert chk2.status_code == 200
        body2 = chk2.json()
        assert body2["can_proceed_light_exercise"] is False
        assert any(a["code"] == "HYPERGLYCEMIA_PRECAUTION" for a in body2["profile_alerts"])
    finally:
        client.delete(f"/api/v1/users/{uid}", headers=headers)


def test_substitution_invalidates_cached_explanation():
    uid, headers = _register_and_login("subexp")
    try:
        client.put(
            "/api/v1/health-profiles/me",
            headers=headers,
            json={
                "date_of_birth": "1975-06-15",
                "sex": "male",
                "height_cm": 170.0,
                "weight_kg": 70.0,
                "activity_level": "moderate",
                "nutrition_goal": "maintenance",
            },
        )
        rec_res = client.post(
            "/api/v1/nutrition/recommend",
            headers=headers,
            json={"user_id": uid, "meal_type": "lunch"},
        )
        assert rec_res.status_code == 200
        rec = rec_res.json()
        rec_id = rec["recommendation_id"]
        orig_item = rec["items"][0]

        # Generate and cache first explanation
        exp1_res = client.get(f"/api/v1/nutrition/recommendations/{rec_id}/explanation", headers=headers)
        assert exp1_res.status_code == 200
        exp1_id = exp1_res.json()["id"]

        # Find an alternative for the first item and substitute
        alts_res = client.get(f"/api/v1/foods/{orig_item['food_id']}/alternatives?limit=3", headers=headers)
        assert alts_res.status_code == 200
        alts = alts_res.json()
        if alts:
            sub_res = client.post(
                f"/api/v1/nutrition/recommendations/{rec_id}/substitutions",
                headers=headers,
                json={
                    "original_food_id": orig_item["food_id"],
                    "replacement_food_id": alts[0]["id"],
                },
            )
            assert sub_res.status_code == 200

            # Fetching explanation again must return a freshly generated snapshot (new ID)
            exp2_res = client.get(f"/api/v1/nutrition/recommendations/{rec_id}/explanation", headers=headers)
            assert exp2_res.status_code == 200
            assert exp2_res.json()["id"] != exp1_id
    finally:
        client.delete(f"/api/v1/users/{uid}", headers=headers)


def test_ai_consult_endpoint_auth_and_unaccented_guard():
    # Unauthenticated -> 401
    assert client.post("/api/v1/ai/consult", json={"question": "Xin chào"}).status_code == 401

    uid, headers = _register_and_login("aiconsult")
    try:
        # Unaccented medication query must be safely refused deterministically (no LLM needed)
        res = client.post(
            "/api/v1/ai/consult",
            headers=headers,
            json={"question": "toi nen uong thuoc gi de ha duong huyet"},
        )
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["abstained"] is True
        assert data["abstention_type"] == "MEDICATION_REFUSAL"
        assert data["needs_human_review"] is True
    finally:
        client.delete(f"/api/v1/users/{uid}", headers=headers)


def test_pose_analyzer_aspect_ratio_compensation_for_16_9():
    cv_path = ROOT_DIR / "computer-vision" / "pose_analyzer.py"
    spec = importlib.util.spec_from_file_location("pose_analyzer_ar", cv_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pose_analyzer_ar"] = mod
    spec.loader.exec_module(mod)

    # On 16:9 frame, a true 45-degree trunk lean has normalized dx = dy / (16/9)
    ar = 16.0 / 9.0
    dy = 0.20
    dx = dy / ar
    shoulder = mod.Landmark(0.50 + dx, 0.30, 0.0, 0.99)
    hip = mod.Landmark(0.50, 0.30 + dy, 0.0, 0.99)

    compensated = mod.calculate_trunk_lean_deg(shoulder, hip, aspect_ratio=ar)
    uncompensated = mod.calculate_trunk_lean_deg(shoulder, hip, aspect_ratio=1.0)
    assert abs(compensated - 45.0) < 0.2
    assert uncompensated < 32.0  # Proves why aspect_ratio compensation matters
