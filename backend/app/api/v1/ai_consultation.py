import importlib
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.services import glucose_service, health_profile_service

router = APIRouter(prefix="/ai", tags=["ai-consultation"])

_RAG_CHAIN_SINGLETON: Optional[Any] = None

_COMORBIDITY_VI = {
    "type2_diabetes": "Đái tháo đường Type 2",
    "hypertension": "Tăng huyết áp",
    "ckd": "Bệnh thận mạn (CKD)",
    "dyslipidemia": "Rối loạn mỡ máu",
    "retinopathy": "Bệnh võng mạc đái tháo đường",
    "neuropathy": "Biến chứng thần kinh ngoại biên",
}

_GLUCOSE_CTX_VI = {
    "fasting": "lúc đói",
    "before_meal": "trước ăn",
    "after_meal": "sau ăn 2 giờ",
    "random": "bất kỳ",
    "other": "khác",
}


class AIChatHistoryItem(BaseModel):
    question: str = Field(..., max_length=1000)
    answer: str = Field(default="", max_length=2000)


class AIConsultationRequest(BaseModel):
    question: str = Field(
        ..., min_length=2, max_length=1000, description="Câu hỏi về đái tháo đường type 2"
    )
    top_k: int = Field(default=4, ge=1, le=8)
    topic: Optional[str] = Field(default=None, max_length=50)
    history: List[AIChatHistoryItem] = Field(
        default_factory=list,
        max_length=6,
        description="Tối đa 6 lượt hội thoại gần nhất để hỗ trợ hỏi nối tiếp",
    )


class AICitationItem(BaseModel):
    kb_id: str
    source_id: str
    section_page: str = ""
    source_title: str = ""
    organization: str = ""
    year: Optional[int] = None
    url: str = ""
    safety_level: str = "Normal"
    similarity_score: float = 0.0


class AIConsultationResponse(BaseModel):
    question: str
    answer: str
    citations: List[AICitationItem] = Field(default_factory=list)
    safety_level: str = "Normal"
    safety_alerts: List[str] = Field(default_factory=list)
    needs_human_review: bool = False
    abstained: bool = False
    abstention_type: Optional[str] = None
    out_of_scope: bool = False
    provider: str = "mock"
    model: str = "mock-rule-engine"
    is_mock: bool = True
    fallback_used: bool = False
    latency_ms: int = 0
    personalized_context_used: bool = False
    personalized_summary: Optional[str] = None


def _get_rag_chain() -> Any:
    global _RAG_CHAIN_SINGLETON
    if _RAG_CHAIN_SINGLETON is None:
        root_dir = Path(__file__).resolve().parents[4]
        if str(root_dir) not in sys.path:
            sys.path.insert(0, str(root_dir))
        gen_mod = importlib.import_module("generator")
        rag_mod = importlib.import_module("rag_chain")
        generator = gen_mod.GeminiLLMGenerator(
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model,
            temperature=settings.llm_temperature,
            max_output_tokens=settings.llm_max_output_tokens,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            provider=settings.llm_provider,
            use_mock=True if settings.use_mock_llm else None,
        )
        _RAG_CHAIN_SINGLETON = rag_mod.RAGChain(generator=generator)
    return _RAG_CHAIN_SINGLETON


def _build_anonymized_user_context(
    db: Session, user_id: Any
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Build strictly anonymized clinical context (NO name, email, DOB, or user_id)
    from HealthProfile + latest GlucoseRecord so AI consultation can tailor safety notes.
    """
    profile = health_profile_service.get_profile_by_user_id(db, user_id)
    latest_glucose_list = glucose_service.list_glucose_records(db, user_id=user_id, limit=1)
    latest_glucose = latest_glucose_list[0] if latest_glucose_list else None

    ctx: Dict[str, Any] = {}
    summary_parts: List[str] = []

    if profile is not None:
        comorbidities_raw = [c for c in (profile.comorbidities or []) if isinstance(c, str) and c.strip()]
        if comorbidities_raw:
            comorb_vi = [_COMORBIDITY_VI.get(c.lower().strip(), c) for c in comorbidities_raw]
            ctx["comorbidities"] = comorb_vi
            non_t2dm = [c for c in comorb_vi if "type 2" not in c.lower()]
            if non_t2dm:
                summary_parts.append(f"Bệnh kèm: {', '.join(non_t2dm)}")

        allergies_raw = [a for a in (profile.allergies or []) if isinstance(a, str) and a.strip()]
        if allergies_raw:
            ctx["allergies"] = allergies_raw
            summary_parts.append(f"Dị ứng: {len(allergies_raw)} mục")

        if profile.dietary_preference:
            ctx["dietary_preference"] = profile.dietary_preference
        if profile.nutrition_goal:
            ctx["nutrition_goal"] = profile.nutrition_goal

        bmi = health_profile_service.calculate_bmi(profile.height_cm, profile.weight_kg)
        if bmi is not None:
            ctx["bmi"] = bmi
            summary_parts.append(f"BMI {bmi:.1f}")

    if latest_glucose is not None:
        ctx_label = _GLUCOSE_CTX_VI.get(latest_glucose.measurement_context or "", "")
        gl_text = f"{float(latest_glucose.glucose_value):.1f} {latest_glucose.unit}"
        if ctx_label:
            gl_text += f" ({ctx_label})"
        ctx["latest_glucose"] = gl_text
        summary_parts.append(f"ĐH gần nhất: {gl_text}")

    if not ctx:
        return None, None
    return ctx, " · ".join(summary_parts) if summary_parts else "Hồ sơ cá nhân ẩn danh"


@router.post(
    "/consult",
    response_model=AIConsultationResponse,
    status_code=status.HTTP_200_OK,
    summary="AI Knowledge Consultation (Personalized RAG + Gemini + Safety Guard)",
    description=(
        "Trả lời câu hỏi kiến thức tự quản lý đái tháo đường type 2 dựa trên FAISS Knowledge Base "
        "(K001–K029), SourceResolver (M001–M008), SafetyChecker, bối cảnh hồ sơ ẩn danh và Gemini API / Mock LLM."
    ),
)
def consult_ai_endpoint(
    payload: AIConsultationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AIConsultationResponse:
    user_ctx, summary = _build_anonymized_user_context(db, current_user.id)
    history_dicts = [
        {"question": h.question, "answer": h.answer} for h in (payload.history or [])
    ]

    chain = _get_rag_chain()
    result = chain.query(
        question=payload.question,
        top_k=payload.top_k,
        topic=payload.topic,
        user_context=user_ctx,
        conversation_history=history_dicts or None,
    )
    citations = [
        AICitationItem(
            kb_id=str(c.get("kb_id", "")),
            source_id=str(c.get("source_id", "")),
            section_page=str(c.get("section_page", "")),
            source_title=str(c.get("source_title", "")),
            organization=str(c.get("organization", "")),
            year=int(c["year"]) if c.get("year") else None,
            url=str(c.get("url", "")),
            safety_level=str(c.get("safety_level", "Normal")),
            similarity_score=float(c.get("similarity_score", 0.0)),
        )
        for c in (result.get("citations") or [])
    ]
    used_personalization = bool(user_ctx) and not bool(result.get("abstained", False))
    return AIConsultationResponse(
        question=result.get("question", payload.question),
        answer=result.get("answer", ""),
        citations=citations,
        safety_level=str(result.get("safety_level", "Normal")),
        safety_alerts=list(result.get("safety_alerts") or []),
        needs_human_review=bool(result.get("needs_human_review", False)),
        abstained=bool(result.get("abstained", False)),
        abstention_type=result.get("abstention_type"),
        out_of_scope=bool(result.get("out_of_scope", False)),
        provider=str(result.get("provider", "mock")),
        model=str(result.get("model", "")),
        is_mock=bool(result.get("is_mock", False)),
        fallback_used=bool(result.get("fallback_used", False)),
        latency_ms=int(result.get("latency_ms", 0)),
        personalized_context_used=used_personalization,
        personalized_summary=summary if used_personalization else None,
    )
