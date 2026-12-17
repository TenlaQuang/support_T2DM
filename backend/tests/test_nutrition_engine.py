import uuid
from decimal import Decimal

from app.models.food import Food
from app.models.health_profile import HealthProfile
from app.schemas.nutrition import (
    MealRecommendationRequest,
    NutritionTarget,
)
from app.services.nutrition_engine import (
    ConstraintEngine,
    MealComposer,
    NutritionScoringEngine,
    ScoringConfig,
)


def _make_dummy_food(
    name: str,
    category: str,
    carb: float,
    protein: float,
    fat: float,
    fiber: float = 0.0,
    sugar: float = 0.0,
    gi: float = None,
    gl: float = None,
) -> Food:
    return Food(
        id=uuid.uuid4(),
        name=name,
        category=category,
        serving_size_g=Decimal("100.00"),
        energy_kcal=Decimal(str(carb * 4 + protein * 4 + fat * 9)),
        carbohydrate_g=Decimal(str(carb)),
        protein_g=Decimal(str(protein)),
        fat_g=Decimal(str(fat)),
        fiber_g=Decimal(str(fiber)),
        sugar_g=Decimal(str(sugar)),
        glycemic_index=Decimal(str(gi)) if gi is not None else None,
        glycemic_load=Decimal(str(gl)) if gl is not None else None,
        is_test_data=True,
    )


def test_scoring_engine_fiber_and_gi():
    """Verify that fiber and low GI increase the food score."""
    low_gi_high_fiber_food = _make_dummy_food(
        name="Brown Rice",
        category="staple",
        carb=30.0,
        protein=4.0,
        fat=1.0,
        fiber=4.0,  # +12 pts
        gi=50.0,     # +15 pts
        gl=15.0,     # 0 pts
    )
    score, reasons, warning = NutritionScoringEngine.score_item(low_gi_high_fiber_food)
    # base 50 + 12 (fiber) + 15 (low gi) = 77
    assert score >= 75.0
    assert any("Chất xơ cao" in r for r in reasons)
    assert any("Chỉ số đường huyết thấp" in r for r in reasons)
    assert warning is None


def test_scoring_engine_high_gi_penalty():
    """Verify high GI food incurs score penalty and warning."""
    high_gi_food = _make_dummy_food(
        name="White Bread",
        category="staple",
        carb=50.0,
        protein=4.0,
        fat=1.0,
        fiber=0.5,
        gi=75.0,  # -20 pts
    )
    score, reasons, warning = NutritionScoringEngine.score_item(high_gi_food)
    assert score < 50.0
    assert any("Chỉ số đường huyết cao" in r for r in reasons)
    assert warning is not None


def test_scoring_engine_handles_missing_required_nutrients():
    """Transient Food objects with missing nutrients must not crash scoring and must NOT be treated as 0g (P9.1C)."""
    food = _make_dummy_food("Món chưa đủ dữ liệu", "protein", 10, 0, 0)
    food.protein_g = None
    food.fat_g = None
    food.carbohydrate_g = None
    food.sugar_g = None

    score, reasons, warning = NutritionScoringEngine.score_item(
        food, preference="low_carb"
    )

    assert isinstance(score, float)
    # Missing carbohydrate_g must NOT be defaulted to 0 and rewarded as low_carb
    assert not any("Carbohydrate thấp" in reason for reason in reasons)
    assert any("Chưa có dữ liệu đường đơn" in reason for reason in reasons)
    assert any("Chưa có đầy đủ dữ liệu đạm/chất béo" in reason for reason in reasons)


def test_constraint_engine_exclusions():
    """Verify keyword and ID exclusion rules."""
    food1 = _make_dummy_food("Tôm hấp", "protein", 0, 20, 1)
    food2 = _make_dummy_food("Ức gà luộc", "protein", 0, 25, 2)
    food3 = _make_dummy_food("Đậu phụ sốt cà", "protein", 5, 10, 5)

    request = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_keywords=["tôm"],
        excluded_food_ids=[food2.id],
    )

    filtered = ConstraintEngine.filter_foods(
        foods=[food1, food2, food3],
        request=request,
    )

    assert len(filtered) == 1
    assert filtered[0].name == "Đậu phụ sốt cà"


def test_constraint_engine_vegetarian_preference():
    """Verify vegetarian constraint excludes meats and fish."""
    chicken = _make_dummy_food("Ức gà phi lê", "protein", 0, 30, 3)
    salmon = _make_dummy_food("Cá hồi áp chảo", "protein", 0, 22, 10)
    tofu = _make_dummy_food("Đậu phụ trắng hấp", "protein", 2, 10, 5)

    request = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="vegetarian",
    )

    filtered = ConstraintEngine.filter_foods(
        foods=[chicken, salmon, tofu],
        request=request,
    )

    assert len(filtered) == 1
    assert filtered[0].name == "Đậu phụ trắng hấp"


def test_meal_composer_plate_method_and_safety_disclaimer():
    """Verify meal composer balances staple, protein, and vegetables with clinical disclaimer."""
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Ức gà", "protein", 0, 30, 3)
    veg = _make_dummy_food("Bông cải xanh", "vegetables", 8, 3, 0.5, fiber=3.5, gi=15)

    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
    )

    assert len(items) >= 3
    categories = [i.category for i in items]
    assert "staple" in categories
    assert "protein" in categories
    assert "vegetables" in categories
    assert "Đĩa ăn" in meal_eval
    assert MealComposer.CLINICAL_DISCLAIMER is not None


def test_allergy_exclusion_single_food():
    """Verify that when a user is allergic to a specific food (e.g. tôm), that food is excluded while safe foods remain."""
    shrimp = _make_dummy_food("Tôm hấp sả", "protein", 0, 24, 1)
    fish = _make_dummy_food("Cá basa hấp", "protein", 0, 18, 5)
    rice = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3)

    req = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_keywords=["tôm"],
    )

    candidates = ConstraintEngine.filter_foods(
        foods=[shrimp, fish, rice],
        request=req,
    )

    assert len(candidates) == 2
    names = [f.name for f in candidates]
    assert "Tôm hấp sả" not in names
    assert "Cá basa hấp" in names
    assert "Gạo lứt" in names


def test_all_foods_excluded_returns_empty_candidates():
    """Verify that when all foods violate safety exclusions, ConstraintEngine returns an empty list without error."""
    food1 = _make_dummy_food("Ức gà luộc", "protein", 0, 30, 2)
    food2 = _make_dummy_food("Trứng luộc", "protein", 0, 12, 10)

    req = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_keywords=["gà", "trứng"],
    )

    candidates = ConstraintEngine.filter_foods(
        foods=[food1, food2],
        request=req,
    )

    assert candidates == []


def test_meal_composer_no_candidates_no_unsafe_fallback():
    """Verify that when candidate list is empty, MealComposer returns empty items and safe message, NEVER falling back."""
    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[],
        meal_type="lunch",
    )

    assert items == []
    assert "Không tìm thấy thực phẩm phù hợp với các ràng buộc an toàn" in meal_eval
    assert any("Cảnh báo an toàn" in n for n in safety_notes)


def test_meal_composer_with_valid_foods_works_normally():
    """Verify that when valid foods are present, MealComposer still creates a balanced plate normally."""
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Đậu phụ hấp", "protein", 2, 10, 5, fiber=1)
    veg = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.5, fiber=3, gi=15)

    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
    )

    assert len(items) == 3
    assert any(i.category == "staple" for i in items)
    assert any(i.category == "protein" for i in items)
    assert any(i.category == "vegetables" for i in items)
    assert "Đĩa ăn" in meal_eval


def test_constraint_engine_vegan_excludes_eggs_and_dairy():
    """Verify vegan constraint excludes meats, fish, eggs, and dairy products."""
    chicken = _make_dummy_food("Ức gà phi lê", "protein", 0, 30, 3)
    salmon = _make_dummy_food("Cá hồi phi lê", "protein", 0, 22, 10)
    egg = _make_dummy_food("Trứng gà luộc", "protein", 0.6, 6.3, 5.3)
    yogurt = _make_dummy_food("Sữa chua không đường", "dairy", 4.5, 12, 0.5)
    tofu = _make_dummy_food("Đậu phụ trắng hấp", "protein", 2, 10, 5)
    broccoli = _make_dummy_food("Bông cải xanh luộc", "vegetables", 8, 3, 0.5, fiber=3.5)

    request = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="vegan",
    )

    filtered = ConstraintEngine.filter_foods(
        foods=[chicken, salmon, egg, yogurt, tofu, broccoli],
        request=request,
    )

    filtered_names = [f.name for f in filtered]
    assert "Trứng gà luộc" not in filtered_names
    assert "Sữa chua không đường" not in filtered_names
    assert "Ức gà phi lê" not in filtered_names
    assert "Cá hồi phi lê" not in filtered_names
    assert "Đậu phụ trắng hấp" in filtered_names
    assert "Bông cải xanh luộc" in filtered_names

    # Also test Vietnamese keyword "thuần chay"
    request_vn = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="thuần chay",
    )
    filtered_vn = ConstraintEngine.filter_foods(
        foods=[chicken, salmon, egg, yogurt, tofu, broccoli],
        request=request_vn,
    )
    filtered_vn_names = [f.name for f in filtered_vn]
    assert "Trứng gà luộc" not in filtered_vn_names
    assert "Sữa chua không đường" not in filtered_vn_names
    assert "Đậu phụ trắng hấp" in filtered_vn_names


def test_constraint_engine_vegetarian_allows_eggs_and_dairy():
    """Verify vegetarian constraint excludes meats and fish, but allows eggs and dairy."""
    chicken = _make_dummy_food("Ức gà phi lê", "protein", 0, 30, 3)
    salmon = _make_dummy_food("Cá hồi phi lê", "protein", 0, 22, 10)
    egg = _make_dummy_food("Trứng gà luộc", "protein", 0.6, 6.3, 5.3)
    yogurt = _make_dummy_food("Sữa chua không đường", "dairy", 4.5, 12, 0.5)
    tofu = _make_dummy_food("Đậu phụ trắng hấp", "protein", 2, 10, 5)

    request = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="vegetarian",
    )

    filtered = ConstraintEngine.filter_foods(
        foods=[chicken, salmon, egg, yogurt, tofu],
        request=request,
    )

    filtered_names = [f.name for f in filtered]
    assert "Ức gà phi lê" not in filtered_names
    assert "Cá hồi phi lê" not in filtered_names
    assert "Trứng gà luộc" in filtered_names
    assert "Sữa chua không đường" in filtered_names
    assert "Đậu phụ trắng hấp" in filtered_names

    # Also test Vietnamese keyword "ăn chay"
    request_vn = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        dietary_preference="ăn chay",
    )
    filtered_vn = ConstraintEngine.filter_foods(
        foods=[chicken, salmon, egg, yogurt, tofu],
        request=request_vn,
    )
    filtered_vn_names = [f.name for f in filtered_vn]
    assert "Trứng gà luộc" in filtered_vn_names
    assert "Sữa chua không đường" in filtered_vn_names
    assert "Ức gà phi lê" not in filtered_vn_names


def test_meal_composer_default_multiplier_without_targets():
    """Verify serving_multiplier remains 1.0 when no energy or carb targets are provided."""
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Đậu phụ hấp", "protein", 2, 10, 5, fiber=1)
    veg = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.5, fiber=3, gi=15)

    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
        custom_target=None,
    )

    assert len(items) == 3
    for item in items:
        assert item.serving_multiplier == 1.0
        assert not any("Khẩu phần được điều chỉnh" in r for r in item.reasons)


def test_meal_composer_scales_portion_with_target_energy():
    """Verify serving_multiplier scales proportionally with target_energy_kcal and syncs all nutrients."""
    # Base kcal: staple = 165, protein = 93, veg = 32.5 -> Total base kcal = 290.5
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Đậu phụ hấp", "protein", 2, 10, 5, fiber=1)
    veg = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.5, fiber=3, gi=15)

    target_kcal = 435.75  # 1.5x of 290.5
    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
        custom_target=NutritionTarget(target_energy_kcal=target_kcal),
    )

    assert len(items) == 3
    for item in items:
        assert item.serving_multiplier == 1.5
        assert any("Khẩu phần được điều chỉnh x1.50" in r for r in item.reasons)

    # Verify scaled totals match sum of scaled items
    total_kcal = round(sum(i.energy_kcal for i in items), 2)
    assert abs(total_kcal - target_kcal) < 0.5
    # Verify GL scaled while GI stayed unchanged
    staple_item = next(i for i in items if i.category == "staple")
    assert staple_item.glycemic_index == 55.0
    assert staple_item.glycemic_load == round(19.0 * 1.5, 2)


def test_meal_composer_respects_target_carbohydrate_limit():
    """Verify min(energy_ratio, carb_ratio) prioritizes glycemic control when carb target is strict."""
    # Base kcal = 290.5, Base carb = 35 + 2 + 4 = 41g
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Đậu phụ hấp", "protein", 2, 10, 5, fiber=1)
    veg = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.5, fiber=3, gi=15)

    # High energy target (500 kcal -> ratio ~1.72) vs strict carb target (30g -> ratio ~0.73)
    items, meal_eval, safety_notes = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
        custom_target=NutritionTarget(
            target_energy_kcal=500.0,
            target_carbohydrate_g=30.0,
        ),
    )

    assert len(items) == 3
    expected_multiplier = round(30.0 / 41.0, 2)  # 0.73
    for item in items:
        assert item.serving_multiplier == expected_multiplier

    total_carb = round(sum(i.carbohydrate_g for i in items), 2)
    assert total_carb <= 30.5  # Within rounding tolerance of 30g


def test_meal_composer_clamps_extreme_targets_with_warning():
    """Verify extreme low/high targets clamp serving_multiplier to [0.5, 2.0] and emit clear warnings."""
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    protein = _make_dummy_food("Đậu phụ hấp", "protein", 2, 10, 5, fiber=1)
    veg = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.5, fiber=3, gi=15)

    # Case 1: Extremely low target (50 kcal -> raw ~0.17, clamped to 0.5)
    low_items, _, low_warnings = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
        custom_target=NutritionTarget(target_energy_kcal=50.0),
    )
    assert all(i.serving_multiplier == 0.5 for i in low_items)
    assert any("tối thiểu 0.5x" in w for w in low_warnings)

    # Case 2: Extremely high target (2500 kcal -> raw ~8.6, clamped to 2.0)
    high_items, _, high_warnings = MealComposer.compose(
        candidate_foods=[staple, protein, veg],
        meal_type="lunch",
        custom_target=NutritionTarget(target_energy_kcal=2500.0),
    )
    assert all(i.serving_multiplier == 2.0 for i in high_items)
    assert any("tối đa 2.0x" in w for w in high_warnings)


def test_scoring_and_safety_notes_sodium_and_saturated_fat():
    """Verify high sodium (>500mg) and high saturated fat (>5g) incur penalties and trigger cardiovascular safety notes (>700mg / >7g), while None is handled safely."""
    staple = _make_dummy_food("Gạo lứt", "staple", 35, 4, 1, fiber=3, gi=55, gl=19)
    staple.sodium_mg = 5.0
    staple.saturated_fat_g = 0.3

    salty_fatty_protein = _make_dummy_food("Thịt kho mặn", "protein", 2, 20, 18, fiber=0)
    salty_fatty_protein.sodium_mg = 850.0  # > 500mg item & > 700mg meal
    salty_fatty_protein.saturated_fat_g = 8.0  # > 5g item & > 7g meal

    veg = _make_dummy_food("Bông cải xanh", "vegetables", 8, 3, 0.5, fiber=3.5, gi=15)
    # Intentionally leave sodium_mg and saturated_fat_g as None on veg to test safe None handling

    # 1. Verify item-level scoring penalties
    score, reasons, _ = NutritionScoringEngine.score_item(salty_fatty_protein)
    assert any("Natri cao" in r for r in reasons)
    assert any("Chất béo bão hòa cao" in r for r in reasons)

    # 2. Verify meal-level cardiovascular safety notes
    items, _, safety_notes = MealComposer.compose(
        candidate_foods=[staple, salty_fatty_protein, veg],
        meal_type="lunch",
    )
    assert any("Cảnh báo tim mạch: Tổng lượng natri bữa ăn" in note for note in safety_notes)
    assert any("Cảnh báo tim mạch: Tổng chất béo bão hòa" in note for note in safety_notes)
    protein_item = next(i for i in items if i.food_name == "Thịt kho mặn")
    assert protein_item.sodium_mg == 850.0
    assert protein_item.saturated_fat_g == 8.0


def test_constraint_engine_structured_allergens_and_keyword_fallback():
    """Verify structured food.allergens filtering (shellfish, soy, egg) and backward-compatible keyword fallback."""
    from app.models.allergen import Allergen

    shellfish_allergen = Allergen(code="shellfish", name_vi="Hải sản có vỏ", name_en="Shellfish")
    seafood_allergen = Allergen(code="seafood", name_vi="Hải sản", name_en="Seafood")
    soy_allergen = Allergen(code="soy", name_vi="Đậu nành", name_en="Soy")
    egg_allergen = Allergen(code="egg", name_vi="Trứng", name_en="Egg")

    shrimp = _make_dummy_food("Tôm sú hấp sả", "protein", 0.2, 22.8, 0.8)
    shrimp.allergens = [shellfish_allergen, seafood_allergen]

    # Name intentionally does NOT contain "soy" or "đậu nành" — must be caught via structured allergen relation
    yuba = _make_dummy_food("Tàu hũ ky tươi hấp", "protein", 4.2, 16.5, 7.2)
    yuba.allergens = [soy_allergen]

    egg_white = _make_dummy_food("Lòng trắng trứng gà hấp", "protein", 0.7, 10.9, 0.2)
    egg_white.allergens = [egg_allergen]

    chicken = _make_dummy_food("Ức gà phi lê áp chảo", "protein", 0.0, 31.0, 3.6)
    chicken.allergens = []

    # Legacy food without structured allergens — must still be excluded by keyword fallback
    legacy_peanut = _make_dummy_food("Đậu phộng luộc nhạt", "snack", 7.4, 4.7, 7.7)
    legacy_peanut.allergens = []

    pool = [shrimp, yuba, egg_white, chicken, legacy_peanut]

    # 1. Exclude shellfish by allergen code
    req_shellfish = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_keywords=["shellfish"],
    )
    res_shellfish = ConstraintEngine.filter_foods(foods=pool, request=req_shellfish)
    names_shellfish = [f.name for f in res_shellfish]
    assert "Tôm sú hấp sả" not in names_shellfish
    assert "Tàu hũ ky tươi hấp" in names_shellfish
    assert "Ức gà phi lê áp chảo" in names_shellfish

    # 2. Exclude soy by Vietnamese allergen name_vi (catches "Tàu hũ ky tươi hấp" even without "đậu nành" in name)
    req_soy = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_keywords=["đậu nành"],
    )
    res_soy = ConstraintEngine.filter_foods(foods=pool, request=req_soy)
    names_soy = [f.name for f in res_soy]
    assert "Tàu hũ ky tươi hấp" not in names_soy
    assert "Ức gà phi lê áp chảo" in names_soy

    # 3. Exclude egg + soy + shellfish via excluded_allergens
    req_multi = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="lunch",
        excluded_allergens=["shellfish", "soy", "egg"],
    )
    res_multi = ConstraintEngine.filter_foods(foods=pool, request=req_multi)
    names_multi = [f.name for f in res_multi]
    assert "Tôm sú hấp sả" not in names_multi
    assert "Tàu hũ ky tươi hấp" not in names_multi
    assert "Lòng trắng trứng gà hấp" not in names_multi
    assert "Ức gà phi lê áp chảo" in names_multi

    # 4. Fallback for untagged food via allergen code "peanut"
    req_peanut = MealRecommendationRequest(
        user_id=uuid.uuid4(),
        meal_type="snack",
        excluded_allergens=["peanut"],
    )
    res_peanut = ConstraintEngine.filter_foods(foods=pool, request=req_peanut)
    assert "Đậu phộng luộc nhạt" not in [f.name for f in res_peanut]


def test_meal_composer_avoid_food_ids_diversifies_lunch_and_dinner():
    """Verify strong anti-repeat penalty rotates dinner onto distinct foods from lunch."""
    s1 = _make_dummy_food("Cơm gạo lứt", "staple", 35, 4, 1, fiber=3.5, gi=50, gl=17)
    s2 = _make_dummy_food("Khoai lang luộc", "staple", 30, 2, 0.2, fiber=3.8, gi=48, gl=14)
    p1 = _make_dummy_food("Ức gà không da luộc", "protein", 0, 28, 2.5, fiber=0, gi=0, gl=0)
    p2 = _make_dummy_food("Cá hồi áp chảo", "protein", 0, 24, 5.0, fiber=0, gi=0, gl=0)
    v1 = _make_dummy_food("Bông cải xanh luộc", "vegetables", 6, 3, 0.4, fiber=3.5, gi=15, gl=1)
    v2 = _make_dummy_food("Rau muống luộc", "vegetables", 4, 3, 0.3, fiber=3.2, gi=15, gl=1)
    v3 = _make_dummy_food("Bí xanh luộc", "vegetables", 4, 1, 0.2, fiber=2.5, gi=15, gl=1)
    v4 = _make_dummy_food("Cải thìa luộc", "vegetables", 3, 2, 0.2, fiber=2.8, gi=15, gl=1)

    pool = [s1, s2, p1, p2, v1, v2, v3, v4]
    lunch_items, _, _ = MealComposer.compose(candidate_foods=pool, meal_type="lunch")
    lunch_ids = {it.food_id for it in lunch_items}

    dinner_items, _, _ = MealComposer.compose(
        candidate_foods=pool,
        meal_type="dinner",
        avoid_food_ids=lunch_ids,
    )
    dinner_ids = {it.food_id for it in dinner_items}
    assert lunch_ids.isdisjoint(dinner_ids), f"Expected distinct dinner foods, overlap={lunch_ids & dinner_ids}"


def test_meal_composer_variation_seed_and_date_rotate_safe_pool():
    """Verify variation_seed / target_date rotates across top-scoring safe candidates deterministically."""
    from datetime import date

    staples = [
        _make_dummy_food("Cơm gạo lứt", "staple", 34, 4, 1, fiber=3.5, gi=50, gl=16),
        _make_dummy_food("Khoai lang hấp", "staple", 30, 2, 0.3, fiber=3.8, gi=48, gl=14),
        _make_dummy_food("Yến mạch nguyên cám", "staple", 28, 5, 2.5, fiber=4.2, gi=52, gl=13),
    ]
    proteins = [
        _make_dummy_food("Ức gà luộc", "protein", 0, 26, 2.5, fiber=0, gi=0, gl=0),
        _make_dummy_food("Cá thu hấp", "protein", 0, 24, 4.5, fiber=0, gi=0, gl=0),
        _make_dummy_food("Đậu phụ hấp", "protein", 2, 12, 4.0, fiber=1.5, gi=15, gl=1),
    ]
    vegs = [
        _make_dummy_food("Bông cải xanh", "vegetables", 6, 3, 0.4, fiber=3.5, gi=15, gl=1),
        _make_dummy_food("Cải ngọt luộc", "vegetables", 4, 2, 0.3, fiber=3.0, gi=15, gl=1),
        _make_dummy_food("Su su luộc", "vegetables", 5, 1, 0.2, fiber=2.8, gi=20, gl=1),
    ]
    pool = staples + proteins + vegs

    day1, _, _ = MealComposer.compose(
        candidate_foods=pool, meal_type="lunch", target_date=date(2026, 12, 14), variation_seed=0
    )
    day2, _, _ = MealComposer.compose(
        candidate_foods=pool, meal_type="lunch", target_date=date(2026, 12, 15), variation_seed=0
    )
    var2, _, _ = MealComposer.compose(
        candidate_foods=pool, meal_type="lunch", target_date=date(2026, 12, 14), variation_seed=1
    )

    assert {i.food_id for i in day1} != {i.food_id for i in day2}
    assert {i.food_id for i in day1} != {i.food_id for i in var2}


def test_meal_composer_caps_fat_oil_to_one_and_excludes_from_snack():
    """Verify bridging never adds 2 cooking oils to a main meal and never adds cooking oil to snacks."""
    staple = _make_dummy_food("Cơm gạo lứt", "staple", 34, 4, 1, fiber=3.5, gi=50, gl=16)
    protein = _make_dummy_food("Ức gà luộc", "protein", 0, 24, 2.0, fiber=0, gi=0, gl=0)
    veg = _make_dummy_food("Bông cải xanh", "vegetables", 6, 3, 0.4, fiber=3.5, gi=15, gl=1)
    oil1 = _make_dummy_food("Dầu ô liu nguyên chất", "fat_oil", 0, 0, 10.0, fiber=0, gi=0, gl=0)
    oil2 = _make_dummy_food("Dầu thực vật", "fat_oil", 0, 0, 10.0, fiber=0, gi=0, gl=0)
    fruit = _make_dummy_food("Quả ổi", "fruits", 8, 2, 0.8, fiber=4.5, gi=30, gl=3)
    nuts = _make_dummy_food("Hạnh nhân rang nhạt", "snack", 3, 6, 12.0, fiber=3.5, gi=15, gl=1)

    pool = [staple, protein, veg, oil1, oil2, fruit, nuts]

    # Main meal needing extra kcal: at most 1 fat_oil item
    lunch_items, _, _ = MealComposer.compose(
        candidate_foods=pool,
        meal_type="lunch",
        custom_target=NutritionTarget(target_energy_kcal=650.0, max_carbohydrate_g=55.0),
    )
    lunch_oils = [i for i in lunch_items if i.category == "fat_oil"]
    assert len(lunch_oils) <= 1

    # Snack needing extra kcal: zero fat_oil items (uses nuts instead)
    snack_items, _, _ = MealComposer.compose(
        candidate_foods=pool,
        meal_type="snack",
        custom_target=NutritionTarget(target_energy_kcal=200.0, max_carbohydrate_g=20.0),
    )
    snack_oils = [i for i in snack_items if i.category == "fat_oil"]
    assert len(snack_oils) == 0
    assert any(i.food_name == "Hạnh nhân rang nhạt" for i in snack_items)







