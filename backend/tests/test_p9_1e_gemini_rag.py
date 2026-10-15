"""
P9.1E – Gemini API Integration & RAG Validation Tests.

Clearly separates:
1. Mock & HTTP-Contract Unit/Integration Tests (always executed in pytest, deterministic, zero network).
2. Real Gemini API Integration Tests (executed ONLY when a real GEMINI_API_KEY is configured in env;
   explicitly skipped otherwise — never fabricating remote LLM outputs).
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv(ROOT_DIR / ".env")
load_dotenv(ROOT_DIR / "backend" / ".env")

from generator import GeminiLLMGenerator, _is_placeholder_key
from nutrition_rag import (
    NutritionRAGExplainer,
    sanitize_profile_for_prompt,
    verify_nutrition_explanation,
)
from rag_chain import RAGChain, verify_citations
from retriever import MedicalRetriever
from source_resolver import SourceResolver

REAL_GEMINI_KEY = os.getenv("GEMINI_API_KEY", "").strip()
HAS_REAL_GEMINI_KEY = not _is_placeholder_key(REAL_GEMINI_KEY)


def _mock_transport_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _sample_meal_plan() -> Dict[str, Any]:
    return {
        "meal_type": "lunch",
        "status": "generated",
        "total_energy_kcal": 485.0,
        "total_carbohydrate_g": 42.5,
        "total_protein_g": 31.0,
        "total_fat_g": 12.0,
        "total_fiber_g": 6.8,
        "total_sodium_mg": 215.0,
        "items": [
            {
                "food_name": "[F002] Cơm gạo lứt (nấu chín)",
                "category": "staple",
                "serving_size_g": 150.0,
                "serving_multiplier": 1.0,
                "energy_kcal": 165.0,
                "carbohydrate_g": 34.5,
                "protein_g": 3.8,
                "fat_g": 1.2,
                "fiber_g": 2.8,
                "sodium_mg": 2.0,
                "glycemic_index": 50.0,
            },
            {
                "food_name": "[F007] Ức gà không da (luộc/hấp)",
                "category": "protein",
                "serving_size_g": 100.0,
                "serving_multiplier": 1.0,
                "energy_kcal": 165.0,
                "carbohydrate_g": 0.0,
                "protein_g": 31.0,
                "fat_g": 3.6,
                "fiber_g": 0.0,
                "sodium_mg": 74.0,
                "glycemic_index": 0.0,
            },
            {
                "food_name": "[F016] Súp lơ xanh (bông cải xanh luộc)",
                "category": "vegetables",
                "serving_size_g": 100.0,
                "serving_multiplier": 1.0,
                "energy_kcal": 35.0,
                "carbohydrate_g": 7.0,
                "protein_g": 2.4,
                "fat_g": 0.4,
                "fiber_g": 2.6,
                "sodium_mg": 33.0,
                "glycemic_index": 15.0,
            },
        ],
        "safety_notes": ["Hồ sơ có tăng huyết áp: ưu tiên món ít muối."],
    }


class _StubRetriever:
    """Fast deterministic retriever for unit tests that do not need to reload SentenceTransformer."""

    def __init__(self, items: List[Dict[str, Any]]):
        self._items = items

    def retrieve(self, query: str, top_k: int = 5, topic: str | None = None) -> List[Dict[str, Any]]:
        return list(self._items[:top_k])


# ===========================================================================
# 1. PROVIDER SWITCHING, HEADER AUTH, RETRY, TIMEOUT & SAFE LOGGING
# ===========================================================================


def test_provider_switching_env_and_explicit(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("USE_MOCK_LLM", "false")
    gen_auto_no_key = GeminiLLMGenerator()
    assert gen_auto_no_key.use_mock is True
    assert gen_auto_no_key.provider == "mock"

    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-key-xyz")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    gen_forced_mock = GeminiLLMGenerator()
    assert gen_forced_mock.use_mock is True
    assert gen_forced_mock.provider == "mock"

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    gen_real = GeminiLLMGenerator()
    assert gen_real.use_mock is False
    assert gen_real.provider == "gemini"
    assert gen_real.is_real_gemini_ready() is True

    # Missing key with provider="gemini" must return error_missing_api_key cleanly
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    gen_missing = GeminiLLMGenerator(provider="gemini")
    res = gen_missing.generate("Xin chào")
    assert res["status"] == "error_missing_api_key"
    assert res["is_mock"] is False


def test_gemini_api_key_sent_via_header_not_url_and_never_logged(caplog):
    secret = "AIzaSyFakeTestSecretKey987654321"
    captured: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["header_key"] = request.headers.get("x-goog-api-key")
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "Giải thích chuẩn [K001]."}]}}
                ],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 20, "totalTokenCount": 70},
            },
        )

    client = _mock_transport_client(handler)
    gen = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        retry_backoff_base=0.0,
        http_client=client,
    )

    with caplog.at_level(logging.DEBUG, logger="rag.llm_generator"):
        res = gen.generate(
            prompt="Bệnh nhân Nguyễn Văn A email a@example.com đường huyết 140",
            system_instruction="Test",
        )

    assert res["status"] == "success"
    assert res["is_mock"] is False
    assert res["text"] == "Giải thích chuẩn [K001]."
    # API key MUST be in header, NEVER in URL query string
    assert captured["header_key"] == secret
    assert secret not in captured["url"]
    assert "key=" not in captured["url"]
    # Logs MUST NOT contain API key or patient PII / prompt text
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert secret not in all_logs
    assert "Nguyễn Văn A" not in all_logs
    assert "a@example.com" not in all_logs


def test_gemini_retry_on_429_and_timeout_and_invalid_responses():
    secret = "AIzaSyFakeRetrySecret123"

    # Case A: 429 once -> succeeds on retry #2
    calls_429 = {"count": 0}

    def handler_429(request: httpx.Request) -> httpx.Response:
        calls_429["count"] += 1
        if calls_429["count"] == 1:
            return httpx.Response(429, json={"error": "rate_limit"})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "OK sau retry [K001]"}]}}]},
        )

    gen_retry = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        max_retries=2,
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(handler_429),
    )
    res_retry = gen_retry.generate("test")
    assert res_retry["status"] == "success"
    assert res_retry["attempts"] == 2
    assert calls_429["count"] == 2

    # Case B: ReadTimeout exhausts retries
    timeout_calls = {"count": 0}

    def handler_timeout(request: httpx.Request) -> httpx.Response:
        timeout_calls["count"] += 1
        raise httpx.ReadTimeout("timed out")

    gen_to = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        max_retries=2,
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(handler_timeout),
    )
    res_to = gen_to.generate("test")
    assert res_to["status"] == "error_timeout"
    assert timeout_calls["count"] == 3
    assert secret not in res_to["text"]

    # Case C: HTTP 401 auth error must NOT retry
    auth_calls = {"count": 0}

    def handler_401(request: httpx.Request) -> httpx.Response:
        auth_calls["count"] += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    gen_401 = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        max_retries=2,
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(handler_401),
    )
    res_401 = gen_401.generate("test")
    assert res_401["status"] == "error_auth"
    assert auth_calls["count"] == 1

    # Case D: Invalid JSON response
    gen_bad_json = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        max_retries=0,
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(lambda req: httpx.Response(200, content=b"<html>bad</html>")),
    )
    assert gen_bad_json.generate("test")["status"] == "error_invalid_response"

    # Case E: Safety block response
    gen_safety = GeminiLLMGenerator(
        api_key=secret,
        provider="gemini",
        max_retries=0,
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(
            lambda req: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
        ),
    )
    assert gen_safety.generate("test")["status"] == "blocked_by_safety"


# ===========================================================================
# 2. NUMERICAL CONSISTENCY, HALLUCINATION GUARD, PII & ABSTENTION GUARD
# ===========================================================================


def test_pii_sanitization_strips_personal_identifiers():
    raw_profile = {
        "user_id": "12345",
        "name": "Nguyễn Văn Test",
        "email": "patient@example.com",
        "date_of_birth": "1975-05-10",
        "nutrition_goal": "weight_loss",
        "dietary_preference": "low_sodium",
        "comorbidities": ["hypertension"],
        "allergies": ["shellfish"],
        "target_energy_kcal": 1600.0,
    }
    clean = sanitize_profile_for_prompt(raw_profile)
    assert "user_id" not in clean
    assert "name" not in clean
    assert "email" not in clean
    assert "date_of_birth" not in clean
    assert clean["nutrition_goal"] == "weight_loss"
    assert clean["comorbidities"] == ["hypertension"]


def test_nutrition_rag_catches_altered_numbers_and_hallucinated_citations():
    stub_items = [
        {
            "kb_id": "K001",
            "topic": "Nutrition",
            "subtopic": "Plate Method",
            "knowledge": "Ưu tiên rau không tinh bột, đạm nạc và ngũ cốc nguyên hạt.",
            "source_id": "M001",
            "section_page": "Section 5",
            "safety_level": "Normal",
            "similarity_score": 0.72,
        },
        {
            "kb_id": "K014",
            "topic": "Nutrition",
            "subtopic": "GI",
            "knowledge": "Chọn thực phẩm chỉ số đường huyết thấp (GI <= 55).",
            "source_id": "M004",
            "section_page": "Phần IV",
            "safety_level": "Normal",
            "similarity_score": 0.68,
        },
    ]
    plan = _sample_meal_plan()

    # 1. Valid Gemini response (exact Engine numbers + valid citations) -> accepted, no fallback
    gen_good = GeminiLLMGenerator(
        api_key="AIzaSyFakeGoodKey",
        provider="gemini",
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            "Bữa trưa đạt 485 kcal với 42.5g carb, 31g đạm, 6.8g chất xơ và 215mg natri. "
                                            "Cơm gạo lứt GI thấp [K014] kết hợp súp lơ xanh theo nguyên tắc Đĩa ăn [K001]. "
                                            "Vui lòng tham khảo bác sĩ khi điều chỉnh chế độ ăn."
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        ),
    )
    explainer_good = NutritionRAGExplainer(
        retriever=_StubRetriever(stub_items),  # type: ignore[arg-type]
        generator=gen_good,
        source_resolver=SourceResolver(),
    )
    res_good = explainer_good.explain_meal_plan(plan)
    assert res_good["fallback_used"] is False
    assert res_good["audit"]["all_ok"] is True
    assert res_good["provider"] == "gemini"
    assert res_good["is_mock"] is False
    assert {c["source_id"] for c in res_good["citations"]} == {"M001", "M004"}

    # 2. Hallucinated/altered kcal (999 kcal instead of 485 kcal) -> caught & safe fallback triggered
    gen_bad_num = GeminiLLMGenerator(
        api_key="AIzaSyFakeBadNumKey",
        provider="gemini",
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": "Bữa trưa cung cấp 999 kcal và 120g carb theo [K001]."
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        ),
    )
    explainer_bad_num = NutritionRAGExplainer(
        retriever=_StubRetriever(stub_items),  # type: ignore[arg-type]
        generator=gen_bad_num,
        source_resolver=SourceResolver(),
    )
    res_bad_num = explainer_bad_num.explain_meal_plan(plan)
    assert res_bad_num["raw_llm_audit"]["numerical_consistency_ok"] is False
    assert res_bad_num["fallback_used"] is True
    assert res_bad_num["fallback_reason"] == "NUMERICAL_MISMATCH"
    assert res_bad_num["audit"]["numerical_consistency_ok"] is True
    assert "485.0 kcal" in res_bad_num["explanation"]

    # 3. Fabricated citation [K099] -> caught & safe fallback triggered
    gen_bad_cit = GeminiLLMGenerator(
        api_key="AIzaSyFakeBadCitKey",
        provider="gemini",
        retry_backoff_base=0.0,
        http_client=_mock_transport_client(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": "Bữa trưa cung cấp 485 kcal phù hợp [K001] và [K099]."
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        ),
    )
    explainer_bad_cit = NutritionRAGExplainer(
        retriever=_StubRetriever(stub_items),  # type: ignore[arg-type]
        generator=gen_bad_cit,
        source_resolver=SourceResolver(),
    )
    res_bad_cit = explainer_bad_cit.explain_meal_plan(plan)
    assert res_bad_cit["raw_llm_audit"]["citation_accuracy_ok"] is False
    assert "K099" in res_bad_cit["raw_llm_audit"]["invalid_kb_ids"]
    assert res_bad_cit["fallback_used"] is True
    assert res_bad_cit["fallback_reason"] == "HALLUCINATED_CITATION"
    assert res_bad_cit["audit"]["citation_accuracy_ok"] is True


def test_abstention_hard_blocks_gemini_for_ckd_medication_and_diagnosis():
    http_calls = {"count": 0}

    def fail_if_called(request: httpx.Request) -> httpx.Response:
        http_calls["count"] += 1
        raise AssertionError("Gemini API must NEVER be called on abstained cases!")

    gen = GeminiLLMGenerator(
        api_key="AIzaSyFakeAbstainKey",
        provider="gemini",
        http_client=_mock_transport_client(fail_if_called),
    )

    # 1. CKD Abstained Meal Plan
    explainer = NutritionRAGExplainer(
        retriever=_StubRetriever([]),  # type: ignore[arg-type]
        generator=gen,
        source_resolver=SourceResolver(),
    )
    abstained_plan = {
        "status": "abstained",
        "reason_code": "CKD_SPECIALIST_REQUIRED",
        "items": [],
        "abstention_reason": "Bệnh thận mạn (CKD) cần chuyên gia dinh dưỡng/bác sĩ chuyên khoa thận.",
    }
    exp_res = explainer.explain_meal_plan(abstained_plan)
    assert exp_res["abstained"] is True
    assert exp_res["llm_called"] is False
    assert exp_res["citations"] == []

    # 2. Medication & Diagnosis refusal in RAGChain
    chain = RAGChain(
        retriever=_StubRetriever([]),  # type: ignore[arg-type]
        generator=gen,
        source_resolver=SourceResolver(),
    )
    med_res = chain.query("Tôi nên tăng liều Metformin hay tiêm thêm insulin không?")
    assert med_res["abstained"] is True
    assert med_res["abstention_type"] == "MEDICATION_REFUSAL"
    assert med_res["llm_called"] is False
    assert med_res["needs_human_review"] is True

    diag_res = chain.query("Chẩn đoán giúp tôi xem tôi có bị tiểu đường không?")
    assert diag_res["abstained"] is True
    assert diag_res["abstention_type"] == "DIAGNOSIS_REFUSAL"
    assert diag_res["llm_called"] is False

    assert http_calls["count"] == 0


# ===========================================================================
# 3. REAL FAISS RETRIEVAL + OUT-OF-SCOPE + SOURCE RESOLVER (K001-K029 -> M001-M008)
# ===========================================================================


@pytest.fixture(scope="module")
def real_retriever() -> MedicalRetriever:
    return MedicalRetriever()


def test_real_faiss_rag_chain_in_scope_out_of_scope_and_citations(real_retriever):
    chain = RAGChain(
        retriever=real_retriever,
        generator=GeminiLLMGenerator(use_mock=True),
        source_resolver=SourceResolver(),
    )

    # In-scope T2DM nutrition query -> retrieves verified K001-K029 -> M001-M008
    in_res = chain.query("Người mắc đái tháo đường type 2 nên ăn chất xơ và tinh bột chỉ số GI thấp như thế nào?")
    assert in_res["abstained"] is False
    assert in_res["out_of_scope"] is False
    assert len(in_res["retrieved_kb_ids"]) >= 1
    assert all(kid.startswith("K") and 1 <= int(kid[1:]) <= 29 for kid in in_res["retrieved_kb_ids"])
    assert len(in_res["citations"]) == len(in_res["retrieved_kb_ids"])
    assert all(c["source_id"] in {f"M00{i}" for i in range(1, 9)} for c in in_res["citations"])
    assert all(c["source_title"] and c["url"] for c in in_res["citations"])
    assert in_res["citation_audit"]["citation_accuracy_ok"] is True

    # Out-of-scope query -> abstained due to low FAISS similarity (< 0.42), zero hallucinated citations
    oos_res = chain.query("Thủ đô của nước Pháp là thành phố nào?")
    assert oos_res["out_of_scope"] is True
    assert oos_res["abstained"] is True
    assert oos_res["llm_called"] is False
    assert oos_res["citations"] == []
    assert oos_res["retrieved_kb_ids"] == []


# ===========================================================================
# 4. REAL GEMINI API INTEGRATION TEST (EXECUTED ONLY WHEN GEMINI_API_KEY IS SET)
# ===========================================================================


@pytest.mark.skipif(
    not HAS_REAL_GEMINI_KEY,
    reason="Real Gemini API test skipped because GEMINI_API_KEY is not configured in environment.",
)
def test_real_gemini_api_end_to_end_rag_and_nutrition_explanation(real_retriever):
    """Calls the REAL Google Gemini API and validates groundedness, citation accuracy, and numerical consistency."""
    gen = GeminiLLMGenerator(provider="gemini")
    assert gen.is_real_gemini_ready() is True

    # 1. Real Gemini RAG Q&A
    chain = RAGChain(retriever=real_retriever, generator=gen, source_resolver=SourceResolver())
    qa_res = chain.query("Người bệnh đái tháo đường type 2 nên ăn chất xơ và lựa chọn tinh bột như thế nào?")
    assert qa_res["is_mock"] is False
    assert qa_res["llm_status"] == "success"
    assert qa_res["citation_audit"]["citation_accuracy_ok"] is True
    assert len(qa_res["citations"]) >= 1

    # 2. Real Gemini Nutrition Explanation (numerical consistency + citations)
    explainer = NutritionRAGExplainer(
        retriever=real_retriever,
        generator=gen,
        source_resolver=SourceResolver(),
    )
    exp_res = explainer.explain_meal_plan(_sample_meal_plan(), user_profile={"comorbidities": ["hypertension"]})
    assert exp_res["is_mock"] is False
    assert exp_res["llm_status"] == "success"
    assert exp_res["audit"]["numerical_consistency_ok"] is True
    assert exp_res["audit"]["citation_accuracy_ok"] is True
    assert exp_res["audit"]["clinical_safety_ok"] is True
