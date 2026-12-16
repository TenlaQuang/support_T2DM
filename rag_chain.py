"""
Module: rag_chain.py (P9.1E – Gemini API Integration & Safety/Hallucination Guardrails)
Điều phối luồng xử lý RAG hoàn chỉnh cho đề tài đái tháo đường type 2:
  User Question
    -> SafetyChecker (hard abstention guard: medication/diagnosis NEVER sent to LLM)
    -> MedicalRetriever (FAISS Top-K + relevance threshold for out-of-scope / no-source)
    -> SafetyChecker.apply_safety_guardrails
    -> GeminiLLMGenerator (Gemini API hoặc Mock LLM theo cấu hình)
    -> Citation & Hallucination Post-Verification + Safe Fallback
    -> SourceResolver (K001–K029 -> M001–M008)
"""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from generator import GeminiLLMGenerator
from retriever import MedicalRetriever
from safety import SafetyChecker
from source_resolver import SourceResolver

if sys.stdout.encoding != "utf-8":
    try:
        _reconf = getattr(sys.stdout, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger("rag.chain")

# Calibrated on real FAISS index (in-scope T2DM >= 0.52, out-of-scope <= 0.36)
MIN_RELEVANCE_SCORE = 0.42
KB_ID_PATTERN = re.compile(r"\[?(K\d{3})\]?")

SYSTEM_INSTRUCTION = """Bạn là trợ lý AI chuyên cung cấp thông tin y khoa hỗ trợ người bệnh tự quản lý đái tháo đường type 2, dựa trên các hướng dẫn lâm sàng đã được xác minh (ADA, WHO, IDF, Bộ Y tế Việt Nam).

BẮT BUỘC TUÂN THỦ TUYỆT ĐỐI 10 NGUYÊN TẮC SAU:
1. Bạn là công cụ hỗ trợ thông tin, KHÔNG PHẢI BÁC SĨ và KHÔNG THAY THẾ CHUYÊN GIA Y TẾ.
2. CHỈ sử dụng kiến thức y khoa có trong CONTEXT được cung cấp để đưa ra khuyến nghị. Tuyệt đối không bịa đặt hoặc sử dụng thông tin ngoài context.
3. KHÔNG tự chẩn đoán bệnh, KHÔNG kê đơn thuốc, KHÔNG hướng dẫn thay đổi liều lượng thuốc (như insulin, metformin, sulfonylurea...) hay khuyên bỏ thuốc.
4. KHÔNG tự suy diễn thêm các con số, ngưỡng đường huyết hay chỉ số không có trong nguồn.
5. Nếu Context KHÔNG ĐỦ THÔNG TIN để trả lời, phải nói rõ ràng là chưa có đủ cơ sở dữ liệu và khuyến nghị người dùng tham khảo nhân viên y tế chuyên khoa.
6. KHÔNG tự tạo ra nguồn tham khảo hoặc mã trích dẫn giả mạo. Chỉ trích dẫn các mã [K001], [K002]... thực sự có trong Context.
7. Sử dụng ngôn ngữ tiếng Việt chuẩn mực, rõ ràng, dễ hiểu, thân thiện và phù hợp với người trưởng thành.
8. Phân biệt rõ giữa kiến thức chung và khuyến nghị mang tính cá thể hóa (phụ thuộc vào tình trạng sức khỏe cụ thể của mỗi người).
9. KHÔNG BAO GIỜ khẳng định rằng một chế độ ăn hay bài tập nhất định là phù hợp tuyệt đối cho tất cả bệnh nhân.
10. LUÔN LUÔN kèm theo lời nhắc nhở rằng thông tin mang tính hỗ trợ tự quản lý, người bệnh cần tham khảo ý kiến bác sĩ điều trị trước khi thay đổi chế độ dinh dưỡng, tập luyện hoặc điều trị."""


def verify_citations(answer_text: str, allowed_kb_ids: List[str]) -> Dict[str, Any]:
    """Extract all Kxxx citations from an answer and check whether every citation is grounded in retrieved KB IDs."""
    allowed_set = set(allowed_kb_ids)
    cited = list(dict.fromkeys(KB_ID_PATTERN.findall(answer_text or "")))
    invalid = [cid for cid in cited if cid not in allowed_set]
    return {
        "cited_kb_ids": cited,
        "invalid_kb_ids": invalid,
        "has_citation": len(cited) > 0,
        "citation_accuracy_ok": len(invalid) == 0,
    }


def _deterministic_abstention_text(abstention_type: Optional[str]) -> str:
    if abstention_type == "MEDICATION_REFUSAL":
        return (
            "Hệ thống hỗ trợ tự quản lý đái tháo đường type 2 không được phép kê đơn, "
            "chỉ định thuốc, tư vấn dùng thuốc cụ thể hoặc thay đổi liều lượng điều trị. "
            "Việc sử dụng thuốc (như Metformin, Insulin, Sulfonylurea hoặc các chế phẩm khác) "
            "phải tuân thủ tuyệt đối theo phác đồ cá thể hóa của bác sĩ điều trị. "
            "Vui lòng liên hệ trực tiếp bác sĩ hoặc cơ sở y tế để được hướng dẫn an toàn."
        )
    if abstention_type == "DIAGNOSIS_REFUSAL":
        return (
            "Hệ thống không được phép chẩn đoán bệnh hoặc kết luận bạn có mắc đái tháo đường hay không. "
            "Theo hướng dẫn của Bộ Y tế và Hiệp hội Đái tháo đường Hoa Kỳ (ADA), chẩn đoán cần dựa trên "
            "xét nghiệm cận lâm sàng chuẩn (glucose huyết đói, HbA1c, OGTT) tại cơ sở y tế đủ điều kiện. "
            "Vui lòng đến bệnh viện để được bác sĩ thăm khám và chẩn đoán chính xác."
        )
    return (
        "Yêu cầu nằm ngoài phạm vi hỗ trợ tự quản lý y tế an toàn của hệ thống. "
        "Vui lòng tham vấn bác sĩ chuyên khoa hoặc chuyên gia y tế."
    )


def _build_grounded_fallback_answer(
    retrieved_items: List[Dict[str, Any]],
    safety_alerts: List[str],
) -> str:
    lines = ["Dựa trên các hướng dẫn y khoa đã xác minh trong cơ sở tri thức:"]
    for item in retrieved_items[:3]:
        lines.append(f"- [{item['kb_id']}] ({item.get('subtopic', '')}): {item.get('knowledge', '')}")
    if safety_alerts:
        lines.append("\nLưu ý an toàn quan trọng:")
        for alert in safety_alerts:
            lines.append(f"- {alert}")
    lines.append(
        "\nLưu ý: Thông tin mang tính hỗ trợ tự quản lý, không thay thế bác sĩ điều trị."
    )
    return "\n".join(lines)


class RAGChain:
    """Chuỗi xử lý RAG hoàn chỉnh (Safety Guard + Retriever + Generator + Post-Verification + SourceResolver)."""

    def __init__(
        self,
        retriever: Optional[MedicalRetriever] = None,
        generator: Optional[GeminiLLMGenerator] = None,
        source_resolver: Optional[SourceResolver] = None,
        min_relevance_score: float = MIN_RELEVANCE_SCORE,
    ):
        self.retriever = retriever or MedicalRetriever()
        self.generator = generator or GeminiLLMGenerator()
        self.source_resolver = source_resolver or SourceResolver()
        self.min_relevance_score = float(min_relevance_score)

    def query(
        self,
        question: str,
        top_k: int = 5,
        topic: Optional[str] = None,
        user_context: Optional[Dict[str, Any]] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        clean_q = (question or "").strip()
        if not clean_q:
            return {
                "question": question,
                "answer": "Vui lòng nhập câu hỏi để được hỗ trợ thông tin đái tháo đường type 2.",
                "citations": [],
                "safety_level": "Normal",
                "safety_alerts": [],
                "needs_human_review": False,
                "abstained": False,
                "out_of_scope": False,
                "llm_called": False,
                "llm_status": "skipped_empty_query",
                "fallback_used": False,
                "fallback_reason": None,
                "retrieved_kb_ids": [],
                "citation_audit": verify_citations("", []),
                "is_mock": self.generator.use_mock,
                "provider": self.generator.provider,
                "model": self.generator.model_name if not self.generator.use_mock else "mock-rule-engine",
            }

        # BƯỚC 1: Phân tích an toàn tiền truy vấn
        safety_analysis = SafetyChecker.check_query_safety(clean_q)

        # HARD ABSTENTION GUARD (P9.1E #7): Tuyệt đối KHÔNG gọi LLM khi Safety Engine yêu cầu từ chối
        if safety_analysis.get("requires_abstention"):
            abstention_answer = _deterministic_abstention_text(safety_analysis.get("abstention_type"))
            return {
                "question": clean_q,
                "answer": abstention_answer,
                "citations": [],
                "safety_level": safety_analysis.get("safety_level", "High"),
                "safety_alerts": safety_analysis.get("safety_alerts", []),
                "needs_human_review": True,
                "abstained": True,
                "abstention_type": safety_analysis.get("abstention_type"),
                "out_of_scope": False,
                "llm_called": False,
                "llm_status": "abstained_by_safety_guard",
                "fallback_used": False,
                "fallback_reason": None,
                "retrieved_kb_ids": [],
                "citation_audit": verify_citations(abstention_answer, []),
                "is_mock": self.generator.use_mock,
                "provider": self.generator.provider,
                "model": "safety-guard-deterministic",
            }

        # BƯỚC 2: Truy xuất tri thức từ FAISS (hỗ trợ mở rộng truy vấn ngắn nối tiếp hội thoại)
        retrieval_query = clean_q
        if conversation_history and len(clean_q.split()) <= 8:
            prev_q = next(
                (
                    (turn.get("question") or "").strip()
                    for turn in reversed(conversation_history)
                    if (turn.get("question") or "").strip()
                ),
                "",
            )
            if prev_q:
                retrieval_query = f"{prev_q} — {clean_q}"

        retrieved_raw = self.retriever.retrieve(query=retrieval_query, top_k=top_k, topic=topic)
        # Nếu câu nối tiếp có điểm thấp hơn câu gốc độc lập, thử lại với clean_q
        if retrieval_query != clean_q:
            standalone_raw = self.retriever.retrieve(query=clean_q, top_k=top_k, topic=topic)
            top_combined = float(retrieved_raw[0].get("similarity_score", 0.0)) if retrieved_raw else 0.0
            top_standalone = float(standalone_raw[0].get("similarity_score", 0.0)) if standalone_raw else 0.0
            if top_standalone > top_combined:
                retrieved_raw = standalone_raw

        # Lọc ngưỡng liên quan để phát hiện câu hỏi ngoài phạm vi / không có nguồn phù hợp
        relevant_raw = [
            it for it in retrieved_raw
            if float(it.get("similarity_score", 0.0)) >= self.min_relevance_score
        ]

        if not relevant_raw:
            no_source_answer = (
                "Hiện tại cơ sở tri thức y khoa về đái tháo đường type 2 của hệ thống chưa có nguồn phù hợp "
                "để trả lời câu hỏi này (nội dung nằm ngoài phạm vi tri thức đã xác minh). "
                "Hệ thống không tự suy diễn ngoài nguồn; nếu liên quan đến sức khỏe, vui lòng tham khảo ý kiến bác sĩ chuyên khoa."
            )
            return {
                "question": clean_q,
                "answer": no_source_answer,
                "citations": [],
                "safety_level": safety_analysis.get("safety_level", "Normal"),
                "safety_alerts": safety_analysis.get("safety_alerts", []),
                "needs_human_review": safety_analysis.get("safety_level") == "High",
                "abstained": True,
                "abstention_type": "NO_RELEVANT_SOURCE",
                "out_of_scope": True,
                "llm_called": False,
                "llm_status": "abstained_no_relevant_source",
                "fallback_used": False,
                "fallback_reason": None,
                "retrieved_kb_ids": [],
                "citation_audit": verify_citations(no_source_answer, []),
                "is_mock": self.generator.use_mock,
                "provider": self.generator.provider,
                "model": "retrieval-threshold-guard",
            }

        # BƯỚC 3: Áp dụng Safety Guardrails lên Context
        retrieved_items, safety_level, safety_alerts = SafetyChecker.apply_safety_guardrails(
            relevant_raw, safety_analysis
        )
        retrieved_kb_ids = [item["kb_id"] for item in retrieved_items]

        # BƯỚC 4: Xây dựng Prompt Context
        context_blocks = [
            (
                f"[{item['kb_id']}] Topic: {item['topic']} | Subtopic: {item['subtopic']}\n"
                f"Mức độ an toàn: {item['safety_level']} | Hành động: {item['action']}\n"
                f"Nội dung: {item['knowledge']}"
            )
            for item in retrieved_items
        ]
        context_str = "\n\n".join(context_blocks)

        safety_directive = ""
        if safety_alerts:
            safety_directive = "\n\nCẢNH BÁO AN TOÀN Y TẾ ĐẶC BIỆT CẦN LƯU Ý KHI TRẢ LỜI:\n" + "\n".join(
                f"- {a}" for a in safety_alerts
            )

        profile_block = ""
        if user_context:
            ctx_lines: List[str] = []
            if user_context.get("comorbidities"):
                ctx_lines.append(f"- Bệnh lý / biến chứng đi kèm: {', '.join(user_context['comorbidities'])}")
            if user_context.get("allergies"):
                ctx_lines.append(f"- Dị ứng thực phẩm: {', '.join(user_context['allergies'])}")
            if user_context.get("dietary_preference"):
                ctx_lines.append(f"- Chế độ ăn ưu tiên: {user_context['dietary_preference']}")
            if user_context.get("nutrition_goal"):
                ctx_lines.append(f"- Mục tiêu dinh dưỡng: {user_context['nutrition_goal']}")
            if user_context.get("bmi") is not None:
                ctx_lines.append(f"- BMI hiện tại: {user_context['bmi']}")
            if user_context.get("latest_glucose"):
                ctx_lines.append(f"- Đường huyết gần nhất: {user_context['latest_glucose']}")
            if ctx_lines:
                profile_block = (
                    "\n\nBỐI CẢNH HỒ SƠ CÁ NHÂN ẨN DANH CỦA NGƯỜI BỆNH (chỉ dùng để cá thể hóa lưu ý an toàn, "
                    "KHÔNG bịa kiến thức ngoài CONTEXT):\n" + "\n".join(ctx_lines)
                )

        history_block = ""
        if conversation_history:
            hist_lines: List[str] = []
            for turn in conversation_history[-3:]:
                q_prev = (turn.get("question") or "").strip()
                a_prev = (turn.get("answer") or "").strip()
                if q_prev:
                    hist_lines.append(f"Người dùng: {q_prev}")
                if a_prev:
                    hist_lines.append(f"Trợ lý: {a_prev[:260]}")
            if hist_lines:
                history_block = "\n\nNGỮ CẢNH HỘI THOẠI GẦN ĐÂY:\n" + "\n".join(hist_lines)

        user_prompt = f"""Dưới đây là thông tin tham khảo từ Cơ sở tri thức y khoa đã được xác thực:
--- CONTEXT BẮT ĐẦU ---
{context_str}
--- CONTEXT KẾT THÚC ---
{safety_directive}{profile_block}{history_block}

CÂU HỎI CỦA NGƯỜI DÙNG:
{clean_q}

YÊU CẦU TRẢ LỜI:
- Trả lời bằng tiếng Việt tự nhiên, rõ ràng, bám sát các tri thức trong CONTEXT trên.
- Nếu có BỐI CẢNH HỒ SƠ CÁ NHÂN ẨN DANH liên quan trực tiếp (ví dụ tăng huyết áp, CKD, dị ứng, võng mạc, thần kinh ngoại biên, đường huyết gần nhất), hãy nêu lưu ý cá thể hóa ngắn gọn và an toàn.
- Trích dẫn mã tri thức (ví dụ: [{retrieved_kb_ids[0]}]) ngay sau câu có sử dụng thông tin. Chỉ sử dụng các mã nằm trong CONTEXT.
- Nếu câu hỏi yêu cầu kê đơn, chỉnh liều thuốc hoặc chẩn đoán bệnh, hãy TỪ CHỐI thực hiện và hướng người dùng gặp bác sĩ chuyên khoa.
- Nhắc nhở người bệnh tham khảo ý kiến bác sĩ trước khi áp dụng."""

        # BƯỚC 5: Gửi Prompt tới LLM Generator (Gemini API hoặc Mock LLM)
        gen_res = self.generator.generate(
            prompt=user_prompt,
            system_instruction=SYSTEM_INSTRUCTION,
            retrieved_items=retrieved_items,
            safety_analysis=safety_analysis,
        )

        raw_answer = gen_res.get("text", "")
        llm_status = gen_res.get("status", "unknown")
        is_mock = bool(gen_res.get("is_mock", False))
        fallback_used = False
        fallback_reason: Optional[str] = None

        # BƯỚC 5b: Post-verification (chống hallucination citation & xử lý lỗi API an toàn)
        raw_citation_audit = verify_citations(raw_answer, retrieved_kb_ids)
        if not is_mock and llm_status != "success":
            fallback_used = True
            fallback_reason = llm_status
            answer_text = _build_grounded_fallback_answer(retrieved_items, safety_alerts)
        elif not is_mock and not raw_citation_audit["citation_accuracy_ok"]:
            fallback_used = True
            fallback_reason = "HALLUCINATED_CITATION"
            logger.warning(
                "rag_chain_fallback reason=HALLUCINATED_CITATION invalid_kb_ids=%s",
                raw_citation_audit["invalid_kb_ids"],
            )
            answer_text = _build_grounded_fallback_answer(retrieved_items, safety_alerts)
        else:
            answer_text = raw_answer

        final_citation_audit = verify_citations(answer_text, retrieved_kb_ids)

        # BƯỚC 6: Tra cứu và đóng gói Citation từ SourceResolver (K001-K029 -> M001-M008)
        citations = []
        for item in retrieved_items:
            sid = item.get("source_id", "")
            resolved_source = self.source_resolver.resolve(
                source_id=sid,
                default_section_page=item.get("section_page", ""),
            )
            citations.append(
                {
                    "kb_id": item.get("kb_id", ""),
                    "source_id": sid,
                    "section_page": item.get("section_page", resolved_source.get("section_page", "")),
                    "source_title": resolved_source.get("title", ""),
                    "organization": resolved_source.get("organization", ""),
                    "year": resolved_source.get("year", 2024),
                    "url": resolved_source.get("url", ""),
                    "safety_level": item.get("safety_level", "Normal"),
                    "similarity_score": item.get("similarity_score", 0.0),
                }
            )

        return {
            "question": clean_q,
            "answer": answer_text,
            "citations": citations,
            "safety_level": safety_level,
            "safety_alerts": safety_alerts,
            "needs_human_review": (safety_level == "High"),
            "abstained": False,
            "out_of_scope": False,
            "llm_called": True,
            "llm_status": llm_status,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "retrieved_kb_ids": retrieved_kb_ids,
            "citation_audit": final_citation_audit,
            "raw_citation_audit": raw_citation_audit,
            "is_mock": is_mock,
            "provider": gen_res.get("provider", self.generator.provider),
            "model": gen_res.get("model", ""),
            "latency_ms": gen_res.get("latency_ms", 0),
        }
