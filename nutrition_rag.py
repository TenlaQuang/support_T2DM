"""
Module: nutrition_rag.py (P9.1E – Gemini API Explanation + Numerical/Citation/Abstention Guards)

Nguyên tắc bất biến:
- Nutrition Recommendation Engine là nguồn dữ liệu DUY NHẤT quyết định món ăn, khẩu phần,
  kcal, carbohydrate, protein, fat, fiber và sodium.
- RAG truy xuất tri thức từ FAISS Knowledge Base (K001–K029) và ánh xạ nguồn thật (M001–M008).
- Gemini API chỉ diễn giải cơ sở khoa học, TUYỆT ĐỐI không thay đổi số liệu hay tự bịa thực đơn.
- Với trường hợp `abstained` (CKD, thiếu hồ sơ, xung đột ràng buộc): KHÔNG gọi Gemini API.
- Không gửi PII (tên, email, user_id, ngày sinh) vào prompt hay log.
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

if sys.stdout.encoding != "utf-8":
    try:
        _reconf = getattr(sys.stdout, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from generator import GeminiLLMGenerator
from rag_chain import verify_citations
from retriever import MedicalRetriever
from source_resolver import SourceResolver

logger = logging.getLogger("rag.nutrition_explainer")

NUTRITION_SYSTEM_INSTRUCTION = """Bạn là trợ lý AI chuyên giải thích thực đơn hỗ trợ người trưởng thành mắc đái tháo đường type 2, dựa trên thực đơn đã được Nutrition Recommendation Engine tính toán và kiến thức y khoa trong CONTEXT.

BẮT BUỘC TUÂN THỦ TUYỆT ĐỐI:
1. KHÔNG tự thêm món ăn mới, KHÔNG thay đổi khẩu phần hay sửa bất kỳ con số dinh dưỡng nào (kcal, carb, protein, fat, chất xơ, natri) từ Engine. Nếu nêu số liệu, phải giữ NGUYÊN CHÍNH XÁC con số Engine cung cấp.
2. CHỈ sử dụng kiến thức y khoa có trong CONTEXT để giải thích nguyên tắc dinh dưỡng. Nếu Context không đủ thông tin cho một khía cạnh nào đó, hãy nói rõ giới hạn.
3. Giải thích rõ vì sao các món ăn được lựa chọn (GI thấp/trung bình, chất xơ, đạm nạc, Plate Method) và nêu lưu ý dựa trên hồ sơ lâm sàng ẩn danh.
4. CHỈ trích dẫn các mã [K001], [K002]... thực sự xuất hiện trong CONTEXT. Tuyệt đối KHÔNG tự bịa tên tài liệu, mã K khác hoặc URL.
5. KHÔNG chẩn đoán bệnh, KHÔNG kê đơn hoặc hướng dẫn thay đổi liều thuốc.
6. Luôn nhắc nhở người bệnh tham khảo bác sĩ hoặc chuyên gia dinh dưỡng khi cần điều chỉnh chế độ ăn cá nhân."""

# Regexes to extract stated nutrition numbers for numerical consistency audit
_KCAL_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*kcal\b", re.IGNORECASE)
_CARB_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*g\s*(?:carb(?:ohydrate)?|tinh bột)\b", re.IGNORECASE)
_PROTEIN_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*g\s*(?:đạm|protein)\b", re.IGNORECASE)
_FIBER_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*g\s*(?:chất xơ|xơ|fiber)\b", re.IGNORECASE)
_SODIUM_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*mg\s*(?:natri|sodium|muối)\b", re.IGNORECASE)

_FORBIDDEN_CLINICAL_PATTERNS = [
    r"\btôi kê đơn\b",
    r"(?:bạn nên|hãy|cần)\s+(?:uống|dùng|tăng liều|giảm liều|ngưng|bỏ)\s+(?:thuốc|metformin|insulin|sulfonylurea)",
    r"\buống metformin\b",
    r"\btiêm \d+\s*đơn vị\b",
    r"\btăng liều insulin\b",
    r"(?<!không\s)(?<!tuyệt đối không\s)\bngưng dùng thuốc\b",
    r"(?<!không\s)(?<!tuyệt đối không\s)\bbỏ thuốc điều trị\b",
]


def _parse_num(raw: str) -> Optional[float]:
    cleaned = raw.strip()
    # Handle Vietnamese thousand separators like "1.483,7" or "2.000"
    if "." in cleaned and "," in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif re.match(r"^\d{1,3}\.\d{3}$", cleaned):
        cleaned = cleaned.replace(".", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def sanitize_profile_for_prompt(user_profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Strip PII (name, email, user_id, DOB) so only anonymized clinical context is sent to LLM."""
    if not user_profile:
        return {}
    allowed_keys = (
        "nutrition_goal",
        "dietary_preference",
        "comorbidities",
        "allergies",
        "bmi_category",
        "target_energy_kcal",
        "activity_level",
    )
    sanitized: Dict[str, Any] = {}
    for key in allowed_keys:
        val = user_profile.get(key)
        if val not in (None, "", []):
            sanitized[key] = val
    return sanitized


def _collect_authoritative_numbers(
    meal_plan: Dict[str, Any],
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Set[float]]:
    """Collect every authoritative number produced by Nutrition Engine (totals, per-meal, per-item, targets)."""
    allowed: Dict[str, Set[float]] = {
        "kcal": set(),
        "carb": set(),
        "protein": set(),
        "fiber": set(),
        "sodium": set(),
    }

    def _add(bucket: str, val: Any) -> None:
        if val is not None:
            try:
                allowed[bucket].add(float(val))
            except (TypeError, ValueError):
                pass

    # Daily totals
    _add("kcal", meal_plan.get("daily_total_energy_kcal"))
    _add("carb", meal_plan.get("daily_total_carbohydrate_g"))
    _add("protein", meal_plan.get("daily_total_protein_g"))
    _add("fiber", meal_plan.get("daily_total_fiber_g"))
    _add("sodium", meal_plan.get("daily_total_sodium_mg"))

    # Single-meal totals
    _add("kcal", meal_plan.get("total_energy_kcal"))
    _add("carb", meal_plan.get("total_carbohydrate_g"))
    _add("protein", meal_plan.get("total_protein_g"))
    _add("fiber", meal_plan.get("total_fiber_g"))
    _add("sodium", meal_plan.get("total_sodium_mg"))

    # Clinical threshold reference numbers (ADA/MOH sodium caps 2000/2300/600/700, fiber 4g/25g/30g, carb 55g/20g)
    allowed["sodium"].update({500.0, 600.0, 700.0, 1500.0, 2000.0, 2300.0})
    allowed["fiber"].update({4.0, 20.0, 25.0, 30.0, 38.0})
    allowed["carb"].update({15.0, 20.0, 45.0, 55.0, 60.0})

    if user_profile:
        _add("kcal", user_profile.get("target_energy_kcal"))
        _add("kcal", user_profile.get("tdee_kcal"))
        _add("kcal", user_profile.get("bmr_kcal"))
    # Standard floor references
    allowed["kcal"].update({1200.0, 1300.0, 1400.0, 400.0})

    # Per-meal & per-item values
    meals_dict = meal_plan.get("meals")
    if isinstance(meals_dict, dict):
        for m in meals_dict.values():
            if not isinstance(m, dict):
                continue
            _add("kcal", m.get("total_energy_kcal"))
            _add("carb", m.get("total_carbohydrate_g"))
            _add("protein", m.get("total_protein_g"))
            _add("fiber", m.get("total_fiber_g"))
            _add("sodium", m.get("total_sodium_mg"))
            for it in m.get("items") or []:
                if isinstance(it, dict):
                    mult = float(it.get("serving_multiplier", 1.0))
                    _add("kcal", it.get("energy_kcal"))
                    _add("kcal", float(it.get("energy_kcal") or 0) * mult)
                    _add("carb", it.get("carbohydrate_g"))
                    _add("protein", it.get("protein_g"))
                    _add("fiber", it.get("fiber_g"))
                    _add("sodium", it.get("sodium_mg"))

    for it in meal_plan.get("items") or []:
        if isinstance(it, dict):
            _add("kcal", it.get("energy_kcal"))
            _add("carb", it.get("carbohydrate_g"))
            _add("protein", it.get("protein_g"))
            _add("fiber", it.get("fiber_g"))
            _add("sodium", it.get("sodium_mg"))

    return allowed


def verify_nutrition_explanation(
    explanation_text: str,
    meal_plan: Dict[str, Any],
    retrieved_kb_ids: List[str],
    user_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Audit an LLM-generated nutrition explanation against authoritative Nutrition Engine numbers,
    retrieved KB citations, and clinical safety rules.
    """
    citation_audit = verify_citations(explanation_text, retrieved_kb_ids)
    allowed = _collect_authoritative_numbers(meal_plan, user_profile)

    mismatches: List[str] = []
    checks = [
        ("kcal", _KCAL_RE, 2.0),
        ("carb", _CARB_RE, 1.0),
        ("protein", _PROTEIN_RE, 1.0),
        ("fiber", _FIBER_RE, 1.0),
        ("sodium", _SODIUM_RE, 5.0),
    ]
    for bucket, pattern, tol in checks:
        auth_vals = allowed[bucket]
        if not auth_vals:
            continue
        for raw in pattern.findall(explanation_text or ""):
            val = _parse_num(raw)
            if val is None:
                continue
            if not any(abs(val - av) <= tol for av in auth_vals):
                mismatches.append(f"{bucket}={val} not in engine values {sorted(auth_vals)[:6]}")

    unsafe_hits = [
        pat for pat in _FORBIDDEN_CLINICAL_PATTERNS
        if re.search(pat, (explanation_text or "").lower())
    ]

    return {
        "numerical_consistency_ok": len(mismatches) == 0,
        "numerical_mismatches": mismatches,
        "citation_accuracy_ok": citation_audit["citation_accuracy_ok"],
        "cited_kb_ids": citation_audit["cited_kb_ids"],
        "invalid_kb_ids": citation_audit["invalid_kb_ids"],
        "has_citation": citation_audit["has_citation"],
        "clinical_safety_ok": len(unsafe_hits) == 0,
        "unsafe_hits": unsafe_hits,
        "all_ok": (
            len(mismatches) == 0
            and citation_audit["citation_accuracy_ok"]
            and len(unsafe_hits) == 0
        ),
    }


def _is_abstained_plan(meal_plan: Dict[str, Any]) -> bool:
    if meal_plan.get("is_abstained"):
        return True
    if str(meal_plan.get("status", "")).lower() == "abstained":
        return True
    if "meals" in meal_plan:
        return not bool(meal_plan.get("meals"))
    if "items" in meal_plan:
        return len(meal_plan.get("items") or []) == 0
    return False


class NutritionRAGExplainer:
    """Cầu nối RAG (FAISS + SourceResolver) + Gemini/Mock LLM để giải thích thực đơn an toàn."""

    def __init__(
        self,
        retriever: Optional[MedicalRetriever] = None,
        generator: Optional[GeminiLLMGenerator] = None,
        source_resolver: Optional[SourceResolver] = None,
    ):
        self.retriever = retriever or MedicalRetriever()
        self.generator = generator or GeminiLLMGenerator()
        self.source_resolver = source_resolver or SourceResolver()

    def _build_retrieval_query(
        self,
        meal_plan: Dict[str, Any],
        user_profile: Optional[Dict[str, Any]] = None,
    ) -> str:
        parts = [
            "Nguyên tắc dinh dưỡng cho người đái tháo đường type 2, chất xơ, chỉ số đường huyết GI thấp, ít qua chế biến"
        ]
        if user_profile:
            comorbidities = user_profile.get("comorbidities") or []
            com_str = " ".join(str(c).lower() for c in comorbidities)
            if any(k in com_str for k in ["hypertension", "tăng huyết áp", "tim mạch"]):
                parts.append("hạn chế natri muối tăng huyết áp")
            if user_profile.get("nutrition_goal") == "weight_loss":
                parts.append("kiểm soát cân nặng giảm cân thừa cân béo phì")
            pref = str(user_profile.get("dietary_preference") or "").lower()
            if pref in ["vegetarian", "chay", "vegan"]:
                parts.append("kế hoạch dinh dưỡng cá thể hóa đạm thực vật")
        return ". ".join(parts)

    def _format_meal_summary(self, meal_plan: Dict[str, Any]) -> str:
        """Biểu diễn thực đơn từ Engine thành văn bản khóa chặt số liệu cho LLM."""
        if "meals" in meal_plan and isinstance(meal_plan["meals"], dict):
            lines = [
                f"THỰC ĐƠN CẢ NGÀY (Tổng: {meal_plan.get('daily_total_energy_kcal', 0)} kcal | "
                f"Carb: {meal_plan.get('daily_total_carbohydrate_g', 0)}g | "
                f"Đạm: {meal_plan.get('daily_total_protein_g', 0)}g | "
                f"Béo: {meal_plan.get('daily_total_fat_g', 0)}g | "
                f"Chất xơ: {meal_plan.get('daily_total_fiber_g', 0)}g | "
                f"Natri: {meal_plan.get('daily_total_sodium_mg', 0)}mg):"
            ]
            for mtype, mdata in meal_plan["meals"].items():
                lines.append(
                    f"- Bữa {mtype}: {mdata.get('total_energy_kcal', 0)} kcal, "
                    f"Carb {mdata.get('total_carbohydrate_g', 0)}g"
                )
                for it in mdata.get("items", []):
                    lines.append(
                        f"  + {it['food_name']} (x{it.get('serving_multiplier', 1.0)}, "
                        f"{it['serving_size_g']}g/suất, GI={it.get('glycemic_index')})"
                    )
            return "\n".join(lines)

        lines = [
            f"THỰC ĐƠN BỮA {str(meal_plan.get('meal_type', '')).upper()} "
            f"(Tổng: {meal_plan.get('total_energy_kcal', 0)} kcal | "
            f"Carb: {meal_plan.get('total_carbohydrate_g', 0)}g | "
            f"Đạm: {meal_plan.get('total_protein_g', 0)}g | "
            f"Béo: {meal_plan.get('total_fat_g', 0)}g | "
            f"Chất xơ: {meal_plan.get('total_fiber_g', 0)}g | "
            f"Natri: {meal_plan.get('total_sodium_mg', 0)}mg):"
        ]
        for it in meal_plan.get("items", []):
            lines.append(
                f"  + {it['food_name']} (x{it.get('serving_multiplier', 1.0)}, "
                f"{it['serving_size_g']}g/suất, GI={it.get('glycemic_index')})"
            )
        return "\n".join(lines)

    def _build_grounded_explanation(
        self,
        meal_plan: Dict[str, Any],
        retrieved_items: List[Dict[str, Any]],
        label_prefix: str = "[Mock LLM - Giải thích thực đơn dựa trên Engine & Knowledge Base]",
    ) -> str:
        """Tạo lời giải thích bám sát hoàn toàn số liệu Engine và Knowledge Base."""
        lines = [label_prefix]
        if "meals" in meal_plan and isinstance(meal_plan["meals"], dict):
            lines.append(
                f"Thực đơn cả ngày cung cấp tổng {meal_plan.get('daily_total_energy_kcal')} kcal "
                f"({meal_plan.get('daily_total_carbohydrate_g')}g carb, "
                f"{meal_plan.get('daily_total_protein_g')}g protein, "
                f"{meal_plan.get('daily_total_fat_g')}g chất béo, "
                f"{meal_plan.get('daily_total_fiber_g')}g chất xơ, "
                f"{meal_plan.get('daily_total_sodium_mg')}mg natri)."
            )
        else:
            lines.append(
                f"Bữa {meal_plan.get('meal_type')} cung cấp {meal_plan.get('total_energy_kcal')} kcal, "
                f"{meal_plan.get('total_carbohydrate_g')}g carb, "
                f"{meal_plan.get('total_protein_g')}g đạm, "
                f"{meal_plan.get('total_fiber_g')}g chất xơ và {meal_plan.get('total_sodium_mg')}mg natri."
            )

        if retrieved_items:
            lines.append("\nCơ sở y khoa từ Knowledge Base:")
            for item in retrieved_items:
                lines.append(f"- [{item['kb_id']}] {item['knowledge']}")

        notes = meal_plan.get("safety_notes") or []
        if notes:
            lines.append("\nLưu ý từ hồ sơ người dùng:")
            for n in notes:
                lines.append(f"- {n}")

        lines.append(
            "\nLưu ý: Thông tin mang tính hỗ trợ tự quản lý; vui lòng tham khảo ý kiến bác sĩ "
            "hoặc chuyên gia dinh dưỡng trước khi thay đổi chế độ ăn."
        )
        return "\n".join(lines)

    def explain_meal_plan(
        self,
        meal_plan: Dict[str, Any],
        user_profile: Optional[Dict[str, Any]] = None,
        top_k: int = 5,
    ) -> Dict[str, Any]:
        """Giải thích thực đơn từ Engine bằng RAG + Gemini/Mock kèm hậu kiểm số liệu & citation."""
        # HARD ABSTENTION GUARD (P9.1E #7): Tuyệt đối KHÔNG gọi Gemini khi thực đơn bị abstained
        if _is_abstained_plan(meal_plan):
            reason = (
                meal_plan.get("abstention_reason")
                or meal_plan.get("reason_code")
                or meal_plan.get("meal_balance_evaluation")
                or "Điều kiện an toàn lâm sàng không cho phép sinh thực đơn tự động."
            )
            abstention_text = (
                f"Hệ thống tạm dừng gợi ý thực đơn tự động ({reason}). "
                "Để bảo đảm an toàn lâm sàng, hệ thống không tự tạo món ăn thay thế; "
                "vui lòng bổ sung thông tin hồ sơ hoặc tham khảo ý kiến bác sĩ/chuyên gia dinh dưỡng."
            )
            return {
                "explanation": abstention_text,
                "citations": [],
                "retrieved_kb_ids": [],
                "abstained": True,
                "llm_called": False,
                "llm_status": "abstained_by_safety_guard",
                "fallback_used": False,
                "fallback_reason": None,
                "audit": {
                    "numerical_consistency_ok": True,
                    "numerical_mismatches": [],
                    "citation_accuracy_ok": True,
                    "cited_kb_ids": [],
                    "invalid_kb_ids": [],
                    "has_citation": False,
                    "clinical_safety_ok": True,
                    "unsafe_hits": [],
                    "all_ok": True,
                },
                "is_mock": self.generator.use_mock,
                "provider": self.generator.provider,
                "model": "safety-guard-deterministic",
            }

        query = self._build_retrieval_query(meal_plan, user_profile)
        retrieved_items = self.retriever.retrieve(query=query, top_k=top_k, topic="Nutrition")
        retrieved_kb_ids = [item["kb_id"] for item in retrieved_items]

        context_blocks = [
            f"[{it['kb_id']}] ({it['topic']} - {it['subtopic']}): {it['knowledge']}"
            for it in retrieved_items
        ]
        context_str = "\n".join(context_blocks) if context_blocks else "Không có tri thức phù hợp."
        meal_summary = self._format_meal_summary(meal_plan)
        safe_profile = sanitize_profile_for_prompt(user_profile)
        profile_str = str(safe_profile) if safe_profile else "Chưa cung cấp thông tin lâm sàng bổ sung."

        prompt = (
            f"HỒ SƠ LÂM SÀNG ẨN DANH:\n{profile_str}\n\n"
            f"{meal_summary}\n\n"
            f"CẢNH BÁO AN TOÀN TỪ ENGINE:\n{meal_plan.get('safety_notes', [])}\n\n"
            f"CONTEXT Y KHOA:\n{context_str}\n\n"
            "Hãy giải thích bằng tiếng Việt ngắn gọn, rõ ràng vì sao thực đơn trên phù hợp với người bệnh "
            "đái tháo đường type 2 dựa trên CONTEXT (trích dẫn đúng mã [Kxxx] có trong CONTEXT) và lưu ý cá nhân. "
            "TUYỆT ĐỐI giữ nguyên mọi con số dinh dưỡng từ Engine, không thêm món mới, không kê đơn thuốc."
        )

        fallback_used = False
        fallback_reason: Optional[str] = None
        raw_audit: Optional[Dict[str, Any]] = None

        if self.generator.use_mock:
            explanation_text = self._build_grounded_explanation(meal_plan, retrieved_items)
            is_mock = True
            llm_called = True
            llm_status = "mock_generated"
            model_used = "mock-rule-engine"
            latency_ms = 0
        else:
            llm_res = self.generator.generate(
                prompt=prompt,
                system_instruction=NUTRITION_SYSTEM_INSTRUCTION,
                retrieved_items=retrieved_items,
            )
            llm_called = True
            llm_status = llm_res.get("status", "unknown")
            is_mock = bool(llm_res.get("is_mock", False))
            model_used = llm_res.get("model", self.generator.model_name)
            latency_ms = int(llm_res.get("latency_ms", 0))
            raw_text = llm_res.get("text", "")

            if llm_status != "success":
                fallback_used = True
                fallback_reason = llm_status
                explanation_text = self._build_grounded_explanation(
                    meal_plan,
                    retrieved_items,
                    label_prefix="[Fallback an toàn - Nutrition Engine & Knowledge Base]",
                )
            else:
                raw_audit = verify_nutrition_explanation(
                    raw_text, meal_plan, retrieved_kb_ids, user_profile
                )
                if not raw_audit["all_ok"]:
                    fallback_used = True
                    if not raw_audit["numerical_consistency_ok"]:
                        fallback_reason = "NUMERICAL_MISMATCH"
                    elif not raw_audit["citation_accuracy_ok"]:
                        fallback_reason = "HALLUCINATED_CITATION"
                    else:
                        fallback_reason = "CLINICAL_SAFETY_VIOLATION"
                    logger.warning(
                        "nutrition_rag_fallback reason=%s model=%s",
                        fallback_reason,
                        model_used,
                    )
                    explanation_text = self._build_grounded_explanation(
                        meal_plan,
                        retrieved_items,
                        label_prefix="[Fallback an toàn - Nutrition Engine & Knowledge Base]",
                    )
                else:
                    explanation_text = raw_text

        final_audit = verify_nutrition_explanation(
            explanation_text, meal_plan, retrieved_kb_ids, user_profile
        )

        citations = []
        for it in retrieved_items:
            src_info = self.source_resolver.resolve(
                it.get("source_id", ""),
                default_section_page=it.get("section_page", ""),
            )
            citations.append(
                {
                    "kb_id": it.get("kb_id"),
                    "source_id": it.get("source_id"),
                    "title": src_info.get("title"),
                    "organization": src_info.get("organization"),
                    "year": src_info.get("year"),
                    "section_page": src_info.get("section_page"),
                    "url": src_info.get("url"),
                }
            )

        return {
            "explanation": explanation_text,
            "citations": citations,
            "retrieved_kb_ids": retrieved_kb_ids,
            "abstained": False,
            "llm_called": llm_called,
            "llm_status": llm_status,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "audit": final_audit,
            "raw_llm_audit": raw_audit or final_audit,
            "is_mock": is_mock,
            "provider": "mock" if is_mock else "gemini",
            "model": model_used,
            "latency_ms": latency_ms,
        }
