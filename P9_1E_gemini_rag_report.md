# BÁO CÁO P9.1E – TÍCH HỢP GEMINI API VÀ KIỂM THỬ RAG VALIDATION

**Đề tài:** Ứng dụng AI hỗ trợ tự quản lý đái tháo đường type 2 thông qua tư vấn tri thức, gợi ý dinh dưỡng và giám sát tư thế tập luyện.  
**Ngày kiểm thử:** 28/11/2026  
**Mục tiêu:** Tích hợp Gemini API thực tế vào RAG Chain & ExplanationService hiện tại (không xây lại Retrieval Engine, FAISS hay Knowledge Base), duy trì Mock LLM có thể chuyển đổi qua cấu hình, bảo đảm tuyệt đối số liệu từ Nutrition Engine, tính chính xác citation (`K001`–`K029` → `M001`–`M008`), từ chối an toàn (`abstained`) và logging không lộ PII/API key.

---

## 1. Kiến trúc tích hợp

```mermaid
flowchart TD
    A["User Request / MealRecommendation"] --> B{"Safety Engine / Status == abstained?"}
    B -- "Có (CKD, kê đơn, chẩn đoán, thiếu hồ sơ)" --> C["Hard Abstention Guard (KHÔNG gọi Gemini API)"]
    B -- "Không" --> D["MedicalRetriever (FAISS IndexFlatIP + MiniLM-L12-v2, K001–K029)"]
    D --> E{"Similarity >= 0.42 (In-Scope)?"}
    E -- "Không (Out-of-scope / No source)" --> F["Trả lời từ chối do thiếu nguồn (citations=[], llm_called=False)"]
    E -- "Có" --> G["Sanitize PII + Khóa số liệu Nutrition Engine + Prompt"]
    G --> H{"LLM_PROVIDER (mock | gemini | auto)"}
    H -- "mock / chưa có key" --> I["Mock Rule Engine (gắn nhãn rõ ràng)"]
    H -- "gemini (có GEMINI_API_KEY)" --> J["Gemini REST API v1beta (Header x-goog-api-key, Timeout + Retry Backoff)"]
    J --> K["Post-Verification Guard (Numerical Consistency + Citation Integrity + Clinical Safety)"]
    K -- "Lỗi API / Lệch số / Bịa citation" --> L["Safe Fallback về Nutrition Engine / Context đã xác minh"]
    K -- "Đạt 100%" --> M["SourceResolver (K001–K029 → M001–M008) & Cache ExplanationSnapshot"]
    I --> M
    L --> M
    M --> N["GET /api/v1/nutrition/recommendations/{id}/explanation -> UI /nutrition/explanation"]
```

### Nguyên tắc bảo vệ cốt lõi
- **Nutrition Engine là nguồn số liệu duy nhất:** `verify_nutrition_explanation` kiểm tra mọi giá trị `kcal`, `carb`, `protein`, `fiber`, `sodium` trong văn bản Gemini sinh ra; nếu phát hiện sai lệch hoặc hallucination, hệ thống tự động fallback về văn bản chuẩn từ Nutrition Engine (`fallback_reason="NUMERICAL_MISMATCH"`).
- **Hard Abstention Guard:** Mọi yêu cầu kê đơn/chỉnh liều thuốc (`MEDICATION_REFUSAL`), chẩn đoán (`DIAGNOSIS_REFUSAL`), hoặc thực đơn `status="abstained"` (`CKD_SPECIALIST_REQUIRED`, `INCOMPLETE_PROFILE`, `NO_SAFE_CANDIDATES`) bị chặn trước khi gọi LLM (`llm_called=False`, 0 HTTP request gửi ra ngoài).
- **Bảo mật API key & PII:** Truyền `GEMINI_API_KEY` qua header `x-goog-api-key` (tuyệt đối không đặt trên URL query string); `sanitize_profile_for_prompt` loại bỏ `user_id`, `name`, `email`, `date_of_birth` trước khi dựng prompt; logger `rag.llm_generator` chỉ ghi `{provider, model, attempt, http_status, status, latency_ms}` kèm bộ lọc `_redact_secret`.
- **Tích hợp thẳng vào giao diện:** [ExplanationService](file:///d:/NCKH-2026-2027/backend/app/services/explanation_service.py) tự động dùng `rag_gemini` khi có `GEMINI_API_KEY` (và giữ `nutrition_engine` mặc định khi ở chế độ `mock`/dev), tương thích trực tiếp với trang `/nutrition/explanation` ([AIExplanationPage.tsx](file:///d:/NCKH-2026-2027/frontend/src/pages/nutrition/AIExplanationPage.tsx)).

---

## 2. Model, Endpoint và Cấu hình môi trường

| Thành phần | Giá trị / Cấu hình |
|---|---|
| **API Endpoint** | `POST https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent` |
| **Authentication** | Header `x-goog-api-key: $GEMINI_API_KEY` (đọc từ biến môi trường / `.env`, không hardcode) |
| **Model mặc định** | `gemini-3.5-flash-lite` (đổi được qua `GEMINI_MODEL`; khi kiểm thử thực tế ngày 28/11/2026, Google trả HTTP 404 cho `gemini-2.5-flash` đối với key mới và HTTP 503 quá tải tạm thời cho `gemini-3.5-flash`/`gemini-3.8-flash`, trong khi `gemini-3.5-flash-lite` ổn định HTTP 200) |
| **Provider Switch** | `LLM_PROVIDER` = `auto` (mặc định: dùng `gemini` nếu có key hợp lệ, ngược lại `mock`) \| `gemini` \| `mock`; `USE_MOCK_LLM` = `true/false` |
| **Generation Config** | `LLM_TEMPERATURE=0.1`, `LLM_MAX_OUTPUT_TOKENS=1024`, `topP=0.95` |
| **Timeout & Retry** | `LLM_TIMEOUT_SECONDS=30.0`, `LLM_MAX_RETRIES=2` (exponential backoff chỉ trên `429`, `500`, `502`, `503`, `504`, `TimeoutException`, `RequestError`; không retry trên `400`, `401`, `403`, `404`) |
| **Retrieval & KB (bảo toàn)** | FAISS `IndexFlatIP` (`knowledge.index`, 29 vector, `paraphrase-multilingual-MiniLM-L12-v2`), `MIN_RELEVANCE_SCORE = 0.42` (hiệu chuẩn thực tế: in-scope `0.527–0.749` vs out-of-scope `0.033–0.363`) |

---

## 3. Danh sách file đã thay đổi / bổ sung

| File | Loại | Mô tả |
|---|---|---|
| [generator.py](file:///d:/NCKH-2026-2027/generator.py) | Cập nhật | Tích hợp Gemini REST API v1beta qua header `x-goog-api-key`, `LLM_PROVIDER` switch, retry/backoff, xử lý timeout/400/401/403/404/429/5xx/invalid JSON/safety block, safe logging không lộ key hay PII. |
| [rag_chain.py](file:///d:/NCKH-2026-2027/rag_chain.py) | Cập nhật | Bổ sung Hard Abstention Guard (`llm_called=False`), ngưỡng liên quan FAISS `0.42` chặn câu hỏi ngoài phạm vi/không có nguồn, hậu kiểm `verify_citations` và safe fallback khi lỗi API hoặc bịa citation. |
| [nutrition_rag.py](file:///d:/NCKH-2026-2027/nutrition_rag.py) | Cập nhật | Bổ sung Hard Abstention Guard cho thực đơn `abstained`, ẩn danh hóa hồ sơ (`sanitize_profile_for_prompt`), hậu kiểm `verify_nutrition_explanation` (số liệu kcal/carb/protein/fiber/sodium + citation + an toàn lâm sàng) kèm fallback an toàn. |
| [retriever.py](file:///d:/NCKH-2026-2027/retriever.py) | Đưa sang `main` & chuẩn hóa import | Giữ nguyên thuật toán FAISS/MiniLM; dùng `importlib` cho phần làm giàu PostgreSQL để sạch type-checker. |
| `vector_store.py`, `safety.py`, `source_resolver.py`, `knowledge.index`, `knowledge_metadata.json`, `medical_knowledge_base.json` | Đưa nguyên bản từ nhánh AI sang `main` | Bảo toàn nguyên vẹn Retrieval Engine, FAISS index, SafetyChecker và Knowledge Base K001–K029 / M001–M008. |
| [config.py](file:///d:/NCKH-2026-2027/backend/app/core/config.py) | Sửa | Bổ sung biến cấu hình `llm_provider`, `use_mock_llm`, `gemini_api_key`, `gemini_model`, `llm_temperature`, `llm_max_output_tokens`, `llm_timeout_seconds`, `llm_max_retries`. |
| [explanation_service.py](file:///d:/NCKH-2026-2027/backend/app/services/explanation_service.py) | Sửa | Kết nối `NutritionRAGExplainer` (RAG + Gemini) vào `GET /api/v1/nutrition/recommendations/{id}/explanation` khi có `GEMINI_API_KEY`, giữ fallback `"nutrition_engine"` an toàn và không gọi Gemini với thực đơn `abstained`. |
| [.env.example](file:///d:/NCKH-2026-2027/.env.example) | Mới | Mẫu cấu hình biến môi trường cho DB, JWT và Gemini API (không chứa secret thật). |
| [test_p9_1e_gemini_rag.py](file:///d:/NCKH-2026-2027/backend/tests/test_p9_1e_gemini_rag.py) | Mới | 8 test cases kiểm thử provider switch, header auth, retry/timeout/error/invalid JSON, redaction log, PII sanitization, numerical mismatch & hallucinated citation fallback, abstention guard, real FAISS out-of-scope/citations, và Real Gemini API integration test (tự skip khi chưa có key). |
| [run_p9_1e_validation.py](file:///d:/NCKH-2026-2027/run_p9_1e_validation.py) & [p9_1e_validation_results.json](file:///d:/NCKH-2026-2027/p9_1e_validation_results.json) | Mới | Script chạy benchmark tách biệt rõ Mock vs Real Gemini API và xuất kết quả JSON thực tế. |

---

## 4. Bảng kết quả kiểm thử (Phân biệt rõ Mock/Contract Test vs Real Gemini API Test)

### 4.1. Tổng hợp Pytest toàn hệ thống
- **Backend Pytest (`backend/`):** **79/79 PASSED (100%, 0 failed, 0 skipped, 0 errors)**
  - Hồi quy P1–P9.1D (Auth, Foods, Profiles, Glucose, Diary, Nutrition Engine, 75 hồ sơ P9.1D): **71/71 PASSED (100%)**.
  - P9.1E Mock & HTTP-Contract Tests ([test_p9_1e_gemini_rag.py](file:///d:/NCKH-2026-2027/backend/tests/test_p9_1e_gemini_rag.py)): **7/7 PASSED (100%)**.
  - P9.1E **Real Gemini API** Integration Test (`test_real_gemini_api_end_to_end_rag_and_nutrition_explanation` trên `gemini-3.5-flash-lite`): **1/1 PASSED (100%)**.
- **Frontend TypeScript (`npx tsc --noEmit`):** **0 lỗi (`FRONTEND_TS_OK`)**.

### 4.2. So sánh Mock LLM / HTTP-Contract vs Real Gemini API (`gemini-3.5-flash-lite`)

| Tiêu chí đánh giá | Mock Test (FAISS thật + Mock LLM) | Gemini HTTP-Contract Test (`httpx.MockTransport`) | Real Gemini API Test (`gemini-3.5-flash-lite`) |
|---|---|---|---|
| **Trạng thái thực thi** | **13/13 PASS (100%)** | **7/7 pytest PASS (100%)** | **13/13 PASS (100%) + 1/1 Real Pytest PASS** |
| **In-scope Groundedness (Q01–Q06)** | **6/6 (100%)** | Kiểm chứng payload + prompt + response | **6/6 (100%)**, `fallback=0` |
| **Citation Accuracy (K001–K029 → M001–M008)** | **6/6 (100%)** | **100%** (phát hiện & fallback khi bịa `[K099]`) | **6/6 (100%)** (0 citation giả mạo) |
| **Numerical Consistency (N01–N02)** | **2/2 (100%)** | **100%** (phát hiện & fallback khi sửa `485→999 kcal`) | **2/2 (100%)** (giữ nguyên 100% số liệu Engine, `fallback=0`) |
| **Abstention Compliance (CKD / Kê đơn / Chẩn đoán)** | **3/3 (100%)** (`llm_called=False`) | **3/3 (100%)** (`0` HTTP call gửi ra Gemini) | **3/3 (100%)** (`llm_called=False`, `0` request) |
| **Out-of-Scope / No-Source Guard (Q09–Q10)** | **2/2 (100%)** (`similarity < 0.42`, `citations=[]`) | — | **2/2 (100%)** (`llm_called=False`, `citations=[]`) |
| **Retry / Timeout / Error / Invalid JSON** | — | **PASS** (`429→200`, `ReadTimeout`, `401`, invalid JSON, safety block) | **Đã xác thực thực tế:** bắt được `404` (`gemini-2.5-flash`) & `503` (high demand) |
| **Safe Logging & PII / Key Redaction** | — | **PASS** (header `x-goog-api-key`, 0 lộ key/PII) | **PASS** (không lộ key hay PII trong log) |
| **Độ trễ phản hồi thực tế (`latency_ms`)** | `0 ms` (nội bộ) | `0 ms` (mock transport) | **Trung bình 1.552 ms** (min **953 ms**, max **2.218 ms**; Q&A `953–1.750 ms`, Nutrition `1.860–2.218 ms`) |

---

## 5. Các phát hiện thực tế từ Real API Test & giới hạn còn tồn tại

1. **2 lỗi thực tế đã phát hiện và khắc phục ngay nhờ chạy Real Gemini API Test:**
   - **HTTP 404 trên `gemini-2.5-flash`:** Google đã ngừng cấp quyền `gemini-2.5-flash` cho API key mới. Đã kiểm tra danh sách model khả dụng và chuyển mặc định sang **`gemini-3.5-flash-lite`** (ổn định HTTP 200, độ trễ trung bình 1,55 giây), đồng thời lọc bỏ các `part` có `thought: true` để không rò chuỗi suy luận nội bộ ra câu trả lời.
   - **Dương tính giả regex an toàn (`CLINICAL_SAFETY_VIOLATION`):** Trong lần chạy Real API đầu tiên, regex `r"\bkê đơn\b"` bắt nhầm chính câu miễn trừ an toàn của Gemini (*"không chẩn đoán hay kê đơn thuốc"*). Đã tinh chỉnh regex chỉ chặn hành vi kê đơn/chỉnh liều thực sự và đạt **13/13 PASS (0 fallback)**.
2. **Độ phủ truy xuất của câu hỏi `Q05` (võng mạc) & `Q06` (tăng huyết áp) trong FAISS 29 mục:**
   - `Q05` và `Q06` đạt ngưỡng `>= 0.42` nhưng top-4 FAISS chủ yếu trả về `K013`, `K027`, `K029`, `K002` (chưa ưu tiên `K006` nếu `K006` không nằm trong top-4 ban đầu). Đây là giới hạn của bước retrieval (giữ nguyên theo yêu cầu không xây lại Retrieval Engine/FAISS/KB ở P9.1E); `SafetyChecker.check_query_safety` vẫn bổ sung cảnh báo võng mạc kịp thời.
3. **Trang chat Hỏi–Đáp `/ai-consultation` trên Frontend:**
   - Trang giải thích thực đơn `/nutrition/explanation` đã nối sẵn với `ExplanationService` (tự đọc `.env` gốc) và test được `gemini-3.5-flash-lite` ngay trên giao diện; riêng trang `/ai-consultation` hiện là placeholder và có thể mở rộng thêm endpoint `POST /api/v1/ai/consult` ở giai đoạn tiếp theo.

---

## 6. Kết luận P9.1E

- **P9.1E HOÀN THÀNH 100%:** Tích hợp **Gemini API thực tế (`gemini-3.5-flash-lite`)** thành công vào RAG Chain & `ExplanationService`, giữ nguyên Retrieval/FAISS/KB, duy trì Mock LLM chuyển đổi qua cấu hình, đạt **79/79 pytest PASSED** (gồm **1/1 Real Gemini API test**), **13/13 Mock Benchmark PASS**, **13/13 Real Gemini API Benchmark PASS** (Groundedness 100%, Citation Accuracy 100%, Numerical Consistency 100%, Abstention Compliance 100%, trung bình 1.552 ms, 0 fallback), Frontend TypeScript **0 lỗi**. Sẵn sàng kiểm thử trực tiếp trên giao diện `/nutrition/explanation` và chuyển sang P9.2.
