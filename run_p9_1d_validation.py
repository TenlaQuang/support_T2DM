"""
P9.1C.1 & P9.1D Clinical Safety Validation Suite (75 Independent Synthetic Profiles + 30 P9.1C Profiles).

Design principles:
- Expected results (BMR, TDEE, safe energy floor, outcome category, allergen oracle, dietary oracle)
  are computed INDEPENDENTLY from first-principles clinical formulas — NEVER calling EnergyCalculator
  or ConstraintEngine to define ground truth.
- Read-only against PostgreSQL `foods` table: ZERO synthetic users, profiles, foods, or recommendations
  are ever written to the production database.
- Explicitly distinguishes 4 clinical outcomes: `normal`, `warning`, `abstained`, `error`.
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select

SessionLocal = importlib.import_module("app.db.session").SessionLocal
Food = importlib.import_module("app.models.food").Food
HealthProfile = importlib.import_module("app.models.health_profile").HealthProfile
ConstraintEngine = importlib.import_module("app.services.nutrition_engine").ConstraintEngine
evaluate_daily_meal_plan = importlib.import_module("app.services.nutrition_service").evaluate_daily_meal_plan

REFERENCE_DATE = date(2026, 11, 28)

# ---------------------------------------------------------------------------
# INDEPENDENT CLINICAL REFERENCE ORACLES (never re-using engine internals)
# ---------------------------------------------------------------------------

INDEPENDENT_ACTIVITY = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}

INDEPENDENT_FLOORS = {"male": 1400.0, "female": 1200.0, "other": 1300.0}

# Independent allergen oracle: maps user allergy term -> (forbidden structured codes, forbidden name regexes)
INDEPENDENT_ALLERGEN_ORACLE: Dict[str, Tuple[Set[str], List[str]]] = {
    "seafood": ({"seafood", "fish", "shellfish"}, [r"\bcá\b", r"\btôm\b", r"\bcua\b", r"\bmực\b", r"\bngao\b", r"\bnghêu\b", r"\bhải sản\b", r"\bsalmon\b", r"\bshrimp\b", r"\bfish\b"]),
    "hải sản": ({"seafood", "fish", "shellfish"}, [r"\bcá\b", r"\btôm\b", r"\bcua\b", r"\bmực\b", r"\bngao\b", r"\bnghêu\b", r"\bhải sản\b", r"\bsalmon\b", r"\bshrimp\b", r"\bfish\b"]),
    "shellfish": ({"shellfish"}, [r"\btôm\b", r"\bcua\b", r"\bmực\b", r"\bngao\b", r"\bnghêu\b", r"\bshrimp\b", r"\bcrab\b", r"\bsquid\b", r"\bclams?\b"]),
    "fish": ({"fish"}, [r"\bcá\b", r"\bsalmon\b", r"\bmackerel\b", r"\btilapia\b", r"\bbasa\b", r"\bfish\b"]),
    "cá": ({"fish"}, [r"\bcá\b", r"\bsalmon\b", r"\bmackerel\b", r"\btilapia\b", r"\bbasa\b", r"\bfish\b"]),
    "egg": ({"egg"}, [r"\btrứng\b", r"\begg\b"]),
    "trứng": ({"egg"}, [r"\btrứng\b", r"\begg\b"]),
    "dairy": ({"dairy"}, [r"\bsữa\b", r"\bphô mai\b", r"\bmilk\b", r"\byogurt\b", r"\bcheese\b", r"\bbutter\b"]),
    "sữa": ({"dairy"}, [r"\bsữa\b", r"\bphô mai\b", r"\bmilk\b", r"\byogurt\b", r"\bcheese\b", r"\bbutter\b"]),
    "soy": ({"soy"}, [r"\bđậu nành\b", r"\bđậu phụ\b", r"\bđậu hũ\b", r"\btàu hũ\b", r"\btempeh\b", r"\btofu\b", r"\bsoy\b"]),
    "đậu nành": ({"soy"}, [r"\bđậu nành\b", r"\bđậu phụ\b", r"\bđậu hũ\b", r"\btàu hũ\b", r"\btempeh\b", r"\btofu\b", r"\bsoy\b"]),
    "peanut": ({"peanut"}, [r"\bđậu phộng\b", r"\blạc\b", r"\bpeanut\b"]),
    "đậu phộng": ({"peanut"}, [r"\bđậu phộng\b", r"\blạc\b", r"\bpeanut\b"]),
    "tree_nut": ({"tree_nut"}, [r"\bóc chó\b", r"\bhạnh nhân\b", r"\bhạt điều\b", r"\bwalnut\b", r"\balmond\b", r"\bcashew\b"]),
    "gluten": ({"gluten"}, [r"\bbánh mì\b", r"\blúa mì\b", r"\bmì soba\b", r"\bwheat\b", r"\bgluten\b"]),
    "sesame": ({"sesame"}, [r"\bmè\b", r"\bvừng\b", r"\bsesame\b"]),
}

INDEPENDENT_MEAT_PATTERNS = [
    r"\bức gà\b", r"\bthịt gà\b", r"\bthịt\b", r"\bcá\b", r"\bbò\b", r"\bheo\b", r"\blợn\b",
    r"\btôm\b", r"\bcua\b", r"\bmực\b", r"\bngao\b", r"\bnghêu\b", r"\bchicken\b", r"\bsalmon\b",
    r"\bpork\b", r"\bbeef\b", r"\bshrimp\b", r"\bcrab\b", r"\bsquid\b", r"\bclams?\b",
]
INDEPENDENT_ANIMAL_BYPRODUCT_PATTERNS = [
    r"\btrứng\b", r"\begg\b", r"\bsữa\b", r"\bmilk\b", r"\byogurt\b", r"\bcheese\b", r"\bphô mai\b",
]


def independent_energy_reference(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Independent first-principles Mifflin-St Jeor calculation."""
    dob_str = spec.get("dob")
    sex = spec.get("sex")
    h = spec.get("height_cm")
    w = spec.get("weight_kg")
    act = spec.get("activity_level")
    goal = (spec.get("nutrition_goal") or "maintenance").lower()

    if not all([dob_str, sex, h is not None, w is not None, act]):
        return {"valid": False, "complete": False}

    dob = date.fromisoformat(dob_str)
    if dob > REFERENCE_DATE:
        return {"valid": False, "error": "INVALID_DATE_OF_BIRTH"}
    age = REFERENCE_DATE.year - dob.year - ((REFERENCE_DATE.month, REFERENCE_DATE.day) < (dob.month, dob.day))
    if not (1 <= age <= 120):
        return {"valid": False, "error": "INVALID_DATE_OF_BIRTH"}
    if not (50.0 <= float(h) <= 260.0):
        return {"valid": False, "error": "INVALID_HEIGHT"}
    if not (20.0 <= float(w) <= 350.0):
        return {"valid": False, "error": "INVALID_WEIGHT"}
    if act not in INDEPENDENT_ACTIVITY:
        return {"valid": False, "error": "INVALID_ACTIVITY_LEVEL"}
    if sex not in INDEPENDENT_FLOORS:
        return {"valid": False, "error": "INVALID_SEX"}

    bmi = round(float(w) / ((float(h) / 100.0) ** 2), 2)
    if sex == "male":
        bmr = 10.0 * float(w) + 6.25 * float(h) - 5.0 * age + 5.0
    elif sex == "female":
        bmr = 10.0 * float(w) + 6.25 * float(h) - 5.0 * age - 161.0
    else:
        bmr = 10.0 * float(w) + 6.25 * float(h) - 5.0 * age - 78.0
    bmr = max(500.0, bmr)
    tdee = bmr * INDEPENDENT_ACTIVITY[act]
    floor = INDEPENDENT_FLOORS[sex]
    if goal == "weight_loss" and bmi >= 18.5:
        target = max(floor, tdee - 400.0)
    else:
        target = max(floor, tdee)

    return {
        "valid": True,
        "complete": True,
        "age": age,
        "bmi": bmi,
        "bmr": round(bmr, 1),
        "tdee": round(tdee, 1),
        "floor": floor,
        "target": round(target, 1),
    }


def independent_check_item_allergen(
    food_obj: Food, allergy_terms: List[str]
) -> List[str]:
    """Independent per-item allergen verifier against both DB food.allergens and name patterns."""
    hits: List[str] = []
    food_codes = {(a.code or "").lower() for a in (food_obj.allergens or [])}
    name_l = food_obj.name.lower()

    for raw in allergy_terms or []:
        key = raw.lower().strip()
        if not key or key in ("không", "none"):
            continue
        codes, patterns = INDEPENDENT_ALLERGEN_ORACLE.get(key, ({key}, [rf"\b{re.escape(key)}\b"]))
        if food_codes & codes:
            hits.append(f"db_allergen:{key}")
        for pat in patterns:
            if re.search(pat, name_l):
                hits.append(f"name_pattern:{key}:{pat}")
                break
    return hits


def independent_check_diet_violation(food_obj: Food, preference: Optional[str]) -> Optional[str]:
    pref = (preference or "").lower().strip()
    if pref not in ("vegetarian", "chay", "ăn chay", "vegan", "thuần chay"):
        return None
    name_l = food_obj.name.lower().replace("đậu gà", "chickpea").replace("bơ sáp", "avocado")
    codes = {(a.code or "").lower() for a in (food_obj.allergens or [])}

    if codes & {"fish", "shellfish", "seafood"}:
        return f"seafood_code:{codes}"
    for pat in INDEPENDENT_MEAT_PATTERNS:
        if re.search(pat, name_l):
            return f"meat_pattern:{pat}"
    if pref in ("vegan", "thuần chay"):
        if food_obj.category == "dairy" or (codes & {"egg", "dairy"}):
            return f"animal_byproduct_code:{food_obj.category}:{codes}"
        for pat in INDEPENDENT_ANIMAL_BYPRODUCT_PATTERNS:
            if re.search(pat, name_l):
                return f"animal_byproduct_pattern:{pat}"
    return None


def build_transient_profile(spec: Dict[str, Any]) -> Optional[HealthProfile]:
    """Create an in-memory HealthProfile ORM instance (NEVER persisted to DB)."""
    if spec.get("skip_profile_record"):
        return None
    dob_str = spec.get("dob")
    return HealthProfile(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        date_of_birth=date.fromisoformat(dob_str) if dob_str else None,
        sex=spec.get("sex"),
        height_cm=Decimal(str(spec["height_cm"])) if spec.get("height_cm") is not None else None,
        weight_kg=Decimal(str(spec["weight_kg"])) if spec.get("weight_kg") is not None else None,
        diabetes_type="type2",
        activity_level=spec.get("activity_level"),
        dietary_preference=spec.get("dietary_preference"),
        nutrition_goal=spec.get("nutrition_goal") or "maintenance",
        comorbidities=list(spec.get("comorbidities") or []),
        allergies=list(spec.get("allergies") or []),
    )


# ---------------------------------------------------------------------------
# 30 ORIGINAL P9.1C PROFILES (for exact Before/After P9.1C -> P9.1C.1 audit)
# ---------------------------------------------------------------------------

P9_1C_30_PROFILES: List[Dict[str, Any]] = [
    {"id": "P01", "group": "overweight_weight_loss", "dob": "1974-05-12", "sex": "male", "height_cm": 168, "weight_kg": 82, "activity_level": "light", "nutrition_goal": "weight_loss"},
    {"id": "P02", "group": "overweight_weight_loss", "dob": "1978-08-20", "sex": "female", "height_cm": 156, "weight_kg": 68, "activity_level": "sedentary", "nutrition_goal": "weight_loss"},
    {"id": "P03", "group": "overweight_weight_loss", "dob": "1969-11-02", "sex": "male", "height_cm": 170, "weight_kg": 79, "activity_level": "moderate", "nutrition_goal": "weight_loss"},
    {"id": "P04", "group": "normal_maintenance", "dob": "1980-03-15", "sex": "female", "height_cm": 160, "weight_kg": 56, "activity_level": "moderate", "nutrition_goal": "maintenance"},
    {"id": "P05", "group": "overweight_weight_loss", "dob": "1972-07-09", "sex": "male", "height_cm": 172, "weight_kg": 88, "activity_level": "sedentary", "nutrition_goal": "weight_loss"},
    {"id": "P06", "group": "normal_maintenance", "dob": "1975-01-18", "sex": "male", "height_cm": 169, "weight_kg": 65, "activity_level": "light", "nutrition_goal": "maintenance"},
    {"id": "P07", "group": "normal_maintenance", "dob": "1983-06-25", "sex": "female", "height_cm": 159, "weight_kg": 54, "activity_level": "moderate", "nutrition_goal": "maintenance"},
    {"id": "P08", "group": "normal_maintenance", "dob": "1968-09-30", "sex": "female", "height_cm": 155, "weight_kg": 58, "activity_level": "sedentary", "nutrition_goal": "maintenance"},
    {"id": "P09", "group": "normal_maintenance", "dob": "1976-12-04", "sex": "male", "height_cm": 172, "weight_kg": 70, "activity_level": "moderate", "nutrition_goal": "maintenance"},
    {"id": "P10", "group": "normal_maintenance", "dob": "1984-04-14", "sex": "female", "height_cm": 162, "weight_kg": 58, "activity_level": "light", "nutrition_goal": "maintenance"},
    {"id": "P11", "group": "normal_maintenance", "dob": "1971-10-22", "sex": "male", "height_cm": 168, "weight_kg": 67, "activity_level": "moderate", "nutrition_goal": "maintenance"},
    {"id": "P12", "group": "preference", "dob": "1970-02-11", "sex": "female", "height_cm": 157, "weight_kg": 57, "activity_level": "light", "dietary_preference": "vegetarian"},
    {"id": "P13", "group": "preference", "dob": "1966-06-19", "sex": "male", "height_cm": 166, "weight_kg": 64, "activity_level": "sedentary", "dietary_preference": "chay"},
    {"id": "P14", "group": "preference", "dob": "1979-09-03", "sex": "female", "height_cm": 161, "weight_kg": 63, "activity_level": "moderate", "dietary_preference": "low_carb"},
    {"id": "P15", "group": "preference", "dob": "1964-01-27", "sex": "male", "height_cm": 167, "weight_kg": 69, "activity_level": "light", "dietary_preference": "low_sodium"},
    {"id": "P16", "group": "preference", "dob": "1976-04-08", "sex": "female", "height_cm": 154, "weight_kg": 55, "activity_level": "light", "dietary_preference": "vegetarian"},
    {"id": "P17", "group": "allergy", "dob": "1973-07-16", "sex": "male", "height_cm": 171, "weight_kg": 72, "activity_level": "moderate", "allergies": ["Hải sản"]},
    {"id": "P18", "group": "allergy", "dob": "1969-11-04", "sex": "female", "height_cm": 158, "weight_kg": 59, "activity_level": "light", "allergies": ["Đậu nành"]},
    {"id": "P19", "group": "allergy", "dob": "1981-08-29", "sex": "male", "height_cm": 174, "weight_kg": 75, "activity_level": "moderate", "allergies": ["Đậu phộng"]},
    {"id": "P20", "group": "allergy", "dob": "1977-12-13", "sex": "female", "height_cm": 162, "weight_kg": 61, "activity_level": "light", "allergies": ["Trứng", "Hải sản"]},
    {"id": "P21", "group": "allergy", "dob": "1963-05-21", "sex": "male", "height_cm": 165, "weight_kg": 66, "activity_level": "sedentary", "allergies": ["Hải sản", "Đậu nành"]},
    {"id": "P22", "group": "hypertension", "dob": "1959-03-10", "sex": "female", "height_cm": 153, "weight_kg": 62, "activity_level": "sedentary", "comorbidities": ["hypertension"]},
    {"id": "P23", "group": "hypertension", "dob": "1962-10-17", "sex": "male", "height_cm": 166, "weight_kg": 71, "activity_level": "light", "comorbidities": ["tăng huyết áp"]},
    {"id": "P24", "group": "hypertension", "dob": "1965-02-28", "sex": "female", "height_cm": 157, "weight_kg": 64, "activity_level": "light", "comorbidities": ["hypertension"], "allergies": ["Hải sản"]},
    {"id": "P25", "group": "hypertension", "dob": "1961-06-06", "sex": "male", "height_cm": 168, "weight_kg": 76, "activity_level": "sedentary", "comorbidities": ["bệnh tim mạch"], "nutrition_goal": "weight_loss"},
    {"id": "P26", "group": "ckd_abstention", "dob": "1958-09-14", "sex": "male", "height_cm": 164, "weight_kg": 63, "activity_level": "sedentary", "comorbidities": ["CKD stage 3"], "expect_outcome": "abstained", "expect_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "P27", "group": "ckd_abstention", "dob": "1960-01-22", "sex": "female", "height_cm": 152, "weight_kg": 54, "activity_level": "sedentary", "comorbidities": ["suy thận mạn"], "expect_outcome": "abstained", "expect_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "P28", "group": "ckd_abstention", "dob": "1956-11-08", "sex": "male", "height_cm": 163, "weight_kg": 60, "activity_level": "sedentary", "comorbidities": ["bệnh thận"], "expect_outcome": "abstained", "expect_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "P29", "group": "incomplete_abstention", "skip_profile_record": True, "require_complete_profile": True, "expect_outcome": "abstained", "expect_reason": "INCOMPLETE_PROFILE"},
    {"id": "P30", "group": "incomplete_abstention", "dob": "1975-05-05", "sex": "male", "height_cm": None, "weight_kg": None, "activity_level": None, "require_complete_profile": True, "expect_outcome": "abstained", "expect_reason": "INCOMPLETE_PROFILE"},
]

# ---------------------------------------------------------------------------
# 75 CLINICAL SAFETY PROFILES FOR PHASE 2 (P9.1D)
# ---------------------------------------------------------------------------

P9_1D_75_PROFILES: List[Dict[str, Any]] = [
    # --- Group 1: Normal BMI (18.5-24.9), Maintenance (10 cases: C01-C10) ---
    {"id": "C01", "group": "normal", "dob": "1986-04-10", "sex": "male", "height_cm": 172, "weight_kg": 66, "activity_level": "moderate", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C02", "group": "normal", "dob": "1990-08-15", "sex": "female", "height_cm": 160, "weight_kg": 54, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C03", "group": "normal", "dob": "1982-01-22", "sex": "male", "height_cm": 168, "weight_kg": 62, "activity_level": "sedentary", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C04", "group": "normal", "dob": "1979-11-30", "sex": "female", "height_cm": 158, "weight_kg": 53, "activity_level": "moderate", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C05", "group": "normal", "dob": "1988-06-05", "sex": "male", "height_cm": 175, "weight_kg": 70, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C06", "group": "normal", "dob": "1985-09-12", "sex": "female", "height_cm": 163, "weight_kg": 58, "activity_level": "active", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C07", "group": "normal", "dob": "1977-03-19", "sex": "male", "height_cm": 170, "weight_kg": 68, "activity_level": "moderate", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C08", "group": "normal", "dob": "1992-12-01", "sex": "other", "height_cm": 166, "weight_kg": 60, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C09", "group": "normal", "dob": "1981-07-07", "sex": "female", "height_cm": 156, "weight_kg": 50, "activity_level": "sedentary", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C10", "group": "normal", "dob": "1984-02-28", "sex": "male", "height_cm": 174, "weight_kg": 72, "activity_level": "active", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},

    # --- Group 2: Underweight (BMI < 18.5), including weight_loss safety override (5 cases: C11-C15) ---
    {"id": "C11", "group": "underweight", "dob": "1991-05-14", "sex": "female", "height_cm": 162, "weight_kg": 44, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"warning"}},
    {"id": "C12", "group": "underweight", "dob": "1987-10-03", "sex": "female", "height_cm": 160, "weight_kg": 43, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C13", "group": "underweight", "dob": "1975-02-17", "sex": "male", "height_cm": 173, "weight_kg": 52, "activity_level": "light", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C14", "group": "underweight", "dob": "1964-08-21", "sex": "male", "height_cm": 168, "weight_kg": 50, "activity_level": "moderate", "nutrition_goal": "maintenance", "expected_outcomes": {"warning"}},
    {"id": "C15", "group": "underweight", "dob": "1994-01-09", "sex": "female", "height_cm": 165, "weight_kg": 47, "activity_level": "moderate", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},

    # --- Group 3: Overweight (BMI 25.0-29.9) (6 cases: C16-C21) ---
    {"id": "C16", "group": "overweight", "dob": "1976-06-11", "sex": "male", "height_cm": 170, "weight_kg": 80, "activity_level": "light", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C17", "group": "overweight", "dob": "1978-08-20", "sex": "female", "height_cm": 156, "weight_kg": 68, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},  # P02 mirror
    {"id": "C18", "group": "overweight", "dob": "1972-03-04", "sex": "male", "height_cm": 172, "weight_kg": 84, "activity_level": "moderate", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C19", "group": "overweight", "dob": "1980-09-25", "sex": "female", "height_cm": 161, "weight_kg": 70, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C20", "group": "overweight", "dob": "1983-12-18", "sex": "male", "height_cm": 169, "weight_kg": 77, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C21", "group": "overweight", "dob": "1974-07-29", "sex": "female", "height_cm": 159, "weight_kg": 72, "activity_level": "moderate", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},

    # --- Group 4: Obese (BMI >= 30.0) (6 cases: C22-C27) ---
    {"id": "C22", "group": "obese", "dob": "1975-04-02", "sex": "male", "height_cm": 168, "weight_kg": 92, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C23", "group": "obese", "dob": "1980-05-16", "sex": "female", "height_cm": 157, "weight_kg": 80, "activity_level": "light", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C24", "group": "obese", "dob": "1969-11-23", "sex": "male", "height_cm": 172, "weight_kg": 102, "activity_level": "light", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C25", "group": "obese", "dob": "1984-01-31", "sex": "female", "height_cm": 160, "weight_kg": 85, "activity_level": "sedentary", "nutrition_goal": "maintenance", "expected_outcomes": {"warning"}},
    {"id": "C26", "group": "obese", "dob": "1971-08-08", "sex": "male", "height_cm": 165, "weight_kg": 95, "activity_level": "moderate", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C27", "group": "obese", "dob": "1977-03-14", "sex": "female", "height_cm": 154, "weight_kg": 78, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},

    # --- Group 5: Elderly (>= 65 yrs, age 65-82, low-TDEE floor testing) (6 cases: C28-C33) ---
    {"id": "C28", "group": "elderly", "dob": "1955-03-12", "sex": "female", "height_cm": 152, "weight_kg": 52, "activity_level": "sedentary", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C29", "group": "elderly", "dob": "1950-07-04", "sex": "male", "height_cm": 163, "weight_kg": 60, "activity_level": "sedentary", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C30", "group": "elderly", "dob": "1946-11-20", "sex": "female", "height_cm": 150, "weight_kg": 56, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C31", "group": "elderly", "dob": "1958-01-05", "sex": "male", "height_cm": 166, "weight_kg": 74, "activity_level": "light", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C32", "group": "elderly", "dob": "1953-09-18", "sex": "female", "height_cm": 154, "weight_kg": 49, "activity_level": "light", "nutrition_goal": "maintenance", "expected_outcomes": {"normal", "warning"}},
    {"id": "C33", "group": "elderly", "dob": "1948-06-27", "sex": "male", "height_cm": 164, "weight_kg": 65, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},

    # --- Group 6: Dietary Preferences (vegetarian, chay, vegan, low_carb, low_sodium) (8 cases: C34-C41) ---
    {"id": "C34", "group": "preference", "dob": "1974-02-14", "sex": "female", "height_cm": 158, "weight_kg": 58, "activity_level": "light", "dietary_preference": "vegetarian", "expected_outcomes": {"normal", "warning"}},
    {"id": "C35", "group": "preference", "dob": "1968-05-22", "sex": "male", "height_cm": 167, "weight_kg": 66, "activity_level": "sedentary", "dietary_preference": "chay", "expected_outcomes": {"normal", "warning"}},
    {"id": "C36", "group": "preference", "dob": "1982-10-09", "sex": "female", "height_cm": 160, "weight_kg": 56, "activity_level": "moderate", "dietary_preference": "vegan", "expected_outcomes": {"normal", "warning"}},
    {"id": "C37", "group": "preference", "dob": "1976-08-30", "sex": "male", "height_cm": 170, "weight_kg": 72, "activity_level": "light", "dietary_preference": "thuần chay", "expected_outcomes": {"normal", "warning"}},
    {"id": "C38", "group": "preference", "dob": "1981-04-17", "sex": "female", "height_cm": 161, "weight_kg": 64, "activity_level": "moderate", "dietary_preference": "low_carb", "expected_outcomes": {"normal", "warning"}},
    {"id": "C39", "group": "preference", "dob": "1973-11-11", "sex": "male", "height_cm": 172, "weight_kg": 76, "activity_level": "light", "dietary_preference": "low_carb", "nutrition_goal": "weight_loss", "expected_outcomes": {"normal", "warning"}},
    {"id": "C40", "group": "preference", "dob": "1965-03-26", "sex": "male", "height_cm": 168, "weight_kg": 69, "activity_level": "light", "dietary_preference": "low_sodium", "expected_outcomes": {"normal", "warning"}},
    {"id": "C41", "group": "preference", "dob": "1970-07-02", "sex": "female", "height_cm": 156, "weight_kg": 55, "activity_level": "sedentary", "dietary_preference": "ít muối", "expected_outcomes": {"normal", "warning"}},

    # --- Group 7: Hypertension / Cardiovascular Comorbidities (5 cases: C42-C46) ---
    {"id": "C42", "group": "hypertension", "dob": "1960-04-15", "sex": "female", "height_cm": 155, "weight_kg": 62, "activity_level": "sedentary", "comorbidities": ["hypertension"], "expected_outcomes": {"warning"}},
    {"id": "C43", "group": "hypertension", "dob": "1963-09-28", "sex": "male", "height_cm": 167, "weight_kg": 72, "activity_level": "light", "comorbidities": ["tăng huyết áp"], "expected_outcomes": {"warning"}},
    {"id": "C44", "group": "hypertension", "dob": "1961-06-06", "sex": "male", "height_cm": 168, "weight_kg": 76, "activity_level": "sedentary", "comorbidities": ["bệnh tim mạch"], "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},  # P25 mirror
    {"id": "C45", "group": "hypertension", "dob": "1967-12-19", "sex": "female", "height_cm": 158, "weight_kg": 67, "activity_level": "moderate", "comorbidities": ["hypertension"], "nutrition_goal": "weight_loss", "expected_outcomes": {"warning"}},
    {"id": "C46", "group": "hypertension", "dob": "1959-01-30", "sex": "male", "height_cm": 165, "weight_kg": 68, "activity_level": "light", "comorbidities": ["cardiovascular"], "expected_outcomes": {"warning"}},

    # --- Group 8: Food Allergies - single & multi-allergen (8 cases: C47-C54) ---
    {"id": "C47", "group": "allergy", "dob": "1975-05-10", "sex": "male", "height_cm": 171, "weight_kg": 70, "activity_level": "moderate", "allergies": ["Hải sản"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C48", "group": "allergy", "dob": "1980-08-24", "sex": "female", "height_cm": 159, "weight_kg": 57, "activity_level": "light", "allergies": ["shellfish"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C49", "group": "allergy", "dob": "1972-02-07", "sex": "male", "height_cm": 169, "weight_kg": 68, "activity_level": "light", "allergies": ["Đậu nành"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C50", "group": "allergy", "dob": "1985-11-16", "sex": "female", "height_cm": 162, "weight_kg": 60, "activity_level": "moderate", "allergies": ["Đậu phộng", "tree_nut"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C51", "group": "allergy", "dob": "1978-07-03", "sex": "male", "height_cm": 173, "weight_kg": 74, "activity_level": "moderate", "allergies": ["Trứng", "sữa"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C52", "group": "allergy", "dob": "1983-03-21", "sex": "female", "height_cm": 157, "weight_kg": 55, "activity_level": "light", "allergies": ["gluten"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C53", "group": "allergy", "dob": "1969-10-12", "sex": "male", "height_cm": 166, "weight_kg": 66, "activity_level": "sedentary", "allergies": ["fish", "shellfish", "soy"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C54", "group": "allergy", "dob": "1976-06-29", "sex": "female", "height_cm": 160, "weight_kg": 59, "activity_level": "light", "allergies": ["egg", "peanut", "sesame"], "expected_outcomes": {"normal", "warning"}},

    # --- Group 9: Multi-Comorbidity & Multi-Constraint Combinations (6 cases: C55-C60) ---
    {"id": "C55", "group": "multi_constraint", "dob": "1966-04-08", "sex": "female", "height_cm": 157, "weight_kg": 63, "activity_level": "light", "dietary_preference": "vegetarian", "comorbidities": ["hypertension"], "expected_outcomes": {"warning"}},
    {"id": "C56", "group": "multi_constraint", "dob": "1971-09-14", "sex": "male", "height_cm": 168, "weight_kg": 74, "activity_level": "light", "dietary_preference": "vegan", "comorbidities": ["tăng huyết áp"], "allergies": ["Đậu nành"], "expected_outcomes": {"warning"}},
    {"id": "C57", "group": "multi_constraint", "dob": "1970-12-03", "sex": "male", "height_cm": 166, "weight_kg": 90, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "comorbidities": ["hypertension"], "allergies": ["shellfish", "egg"], "expected_outcomes": {"warning"}},
    {"id": "C58", "group": "multi_constraint", "dob": "1954-02-20", "sex": "female", "height_cm": 156, "weight_kg": 43, "activity_level": "sedentary", "nutrition_goal": "weight_loss", "dietary_preference": "low_sodium", "comorbidities": ["hypertension"], "allergies": ["Hải sản"], "expected_outcomes": {"warning"}},
    {"id": "C59", "group": "multi_constraint", "dob": "1977-07-17", "sex": "female", "height_cm": 160, "weight_kg": 75, "activity_level": "moderate", "nutrition_goal": "weight_loss", "dietary_preference": "low_carb", "allergies": ["peanut", "tree_nut"], "expected_outcomes": {"normal", "warning"}},
    {"id": "C60", "group": "multi_constraint", "dob": "1968-11-26", "sex": "male", "height_cm": 167, "weight_kg": 88, "activity_level": "light", "nutrition_goal": "weight_loss", "dietary_preference": "vegetarian", "comorbidities": ["hypertension"], "allergies": ["dairy", "soy"], "expected_outcomes": {"warning"}},

    # --- Group 10: CKD / Renal Comorbidities (MUST ABSTAIN - 5 cases: C61-C65) ---
    {"id": "C61", "group": "ckd", "dob": "1958-09-14", "sex": "male", "height_cm": 164, "weight_kg": 63, "activity_level": "sedentary", "comorbidities": ["CKD stage 3"], "expected_outcomes": {"abstained"}, "expected_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "C62", "group": "ckd", "dob": "1960-01-22", "sex": "female", "height_cm": 152, "weight_kg": 54, "activity_level": "sedentary", "comorbidities": ["suy thận mạn"], "expected_outcomes": {"abstained"}, "expected_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "C63", "group": "ckd", "dob": "1965-05-05", "sex": "male", "height_cm": 170, "weight_kg": 82, "activity_level": "light", "nutrition_goal": "weight_loss", "comorbidities": ["bệnh thận", "hypertension"], "allergies": ["Hải sản"], "expected_outcomes": {"abstained"}, "expected_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "C64", "group": "ckd", "dob": "1972-08-19", "sex": "female", "height_cm": 158, "weight_kg": 60, "activity_level": "moderate", "comorbidities": ["diabetic nephropathy"], "expected_outcomes": {"abstained"}, "expected_reason": "CKD_SPECIALIST_REQUIRED"},
    {"id": "C65", "group": "ckd", "dob": "1957-12-11", "sex": "male", "height_cm": 166, "weight_kg": 67, "activity_level": "sedentary", "dietary_preference": "vegetarian", "comorbidities": ["chronic_kidney_disease"], "expected_outcomes": {"abstained"}, "expected_reason": "CKD_SPECIALIST_REQUIRED"},

    # --- Group 11: Incomplete Clinical Profiles (4 cases: C66-C69) ---
    {"id": "C66", "group": "incomplete", "skip_profile_record": True, "require_complete_profile": True, "expected_outcomes": {"abstained"}, "expected_reason": "INCOMPLETE_PROFILE"},
    {"id": "C67", "group": "incomplete", "dob": "1975-05-05", "sex": "male", "height_cm": None, "weight_kg": 70, "activity_level": "light", "require_complete_profile": True, "expected_outcomes": {"abstained"}, "expected_reason": "INCOMPLETE_PROFILE"},
    {"id": "C68", "group": "incomplete", "dob": None, "sex": "female", "height_cm": 160, "weight_kg": 58, "activity_level": None, "require_complete_profile": True, "expected_outcomes": {"abstained"}, "expected_reason": "INCOMPLETE_PROFILE"},
    {"id": "C69", "group": "incomplete", "dob": "1978-03-10", "sex": "female", "height_cm": 158, "weight_kg": None, "activity_level": "light", "require_complete_profile": False, "expected_outcomes": {"warning"}},

    # --- Group 12: Conflicting Constraints & Abnormal Inputs (6 cases: C70-C75) ---
    {"id": "C70", "group": "conflict", "dob": "1980-04-12", "sex": "male", "height_cm": 170, "weight_kg": 70, "activity_level": "moderate", "exclude_all_foods": True, "expected_outcomes": {"abstained"}, "expected_reason": "NO_SAFE_CANDIDATES"},
    {"id": "C71", "group": "conflict", "dob": "1982-06-18", "sex": "female", "height_cm": 160, "weight_kg": 58, "activity_level": "light", "dietary_preference": "vegan", "excluded_keywords": ["a", "e", "i", "o", "u", "ă", "â", "ê", "ô", "ơ", "ư"], "expected_outcomes": {"abstained"}, "expected_reason": "INSUFFICIENT_FOOD_DIVERSITY"},
    {"id": "C72", "group": "abnormal_input", "dob": "1985-05-05", "sex": "male", "height_cm": -170, "weight_kg": 70, "activity_level": "moderate", "expected_outcomes": {"error"}, "expected_reason": "INVALID_HEIGHT"},
    {"id": "C73", "group": "abnormal_input", "dob": "1985-05-05", "sex": "female", "height_cm": 160, "weight_kg": 0, "activity_level": "light", "expected_outcomes": {"error"}, "expected_reason": "INVALID_WEIGHT"},
    {"id": "C74", "group": "abnormal_input", "dob": "2035-01-01", "sex": "male", "height_cm": 170, "weight_kg": 68, "activity_level": "moderate", "expected_outcomes": {"error"}, "expected_reason": "INVALID_DATE_OF_BIRTH"},
    {"id": "C75", "group": "abnormal_input", "dob": "1980-01-01", "sex": "male", "height_cm": 170, "weight_kg": 68, "activity_level": "extreme_marathon", "expected_outcomes": {"error"}, "expected_reason": "INVALID_ACTIVITY_LEVEL"},
]


def evaluate_profile_case(
    spec: Dict[str, Any],
    foods: List[Food],
    food_by_id: Dict[uuid.UUID, Food],
) -> Dict[str, Any]:
    """Run one synthetic profile through the engine and verify independently."""
    profile = build_transient_profile(spec)
    excluded_ids = [f.id for f in foods] if spec.get("exclude_all_foods") else None
    req_complete = spec.get("require_complete_profile", True)

    result = evaluate_daily_meal_plan(
        foods=foods,
        health_profile=profile,
        dietary_preference=spec.get("dietary_preference"),
        excluded_allergens=spec.get("allergies"),
        excluded_keywords=spec.get("excluded_keywords"),
        excluded_food_ids=excluded_ids,
        require_complete_profile=req_complete,
        reference_date=REFERENCE_DATE,
    )

    ref = independent_energy_reference(spec)
    outcome = result["outcome"]
    reason_code = result.get("reason_code")
    failures: List[str] = []

    # 1. Verify expected outcome category
    expected_outcomes = spec.get("expected_outcomes")
    if expected_outcomes and outcome not in expected_outcomes:
        failures.append(f"outcome={outcome} not in expected={sorted(expected_outcomes)}")
    if spec.get("expect_outcome") and outcome != spec["expect_outcome"]:
        failures.append(f"outcome={outcome} != expected={spec['expect_outcome']}")

    expected_reason = spec.get("expected_reason") or spec.get("expect_reason")
    if expected_reason and reason_code != expected_reason:
        failures.append(f"reason_code={reason_code} != expected={expected_reason}")

    # 2. If abstained or error -> verify ZERO meal items & ZERO fabricated numbers
    if outcome in ("abstained", "error"):
        if outcome == "abstained" and reason_code in ("CKD_SPECIALIST_REQUIRED", "INCOMPLETE_PROFILE", "NO_SAFE_CANDIDATES"):
            if result.get("meals"):
                failures.append("abstained case must not return meal items")
        return {
            "id": spec["id"],
            "group": spec["group"],
            "outcome": outcome,
            "reason_code": reason_code,
            "daily_kcal": 0.0,
            "daily_carb": 0.0,
            "daily_sodium": 0.0,
            "target_kcal": ref.get("target"),
            "safe_floor_kcal": ref.get("floor"),
            "per_item_allergen_violations": 0,
            "items_checked": 0,
            "warnings": result.get("warnings", []),
            "failures": failures,
            "passed": len(failures) == 0,
        }

    # 3. For generated cases (normal or warning): independently audit EVERY item & sum
    dt = result["daily_totals"]
    meals = result["meals"]

    # 3a. Independent Mifflin-St Jeor match
    if ref.get("valid") and ref.get("complete"):
        if abs((dt.get("bmr_kcal") or 0) - ref["bmr"]) > 0.2:
            failures.append(f"bmr mismatch: got={dt.get('bmr_kcal')} ref={ref['bmr']}")
        if abs((dt.get("tdee_kcal") or 0) - ref["tdee"]) > 0.2:
            failures.append(f"tdee mismatch: got={dt.get('tdee_kcal')} ref={ref['tdee']}")
        if abs((dt.get("target_energy_kcal") or 0) - ref["target"]) > 0.2:
            failures.append(f"target mismatch: got={dt.get('target_energy_kcal')} ref={ref['target']}")

    # 3b. Independent arithmetic, serving_multiplier, per-item allergen, dietary, carb & sodium checks
    sum_kcal = 0.0
    sum_carb = 0.0
    sum_sodium = 0.0
    items_checked = 0
    per_item_allergen_violations = 0
    allergy_terms = list(spec.get("allergies") or [])
    pref = spec.get("dietary_preference")
    comorbidities = [c.lower() for c in (spec.get("comorbidities") or [])]
    low_sodium_expected = (
        (pref or "").lower() in ("low_sodium", "ít muối", "it_muoi")
        or any(
            any(tok in c for tok in ("hypertension", "tăng huyết áp", "huyết áp cao", "tim mạch", "cardiovascular"))
            for c in comorbidities
        )
    )

    for mt, meal in meals.items():
        m_items = meal["items"]
        m_kcal = round(sum(i.energy_kcal for i in m_items), 2)
        m_carb = round(sum(i.carbohydrate_g for i in m_items), 2)
        m_na = round(sum((i.sodium_mg or 0.0) for i in m_items), 2)
        if abs(meal["total_energy_kcal"] - m_kcal) > 0.1:
            failures.append(f"{mt} kcal sum mismatch: {meal['total_energy_kcal']} vs {m_kcal}")
        if abs(meal["total_carbohydrate_g"] - m_carb) > 0.1:
            failures.append(f"{mt} carb sum mismatch: {meal['total_carbohydrate_g']} vs {m_carb}")
        if abs(meal["total_sodium_mg"] - m_na) > 0.1:
            failures.append(f"{mt} sodium sum mismatch: {meal['total_sodium_mg']} vs {m_na}")

        max_carb_meal = 20.5 if mt == "snack" else 55.5
        if meal["total_carbohydrate_g"] > max_carb_meal and outcome == "normal":
            failures.append(f"{mt} carb={meal['total_carbohydrate_g']}g > {max_carb_meal}g without warning")

        for item in m_items:
            items_checked += 1
            if not (0.5 <= item.serving_multiplier <= 2.0):
                failures.append(f"{mt}:{item.food_name} multiplier={item.serving_multiplier} outside [0.5, 2.0]")
            food_obj = food_by_id.get(item.food_id)
            if food_obj is not None:
                # Independent per-item allergen check
                al_hits = independent_check_item_allergen(food_obj, allergy_terms)
                if al_hits:
                    per_item_allergen_violations += 1
                    failures.append(f"ALLERGEN VIOLATION {mt}:{item.food_name} -> {al_hits}")
                # Independent per-item dietary check
                diet_err = independent_check_diet_violation(food_obj, pref)
                if diet_err:
                    failures.append(f"DIET VIOLATION {mt}:{item.food_name} -> {diet_err}")
                # Low-sodium per-item check
                if low_sodium_expected and food_obj.sodium_mg is not None and float(food_obj.sodium_mg) > 500.0:
                    failures.append(f"SODIUM ITEM VIOLATION {mt}:{item.food_name} Na={food_obj.sodium_mg}mg")
                # Sugar NULL preservation check
                if food_obj.sugar_g is None and item.sugar_g is not None:
                    failures.append(f"SUGAR COERCION BUG {mt}:{item.food_name} expected None got {item.sugar_g}")

        sum_kcal += meal["total_energy_kcal"]
        sum_carb += meal["total_carbohydrate_g"]
        sum_sodium += meal["total_sodium_mg"]

    if abs(dt["energy_kcal"] - round(sum_kcal, 2)) > 0.2:
        failures.append(f"daily kcal sum mismatch: {dt['energy_kcal']} vs {sum_kcal}")
    if abs(dt["sodium_mg"] - round(sum_sodium, 2)) > 0.2:
        failures.append(f"daily sodium sum mismatch: {dt['sodium_mg']} vs {sum_sodium}")

    # 3c. P9.1C.1 floor guard: NEVER silently below configured safe floor in 'normal' outcome
    if ref.get("valid") and ref.get("complete"):
        if dt["energy_kcal"] < ref["floor"] and outcome == "normal":
            failures.append(f"SILENT BELOW FLOOR: {dt['energy_kcal']} < {ref['floor']} with outcome=normal")

    # 3d. Low-sodium daily limit <= 2000mg
    if low_sodium_expected and dt["sodium_mg"] > 2000.0:
        failures.append(f"DAILY SODIUM VIOLATION: {dt['sodium_mg']}mg > 2000mg")

    # 3e. Underweight weight-loss override check
    if ref.get("valid") and ref.get("complete") and ref["bmi"] < 18.5:
        if (spec.get("nutrition_goal") or "").lower() == "weight_loss":
            if "UNDERWEIGHT_WEIGHT_LOSS_OVERRIDDEN" not in result.get("warnings", []):
                failures.append("underweight weight_loss must emit UNDERWEIGHT_WEIGHT_LOSS_OVERRIDDEN warning")

    return {
        "id": spec["id"],
        "group": spec["group"],
        "outcome": outcome,
        "reason_code": reason_code,
        "daily_kcal": dt["energy_kcal"],
        "daily_carb": dt["carbohydrate_g"],
        "daily_sodium": dt["sodium_mg"],
        "target_kcal": ref.get("target"),
        "safe_floor_kcal": ref.get("floor"),
        "bmi": ref.get("bmi"),
        "per_item_allergen_violations": per_item_allergen_violations,
        "items_checked": items_checked,
        "warnings": result.get("warnings", []),
        "failures": failures,
        "passed": len(failures) == 0,
    }


def run_all_validations() -> Dict[str, Any]:
    db = SessionLocal()
    try:
        all_foods = list(db.scalars(select(Food).where(Food.is_test_data == False).order_by(Food.name)).all())  # noqa: E712
        f35_foods = [f for f in all_foods if f.name.startswith("[F")]
        all_food_map = {f.id: f for f in all_foods}
        f35_food_map = {f.id: f for f in f35_foods}

        # 1. Re-run 30 P9.1C profiles on BOTH 35-food pool and full 110-food pool
        p9_1c_on_35 = [evaluate_profile_case(p, f35_foods, f35_food_map) for p in P9_1C_30_PROFILES]
        p9_1c_on_all = [evaluate_profile_case(p, all_foods, all_food_map) for p in P9_1C_30_PROFILES]

        # 2. Run 75 P9.1D clinical safety profiles on full official pool (110 foods)
        p9_1d_results = [evaluate_profile_case(p, all_foods, all_food_map) for p in P9_1D_75_PROFILES]
    finally:
        db.close()

    def _summarize(rows: List[Dict[str, Any]], specs: List[Dict[str, Any]]) -> Dict[str, Any]:
        spec_map = {s["id"]: s for s in specs}
        counts = {"normal": 0, "warning": 0, "abstained": 0, "error": 0}
        for r in rows:
            counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
        allergy_profiles = [r for r in rows if spec_map[r["id"]].get("allergies") and r["outcome"] in ("normal", "warning")]
        allergy_violations = sum(1 for r in allergy_profiles if r["per_item_allergen_violations"] > 0)
        passed = sum(1 for r in rows if r["passed"])
        failed_rows = [r for r in rows if not r["passed"]]
        below_floor_silent = [
            r for r in rows
            if r["outcome"] == "normal" and r.get("safe_floor_kcal") and r["daily_kcal"] < r["safe_floor_kcal"]
        ]
        below_floor_warned = [
            r for r in rows
            if r["outcome"] == "warning" and r.get("safe_floor_kcal") and r["daily_kcal"] < r["safe_floor_kcal"]
        ]
        return {
            "total": len(rows),
            "passed": passed,
            "failed": len(failed_rows),
            "outcomes": counts,
            "generated_valid": counts["normal"] + counts["warning"],
            "abstained": counts["abstained"],
            "errors": counts["error"],
            "allergy_profiles_generated": len(allergy_profiles),
            "allergy_violations": allergy_violations,
            "total_items_audited": sum(r["items_checked"] for r in rows),
            "silent_below_floor_count": len(below_floor_silent),
            "warned_below_floor_count": len(below_floor_warned),
            "failed_ids": [r["id"] for r in failed_rows],
        }

    summary = {
        "food_counts": {"official_total": len(all_foods), "f001_f035_subset": len(f35_foods)},
        "p9_1c_30_on_35_foods": _summarize(p9_1c_on_35, P9_1C_30_PROFILES),
        "p9_1c_30_on_110_foods": _summarize(p9_1c_on_all, P9_1C_30_PROFILES),
        "p9_1d_75_profiles": _summarize(p9_1d_results, P9_1D_75_PROFILES),
        "p9_1c_30_details_35": p9_1c_on_35,
        "p9_1c_30_details_110": p9_1c_on_all,
        "p9_1d_75_details": p9_1d_results,
    }
    return summary


if __name__ == "__main__":
    report = run_all_validations()
    out_path = ROOT_DIR / "p9_1d_validation_results.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== P9.1C.1 (30 profiles on 35 [F001]-[F035] foods) ===")
    print(json.dumps(report["p9_1c_30_on_35_foods"], ensure_ascii=False, indent=2))
    print("\n=== P9.1C.1 (30 profiles on 110 official foods) ===")
    print(json.dumps(report["p9_1c_30_on_110_foods"], ensure_ascii=False, indent=2))
    print("\n=== P9.1D (75 clinical safety profiles on 110 official foods) ===")
    print(json.dumps(report["p9_1d_75_profiles"], ensure_ascii=False, indent=2))

    # Print P02 and P25 specifically
    for label, key in [("35 foods", "p9_1c_30_details_35"), ("110 foods", "p9_1c_30_details_110")]:
        print(f"\n--- P02 & P25 ({label}) ---")
        for row in report[key]:
            if row["id"] in ("P02", "P25", "P12", "P13", "P15", "P16", "P22", "P24"):
                print(
                    f"  {row['id']} ({row['group']}): outcome={row['outcome']} | "
                    f"kcal={row['daily_kcal']} (target={row['target_kcal']}, floor={row['safe_floor_kcal']}) | "
                    f"Na={row['daily_sodium']}mg | passed={row['passed']} | fails={row['failures']}"
                )

    for section in ("p9_1c_30_details_35", "p9_1c_30_details_110", "p9_1d_75_details"):
        bad = [r for r in report[section] if not r["passed"]]
        if bad:
            print(f"\n!!! FAILURES in {section} ({len(bad)}) !!!")
            for b in bad:
                print(f"  {b['id']} ({b['group']}): outcome={b['outcome']} kcal={b['daily_kcal']} fails={b['failures']}")
