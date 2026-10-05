import importlib
import sys
from pathlib import Path
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.core.config import settings
from app.models.user import User

router = APIRouter(prefix="/ai", tags=["ai-consultation"])

_RAG_CHAIN_SINGLETON: Optional[Any] = None


class AIConsultationRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000, description="Câu hỏi về đái tháo đường type 2")
    top_k: int = Field(default=4, ge=1, le=8)
    topic: Optional[str] = Field(default=None, max_length=50)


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


@router.post(
    "/consult",
    response_model=AIConsultationResponse,
    status_code=status.HTTP_200_OK,
    summary="AI Knowledge Consultation (RAG + Gemini + Safety Guard)",
    description=(
        "Trả lời câu hỏi kiến thức tự quản lý đái tháo đường type 2 dựa trên FAISS Knowledge Base "
        "(K001–K029), SourceResolver (M001–M008), SafetyChecker và Gemini API / Mock LLM."
    ),
)
def consult_ai_endpoint(
    payload: AIConsultationRequest,
    current_user: User = Depends(get_current_user),
) -> AIConsultationResponse:
    _ = current_user
    chain = _get_rag_chain()
    result = chain.query(
        question=payload.question,
        top_k=payload.top_k,
        topic=payload.topic,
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
    )
