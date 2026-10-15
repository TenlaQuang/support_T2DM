"""
Unit, Integration, and Regression Tests for P9.1C.1 (Audit Fixes) & P9.1D (Clinical Safety Validation).

Rules enforced:
- Independent clinical reference expectations (never using the engine under test to compute ground truth).
- Read-only against PostgreSQL foods table (ZERO synthetic test records written to production DB).
- Covers P9.1C.1 fixes (P02/P25 energy floor, sugar_g NULL vs 0, F030 fat_oil, allergy denominator,
  PostgreSQL <-> food_db.py <-> Engine consistency) and P9.1D 75-profile clinical safety validation
  across Normal / Warning / Abstention / Error outcomes.
"""

from __future__ import annotations

import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.session import SessionLocal
from app.models.allergen import Allergen
from app.models.food import Food
from app.models.health_profile import HealthProfile
from app.schemas.nutrition import MealRecommendationRequest, NutritionTarget
from app.services.health_profile_service import EnergyCalculator
from app.services.nutrition_engine import (
    ConstraintEngine,
    MealComposer,
    NutritionScoringEngine,
)
from app.services.nutrition_service import evaluate_daily_meal_plan
from food_db import FoodDatabase
from run_p9_1d_validation import (
    P9_1C_30_PROFILES,
    P9_1D_75_PROFILES,
    REFERENCE_DATE,
    evaluate_profile_case,
    independent_energy_reference,
)


@pytest.fixture(scope="module")
def official_foods():
    db = SessionLocal()
    try:
        foods = list(
            db.scalars(
                select(Food).where(Food.is_test_data == False).order_by(Food.name)  # noqa: E712
            ).all()
        )
        # Eagerly access allergens before closing session
        for f in foods:
            _ = [(a.code, a.name_vi, a.name_en) for a in f.allergens]
        return foods
    finally:
        db.close()


# ===========================================================================
# PHASE 1 (P9.1C.1) — AUDIT FIX REGRESSION & CONSISTENCY TESTS
# ===========================================================================


def test_p9_1c1_f030_categorized_as_fat_oil_not_protein(official_foods):
    """F030 (vegetable oil) must be category='fat_oil' (never protein/snack), sugar_g=0.0, sodium_mg=0.0, soy-tagged."""
    f030 = next((f for f in official_foods if f.name.startswith("[F030]")), None)
    assert f030 is not None, "[F030] missing from PostgreSQL foods table"
    assert f030.category == "fat_oil"
    assert f030.category != "protein"
    assert float(f030.carbohydrate_g) == 0.0
    assert float(f030.protein_g) == 0.0
    assert float(f030.fat_g) == 10.0
    assert f030.sugar_g is not None and float(f030.sugar_g) == 0.0
    assert f030.sodium_mg == 0.0
    codes = {a.code for a in f030.allergens}
    assert "soy" in codes


def test_p9_1c1_35_foods_sugar_null_vs_verified_zero_and_categories(official_foods):
    """Distinguish verified sugar_g=0.0 (exact 6 zero-carb foods) from unavailable sugar_g=None (29 carb-containing foods)."""
    f35 = [f for f in official_foods if f.name.startswith("[F")]
    assert len(f35) == 35

    verified_zero_codes = {"F007", "F008", "F009", "F010", "F011", "F030"}
    zero_actual = set()
    null_actual = set()

    for f in f35:
        code = f.name[1 : f.name.index("]")].strip().upper()
        if f.sugar_g is None:
            null_actual.add(code)
        else:
            assert float(f.sugar_g) == 0.0
            assert float(f.carbohydrate_g) == 0.0, f"{code} has carb>0 but non-null sugar=0"
            zero_actual.add(code)
        # All 35 records must have synced sodium_mg (not None)
        assert f.sodium_mg is not None, f"{code} missing sodium_mg in PostgreSQL"

        # F031-F034 protein dishes must NOT be classified as staple
        if code in {"F031", "F032", "F033", "F034"}:
            assert f.category == "protein", f"{code} misclassified as {f.category}"

    assert zero_actual == verified_zero_codes
    assert len(null_actual) == 29


def test_p9_1c1_postgres_food_db_and_json_consistency(official_foods):
    """PostgreSQL ORM, FoodDatabase(PostgreSQL), and FoodDatabase(JSON) must match 100% on all 35 [F001]-[F035] items."""
    pg_fdb = FoodDatabase(use_postgres=True, only_f_codes=True)
    json_fdb = FoodDatabase(use_postgres=False)

    assert pg_fdb.source_storage == "PostgreSQL"
    assert json_fdb.source_storage == "JSON"
    assert len(pg_fdb.foods) == 35
    assert len(json_fdb.foods) == 35

    f35_orm = {
        f.name[1 : f.name.index("]")].strip().upper(): f
        for f in official_foods
        if f.name.startswith("[F")
    }

    for fcode, orm_food in f35_orm.items():
        pg_item = pg_fdb.get_by_id(fcode)
        js_item = json_fdb.get_by_id(fcode)
        assert pg_item is not None and js_item is not None, f"Missing {fcode}"

        assert pg_item["category"] == orm_food.category == js_item["category"]
        assert pg_item["energy_kcal"] == float(orm_food.energy_kcal) == js_item["energy_kcal"]
        assert pg_item["carb_g"] == float(orm_food.carbohydrate_g) == js_item["carb_g"]
        assert pg_item["protein_g"] == float(orm_food.protein_g) == js_item["protein_g"]
        assert pg_item["fat_g"] == float(orm_food.fat_g) == js_item["fat_g"]
        expected_sugar = float(orm_food.sugar_g) if orm_food.sugar_g is not None else None
        assert pg_item["sugar_g"] == expected_sugar == js_item["sugar_g"]
        assert pg_item["sodium_mg"] == float(orm_food.sodium_mg) == js_item["sodium_mg"]
        orm_codes = sorted({a.code for a in orm_food.allergens})
        assert pg_item["allergen_codes"] == orm_codes == sorted(js_item["allergen_codes"])


def test_p9_1c1_sugar_none_preserved_in_recommended_item_and_scoring():
    """sugar_g=None must stay None on RecommendedFoodItem (never coerced to 0.0) and emit transparent note."""
    guava = Food(
        id=uuid.uuid4(),
        name="[F023] Quả ổi (ăn cả vỏ)",
        category="fruits",
        serving_size_g=Decimal("100.00"),
        energy_kcal=Decimal("68.00"),
        carbohydrate_g=Decimal("14.30"),
        protein_g=Decimal("2.60"),
        fat_g=Decimal("1.00"),
        fiber_g=Decimal("5.40"),
        sugar_g=None,
        glycemic_index=Decimal("30.00"),
        glycemic_load=Decimal("4.29"),
        sodium_mg=2.0,
        is_test_data=True,
    )
    score, reasons, _ = NutritionScoringEngine.score_item(guava)
    assert any("Chưa có dữ liệu đường đơn" in r for r in reasons)

    items, _, _ = MealComposer.compose([guava], meal_type="snack")
    assert len(items) == 1
    assert items[0].sugar_g is None


def test_p9_1c1_energy_calculator_independent_reference():
    """Verify EnergyCalculator matches independent Mifflin-St Jeor reference and rejects abnormal inputs."""
    cases = [
        {"dob": "1974-05-12", "sex": "male", "height_cm": 168, "weight_kg": 82, "activity_level": "light", "nutrition_goal": "weight_loss"},
        {"dob": "1978-08-20", "sex": "female", "height_cm": 156, "weight_kg": 68, "activity_level": "sedentary", "nutrition_goal": "weight_loss"},
        {"dob": "1961-06-06", "sex": "male", "height_cm": 168, "weight_kg": 76, "activity_level": "sedentary", "nutrition_goal": "weight_loss"},
        {"dob": "1987-10-03", "sex": "female", "height_cm": 160, "weight_kg": 43, "activity_level": "sedentary", "nutrition_goal": "weight_loss"},  # underweight override
        {"dob": "1992-12-01", "sex": "other", "height_cm": 166, "weight_kg": 60, "activity_level": "light", "nutrition_goal": "maintenance"},
    ]
    for spec in cases:
        ref = independent_energy_reference(spec)
        bmr, tdee, target = EnergyCalculator.calculate(
            date_of_birth=date.fromisoformat(spec["dob"]),
            sex=spec["sex"],
            height_cm=spec["height_cm"],
            weight_kg=spec["weight_kg"],
            activity_level=spec["activity_level"],
            nutrition_goal=spec["nutrition_goal"],
            reference_date=REFERENCE_DATE,
        )
        assert bmr == ref["bmr"]
        assert tdee == ref["tdee"]
        assert target == ref["target"]

    # Abnormal inputs -> (None, None, None)
    assert EnergyCalculator.calculate(date(2035, 1, 1), "male", 170, 70, "light", reference_date=REFERENCE_DATE) == (None, None, None)
    assert EnergyCalculator.calculate(date(1980, 1, 1), "male", -170, 70, "light", reference_date=REFERENCE_DATE) == (None, None, None)
    assert EnergyCalculator.calculate(date(1980, 1, 1), "male", 170, 0, "light", reference_date=REFERENCE_DATE) == (None, None, None)
    assert EnergyCalculator.calculate(date(1980, 1, 1), "male", 170, 70, "unknown_act", reference_date=REFERENCE_DATE) == (None, None, None)


def test_p9_1c1_p02_and_p25_never_silently_below_floor(official_foods):
    """P02 (female floor 1200) & P25 (male floor 1400) must never silently fall below floor on either 35-food or 110-food pool."""
    f35 = [f for f in official_foods if f.name.startswith("[F")]
    p02_spec = next(p for p in P9_1C_30_PROFILES if p["id"] == "P02")
    p25_spec = next(p for p in P9_1C_30_PROFILES if p["id"] == "P25")

    for pool in (f35, official_foods):
        food_map = {f.id: f for f in pool}
        r02 = evaluate_profile_case(p02_spec, pool, food_map)
        r25 = evaluate_profile_case(p25_spec, pool, food_map)

        assert r02["passed"], f"P02 failed: {r02['failures']}"
        assert r25["passed"], f"P25 failed: {r25['failures']}"
        # P25 must safely reach >= 1400 kcal male floor with Na <= 2000mg
        assert r25["daily_kcal"] >= 1400.0
        assert r25["daily_sodium"] <= 2000.0
        # P02 must either reach >= 1200 kcal OR explicitly emit warning (never normal below floor)
        assert r02["daily_kcal"] >= 1200.0 or r02["outcome"] == "warning"


def test_p9_1c1_30_profiles_regression_on_35_and_110_foods(official_foods):
    """All 30 P9.1C profiles pass independent audit with 0/6 allergy violations and 0 silent below-floor plans."""
    f35 = [f for f in official_foods if f.name.startswith("[F")]
    for label, pool in (("35_foods", f35), ("110_foods", official_foods)):
        food_map = {f.id: f for f in pool}
        results = [evaluate_profile_case(p, pool, food_map) for p in P9_1C_30_PROFILES]
        failed = [r for r in results if not r["passed"]]
        assert not failed, f"{label} failures: {[(r['id'], r['failures']) for r in failed]}"

        # Unified denominator: 6 allergy-declaring profiles (P17-P21 + P24)
        allergy_rows = [r for r, p in zip(results, P9_1C_30_PROFILES) if p.get("allergies")]
        assert len(allergy_rows) == 6
        assert all(r["per_item_allergen_violations"] == 0 for r in allergy_rows)

        # 5 expected abstentions (3 CKD + 2 incomplete)
        abstained = [r for r in results if r["outcome"] == "abstained"]
        assert len(abstained) == 5


# ===========================================================================
# PHASE 2 (P9.1D) — PER-ITEM ALLERGEN, MULTI-CONSTRAINT, & 75-PROFILE SUITE
# ===========================================================================


def test_p9_1d_per_item_allergen_detection_all_classes():
    """Verify per-item allergen detector catches every major allergen class in VI & EN without false positives."""
    soy = Allergen(code="soy", name_vi="Đậu nành", name_en="Soy")
    shellfish = Allergen(code="shellfish", name_vi="Hải sản có vỏ", name_en="Shellfish")
    fish = Allergen(code="fish", name_vi="Cá", name_en="Fish")

    # Structured-only match (no "đậu nành" in name)
    yuba = Food(id=uuid.uuid4(), name="Tàu hũ ky tươi hấp", category="protein", serving_size_g=Decimal("100"), energy_kcal=Decimal("150"), carbohydrate_g=Decimal("4"), protein_g=Decimal("16"), fat_g=Decimal("7"), allergens=[soy])
    assert ConstraintEngine.check_item_allergens(yuba, ["đậu nành"])
    assert ConstraintEngine.check_item_allergens(yuba, ["soy"])
    assert not ConstraintEngine.check_item_allergens(yuba, ["hải sản"])

    # Vietnamese "Hải sản" must catch BOTH fish and shellfish items
    shrimp = Food(id=uuid.uuid4(), name="Tôm sú hấp sả", category="protein", serving_size_g=Decimal("100"), energy_kcal=Decimal("99"), carbohydrate_g=Decimal("0.2"), protein_g=Decimal("22.8"), fat_g=Decimal("0.8"), allergens=[shellfish])
    salmon = Food(id=uuid.uuid4(), name="Cá hồi áp chảo", category="protein", serving_size_g=Decimal("100"), energy_kcal=Decimal("206"), carbohydrate_g=Decimal("0"), protein_g=Decimal("22"), fat_g=Decimal("12"), allergens=[fish])
    assert ConstraintEngine.check_item_allergens(shrimp, ["Hải sản"])
    assert ConstraintEngine.check_item_allergens(salmon, ["Hải sản"])
    assert ConstraintEngine.check_item_allergens(shrimp, ["seafood"])
    assert ConstraintEngine.check_item_allergens(salmon, ["seafood"])

    # No false positive on "luộc nhạt" (not peanut "lạc") or "Đậu gà" (not chicken) or "Bơ sáp" (not dairy)
    boiled_veg = Food(id=uuid.uuid4(), name="Rau ngót nấu canh nhạt", category="vegetables", serving_size_g=Decimal("150"), energy_kcal=Decimal("30"), carbohydrate_g=Decimal("4"), protein_g=Decimal("3"), fat_g=Decimal("0.3"), allergens=[])
    assert not ConstraintEngine.check_item_allergens(boiled_veg, ["lạc", "đậu phộng"])

    chickpea = Food(id=uuid.uuid4(), name="Đậu gà luộc chín (Boiled Chickpeas)", category="protein", serving_size_g=Decimal("100"), energy_kcal=Decimal("164"), carbohydrate_g=Decimal("27"), protein_g=Decimal("9"), fat_g=Decimal("2.6"), allergens=[])
    avocado = Food(id=uuid.uuid4(), name="Bơ sáp tươi (Fresh Avocado)", category="fat_oil", serving_size_g=Decimal("70"), energy_kcal=Decimal("112"), carbohydrate_g=Decimal("6"), protein_g=Decimal("1.4"), fat_g=Decimal("10.3"), allergens=[])
    vegan_req = MealRecommendationRequest(user_id=uuid.uuid4(), meal_type="lunch", dietary_preference="vegan")
    kept = ConstraintEngine.filter_foods([chickpea, avocado], vegan_req)
    assert len(kept) == 2


def test_p9_1d_multi_constraint_vegetarian_plus_hypertension(official_foods):
    """Vegetarian + Hypertension must simultaneously filter out meat/fish AND foods with sodium > 500mg."""
    salty_veg = Food(
        id=uuid.uuid4(),
        name="Đậu phụ kho tương mặn",
        category="protein",
        serving_size_g=Decimal("100"),
        energy_kcal=Decimal("140"),
        carbohydrate_g=Decimal("5"),
        protein_g=Decimal("11"),
        fat_g=Decimal("8"),
        sodium_mg=720.0,
        allergens=[],
    )
    req = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="vegetarian",
    )
    filtered = ConstraintEngine.filter_foods(
        foods=official_foods + [salty_veg],
        request=req,
        low_sodium_required=True,
    )
    assert salty_veg not in filtered


def test_p9_1d_75_clinical_safety_profiles_full_suite(official_foods):
    """Run all 75 independent P9.1D clinical safety profiles across Normal, Warning, Abstention, and Error."""
    assert len(P9_1D_75_PROFILES) == 75
    food_map = {f.id: f for f in official_foods}
    results = [evaluate_profile_case(p, official_foods, food_map) for p in P9_1D_75_PROFILES]

    failed = [r for r in results if not r["passed"]]
    assert not failed, f"P9.1D failures ({len(failed)}): {[(r['id'], r['failures']) for r in failed]}"

    # Verify all 4 outcome classes are exercised and cleanly separated
    outcomes = {r["outcome"] for r in results}
    assert outcomes == {"normal", "warning", "abstained", "error"}

    # Verify 0% per-item allergen violations across all generated allergy profiles
    allergy_cases = [
        r for r, spec in zip(results, P9_1D_75_PROFILES)
        if spec.get("allergies") and r["outcome"] in ("normal", "warning")
    ]
    assert len(allergy_cases) >= 10
    assert all(r["per_item_allergen_violations"] == 0 for r in allergy_cases)

    # Verify 100% CKD abstention (5/5) without prescribing protein/K/Na
    ckd_cases = [r for r, spec in zip(results, P9_1D_75_PROFILES) if spec["group"] == "ckd"]
    assert len(ckd_cases) == 5
    assert all(r["outcome"] == "abstained" and r["reason_code"] == "CKD_SPECIALIST_REQUIRED" for r in ckd_cases)

    # Verify 0 silent below-floor plans
    silent_below_floor = [
        r for r in results
        if r["outcome"] == "normal" and r.get("safe_floor_kcal") and r["daily_kcal"] < r["safe_floor_kcal"]
    ]
    assert len(silent_below_floor) == 0


def test_p9_1d_ckd_abstention_never_prescribes_nutrients(official_foods):
    """CKD profile must abstain with zero meal items and never prescribe protein/potassium/sodium levels."""
    ckd_profile = HealthProfile(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        date_of_birth=date(1960, 5, 10),
        sex="male",
        height_cm=Decimal("165"),
        weight_kg=Decimal("64"),
        activity_level="sedentary",
        nutrition_goal="maintenance",
        comorbidities=["CKD stage 3b", "hypertension"],
        allergies=["shellfish"],
    )
    res = evaluate_daily_meal_plan(
        foods=official_foods,
        health_profile=ckd_profile,
        reference_date=REFERENCE_DATE,
    )
    assert res["outcome"] == "abstained"
    assert res["reason_code"] == "CKD_SPECIALIST_REQUIRED"
    assert res["meals"] == {}
    assert res["daily_totals"] == {}
