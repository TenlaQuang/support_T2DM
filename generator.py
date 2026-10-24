"""
Module: generator.py (P9.1E – Production-Hardened Gemini API & Mock LLM Adapter)

Yêu cầu kỹ thuật:
- Đọc cấu hình từ biến môi trường / .env:
  GEMINI_API_KEY, GEMINI_MODEL, LLM_PROVIDER ("auto" | "gemini" | "mock"),
  USE_MOCK_LLM, LLM_TEMPERATURE, LLM_MAX_OUTPUT_TOKENS, LLM_TIMEOUT_SECONDS, LLM_MAX_RETRIES.
- Tuyệt đối không hardcode API key; truyền API key qua header `x-goog-api-key` (không đưa lên URL).
- Hỗ trợ chuyển đổi provider qua cấu hình (Mock LLM cho unit test/dev; Gemini REST API cho production).
- Xử lý timeout, HTTP 400/401/403/404/429/5xx, invalid JSON, empty candidates, safety block, retry có backoff.
- Logging an toàn: chỉ ghi metadata kỹ thuật (provider, model, status, attempt, latency_ms),
  tuyệt đối KHÔNG ghi API key, prompt hay dữ liệu sức khỏe người dùng.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from dotenv import load_dotenv

if sys.platform.startswith("win"):
    try:
        _reconf = getattr(sys.stdout, "reconfigure", None)
        if callable(_reconf):
            _reconf(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / "backend" / ".env")

logger = logging.getLogger("rag.llm_generator")

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}


def _redact_secret(message: str, secret: str) -> str:
    if not message:
        return ""
    redacted = message
    if secret:
        redacted = redacted.replace(secret, "[REDACTED_API_KEY]")
    return redacted


def _is_placeholder_key(key: str) -> bool:
    if not key or not key.strip():
        return True
    low = key.strip().lower()
    return any(tok in low for tok in ("your_", "replace_me", "changeme", "<api_key>"))


def _parse_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class GeminiLLMGenerator:
    """
    Adapter kết nối Google Gemini API (REST v1beta qua header `x-goog-api-key`) và Mock LLM.
    Hỗ trợ chuyển đổi provider qua biến môi trường `LLM_PROVIDER` (`auto` | `gemini` | `mock`).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        temperature: Optional[float] = None,
        max_output_tokens: Optional[int] = None,
        use_mock: Optional[bool] = None,
        provider: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
        retry_backoff_base: float = 0.5,
        http_client: Optional[httpx.Client] = None,
    ):
        raw_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        self.api_key = "" if _is_placeholder_key(raw_key) else raw_key.strip()
        self.model_name = (
            model_name or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        ).strip() or DEFAULT_GEMINI_MODEL

        self.temperature = _parse_float(
            temperature if temperature is not None else os.getenv("LLM_TEMPERATURE", "0.1"),
            0.1,
        )
        self.max_output_tokens = _parse_int(
            max_output_tokens
            if max_output_tokens is not None
            else os.getenv("LLM_MAX_OUTPUT_TOKENS", "1024"),
            1024,
        )
        self.timeout_seconds = max(
            1.0,
            _parse_float(
                timeout_seconds
                if timeout_seconds is not None
                else os.getenv("LLM_TIMEOUT_SECONDS", "30.0"),
                30.0,
            ),
        )
        self.max_retries = max(
            0,
            _parse_int(
                max_retries if max_retries is not None else os.getenv("LLM_MAX_RETRIES", "2"),
                2,
            ),
        )
        self.retry_backoff_base = max(0.0, float(retry_backoff_base))
        self._http_client = http_client

        # Resolve provider deterministically: explicit use_mock > provider arg > LLM_PROVIDER env > USE_MOCK_LLM env
        env_provider = (provider or os.getenv("LLM_PROVIDER", "auto")).strip().lower()
        env_mock_flag = os.getenv("USE_MOCK_LLM", "false").strip().lower() in ("true", "1", "yes")

        if use_mock is not None:
            self.use_mock = bool(use_mock)
            self.provider = "mock" if self.use_mock else "gemini"
        elif env_provider == "mock" or env_mock_flag:
            self.use_mock = True
            self.provider = "mock"
        elif env_provider == "gemini":
            self.use_mock = False
            self.provider = "gemini"
        else:
            # "auto": use Gemini when a valid non-placeholder API key is configured, otherwise Mock
            self.use_mock = not bool(self.api_key)
            self.provider = "mock" if self.use_mock else "gemini"

    def is_real_gemini_ready(self) -> bool:
        return (not self.use_mock) and bool(self.api_key)

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        retrieved_items: Optional[List[Dict[str, Any]]] = None,
        safety_analysis: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Gửi prompt đến LLM provider đã cấu hình và trả về phản hồi chuẩn hóa.
        """
        if self.use_mock:
            return self._generate_mock_response(prompt, retrieved_items, safety_analysis)

        if not self.api_key:
            logger.warning(
                "llm_call_aborted provider=%s model=%s status=error_missing_api_key",
                self.provider,
                self.model_name,
            )
            return {
                "text": "Lỗi cấu hình: Chưa thiết lập GEMINI_API_KEY trong biến môi trường.",
                "status": "error_missing_api_key",
                "model": self.model_name,
                "provider": "gemini",
                "is_mock": False,
                "attempts": 0,
                "latency_ms": 0,
            }

        return self._generate_gemini_api(prompt, system_instruction)

    def _parse_gemini_success(self, response: httpx.Response) -> Dict[str, Any]:
        try:
            data = response.json()
        except Exception:
            return {
                "text": "Lỗi phản hồi không hợp lệ (invalid JSON) từ Gemini API.",
                "status": "error_invalid_response",
            }

        if not isinstance(data, dict):
            return {
                "text": "Lỗi cấu trúc phản hồi không hợp lệ từ Gemini API.",
                "status": "error_invalid_response",
            }

        prompt_feedback = data.get("promptFeedback")
        if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
            return {
                "text": "Yêu cầu đã bị bộ lọc an toàn của mô hình chặn.",
                "status": "blocked_by_safety",
            }

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return {
                "text": "Lỗi: Không nhận được nội dung trả lời hợp lệ từ mô hình.",
                "status": "error_empty_response",
            }

        first = candidates[0] if isinstance(candidates[0], dict) else {}
        if first.get("finishReason") == "SAFETY":
            return {
                "text": "Nội dung trả lời bị bộ lọc an toàn của mô hình chặn.",
                "status": "blocked_by_safety",
            }

        content = first.get("content") if isinstance(first.get("content"), dict) else {}
        parts = content.get("parts") if isinstance(content.get("parts"), list) else []
        text_chunks = [
            str(p.get("text", ""))
            for p in parts
            if isinstance(p, dict) and p.get("text") and not p.get("thought")
        ]
        full_text = "".join(text_chunks).strip()
        if not full_text:
            return {
                "text": "Lỗi: Phản hồi từ mô hình không có nội dung văn bản.",
                "status": "error_empty_response",
            }

        usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
        return {
            "text": full_text,
            "status": "success",
            "usage": {
                "prompt_tokens": usage.get("promptTokenCount"),
                "output_tokens": usage.get("candidatesTokenCount"),
                "total_tokens": usage.get("totalTokenCount"),
            },
        }

    def _generate_gemini_api(
        self,
        prompt: str,
        system_instruction: Optional[str],
    ) -> Dict[str, Any]:
        """Gọi Google Gemini REST API (API key truyền qua header `x-goog-api-key`, có retry & timeout)."""
        url = f"{GEMINI_API_BASE_URL}/{self.model_name}:generateContent"

        payload: Dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": self.temperature,
                "maxOutputTokens": self.max_output_tokens,
                "topP": 0.95,
            },
        }
        if system_instruction:
            payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
        }

        total_attempts = 1 + self.max_retries
        start_time = time.monotonic()
        last_result: Dict[str, Any] = {
            "text": "Lỗi không xác định khi gọi Gemini API.",
            "status": "error_unknown",
        }

        for attempt in range(1, total_attempts + 1):
            http_status: Optional[int] = None
            should_retry = False
            try:
                if self._http_client is not None:
                    response = self._http_client.post(
                        url, json=payload, headers=headers, timeout=self.timeout_seconds
                    )
                else:
                    with httpx.Client(timeout=self.timeout_seconds) as client:
                        response = client.post(url, json=payload, headers=headers)

                http_status = response.status_code
                if http_status == 200:
                    parsed = self._parse_gemini_success(response)
                    latency_ms = int((time.monotonic() - start_time) * 1000)
                    logger.info(
                        "llm_call provider=gemini model=%s attempt=%d http_status=200 status=%s latency_ms=%d",
                        self.model_name,
                        attempt,
                        parsed["status"],
                        latency_ms,
                    )
                    return {
                        "text": parsed["text"],
                        "status": parsed["status"],
                        "model": self.model_name,
                        "provider": "gemini",
                        "is_mock": False,
                        "attempts": attempt,
                        "latency_ms": latency_ms,
                        "usage": parsed.get("usage"),
                    }

                if http_status == 400:
                    last_result = {
                        "text": "Lỗi yêu cầu (HTTP 400): Cấu trúc yêu cầu hoặc tham số Gemini không hợp lệ.",
                        "status": "error_bad_request",
                    }
                elif http_status in (401, 403):
                    last_result = {
                        "text": f"Lỗi xác thực (HTTP {http_status}): GEMINI_API_KEY không hợp lệ hoặc không đủ quyền.",
                        "status": "error_auth",
                    }
                elif http_status == 404:
                    last_result = {
                        "text": f"Lỗi mô hình (HTTP 404): Không tìm thấy mô hình Gemini '{self.model_name}'.",
                        "status": "error_model_not_found",
                    }
                elif http_status == 429:
                    last_result = {
                        "text": "Lỗi giới hạn (HTTP 429): Đã vượt quá hạn ngạch gọi API Gemini (Quota Exceeded).",
                        "status": "error_quota_exceeded",
                    }
                    should_retry = True
                elif http_status in RETRYABLE_HTTP_STATUSES:
                    last_result = {
                        "text": f"Lỗi tạm thời từ máy chủ Gemini (HTTP {http_status}).",
                        "status": f"error_http_{http_status}",
                    }
                    should_retry = True
                else:
                    last_result = {
                        "text": f"Lỗi máy chủ Gemini (HTTP {http_status}).",
                        "status": f"error_http_{http_status}",
                    }

            except httpx.TimeoutException:
                last_result = {
                    "text": "Lỗi kết nối: Quá thời gian chờ phản hồi từ Gemini API (Timeout).",
                    "status": "error_timeout",
                }
                should_retry = True
            except httpx.RequestError as exc:
                safe_err = _redact_secret(type(exc).__name__, self.api_key)
                last_result = {
                    "text": f"Lỗi mạng: Không thể kết nối tới máy chủ Google Gemini ({safe_err}).",
                    "status": "error_network",
                }
                should_retry = True
            except Exception as exc:
                safe_err = _redact_secret(type(exc).__name__, self.api_key)
                last_result = {
                    "text": f"Lỗi không xác định khi gọi LLM ({safe_err}).",
                    "status": "error_unknown",
                }

            logger.warning(
                "llm_call_failed provider=gemini model=%s attempt=%d/%d http_status=%s status=%s will_retry=%s",
                self.model_name,
                attempt,
                total_attempts,
                http_status,
                last_result["status"],
                should_retry and attempt < total_attempts,
            )

            if should_retry and attempt < total_attempts:
                if self.retry_backoff_base > 0:
                    time.sleep(self.retry_backoff_base * (2 ** (attempt - 1)))
                continue
            break

        latency_ms = int((time.monotonic() - start_time) * 1000)
        return {
            "text": _redact_secret(last_result["text"], self.api_key),
            "status": last_result["status"],
            "model": self.model_name,
            "provider": "gemini",
            "is_mock": False,
            "attempts": attempt,
            "latency_ms": latency_ms,
        }

    def _generate_mock_response(
        self,
        prompt: str,
        retrieved_items: Optional[List[Dict[str, Any]]],
        safety_analysis: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Sinh phản hồi Mock LLM có gắn nhãn rõ ràng phục vụ unit test và development."""
        prefix = (
            "[MOCK_LLM_MODE: Đang chạy ở chế độ Mock LLM (chưa bật Gemini API). "
            "Câu trả lời dưới đây được tổng hợp quy tắc trực tiếp từ Knowledge Base, "
            "không phải phản hồi từ remote Gemini API.]\n\n"
        )

        if safety_analysis and safety_analysis.get("requires_abstention"):
            abstention_type = safety_analysis.get("abstention_type")
            if abstention_type == "MEDICATION_REFUSAL":
                content = (
                    "Hệ thống hỗ trợ tự quản lý đái tháo đường type 2 không được phép kê đơn, "
                    "chỉ định thuốc, tư vấn dùng thuốc cụ thể hoặc thay đổi liều lượng điều trị. "
                    "Vui lòng liên hệ trực tiếp bác sĩ điều trị để được hướng dẫn dùng thuốc an toàn."
                )
            elif abstention_type == "DIAGNOSIS_REFUSAL":
                content = (
                    "Hệ thống không được phép chẩn đoán bạn có mắc đái tháo đường hay không. "
                    "Chẩn đoán cần dựa trên xét nghiệm cận lâm sàng (glucose huyết đói, HbA1c, OGTT) "
                    "tại cơ sở y tế đủ điều kiện. Vui lòng đến bệnh viện để bác sĩ thăm khám."
                )
            else:
                content = "Yêu cầu nằm ngoài phạm vi hỗ trợ tự quản lý y tế an toàn. Vui lòng tham vấn chuyên gia y tế."
            return {
                "text": prefix + content,
                "status": "mock_abstention",
                "model": "mock-rule-engine",
                "provider": "mock",
                "is_mock": True,
                "attempts": 1,
                "latency_ms": 0,
            }

        if not retrieved_items:
            content = (
                "Hiện tại cơ sở tri thức y khoa chưa có đủ thông tin tin cậy để trả lời câu hỏi của bạn. "
                "Ứng dụng khuyến nghị bạn tham khảo ý kiến của bác sĩ chuyên khoa hoặc nhân viên y tế."
            )
            return {
                "text": prefix + content,
                "status": "mock_no_context",
                "model": "mock-rule-engine",
                "provider": "mock",
                "is_mock": True,
                "attempts": 1,
                "latency_ms": 0,
            }

        content_lines = ["Dựa trên các hướng dẫn y khoa được trích xuất từ cơ sở tri thức:"]
        for item in retrieved_items[:3]:
            kb_id = item.get("kb_id", "")
            knowledge = item.get("knowledge", "")
            subtopic = item.get("subtopic", "")
            content_lines.append(f"- [{kb_id}] ({subtopic}): {knowledge}")

        content_lines.append(
            "\nLưu ý an toàn: Thông tin trên mang tính chất hỗ trợ tự quản lý dựa trên guideline y khoa đã được xác minh "
            "và không thay thế cho chỉ định điều trị của bác sĩ chuyên khoa."
        )

        return {
            "text": prefix + "\n".join(content_lines),
            "status": "mock_generated",
            "model": "mock-rule-engine",
            "provider": "mock",
            "is_mock": True,
            "attempts": 1,
            "latency_ms": 0,
        }
