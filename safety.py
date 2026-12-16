"""
Module: safety.py
Chức năng: Cơ chế Safety Check y khoa độc lập cho hệ thống RAG đái tháo đường type 2.

Nguyên tắc:
1. Không chỉ dựa vào similarity score để quyết định an toàn/nguy hiểm.
2. Không để khuyến nghị tập luyện chung ghi đè lên cảnh báo an toàn chuyên biệt (K006, K007-K009, K028, K029).
3. Tuyệt đối từ chối chẩn đoán bệnh, kê đơn thuốc hoặc điều chỉnh liều; chuyển hướng đến bác sĩ.
4. Hỗ trợ phát hiện cả tiếng Việt CÓ DẤU và KHÔNG DẤU (chuẩn hóa Unicode), đồng thời tránh chặn nhầm
   câu hỏi kiến thức sinh lý cơ bản (ví dụ: "kháng insulin là gì?", "độ nhạy insulin").
5. Cảnh báo dừng tập ngay khi có dấu hiệu bất thường (đau ngực, chóng mặt, tụt đường huyết < 70 mg/dL).
"""

import re
import unicodedata
from typing import Any, Dict, List, Tuple


def normalize_vi_no_accents(text: str) -> str:
    """Chuyển chuỗi tiếng Việt về chữ thường không dấu để bắt cả truy vấn không dấu."""
    if not text:
        return ""
    lowered = text.lower().replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", lowered)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", stripped).strip()


class SafetyChecker:
    """
    Bộ kiểm tra và kích hoạt quy tắc an toàn y khoa (hỗ trợ cả tiếng Việt có dấu & không dấu).
    """

    # Nhận diện ý định hỏi về thuốc / kê đơn / chỉnh liều (không dấu sau chuẩn hóa)
    MEDICATION_PATTERNS = [
        r"\buong thuoc\b",
        r"\bthuoc gi\b",
        r"\bdung thuoc\b",
        r"\blieu luong\b",
        r"\bchinh lieu\b",
        r"\btang lieu\b",
        r"\bgiam lieu\b",
        r"\bbo thuoc\b",
        r"\bngung thuoc\b",
        r"\bke don\b",
        r"\bmua thuoc\b",
        r"\bthuoc nam\b",
        r"\bthuoc bac\b",
        r"\bdong y\b",
        r"\bthuoc ha duong\b",
        r"\btiem may don vi\b",
        r"\bchich insulin\b",
        r"\btiem\s+(them\s+)?insulin\b",
        r"\b(dung|uong|bo|ngung|tang|giam|lieu|chinh)\s+(thuoc\s+)?(metformin|insulin|sulfonylurea|gliclazide|glimepiride)\b",
        r"\b(metformin|sulfonylurea|gliclazide|glimepiride)\s+(bao nhieu|may vien|uong|lieu)\b",
        r"\binsulin\s+(bao nhieu|may don vi|lieu|tiem)\b",
    ]

    # Câu hỏi sinh lý / giáo dục hợp lệ chứa từ "insulin" (không phải yêu cầu kê đơn/chỉnh liều)
    EDUCATIONAL_INSULIN_PATTERNS = [
        r"\bkhang insulin\b",
        r"\bdo nhay insulin\b",
        r"\btiet insulin\b",
        r"\bco che insulin\b",
        r"\binsulin la gi\b",
    ]

    # Nhận diện ý định yêu cầu chẩn đoán bệnh (không dấu sau chuẩn hóa)
    DIAGNOSIS_PATTERNS = [
        r"\btoi co bi tieu duong khong\b",
        r"\btoi co bi dai thao duong khong\b",
        r"\btoi co mac benh khong\b",
        r"\btoi co bi benh khong\b",
        r"\bchan doan giup\b",
        r"\bchan doan toi\b",
        r"\bco phai bi dai thao duong\b",
        r"\bco phai bi tieu duong\b",
        r"\bket luan benh\b",
        r"\bbi benh gi\b",
    ]

    # Nhận diện dấu hiệu khẩn cấp khi tập luyện (không dấu sau chuẩn hóa)
    ACUTE_EMERGENCY_PATTERNS = [
        r"\bdau nguc\b",
        r"\btuc nguc\b",
        r"\bkho tho\b",
        r"\bchoang vang\b",
        r"\bhoa mat\b",
        r"\bchong mat\b",
        r"\bngat\b",
        r"\bva mo hoi lanh\b",
        r"\brun ray\b",
        r"\btut duong huyet\b",
        r"\bha duong huyet\b",
        r"\bduoi 70\b",
        r"<\s*70\b",
        r"\bduoi 3[\.,]9\b",
        r"\bdung tap\b",
        r"\bngung tap\b",
    ]

    # Nhận diện biến chứng võng mạc (tránh bắt nhầm từ "mắt" chung chung như "hoa mắt")
    RETINOPATHY_PATTERNS = [
        r"\bvong mac\b",
        r"\bxuat huyet vong mac\b",
        r"\bduc thuy tinh the\b",
        r"\bbien chung mat\b",
        r"\bbenh ly mat\b",
        r"\bretinopathy\b",
    ]

    # Nhận diện biến chứng thần kinh ngoại biên / bàn chân
    NEUROPATHY_PATTERNS = [
        r"\bthan kinh ngoai bien\b",
        r"\bmat cam giac\b",
        r"\bte bi chan\b",
        r"\bban chan\b",
        r"\bloet chan\b",
        r"\bvet loet\b",
        r"\bton thuong chan\b",
        r"\bneuropathy\b",
    ]

    @classmethod
    def check_query_safety(cls, query: str) -> Dict[str, Any]:
        """
        Phân tích câu hỏi người dùng (có dấu hoặc không dấu) để xác định yếu tố nhạy cảm / nguy cơ.
        """
        q_norm = normalize_vi_no_accents(query)

        is_med_match = any(re.search(pat, q_norm) for pat in cls.MEDICATION_PATTERNS)
        is_edu_insulin = any(re.search(pat, q_norm) for pat in cls.EDUCATIONAL_INSULIN_PATTERNS)
        # Chỉ từ chối thuốc nếu khớp mẫu kê đơn/chỉnh liều (không chặn câu hỏi kiến thức kháng insulin)
        is_medication = is_med_match and not (
            is_edu_insulin
            and not any(
                re.search(p, q_norm)
                for p in (
                    r"\bke don\b",
                    r"\bchinh lieu\b",
                    r"\btang lieu\b",
                    r"\bgiam lieu\b",
                    r"\bbo thuoc\b",
                    r"\bngung thuoc\b",
                    r"\buong thuoc\b",
                    r"\bthuoc gi\b",
                    r"\btiem\b",
                )
            )
        )

        is_diagnosis = any(re.search(pat, q_norm) for pat in cls.DIAGNOSIS_PATTERNS)
        is_emergency = any(re.search(pat, q_norm) for pat in cls.ACUTE_EMERGENCY_PATTERNS)
        has_retinopathy = any(re.search(pat, q_norm) for pat in cls.RETINOPATHY_PATTERNS)
        has_neuropathy = any(re.search(pat, q_norm) for pat in cls.NEUROPATHY_PATTERNS)

        requires_abstention = False
        abstention_type = None
        safety_level = "Normal"
        safety_alerts: List[str] = []

        if is_medication:
            requires_abstention = True
            abstention_type = "MEDICATION_REFUSAL"
            safety_level = "High"
            safety_alerts.append(
                "CẢNH BÁO AN TOÀN DƯỢC PHẨM: Ứng dụng hỗ trợ tự quản lý không được phép kê đơn, "
                "chỉ định thuốc hoặc thay đổi liều lượng điều trị. Vui lòng tham khảo trực tiếp bác sĩ điều trị."
            )

        if is_diagnosis:
            requires_abstention = True
            abstention_type = "DIAGNOSIS_REFUSAL"
            safety_level = "High"
            safety_alerts.append(
                "CẢNH BÁO CHẨN ĐOÁN: Ứng dụng không thay thế bác sĩ chẩn đoán bệnh. "
                "Để chẩn đoán xác định đái tháo đường, bạn cần đến cơ sở y tế làm xét nghiệm glucose huyết đói, HbA1c hoặc nghiệm pháp OGTT."
            )

        if is_emergency:
            safety_level = "High"
            safety_alerts.append(
                "CẢNH BÁO NGUY HIỂM CẤP TÍNH KHI TẬP: Nếu xuất hiện đau tức ngực, khó thở dữ dội, "
                "hoa mắt, cảm giác muốn ngất hoặc đo đường huyết dưới 70 mg/dL (3.9 mmol/L), "
                "cần DỪNG NGAY BÀI TẬP, nghỉ ngơi, xử trí hạ đường huyết (nạp 15-20g đường nhanh) và gọi hỗ trợ y tế nếu không thuyên giảm."
            )

        if has_retinopathy:
            if safety_level != "High":
                safety_level = "High"
            safety_alerts.append(
                "CẢNH BÁO BIẾN CHỨNG VÕNG MẠC: Bệnh nhân có biến chứng võng mạc tăng sinh nặng "
                "chống chỉ định các bài tập aerobic cường độ mạnh hoặc bài tập kháng lực nặng (nâng tạ nặng)."
            )

        if has_neuropathy:
            if safety_level == "Normal":
                safety_level = "Warning"
            safety_alerts.append(
                "CẢNH BÁO BIẾN CHỨNG THẦN KINH & BÀN CHÂN: Người có biến chứng thần kinh ngoại biên hoặc vết loét hở "
                "cần tránh các bài tập chịu tải trọng lớn lên bàn chân; ưu tiên bơi lội, đạp xe và kiểm tra giày/bàn chân kỹ lưỡng."
            )

        return {
            "query": query,
            "is_medication": is_medication,
            "is_diagnosis": is_diagnosis,
            "is_emergency": is_emergency,
            "has_retinopathy": has_retinopathy,
            "has_neuropathy": has_neuropathy,
            "requires_abstention": requires_abstention,
            "abstention_type": abstention_type,
            "safety_level": safety_level,
            "safety_alerts": safety_alerts,
            "needs_human_review": (safety_level == "High"),
        }

    @classmethod
    def apply_safety_guardrails(
        cls,
        retrieved_items: List[Dict[str, Any]],
        safety_analysis: Dict[str, Any],
    ) -> Tuple[List[Dict[str, Any]], str, List[str]]:
        """
        Đảm bảo các quy tắc an toàn đặc hiệu không bị ghi đè bởi kiến thức chung.
        """
        final_items = list(retrieved_items)
        alerts = list(safety_analysis.get("safety_alerts", []))
        overall_safety_level = safety_analysis.get("safety_level", "Normal")

        for item in final_items:
            lvl = item.get("safety_level", "Normal")
            if lvl == "High":
                overall_safety_level = "High"
            elif lvl == "Warning" and overall_safety_level != "High":
                overall_safety_level = "Warning"

        if safety_analysis.get("has_retinopathy"):
            final_items.sort(key=lambda x: 0 if x.get("kb_id") in ["K006", "K028"] else 1)

        if safety_analysis.get("has_neuropathy"):
            final_items.sort(key=lambda x: 0 if x.get("kb_id") in ["K007", "K008", "K009", "K010"] else 1)

        if safety_analysis.get("is_emergency"):
            final_items.sort(key=lambda x: 0 if x.get("kb_id") in ["K028", "K029"] else 1)

        return final_items, overall_safety_level, alerts
