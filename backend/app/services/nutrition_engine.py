import math
import re
import uuid
from datetime import date
from decimal import Decimal
from typing import List, Optional, Set, Tuple

from app.models.food import Food
from app.models.health_profile import HealthProfile
from app.schemas.nutrition import (
    MealRecommendationRequest,
    MealType,
    NutritionTarget,
    RecommendedFoodItem,
)


class ScoringConfig:
    """Configurable scoring weights with explicit rationales for Type 2 Diabetes meal recommendation."""

    def __init__(
        self,
        base_score: float = 50.0,
        fiber_weight: float = 3.0,
        max_fiber_bonus: float = 15.0,
        low_gi_bonus: float = 15.0,
        medium_gi_bonus: float = 5.0,
        high_gi_penalty: float = 20.0,
        low_gl_bonus: float = 10.0,
        high_gl_penalty: float = 15.0,
        sugar_penalty_per_gram: float = 1.0,
        lean_protein_bonus: float = 10.0,
        high_fat_penalty: float = 8.0,
        high_sodium_penalty: float = 8.0,
        high_saturated_fat_penalty: float = 8.0,
        preference_match_bonus: float = 10.0,
    ):
        self.base_score = base_score
        self.fiber_weight = fiber_weight
        self.max_fiber_bonus = max_fiber_bonus
        self.low_gi_bonus = low_gi_bonus
        self.medium_gi_bonus = medium_gi_bonus
        self.high_gi_penalty = high_gi_penalty
        self.low_gl_bonus = low_gl_bonus
        self.high_gl_penalty = high_gl_penalty
        self.sugar_penalty_per_gram = sugar_penalty_per_gram
        self.lean_protein_bonus = lean_protein_bonus
        self.high_fat_penalty = high_fat_penalty
        self.high_sodium_penalty = high_sodium_penalty
        self.high_saturated_fat_penalty = high_saturated_fat_penalty
        self.preference_match_bonus = preference_match_bonus


# Default scoring configuration
DEFAULT_SCORING_CONFIG = ScoringConfig()


MEAT_AND_SEAFOOD_KEYWORDS = [
    "gà",
    "thịt",
    "cá",
    "bò",
    "heo",
    "lợn",
    "vịt",
    "chicken",
    "salmon",
    "meat",
    "pork",
    "beef",
    "tôm",
    "cua",
    "mực",
    "hải sản",
    "seafood",
]

ANIMAL_BYPRODUCT_KEYWORDS = [
    "trứng",
    "egg",
    "sữa",
    "milk",
    "yogurt",
    "sữa chua",
    "cheese",
    "phô mai",
    "bơ",
    "butter",
    "mật ong",
    "honey",
]


ALLERGEN_FALLBACK_KEYWORDS = {
    "seafood": ["cá", "tôm", "cua", "mực", "ngao", "nghêu", "sò", "ốc", "hải sản", "fish", "salmon", "shrimp", "crab", "squid", "clam", "seafood"],
    "shellfish": ["tôm", "cua", "mực", "ngao", "nghêu", "sò", "ốc", "giáp xác", "shrimp", "crab", "squid", "clam", "shellfish"],
    "fish": ["cá", "fish", "salmon", "mackerel", "tilapia", "basa"],
    "egg": ["trứng", "egg"],
    "dairy": ["sữa", "sữa chua", "phô mai", "milk", "yogurt", "cheese", "butter", "dairy"],
    "soy": ["đậu nành", "đậu phụ", "đậu hũ", "tàu hũ", "tempeh", "tofu", "soy", "dầu đậu nành"],
    "peanut": ["đậu phộng", "lạc", "peanut"],
    "tree_nut": ["hạnh nhân", "óc chó", "hạt điều", "hạt cây", "almond", "walnut", "cashew", "tree_nut"],
    "gluten": ["bánh mì", "lúa mì", "lúa mạch", "mì soba", "wheat", "rye", "gluten"],
    "sesame": ["mè", "vừng", "sesame"],
}

ALLERGEN_TERM_TO_CODES = {
    "seafood": {"seafood", "fish", "shellfish"},
    "hải sản": {"seafood", "fish", "shellfish"},
    "hai san": {"seafood", "fish", "shellfish"},
    "shellfish": {"shellfish"},
    "hải sản có vỏ": {"shellfish"},
    "động vật giáp xác": {"shellfish"},
    "giáp xác": {"shellfish"},
    "tôm": {"shellfish"},
    "shrimp": {"shellfish"},
    "cua": {"shellfish"},
    "crab": {"shellfish"},
    "mực": {"shellfish"},
    "squid": {"shellfish"},
    "ngao": {"shellfish"},
    "nghêu": {"shellfish"},
    "fish": {"fish"},
    "cá": {"fish"},
    "salmon": {"fish"},
    "egg": {"egg"},
    "trứng": {"egg"},
    "trung": {"egg"},
    "dairy": {"dairy"},
    "sữa": {"dairy"},
    "sua": {"dairy"},
    "milk": {"dairy"},
    "soy": {"soy"},
    "đậu nành": {"soy"},
    "dau nanh": {"soy"},
    "đậu phụ": {"soy"},
    "đậu hũ": {"soy"},
    "tofu": {"soy"},
    "peanut": {"peanut"},
    "đậu phộng": {"peanut"},
    "dau phong": {"peanut"},
    "lạc": {"peanut"},
    "tree_nut": {"tree_nut"},
    "tree nut": {"tree_nut"},
    "hạt cây": {"tree_nut"},
    "hạt óc chó": {"tree_nut"},
    "óc chó": {"tree_nut"},
    "hạnh nhân": {"tree_nut"},
    "hạt điều": {"tree_nut"},
    "gluten": {"gluten"},
    "lúa mì": {"gluten"},
    "wheat": {"gluten"},
    "sesame": {"sesame"},
    "mè": {"sesame"},
    "vừng": {"sesame"},
}


def _strip_plant_false_positives(name_lower: str) -> str:
    """Mask plant-based Vietnamese terms that share substrings with animal keywords (e.g. đậu gà, bơ sáp)."""
    cleaned = name_lower.replace("đậu gà", "chickpea")
    cleaned = cleaned.replace("bơ sáp", "avocado")
    if "avocado" in cleaned:
        cleaned = re.sub(r"(?<!\w)bơ(?!\w)", "avocado", cleaned)
    return cleaned


class ConstraintEngine:
    """Rule-based filtering for meals based on user profile, exclusions, structured allergens, and dietary constraints."""

    @staticmethod
    def _term_matches_text(term: str, text: str) -> bool:
        if not term or not text:
            return False
        if term == text:
            return True
        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) is not None

    @classmethod
    def _expand_allergen_codes(cls, terms: List[str]) -> Set[str]:
        codes: Set[str] = set()
        for raw in terms:
            term = raw.lower().strip()
            if not term or term in ("không", "none"):
                continue
            normalized = term.replace(" ", "_").replace("-", "_")
            if term in ALLERGEN_TERM_TO_CODES:
                codes.update(ALLERGEN_TERM_TO_CODES[term])
            if normalized in ALLERGEN_TERM_TO_CODES:
                codes.update(ALLERGEN_TERM_TO_CODES[normalized])
            if normalized in ALLERGEN_FALLBACK_KEYWORDS:
                codes.add(normalized)
        return codes

    @classmethod
    def _matches_structured_allergens(cls, food: Food, terms: List[str]) -> bool:
        """Check user allergy/exclusion terms against normalized food.allergens (code, name_vi, name_en)."""
        allergens = getattr(food, "allergens", None) or []
        if not allergens or not terms:
            return False

        expanded_codes = cls._expand_allergen_codes(terms)

        for allergen in allergens:
            code = (getattr(allergen, "code", "") or "").lower().strip()
            name_vi = (getattr(allergen, "name_vi", "") or "").lower().strip()
            name_en = (getattr(allergen, "name_en", "") or "").lower().strip()

            if code and code in expanded_codes:
                return True

            for term in terms:
                normalized_code = term.replace(" ", "_").replace("-", "_")
                if normalized_code == code or term == code:
                    return True
                if cls._term_matches_text(term, name_vi) or cls._term_matches_text(term, name_en):
                    return True
        return False

    @classmethod
    def check_item_allergens(cls, food: Food, allergy_terms: List[str]) -> List[str]:
        """
        Inspect a single food item against declared allergy/exclusion terms.
        Returns a list of matched allergen triggers (empty list means item is allergen-safe).
        """
        cleaned_terms = [
            t.lower().strip()
            for t in (allergy_terms or [])
            if isinstance(t, str) and t.strip() and t.strip().lower() not in ("không", "none")
        ]
        if not cleaned_terms:
            return []

        matches: List[str] = []
        name_lower = (food.name or "").lower()
        food_allergens = getattr(food, "allergens", None) or []
        expanded_codes = cls._expand_allergen_codes(cleaned_terms)

        # 1. Structured allergen relation check
        for allergen in food_allergens:
            code = (getattr(allergen, "code", "") or "").lower().strip()
            name_vi = (getattr(allergen, "name_vi", "") or "").lower().strip()
            name_en = (getattr(allergen, "name_en", "") or "").lower().strip()
            if code and code in expanded_codes:
                matches.append(f"structured:{code}")
                continue
            for term in cleaned_terms:
                normalized_code = term.replace(" ", "_").replace("-", "_")
                if (
                    normalized_code == code
                    or term == code
                    or cls._term_matches_text(term, name_vi)
                    or cls._term_matches_text(term, name_en)
                ):
                    matches.append(f"structured:{code or term}")
                    break

        # 2. Direct term & expanded fallback keyword match on food name (word-boundary safe)
        for term in cleaned_terms:
            if cls._term_matches_text(term, name_lower):
                matches.append(f"name:{term}")
        for code in sorted(expanded_codes):
            for fkw in ALLERGEN_FALLBACK_KEYWORDS.get(code, []):
                if cls._term_matches_text(fkw, name_lower):
                    matches.append(f"keyword:{code}:{fkw}")
                    break

        return list(dict.fromkeys(matches))

    @staticmethod
    def filter_foods(
        foods: List[Food],
        request: MealRecommendationRequest,
        health_profile: Optional[HealthProfile] = None,
        low_sodium_required: bool = False,
    ) -> List[Food]:
        filtered: List[Food] = []

        # 1. Determine active dietary preference (from request or fallback to profile)
        active_preference = (
            request.dietary_preference
            or (health_profile.dietary_preference if health_profile else None)
        )
        pref_lower = active_preference.lower().strip() if active_preference else ""

        # Activate low_sodium independently when required by comorbidity OR preference
        effective_low_sodium = low_sodium_required or (
            pref_lower in ["low_sodium", "ít muối", "it_muoi"]
        )

        # 2. Build set of excluded food IDs
        excluded_ids = set(request.excluded_food_ids or [])

        # 3. Build lists of lowercase exclusion keywords and structured allergen terms
        excluded_keywords = [
            k.lower().strip() for k in (request.excluded_keywords or []) if k and k.strip()
        ]
        excluded_allergens = [
            a.lower().strip() for a in (request.excluded_allergens or []) if a and a.strip()
        ]
        all_allergy_terms = list(dict.fromkeys(excluded_allergens + excluded_keywords))

        # 4. Check each food item against constraints
        for food in foods:
            # Rule 1: Exclude by ID
            if food.id in excluded_ids:
                continue

            name_lower = food.name.lower()
            sanitized_name = _strip_plant_false_positives(name_lower)
            food_allergens = getattr(food, "allergens", None) or []
            food_allergen_codes = {
                (getattr(a, "code", "") or "").lower().strip() for a in food_allergens
            }

            # Rule 2A & 2B: Unified per-item allergen & keyword check (structured + word-boundary fallback)
            if all_allergy_terms and ConstraintEngine.check_item_allergens(food, all_allergy_terms):
                continue

            # Explicit substring keyword exclusion for user-entered free-text keywords
            if any(kw in name_lower for kw in excluded_keywords):
                continue

            # Rule 3: Vegetarian vs Vegan constraints
            # Group 3A: Vegan (Thuần chay) - Loại bỏ thịt, cá/hải sản VÀ toàn bộ sản phẩm từ động vật (trứng, sữa, bơ sữa...)
            if pref_lower in ["vegan", "thuần chay"]:
                if food.category == "dairy":
                    continue
                if food_allergen_codes & {"fish", "shellfish", "seafood", "egg", "dairy"}:
                    continue
                if any(ConstraintEngine._term_matches_text(mk, sanitized_name) for mk in MEAT_AND_SEAFOOD_KEYWORDS):
                    continue
                if any(ConstraintEngine._term_matches_text(ak, sanitized_name) for ak in ANIMAL_BYPRODUCT_KEYWORDS):
                    continue

            # Group 3B: Vegetarian (Ăn chay có trứng/sữa) - Chỉ loại bỏ thịt/hải sản, vẫn cho phép trứng và sữa
            elif pref_lower in ["vegetarian", "chay", "ăn chay"]:
                if food_allergen_codes & {"fish", "shellfish", "seafood"}:
                    continue
                if any(ek in sanitized_name for ek in ["trứng", "egg"]):
                    # Trứng gà / trứng vịt được phép cho người ăn chay, trừ khi có kèm thịt/hải sản thực sự
                    real_meat_keywords = [
                        "thịt",
                        "bò",
                        "heo",
                        "lợn",
                        "cá",
                        "tôm",
                        "cua",
                        "mực",
                        "hải sản",
                        "salmon",
                        "pork",
                        "beef",
                        "meat",
                        "seafood",
                    ]
                    if any(ConstraintEngine._term_matches_text(rmk, sanitized_name) for rmk in real_meat_keywords):
                        continue
                elif any(ConstraintEngine._term_matches_text(mk, sanitized_name) for mk in MEAT_AND_SEAFOOD_KEYWORDS):
                    continue

            # Rule 3C: Low-sodium constraint (independent of vegetarian/vegan/low_carb so multi-constraints combine safely)
            if effective_low_sodium:
                if food.sodium_mg is not None and float(food.sodium_mg) > 500.0:
                    continue

            # Rule 4: Extreme sugar filter for standalone staples/proteins (only when sugar_g is verified, never assuming None=0)
            if (
                food.category in ["staple", "protein"]
                and food.sugar_g is not None
                and float(food.sugar_g) > 15.0
            ):
                continue

            filtered.append(food)

        return filtered


class NutritionScoringEngine:
    """Scoring and ranking algorithm assessing nutrient density, fiber, GI/GL, and meal balance."""

    @staticmethod
    def score_item(
        food: Food,
        config: ScoringConfig = DEFAULT_SCORING_CONFIG,
        preference: Optional[str] = None,
        low_sodium_required: bool = False,
    ) -> Tuple[float, List[str], Optional[str]]:
        score = config.base_score
        reasons: List[str] = []
        warning: Optional[str] = None

        # 1. Fiber Assessment (only when fiber_g is present)
        if food.fiber_g is not None:
            fiber = float(food.fiber_g)
            if fiber > 0:
                fiber_bonus = min(fiber * config.fiber_weight, config.max_fiber_bonus)
                score += fiber_bonus
                reasons.append(
                    f"Chất xơ cao ({fiber:.1f}g) hỗ trợ làm chậm hấp thu glucose (+{fiber_bonus:.1f}đ)"
                )

        # 2. Glycemic Index (GI) Assessment
        if food.glycemic_index is not None:
            gi = float(food.glycemic_index)
            if gi <= 55:
                score += config.low_gi_bonus
                reasons.append(
                    f"Chỉ số đường huyết thấp GI={gi:.0f} (<= 55) giảm nguy cơ tăng vọt đường huyết (+{config.low_gi_bonus:.0f}đ)"
                )
            elif gi <= 69:
                score += config.medium_gi_bonus
                reasons.append(
                    f"Chỉ số đường huyết trung bình GI={gi:.0f} (+{config.medium_gi_bonus:.0f}đ)"
                )
            else:
                score -= config.high_gi_penalty
                reasons.append(
                    f"Chỉ số đường huyết cao GI={gi:.0f} (>= 70) (-{config.high_gi_penalty:.0f}đ)"
                )
                warning = f"Chỉ số GI của món ({gi:.0f}) ở mức cao; nên kết hợp nhiều rau xanh và kiểm soát lượng ăn."
        else:
            reasons.append("Chưa có kiểm định GI chính thức từ nguồn (đánh giá dựa trên carb và chất xơ)")

        # 3. Glycemic Load (GL) Assessment
        if food.glycemic_load is not None:
            gl = float(food.glycemic_load)
            if gl <= 10:
                score += config.low_gl_bonus
                reasons.append(
                    f"Tải lượng đường huyết thấp GL={gl:.1f} (<= 10) an toàn trong mỗi khẩu phần (+{config.low_gl_bonus:.0f}đ)"
                )
            elif gl >= 20:
                score -= config.high_gl_penalty
                reasons.append(
                    f"Tải lượng đường huyết cao GL={gl:.1f} (>= 20) (-{config.high_gl_penalty:.0f}đ)"
                )

        # 4. Sugar Penalty (distinguish verified sugar_g from unavailable NULL)
        if food.sugar_g is not None:
            sugar = float(food.sugar_g)
            if sugar > 5.0:
                penalty = (sugar - 5.0) * config.sugar_penalty_per_gram
                score -= penalty
                reasons.append(
                    f"Lượng đường đơn {sugar:.1f}g (> 5g/khẩu phần) (-{penalty:.1f}đ)"
                )
        else:
            reasons.append("Chưa có dữ liệu đường đơn từ nguồn (đánh giá qua tổng carb, chất xơ và GI)")

        # 5. Lean Protein & Healthy Fat (do NOT coerce missing protein_g/fat_g to 0)
        if food.protein_g is not None and food.fat_g is not None:
            protein = float(food.protein_g)
            fat = float(food.fat_g)
            if protein >= 10.0 and fat <= 6.0:
                score += config.lean_protein_bonus
                reasons.append(
                    f"Nguồn đạm nạc chất lượng ({protein:.1f}g protein, ít chất béo bão hòa) (+{config.lean_protein_bonus:.0f}đ)"
                )
            elif fat > 15.0 and food.category not in ("snack", "fat_oil"):
                score -= config.high_fat_penalty
                reasons.append(
                    f"Chất béo tương đối cao ({fat:.1f}g) (-{config.high_fat_penalty:.0f}đ)"
                )
        else:
            reasons.append("Chưa có đầy đủ dữ liệu đạm/chất béo từ nguồn")

        # 5b. Cardiovascular Risk Micronutrients (Sodium & Saturated Fat)
        if food.sodium_mg is not None:
            sodium = float(food.sodium_mg)
            if sodium > 500.0:
                score -= config.high_sodium_penalty
                reasons.append(
                    f"Natri cao ({sodium:.0f}mg/khẩu phần) (-{config.high_sodium_penalty:.0f}đ)"
                )
            if low_sodium_required:
                if sodium <= 120.0:
                    score += 8.0
                    reasons.append(
                        f"Natri thấp ({sodium:.0f}mg/khẩu phần) phù hợp kiểm soát huyết áp (+8đ)"
                    )
                elif sodium > 300.0:
                    score -= 12.0
                    reasons.append(
                        f"Natri tương đối cao cho chế độ ít muối ({sodium:.0f}mg/khẩu phần) (-12đ)"
                    )

        if food.saturated_fat_g is not None and float(food.saturated_fat_g) > 5.0:
            score -= config.high_saturated_fat_penalty
            reasons.append(
                f"Chất béo bão hòa cao ({float(food.saturated_fat_g):.1f}g/khẩu phần) (-{config.high_saturated_fat_penalty:.0f}đ)"
            )

        # 6. Dietary Preference Match
        if preference:
            pref = preference.lower().strip()
            name_lower = food.name.lower()
            sanitized_name = _strip_plant_false_positives(name_lower)
            if pref in ["vegan", "thuần chay"]:
                is_animal_product = (
                    food.category == "dairy"
                    or any(ConstraintEngine._term_matches_text(mk, sanitized_name) for mk in MEAT_AND_SEAFOOD_KEYWORDS)
                    or any(ConstraintEngine._term_matches_text(ak, sanitized_name) for ak in ANIMAL_BYPRODUCT_KEYWORDS)
                )
                if not is_animal_product and (
                    food.category in ["vegetables", "fruits", "fat_oil"]
                    or "tofu" in name_lower
                    or "đậu" in name_lower
                    or food.category == "staple"
                ):
                    score += config.preference_match_bonus
                    reasons.append(
                        f"Phù hợp với chế độ thuần chay (+{config.preference_match_bonus:.0f}đ)"
                    )
            elif pref in ["vegetarian", "chay", "ăn chay"] and (
                food.category in ["vegetables", "fruits", "dairy", "fat_oil"]
                or "tofu" in name_lower
                or "đậu" in name_lower
                or "trứng" in name_lower
            ):
                score += config.preference_match_bonus
                reasons.append(
                    f"Phù hợp với sở thích ăn chay (+{config.preference_match_bonus:.0f}đ)"
                )
            elif (
                pref in ["low_carb", "it_carb"]
                and food.carbohydrate_g is not None
                and float(food.carbohydrate_g) <= 15.0
            ):
                score += config.preference_match_bonus
                reasons.append(
                    f"Carbohydrate thấp phù hợp chế độ ít carb (+{config.preference_match_bonus:.0f}đ)"
                )

        # Clamp score between 0.0 and 100.0
        final_score = max(0.0, min(100.0, score))
        return round(final_score, 1), reasons, warning


class MealComposer:
    """Assembles a balanced meal plan according to the Diabetes Plate Method (ADA / VN Ministry of Health)."""

    CLINICAL_DISCLAIMER = (
        "Gợi ý dinh dưỡng mang tính chất hỗ trợ tự quản lý và tham khảo theo chuẩn Plate Method "
        "(ADA/Bộ Y tế). Không phải chỉ định điều trị y khoa. Người bệnh tuyệt đối không tự ý thay đổi thuốc điều trị "
        "và cần tham khảo ý kiến bác sĩ hoặc chuyên gia dinh dưỡng khi điều chỉnh chế độ ăn cá nhân."
    )

    MEAL_TYPE_SEED_OFFSETS = {
        "breakfast": 0,
        "lunch": 1,
        "dinner": 2,
        "snack": 3,
    }
    ANTI_REPEAT_PENALTY = 22.0

    @classmethod
    def _compute_rotation_seed(
        cls,
        meal_type: MealType,
        target_date: Optional[date],
        variation_seed: Optional[int],
    ) -> Optional[int]:
        if target_date is None and variation_seed is None:
            return None
        day_part = target_date.toordinal() if target_date is not None else 0
        var_part = int(variation_seed or 0) * 5
        meal_part = cls.MEAL_TYPE_SEED_OFFSETS.get(meal_type, 0)
        return day_part + var_part + meal_part

    @staticmethod
    def _pick_diverse_items(
        pool: List[Tuple[Food, float, List[str], Optional[str]]],
        count: int,
        seed_int: Optional[int],
        score_band: float = 14.0,
        max_pool: int = 6,
    ) -> List[Tuple[Food, float, List[str], Optional[str]]]:
        """Deterministically pick `count` distinct items from the top-scoring safe band."""
        if not pool or count <= 0:
            return []
        if seed_int is None or len(pool) <= count:
            return pool[:count]

        top_score = pool[0][1]
        eligible = [item for item in pool if item[1] >= top_score - score_band][:max_pool]
        if len(eligible) <= count:
            return pool[:count]

        n = len(eligible)
        start = seed_int % n
        picked: List[Tuple[Food, float, List[str], Optional[str]]] = []
        picked_ids: Set[uuid.UUID] = set()
        for step in range(n):
            cand = eligible[(start + step) % n]
            if cand[0].id not in picked_ids:
                picked.append(cand)
                picked_ids.add(cand[0].id)
                if len(picked) >= count:
                    break
        return picked

    @classmethod
    def compose(
        cls,
        candidate_foods: List[Food],
        meal_type: MealType,
        preference: Optional[str] = None,
        custom_target: Optional[NutritionTarget] = None,
        low_sodium_required: bool = False,
        avoid_food_ids: Optional[Set[uuid.UUID]] = None,
        target_date: Optional[date] = None,
        variation_seed: Optional[int] = None,
    ) -> Tuple[List[RecommendedFoodItem], str, List[str]]:
        # 0. Guard against empty candidate list (all foods filtered out by safety constraints)
        if not candidate_foods:
            meal_eval = (
                "Không tìm thấy thực phẩm phù hợp với các ràng buộc an toàn và chế độ ăn của bạn. "
                "Hệ thống không đề xuất thực đơn để đảm bảo an toàn, tránh vi phạm các yếu tố dị ứng hoặc kiêng khem đã khai báo."
            )
            safety_notes = [
                "Cảnh báo an toàn: Toàn bộ thực phẩm đã bị loại bỏ do vi phạm các ràng buộc an toàn "
                "(dị ứng thực phẩm, món kiêng khem hoặc chế độ ăn). "
                "Hệ thống tuân thủ nguyên tắc an toàn y tế và tuyệt đối không tự động bỏ qua các ràng buộc an toàn."
            ]
            return [], meal_eval, safety_notes

        avoid_set: Set[uuid.UUID] = set(avoid_food_ids or set())
        rotation_seed = cls._compute_rotation_seed(meal_type, target_date, variation_seed)

        # 1. Score all candidates (apply strong soft anti-repeat penalty while keeping items as safe fallback)
        scored_items: List[Tuple[Food, float, List[str], Optional[str]]] = []
        for food in candidate_foods:
            score, reasons, warning = NutritionScoringEngine.score_item(
                food,
                preference=preference,
                low_sodium_required=low_sodium_required,
            )
            if avoid_set and food.id in avoid_set:
                score = round(max(0.0, score - cls.ANTI_REPEAT_PENALTY), 1)
            scored_items.append((food, score, reasons, warning))

        # Sort items descending by score (stable secondary sort by name for deterministic rotation)
        scored_items.sort(key=lambda x: (-x[1], (x[0].name or "").lower()))

        selected_tuples: List[Tuple[Food, float, List[str], Optional[str]]] = []
        safety_notes: List[str] = []

        # 2. Structure composition based on meal_type
        if meal_type in ["lunch", "dinner"]:
            # Plate Method: 1/4 Carb (Staple) + 1/4 Protein + 1/2 Vegetables
            staples = [item for item in scored_items if item[0].category == "staple"]
            proteins = [item for item in scored_items if item[0].category == "protein"]
            vegetables = [item for item in scored_items if item[0].category == "vegetables"]

            if staples:
                selected_tuples.extend(cls._pick_diverse_items(staples, 1, rotation_seed))
            if proteins:
                p_seed = (rotation_seed + 1) if rotation_seed is not None else None
                selected_tuples.extend(cls._pick_diverse_items(proteins, 1, p_seed))
            if vegetables:
                v_seed = (rotation_seed + 2) if rotation_seed is not None else None
                selected_tuples.extend(
                    cls._pick_diverse_items(vegetables, min(2, len(vegetables)), v_seed)
                )

        elif meal_type == "breakfast":
            # Breakfast: pick complementary items from staple/dairy/protein/fruits (avoiding heavy stews/soups when lighter options exist)
            breakfast_candidates = [
                item
                for item in scored_items
                if item[0].category in ["staple", "dairy", "protein", "fruits"]
            ]
            # Prefer breakfast-appropriate items (not heavy lunch/dinner soups/braises) first
            light_breakfast = [
                item
                for item in breakfast_candidates
                if not any(tok in item[0].name.lower() for tok in ("canh ", "kho tộ", "kho tiêu"))
            ]
            ordered_breakfast = light_breakfast + [
                item for item in breakfast_candidates if item not in light_breakfast
            ]
            # Group by category and pick top diverse representative per category
            by_cat: dict[str, List[Tuple[Food, float, List[str], Optional[str]]]] = {}
            for item in ordered_breakfast:
                by_cat.setdefault(item[0].category, []).append(item)

            # Determine category order by best score in each category
            cat_order = sorted(
                by_cat.keys(),
                key=lambda c: (-by_cat[c][0][1], c),
            )
            for idx, cat in enumerate(cat_order):
                c_seed = (rotation_seed + idx) if rotation_seed is not None else None
                picked = cls._pick_diverse_items(by_cat[cat], 1, c_seed)
                if picked:
                    selected_tuples.append(picked[0])
                if len(selected_tuples) >= 2:
                    break

            # If personalized breakfast target is higher than 1.45x of 2 items, add a 3rd complementary item
            # (e.g. dairy/fruit/protein) before scaling to avoid unnecessary 2.0x portion clamping
            if (
                custom_target
                and custom_target.target_energy_kcal
                and len(selected_tuples) == 2
                and sum(float(t[0].energy_kcal) for t in selected_tuples) * 1.45
                < float(custom_target.target_energy_kcal)
            ):
                chosen_cats = {t[0].category for t in selected_tuples}
                for idx, cat in enumerate(cat_order):
                    if cat not in chosen_cats:
                        c_seed = (rotation_seed + idx + 2) if rotation_seed is not None else None
                        picked = cls._pick_diverse_items(by_cat[cat], 1, c_seed)
                        if picked:
                            selected_tuples.append(picked[0])
                            break

        elif meal_type == "snack":
            # Snack: strongly prefer true snack categories (fruits, snack, dairy) first;
            # only fall back to other low-carb items (<= 20g carb, excluding cooking oil) if none exist
            primary_snacks = [
                item
                for item in scored_items
                if item[0].category in ["fruits", "snack", "dairy"]
            ]
            fallback_snacks = [
                item
                for item in scored_items
                if item[0].category not in ["fruits", "snack", "dairy", "fat_oil"]
                and item[0].carbohydrate_g is not None
                and float(item[0].carbohydrate_g) <= 20.0
            ]
            snack_pool = primary_snacks or fallback_snacks
            if snack_pool:
                selected_tuples.extend(cls._pick_diverse_items(snack_pool, 1, rotation_seed))

        # Fallback if specific category was empty: pick top items from safe candidates
        if not selected_tuples and scored_items:
            for item in scored_items[:2]:
                selected_tuples.append(item)

        if not selected_tuples:
            meal_eval = (
                "Không tìm thấy thực phẩm phù hợp cho loại bữa ăn này theo các ràng buộc an toàn đã thiết lập. "
                "Hệ thống không đề xuất thực đơn để đảm bảo an toàn."
            )
            safety_notes.append(
                "Cảnh báo: Không có thực phẩm nào đạt điều kiện an toàn và cấu trúc cho loại bữa ăn này."
            )
            return [], meal_eval, safety_notes

        # 2b. Compute dynamic serving multiplier based on target_energy_kcal / target_carbohydrate_g
        final_multiplier, clamp_warnings = cls._calculate_serving_multiplier(
            selected_tuples=selected_tuples,
            custom_target=custom_target,
        )
        safety_notes.extend(clamp_warnings)

        selected_foods: List[RecommendedFoodItem] = [
            cls._to_recommended_item(item_tuple, multiplier=final_multiplier)
            for item_tuple in selected_tuples
        ]

        # 2c. P9.1C.1 energy shortfall bridging: if personalized energy target is still under-served (< 92%)
        # due to carb ceiling or 2.0x serving cap, add safe low-carb complements (fat_oil / protein / snack / dairy)
        # without violating allergies, carb ceiling, or sodium limits.
        if custom_target and custom_target.target_energy_kcal:
            target_kcal = float(custom_target.target_energy_kcal)
            max_carb_allowed = (
                float(custom_target.max_carbohydrate_g)
                if custom_target.max_carbohydrate_g is not None
                else (20.0 if meal_type == "snack" else 55.0)
            )
            if custom_target.target_carbohydrate_g is not None:
                max_carb_allowed = min(max_carb_allowed, float(custom_target.target_carbohydrate_g))
            sodium_cap = 550.0 if low_sodium_required else 700.0

            used_ids = {f.food_id for f in selected_foods}
            cur_kcal = sum(f.energy_kcal for f in selected_foods)
            cur_carb = sum(f.carbohydrate_g for f in selected_foods)
            cur_sodium = sum((f.sodium_mg or 0.0) for f in selected_foods)

            if cur_kcal < target_kcal * 0.995:
                if meal_type in ["lunch", "dinner"]:
                    cat_priority = {"fat_oil": 0, "protein": 1, "snack": 2, "dairy": 3}
                    max_fat_oil_items = 1
                elif meal_type == "breakfast":
                    cat_priority = {"protein": 0, "dairy": 1, "snack": 2, "fat_oil": 3}
                    max_fat_oil_items = 1
                else:
                    # Snack: strongly prefer natural healthy snacks/dairy/fruits/protein;
                    # allow at most 1 fat_oil ONLY as last-resort safety-floor fallback when non-oil snacks cannot reach target
                    cat_priority = {"snack": 0, "dairy": 1, "fruits": 2, "protein": 3, "fat_oil": 4}
                    max_fat_oil_items = 1

                fat_oil_count = sum(1 for f in selected_foods if f.category == "fat_oil")

                extras = [
                    t for t in scored_items
                    if t[0].id not in used_ids
                    and t[0].category in cat_priority
                    and float(t[0].energy_kcal) > 0
                ]
                # Prefer category priority (natural snacks before oil), non-repeated items, then highest score
                extras.sort(
                    key=lambda t: (
                        cat_priority[t[0].category],
                        1 if t[0].id in avoid_set else 0,
                        -t[1],
                    )
                )

                for cand_tuple in extras:
                    if cur_kcal >= target_kcal * 1.0:
                        break
                    cand = cand_tuple[0]
                    if cand.category == "fat_oil":
                        if fat_oil_count >= max_fat_oil_items:
                            continue
                        # For snacks, only use fat_oil if non-oil items failed to reach 96% of target
                        if meal_type == "snack" and cur_kcal >= target_kcal * 0.96:
                            continue
                    gap_kcal = target_kcal - cur_kcal
                    base_kcal = float(cand.energy_kcal)
                    base_carb = float(cand.carbohydrate_g)
                    base_sodium = float(cand.sodium_mg) if cand.sodium_mg is not None else 0.0

                    # Choose safe multiplier for complement
                    if cand.category == "fat_oil":
                        # 5g–10g healthy oil (0.5x–1.0x)
                        mult = 1.0 if gap_kcal >= base_kcal * 0.85 else 0.5
                    else:
                        raw_m = gap_kcal / base_kcal
                        mult = round(max(0.5, min(1.5, raw_m)), 2)

                    # Shrink multiplier if carb or sodium would exceed cap (floor to avoid rounding overshoot)
                    if base_carb > 0 and cur_carb + base_carb * mult > max_carb_allowed:
                        max_carb_mult = math.floor(((max_carb_allowed - cur_carb) / base_carb) * 100.0) / 100.0
                        if max_carb_mult < 0.5:
                            continue
                        mult = min(mult, max_carb_mult)

                    if base_sodium > 0 and cur_sodium + base_sodium * mult > sodium_cap:
                        max_na_mult = math.floor(((sodium_cap - cur_sodium) / base_sodium) * 100.0) / 100.0
                        if max_na_mult < 0.5:
                            continue
                        mult = min(mult, max_na_mult)

                    if mult < 0.5:
                        continue
                    if cur_kcal + base_kcal * mult > target_kcal * 1.18:
                        capped_m = (target_kcal * 1.12 - cur_kcal) / base_kcal
                        if capped_m < 0.5:
                            continue
                        mult = round(capped_m, 2)

                    comp_item = cls._to_recommended_item(cand_tuple, multiplier=mult)
                    if cand.category == "fat_oil":
                        fat_oil_count += 1
                        comp_item.reasons.append(
                            "Bổ sung chất béo lành mạnh trong chế biến để đạt mức năng lượng an toàn"
                        )
                    else:
                        comp_item.reasons.append(
                            "Bổ sung thực phẩm ít carb an toàn để đáp ứng nhu cầu năng lượng cá nhân"
                        )
                    selected_foods.append(comp_item)
                    used_ids.add(cand.id)
                    cur_kcal += comp_item.energy_kcal
                    cur_carb += comp_item.carbohydrate_g
                    cur_sodium += (comp_item.sodium_mg or 0.0)

        # 3-5. Calculate totals, safety evaluation, and meal summary via shared helper
        meal_eval, eval_notes = cls.evaluate_meal_safety(
            selected_foods=selected_foods,
            meal_type=meal_type,
            custom_target=custom_target,
            low_sodium_required=low_sodium_required,
        )
        safety_notes.extend(eval_notes)

        return selected_foods, meal_eval, safety_notes

    @staticmethod
    def evaluate_meal_safety(
        selected_foods: List[RecommendedFoodItem],
        meal_type: MealType,
        custom_target: Optional[NutritionTarget] = None,
        low_sodium_required: bool = False,
    ) -> Tuple[str, List[str]]:
        """Evaluate meal totals and emit clinical glycemic, energy, & cardiovascular safety notes."""
        notes: List[str] = []
        total_energy = round(sum(f.energy_kcal for f in selected_foods), 2)
        total_carb = round(sum(f.carbohydrate_g for f in selected_foods), 2)
        total_protein = round(sum(f.protein_g for f in selected_foods), 2)
        total_fiber = round(sum((f.fiber_g or 0) for f in selected_foods), 2)

        # Energy target adequacy check (P9.1C.1: never silently violate configured energy floor/target)
        if custom_target and custom_target.target_energy_kcal:
            target_kcal = float(custom_target.target_energy_kcal)
            if target_kcal > 0:
                ratio_pct = round(total_energy / target_kcal * 100.0, 1)
                if total_energy < target_kcal * 0.85:
                    notes.append(
                        f"Cảnh báo năng lượng: Năng lượng bữa ăn ({total_energy:.1f} kcal) chỉ đạt {ratio_pct:.1f}% "
                        f"mục tiêu ({target_kcal:.1f} kcal) do giới hạn khẩu phần hoặc ràng buộc dinh dưỡng. "
                        f"Khuyến nghị tham khảo chuyên gia dinh dưỡng nếu tình trạng thiếu hụt kéo dài."
                    )
                elif total_energy > target_kcal * 1.25:
                    notes.append(
                        f"Cảnh báo năng lượng: Năng lượng bữa ăn ({total_energy:.1f} kcal) vượt quá mục tiêu "
                        f"({target_kcal:.1f} kcal, đạt {ratio_pct:.1f}%)."
                    )

        # Safety evaluation on Carbohydrates
        max_carb_allowed = 55.0  # Default safe upper bound for main meals (ADA recommendation)
        if custom_target and custom_target.max_carbohydrate_g:
            max_carb_allowed = custom_target.max_carbohydrate_g
        elif meal_type == "snack":
            max_carb_allowed = 20.0

        if total_carb > max_carb_allowed:
            notes.append(
                f"Lưu ý: Bữa ăn có tổng lượng carbohydrate {total_carb:.1f}g (vượt ngưỡng gợi ý {max_carb_allowed:.1f}g). "
                f"Khuyến nghị cân nhắc giảm khẩu phần tinh bột hoặc tăng vận động nhẹ sau ăn nếu chỉ số đường huyết trước ăn đang cao."
            )

        if meal_type in ["lunch", "dinner"] and total_fiber < 4.0:
            notes.append(
                "Lượng chất xơ trong bữa ăn còn thấp (< 4g). Hãy bổ sung thêm rau xanh luộc hoặc salad để làm chậm hấp thu đường."
            )
        elif meal_type not in ["lunch", "dinner"] and total_fiber < 2.0:
            notes.append(
                "Lượng chất xơ trong bữa ăn còn thấp (< 2g). Có thể bổ sung thêm rau xanh hoặc trái cây ít ngọt giàu chất xơ."
            )

        # Cardiovascular safety notes (Sodium & Saturated Fat)
        total_sodium = round(
            sum(f.sodium_mg for f in selected_foods if f.sodium_mg is not None), 2
        )
        total_sat_fat = round(
            sum(f.saturated_fat_g for f in selected_foods if f.saturated_fat_g is not None), 2
        )

        sodium_warn_threshold = 600.0 if low_sodium_required else 700.0
        if total_sodium > sodium_warn_threshold:
            notes.append(
                f"Cảnh báo tim mạch: Tổng lượng natri bữa ăn ({total_sodium:.0f}mg) vượt ngưỡng {sodium_warn_threshold:.0f}mg/bữa. "
                f"Khuyến nghị hạn chế muối và nước chấm để kiểm soát huyết áp."
            )

        if total_sat_fat > 7.0:
            notes.append(
                f"Cảnh báo tim mạch: Tổng chất béo bão hòa ({total_sat_fat:.1f}g) vượt ngưỡng 7g/bữa. "
                f"Khuyến nghị giảm mỡ động vật để bảo vệ tim mạch."
            )

        meal_eval = (
            f"Bữa ăn cấu trúc theo nguyên tắc Đĩa ăn cho bệnh nhân đái tháo đường: "
            f"Tổng năng lượng {total_energy:.0f} kcal, "
            f"Carbohydrate {total_carb:.1f}g, Đạm {total_protein:.1f}g, "
            f"Chất xơ {total_fiber:.1f}g. Giữ ổn định chỉ số đường huyết sau bữa ăn."
        )
        return meal_eval, notes

    @staticmethod
    def _calculate_serving_multiplier(
        selected_tuples: List[Tuple[Food, float, List[str], Optional[str]]],
        custom_target: Optional[NutritionTarget],
    ) -> Tuple[float, List[str]]:
        """
        Calculate a safe serving multiplier in [0.5, 2.0] based on target_energy_kcal, target_carbohydrate_g,
        and max_carbohydrate_g. Prioritizes glycemic control by taking the stricter ratio when multiple bounds exist.
        """
        if not custom_target or (
            custom_target.target_energy_kcal is None
            and custom_target.target_carbohydrate_g is None
        ):
            return 1.0, []

        base_kcal = sum(float(t[0].energy_kcal) for t in selected_tuples)
        base_carb = sum(float(t[0].carbohydrate_g) for t in selected_tuples)

        ratios: List[Tuple[str, float]] = []
        if custom_target.target_energy_kcal is not None and base_kcal > 0:
            ratios.append(("energy", custom_target.target_energy_kcal / base_kcal))
        if custom_target.target_carbohydrate_g is not None and base_carb > 0:
            ratios.append(("target_carb", custom_target.target_carbohydrate_g / base_carb))
        elif custom_target.max_carbohydrate_g is not None and base_carb > 0:
            ratios.append(("max_carb", custom_target.max_carbohydrate_g / base_carb))

        if not ratios:
            return 1.0, []

        # Glycemic control priority: take the stricter (smaller) ratio
        binding_kind, raw_multiplier = min(ratios, key=lambda x: x[1])
        warnings: List[str] = []

        if raw_multiplier < 0.5:
            clamped = 0.5
            warnings.append(
                "Cảnh báo khẩu phần: Mục tiêu năng lượng/carbohydrate quá thấp so với khẩu phần tối thiểu an toàn. "
                "Hệ thống đã giữ mức khẩu phần tối thiểu 0.5x để tránh thiếu hụt dinh dưỡng."
            )
        elif raw_multiplier > 2.0:
            clamped = 2.0
            warnings.append(
                "Cảnh báo khẩu phần: Mục tiêu năng lượng/carbohydrate quá cao cho một bữa ăn. "
                "Hệ thống đã giới hạn mức khẩu phần tối đa 2.0x để tránh quá tải chuyển hóa và tăng đường huyết sau ăn."
            )
        elif binding_kind == "max_carb":
            # Floor to 2 decimals when max_carbohydrate_g binds so rounding never pushes total carb over the cap
            clamped = math.floor(raw_multiplier * 100.0) / 100.0
        else:
            clamped = round(raw_multiplier, 2)

        return clamped, warnings

    @staticmethod
    def _to_recommended_item(
        item_tuple: Tuple[Food, float, List[str], Optional[str]],
        multiplier: float = 1.0,
    ) -> RecommendedFoodItem:
        food, score, reasons, warning = item_tuple
        item_reasons = list(reasons)
        if multiplier != 1.0:
            item_reasons.append(
                f"Khẩu phần được điều chỉnh x{multiplier:.2f} theo mục tiêu năng lượng/carbohydrate"
            )

        return RecommendedFoodItem(
            food_id=food.id,
            food_name=food.name,
            category=food.category,
            serving_size_g=float(food.serving_size_g),
            serving_multiplier=multiplier,
            energy_kcal=round(float(food.energy_kcal) * multiplier, 2),
            carbohydrate_g=round(float(food.carbohydrate_g) * multiplier, 2),
            protein_g=round(float(food.protein_g) * multiplier, 2),
            fat_g=round(float(food.fat_g) * multiplier, 2),
            fiber_g=(
                round(float(food.fiber_g) * multiplier, 2)
                if food.fiber_g is not None
                else None
            ),
            sugar_g=(
                round(float(food.sugar_g) * multiplier, 2)
                if food.sugar_g is not None
                else None
            ),
            glycemic_index=float(food.glycemic_index) if food.glycemic_index is not None else None,
            glycemic_load=(
                round(float(food.glycemic_load) * multiplier, 2)
                if food.glycemic_load is not None
                else None
            ),
            sodium_mg=(
                round(float(food.sodium_mg) * multiplier, 2)
                if food.sodium_mg is not None
                else None
            ),
            saturated_fat_g=(
                round(float(food.saturated_fat_g) * multiplier, 2)
                if food.saturated_fat_g is not None
                else None
            ),
            score=score,
            reasons=item_reasons,
            item_warning=warning,
        )

