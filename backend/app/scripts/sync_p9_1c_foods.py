"""Idempotent P9.1C.1 audit sync script for the 35 [F001]-[F035] Vietnamese foods in PostgreSQL.

Fixes audit findings from P9.1C without modifying database schema:
1. Distinguishes verified sugar_g = 0.0 (only 6 pure zero-carb foods: F007-F011, F030)
   from unavailable simple sugar data (sugar_g = NULL for the other 29 VN NIN foods).
2. Reclassifies [F030] vegetable oil to category='fat_oil' (never protein/snack)
   and [F031]-[F034] protein-rich dishes from 'staple' to 'protein'.
3. Populates verified sodium_mg and structured food_allergens relations on all 35 [Fxxx] rows
   so PostgreSQL, food_db.py, and Nutrition Engine stay 100% consistent.

Usage:
    D:\\NCKH-2026-2027\\.venv\\Scripts\\python.exe -m app.scripts.sync_p9_1c_foods
"""

from decimal import Decimal
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.allergen import Allergen
from app.models.food import Food

# Canonical audit metadata for the 35 [F001]-[F035] VN NIN foods
# sugar_g is 0.0 ONLY when carbohydrate_g == 0.0 (verified zero-carb meats/fish/oil);
# None means unavailable in VN NIN 2007 source (must NOT be coerced to 0.0).
P9_1C_FOOD_AUDIT_MAP: Dict[str, Dict[str, Any]] = {
    "F001": {"category": "staple", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": []},
    "F002": {"category": "staple", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": []},
    "F003": {"category": "staple", "sodium_mg": 55.0, "sugar_g": None, "allergen_codes": []},
    "F004": {"category": "staple", "sodium_mg": 3.0, "sugar_g": None, "allergen_codes": []},
    "F005": {"category": "staple", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": ["gluten"]},
    "F006": {"category": "staple", "sodium_mg": 180.0, "sugar_g": None, "allergen_codes": ["gluten"]},
    "F007": {"category": "protein", "sodium_mg": 74.0, "sugar_g": Decimal("0.00"), "allergen_codes": []},
    "F008": {"category": "protein", "sodium_mg": 60.0, "sugar_g": Decimal("0.00"), "allergen_codes": []},
    "F009": {"category": "protein", "sodium_mg": 65.0, "sugar_g": Decimal("0.00"), "allergen_codes": []},
    "F010": {"category": "protein", "sodium_mg": 90.0, "sugar_g": Decimal("0.00"), "allergen_codes": ["fish", "seafood"]},
    "F011": {"category": "protein", "sodium_mg": 59.0, "sugar_g": Decimal("0.00"), "allergen_codes": ["fish", "seafood"]},
    "F012": {"category": "protein", "sodium_mg": 148.0, "sugar_g": None, "allergen_codes": ["shellfish", "seafood"]},
    "F013": {"category": "protein", "sodium_mg": 62.0, "sugar_g": None, "allergen_codes": ["egg"]},
    "F014": {"category": "protein", "sodium_mg": 7.0, "sugar_g": None, "allergen_codes": ["soy"]},
    "F015": {"category": "vegetables", "sodium_mg": 28.0, "sugar_g": None, "allergen_codes": []},
    "F016": {"category": "vegetables", "sodium_mg": 33.0, "sugar_g": None, "allergen_codes": []},
    "F017": {"category": "vegetables", "sodium_mg": 5.0, "sugar_g": None, "allergen_codes": []},
    "F018": {"category": "vegetables", "sodium_mg": 79.0, "sugar_g": None, "allergen_codes": []},
    "F019": {"category": "vegetables", "sodium_mg": 12.0, "sugar_g": None, "allergen_codes": []},
    "F020": {"category": "vegetables", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": []},
    "F021": {"category": "vegetables", "sodium_mg": 5.0, "sugar_g": None, "allergen_codes": []},
    "F022": {"category": "vegetables", "sodium_mg": 6.0, "sugar_g": None, "allergen_codes": []},
    "F023": {"category": "fruits", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": []},
    "F024": {"category": "fruits", "sodium_mg": 1.0, "sugar_g": None, "allergen_codes": []},
    "F025": {"category": "fruits", "sodium_mg": 1.0, "sugar_g": None, "allergen_codes": []},
    "F026": {"category": "fruits", "sodium_mg": 2.0, "sugar_g": None, "allergen_codes": []},
    "F027": {"category": "fruits", "sodium_mg": 1.0, "sugar_g": None, "allergen_codes": []},
    "F028": {"category": "snack", "sodium_mg": 1.0, "sugar_g": None, "allergen_codes": ["tree_nut"]},
    "F029": {"category": "snack", "sodium_mg": 5.0, "sugar_g": None, "allergen_codes": ["peanut"]},
    "F030": {"category": "fat_oil", "sodium_mg": 0.0, "sugar_g": Decimal("0.00"), "allergen_codes": ["soy"]},
    "F031": {"category": "protein", "sodium_mg": 380.0, "sugar_g": None, "allergen_codes": []},
    "F032": {"category": "protein", "sodium_mg": 350.0, "sugar_g": None, "allergen_codes": []},
    "F033": {"category": "protein", "sodium_mg": 420.0, "sugar_g": None, "allergen_codes": ["fish", "seafood"]},
    "F034": {"category": "protein", "sodium_mg": 290.0, "sugar_g": None, "allergen_codes": ["soy"]},
    "F035": {"category": "staple", "sodium_mg": 180.0, "sugar_g": None, "allergen_codes": []},
}


def extract_f_code(name: str) -> Optional[str]:
    stripped = (name or "").strip()
    if stripped.startswith("[F") and "]" in stripped:
        return stripped[1 : stripped.index("]")].strip().upper()
    return None


def sync_p9_1c_foods(db: Session, export_json_path: Optional[Path] = None) -> Dict[str, Any]:
    """Synchronize the 35 [F001]-[F035] PostgreSQL food records with audited P9.1C.1 metadata."""
    allergen_map: Dict[str, Allergen] = {
        a.code.lower(): a for a in db.scalars(select(Allergen)).all()
    }
    foods = list(db.scalars(select(Food).where(Food.name.like("[F%"))).all())

    updated_count = 0
    sugar_null_count = 0
    sugar_zero_count = 0
    exported_rows: List[Dict[str, Any]] = []

    for food in sorted(foods, key=lambda f: extract_f_code(f.name) or f.name):
        fcode = extract_f_code(food.name)
        if not fcode or fcode not in P9_1C_FOOD_AUDIT_MAP:
            continue

        spec = P9_1C_FOOD_AUDIT_MAP[fcode]
        food.category = spec["category"]
        food.sodium_mg = spec["sodium_mg"]
        food.sugar_g = spec["sugar_g"]
        food.allergens = [
            allergen_map[c] for c in spec["allergen_codes"] if c in allergen_map
        ]
        updated_count += 1

        if spec["sugar_g"] is None:
            sugar_null_count += 1
        else:
            sugar_zero_count += 1

        clean_name = food.name[food.name.index("]") + 1 :].strip()
        gi = float(food.glycemic_index) if food.glycemic_index is not None else None
        exported_rows.append(
            {
                "food_id": fcode,
                "name": clean_name,
                "category": food.category,
                "serving_size": float(food.serving_size_g),
                "serving_unit": f"{float(food.serving_size_g):g}g",
                "energy_kcal": float(food.energy_kcal),
                "carb_g": float(food.carbohydrate_g),
                "protein_g": float(food.protein_g),
                "fat_g": float(food.fat_g),
                "fiber_g": float(food.fiber_g) if food.fiber_g is not None else None,
                "sugar_g": float(food.sugar_g) if food.sugar_g is not None else None,
                "sugar_status": "verified_zero" if food.sugar_g is not None else "unavailable",
                "sodium_mg": float(food.sodium_mg) if food.sodium_mg is not None else None,
                "glycemic_index": gi,
                "glycemic_load": float(food.glycemic_load) if food.glycemic_load is not None else None,
                "allergen_codes": list(spec["allergen_codes"]),
                "allergens": (
                    ", ".join(allergen_map[c].name_vi for c in spec["allergen_codes"] if c in allergen_map)
                    if spec["allergen_codes"]
                    else "Không"
                ),
                "source": food.source_name or "Viện Dinh dưỡng Quốc gia (Bảng thành phần thực phẩm VN)",
            }
        )

    db.commit()

    if export_json_path is not None and exported_rows:
        export_json_path.write_text(
            json.dumps(exported_rows, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return {
        "updated_count": updated_count,
        "sugar_null_count": sugar_null_count,
        "sugar_zero_count": sugar_zero_count,
        "exported_count": len(exported_rows),
    }


def main() -> None:
    root_dir = Path(__file__).resolve().parent.parent.parent.parent
    export_path = root_dir / "food_database.json"
    db = SessionLocal()
    try:
        summary = sync_p9_1c_foods(db, export_json_path=export_path)
        print("=== P9.1C.1 FOOD AUDIT SYNC SUMMARY ===")
        for k, v in summary.items():
            print(f"  {k}: {v}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
