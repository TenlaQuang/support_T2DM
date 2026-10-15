"""
Food Database Interface - Phân hệ Dinh dưỡng Đái tháo đường Type 2 (P9.1C.1 Aligned)
Đọc dữ liệu trực tiếp từ PostgreSQL (ưu tiên) hoặc food_database.json (fallback),
bảo đảm nhất quán 100% về category, sugar_g (NULL vs 0.0), sodium_mg và structured allergens
giữa PostgreSQL, food_db.py và Nutrition Engine.
"""

import importlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

if sys.platform.startswith("win"):
    try:
        _reconfigure = getattr(sys.stdout, "reconfigure", None)
        if callable(_reconfigure):
            _reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_JSON_PATH = BASE_DIR / "food_database.json"


class FoodDatabase:
    """Quản lý và truy vấn cơ sở dữ liệu thực phẩm chuẩn hóa."""

    def __init__(
        self,
        json_path: Optional[Path] = None,
        use_postgres: bool = True,
        only_f_codes: bool = False,
    ):
        self.json_path = json_path or DEFAULT_JSON_PATH
        self.use_postgres = use_postgres
        self.only_f_codes = only_f_codes
        self.foods: List[Dict[str, Any]] = []
        self._food_map: Dict[str, Dict[str, Any]] = {}
        self.source_storage: str = "JSON"
        self.load()

    def load(self) -> None:
        """Tải dữ liệu thực phẩm, ưu tiên PostgreSQL, fallback sang JSON."""
        if self.use_postgres:
            try:
                self._load_from_postgres()
                self.source_storage = "PostgreSQL"
                return
            except Exception:
                pass

        self._load_from_json()
        self.source_storage = "JSON"

    def _load_from_json(self) -> None:
        if not self.json_path.exists():
            raise FileNotFoundError(f"Không tìm thấy file cơ sở dữ liệu: {self.json_path}")
        with open(self.json_path, "r", encoding="utf-8") as f:
            self.foods = json.load(f)
        self._food_map = {item["food_id"]: item for item in self.foods if item.get("food_id")}

    def _load_from_postgres(self) -> None:
        backend_dir = BASE_DIR / "backend"
        if str(backend_dir) not in sys.path:
            sys.path.insert(0, str(backend_dir))
        from sqlalchemy import select
        SessionLocal = importlib.import_module("app.db.session").SessionLocal
        Food = importlib.import_module("app.models.food").Food

        session = SessionLocal()
        try:
            stmt = select(Food).where(Food.is_test_data == False)  # noqa: E712
            if self.only_f_codes:
                stmt = stmt.where(Food.name.like("[F%"))
            db_foods = list(session.scalars(stmt.order_by(Food.name)).all())
            if not db_foods:
                raise ValueError("Bảng foods trong PostgreSQL chưa có dữ liệu chính thức.")

            loaded: List[Dict[str, Any]] = []
            for item in db_foods:
                raw_name = item.name.strip()
                food_id = str(item.id)
                clean_name = raw_name
                if raw_name.startswith("[") and "]" in raw_name:
                    food_id = raw_name[1 : raw_name.index("]")].strip().upper()
                    clean_name = raw_name[raw_name.index("]") + 1 :].strip()

                gi = float(item.glycemic_index) if item.glycemic_index is not None else None
                if gi is None:
                    gi_cat = "Chưa có dữ liệu"
                elif gi == 0:
                    gi_cat = "Rất thấp (0)"
                elif gi <= 55:
                    gi_cat = "Thấp"
                elif gi <= 69:
                    gi_cat = "Trung bình"
                else:
                    gi_cat = "Cao"

                allergen_objs = getattr(item, "allergens", None) or []
                allergen_codes = sorted({a.code.lower() for a in allergen_objs})
                allergens_text = (
                    ", ".join(a.name_vi for a in allergen_objs) if allergen_objs else "Không"
                )

                sugar_val = float(item.sugar_g) if item.sugar_g is not None else None
                loaded.append(
                    {
                        "uuid": str(item.id),
                        "food_id": food_id,
                        "name": clean_name,
                        "raw_name": raw_name,
                        "category": item.category,
                        "serving_size": float(item.serving_size_g),
                        "serving_unit": f"{float(item.serving_size_g):g}g",
                        "energy_kcal": float(item.energy_kcal),
                        "carb_g": float(item.carbohydrate_g),
                        "protein_g": float(item.protein_g),
                        "fat_g": float(item.fat_g),
                        "fiber_g": float(item.fiber_g) if item.fiber_g is not None else None,
                        "sugar_g": sugar_val,
                        "sugar_status": (
                            "unavailable"
                            if sugar_val is None
                            else ("verified_zero" if sugar_val == 0.0 else "verified")
                        ),
                        "sodium_mg": float(item.sodium_mg) if item.sodium_mg is not None else None,
                        "glycemic_index": gi,
                        "glycemic_load": (
                            float(item.glycemic_load) if item.glycemic_load is not None else None
                        ),
                        "gi_category": gi_cat,
                        "allergen_codes": allergen_codes,
                        "allergens": allergens_text,
                        "source": item.source_name or "Viện Dinh dưỡng Quốc gia",
                    }
                )
            self.foods = loaded
            self._food_map = {item["food_id"]: item for item in self.foods}
        finally:
            session.close()

    def get_by_id(self, food_id: str) -> Optional[Dict[str, Any]]:
        return self._food_map.get(food_id.strip().upper())

    def search_by_name(self, keyword: str) -> List[Dict[str, Any]]:
        kw = keyword.lower().strip()
        return [f for f in self.foods if kw in f["name"].lower()]

    def filter_by_category(self, category: str) -> List[Dict[str, Any]]:
        cat = category.lower().strip()
        return [f for f in self.foods if f["category"].lower() == cat]

    def summary(self) -> Dict[str, Any]:
        by_cat: Dict[str, int] = {}
        sugar_null = 0
        sugar_zero = 0
        for f in self.foods:
            by_cat[f["category"]] = by_cat.get(f["category"], 0) + 1
            if f.get("sugar_g") is None:
                sugar_null += 1
            elif f.get("sugar_g") == 0.0:
                sugar_zero += 1
        return {
            "source_storage": self.source_storage,
            "total": len(self.foods),
            "by_category": dict(sorted(by_cat.items())),
            "sugar_null": sugar_null,
            "sugar_zero": sugar_zero,
        }
