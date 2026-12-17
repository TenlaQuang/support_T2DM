# AI-support-T2DM (Diabetes Care)

Ứng dụng AI hỗ trợ tự quản lý đái tháo đường type 2 thông qua:
- **AI Knowledge Consultation:** Tư vấn tri thức y khoa dựa trên RAG + FAISS + Gemini API.
- **Nutrition Recommendation:** Gợi ý thực đơn cá nhân hóa theo Đĩa ăn Đái tháo đường (Plate Method), kiểm soát dị ứng và natri.
- **Exercise Pose Monitoring:** Giám sát tư thế tập luyện bằng AI Computer Vision (MediaPipe Pose).

## 1. Cấu trúc thư mục

- `backend/` — FastAPI RESTful API, SQLAlchemy 2.x, Alembic migrations, JWT Auth, Nutrition Engine & Pytest.
- `frontend/` — React 19 + Vite 6 + TypeScript, Unified Healthcare Design System (`Diabetes Care`) gồm Auth và 9 màn hình phân hệ Dinh dưỡng.
- `Docs/`, `ai/`, `computer-vision/`, `database/`, `dataset/`, `tests/` — Dữ liệu và các phân hệ nghiên cứu.
- `PROGRESS_OVERVIEW.md` — Tài liệu theo dõi tiến độ tổng thể của đề tài.

---

## 2. Hướng dẫn cài đặt và chạy dự án (Windows / PowerShell)

### Bước 1: Chuẩn bị Database PostgreSQL
1. Đảm bảo PostgreSQL Server local đang chạy (cổng mặc định `5432`) và tạo database trống tên `diabetes_ai_dev`:
   - Qua **pgAdmin 4**: chuột phải vào **Databases** trên server local (vd. `PostgreSQL 18`) → **Create** → **Database...** → nhập `diabetes_ai_dev` → **Save**.
   - Hoặc qua `psql`: `CREATE DATABASE diabetes_ai_dev;`
2. Tạo file cấu hình môi trường cho Backend:
   ```powershell
   Copy-Item backend\.env.example backend\.env
   ```
   Mở `backend\.env`, thay `YOUR_PASSWORD` bằng mật khẩu PostgreSQL của bạn (ví dụ: `1511`) và đặt `SECRET_KEY` bất kỳ (>= 32 ký tự):
   ```env
   DATABASE_URL=postgresql+psycopg://postgres:1511@localhost:5432/diabetes_ai_dev
   ```
   *(Tùy chọn cho chức năng Tư vấn AI dùng Gemini thật: lấy API key miễn phí tại [Google AI Studio](https://aistudio.google.com/apikey) và điền vào `GEMINI_API_KEY=` trong `backend\.env`.)*

### Bước 2: Cài Backend & chạy Migration
Mở PowerShell tại thư mục gốc của dự án (dùng `python.exe -m ...` để tránh bị Windows Application Control / Smart App Control chặn các file `.exe` wrapper trong `.venv\Scripts\`):
```powershell
# 1. Tạo môi trường ảo và cài đầy đủ thư viện Backend + AI/RAG
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Chạy Alembic migration tạo bảng
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
cd ..
```

### Bước 3: Cài đặt Frontend
```powershell
cd frontend
npm install
Copy-Item .env.example .env -ErrorAction SilentlyContinue
cd ..
```
*(Lệnh `npm install` sẽ tự động chạy `postinstall` để copy MediaPipe WASM và tải model `pose_landmarker_lite.task` về `frontend/public/mediapipe/` giúp Phòng tập AI chạy ổn định cục bộ.)*

### Bước 4: Khởi chạy dự án
- **Cách 1 (Khuyên dùng — 1 lệnh cho cả Backend + Frontend):**
  ```powershell
  .\dev.bat
  ```
  Trình duyệt sẽ tự mở tại `http://localhost:5173` (Swagger UI tại `http://127.0.0.1:8001/docs`). Nhấn `Ctrl+C` để tắt cả hai.
- **Cách 2 (Chạy riêng từng Terminal):**
  - Terminal 1 (Backend):
    ```powershell
    cd backend
    ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
    ```
  - Terminal 2 (Frontend):
    ```powershell
    cd frontend
    npm run dev
    ```

### Bước 5: Chạy kiểm thử (Tests)
- **Kiểm tra Backend (`pytest`):**
  ```powershell
  cd backend
  ..\.venv\Scripts\python.exe -m pytest
  ```
- **Kiểm tra Build Frontend (TypeScript + Vite):**
  ```powershell
  cd frontend
  npm run build
  ```

---

## 3. Lưu ý các nhánh Git hiện tại
- `main`: Chứa Backend FastAPI (JWT Auth, CORS, Nutrition Engine) + Frontend React (9 màn hình Nutrition Recommendation) + `PROGRESS_OVERVIEW.md`.
- `feature/ai-consultation`: Chứa toàn bộ phân hệ AI/RAG (`rag_chain.py`, `retriever.py`, `safety.py`, `nutrition_rag.py`), Knowledge Base `K001`–`K029`, Food DB 35 món, benchmark 30 hồ sơ giả lập và 29 scientific agent skills (`.agents/skills/`).
