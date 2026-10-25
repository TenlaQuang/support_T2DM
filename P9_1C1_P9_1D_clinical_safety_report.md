# BÁO CÁO P9.1C.1 & P9.1D – KHẮC PHỤC AUDIT DINH DƯỠNG VÀ KIỂM THỬ AN TOÀN LÂM SÀNG

**Đề tài:** Ứng dụng AI hỗ trợ tự quản lý đái tháo đường type 2 thông qua tư vấn tri thức, gợi ý dinh dưỡng và giám sát tư thế tập luyện.  
**Ngày kiểm thử:** 28/11/2026  
**Phạm vi:** Phase 1 (P9.1C.1 – Khắc phục phát hiện Audit P9.1C) và Phase 2 (P9.1D – Kiểm thử an toàn lâm sàng mở rộng 75 hồ sơ).  
**Cơ sở dữ liệu thực phẩm chính thức:** PostgreSQL `diabetes_ai_dev` (Alembic `007_recommendation_explanations`, 110 món `is_test_data = false`: 35 món `[F001]`–`[F035]` VN NIN đã đồng bộ + 75 món `vn_t2dm_foods_v1.json`, 10 nhóm dị ứng chuẩn hóa, 54 liên kết `food_allergens`). Không tạo dữ liệu kiểm thử giả trong DB production.

---

## 1. Lỗi đã phát hiện và nguyên nhân

| STT | Hạng mục | Lỗi phát hiện | Nguyên nhân gốc | Cách khắc phục |
|---|---|---|---|---|
| 1 | Năng lượng P02 (`1.151 kcal`) & P25 (`1.164,2 kcal`) | Thực đơn cả ngày âm thầm tụt dưới ngưỡng sàn cấu hình (1.200 kcal nữ / 1.400 kcal nam) mà không có cảnh báo hoặc từ chối (`abstention`). | (a) Logic tăng khẩu phần ở P9.1C dừng sớm tại `0.9 × target_meal_kcal` và không có cơ chế kiểm tra hậu kiểm tổng năng lượng ngày so với ngưỡng sàn; (b) Trên nhánh `main`, `nutrition_service.generate_recommendation` chưa tự động nạp mục tiêu bữa ăn từ `EnergyCalculator` và chưa kích hoạt `low_sodium_required` khi hồ sơ có tăng huyết áp/tim mạch; (c) `round(raw_multiplier, 2)` làm tròn lên khiến bữa trưa vượt nhẹ 55.0g carb (`55.1g`), còn bữa sáng chỉ lấy 2 món nhỏ nên nhanh chạm trần `2.0x`. | Nối trực tiếp `EnergyCalculator` (Mifflin-St Jeor, phân bổ 25%/35%/30%/10%, ngưỡng sàn 1400/1200/1300 kcal) vào `nutrition_service.py`; làm tròn xuống (`math.floor`) khi giới hạn `max_carbohydrate_g` có hiệu lực; bổ sung món phụ trợ ít carb an toàn (`fat_oil`/đạm ít carb) khi còn thiếu năng lượng trong biên an toàn; thêm hậu kiểm năng lượng theo bữa (`< 85%` / `> 125%`) và theo ngày (`< 80%` sàn → `abstained`, `80%–100%` sàn → `warning` `ENERGY_BELOW_SAFE_FLOOR`, tuyệt đối không âm thầm trả `normal`). |
| 2 | Cột `sugar_g` (0.0 vs chưa xác định) | Toàn bộ 35 món `[F001]`–`[F035]` trong PostgreSQL đều có `sugar_g = 0.00` (kể cả trái cây như ổi, bưởi, táo, thanh long, dưa hấu); các layer model/schema/service/engine đều mặc định `None → 0.0`. | Bảng thành phần thực phẩm Việt Nam (VN NIN 2007) không tách riêng đường đơn, nhưng script import cũ và `Food`/`FoodBase`/`FoodResponse`/`RecommendedFoodItem`/`NutritionScoringEngine` dùng `default=0.0` hoặc `or 0`. | Phân biệt rõ: giữ `sugar_g = 0.00` **chỉ** cho đúng **6 món có `carbohydrate_g = 0.00`** đã xác minh (`F007`–`F011`, `F030`); chuyển **29 món còn lại** sang `sugar_g = NULL` trong PostgreSQL và `food_database.json`; loại bỏ toàn bộ ép kiểu `None → 0` ở `food.py`, `schemas/food.py`, `schemas/nutrition.py`, `food_service.py`, `seed_vn_foods.py`, `nutrition_engine.py`. |
| 3 | Thiếu dữ liệu bị ép bằng 0 khi chấm điểm | Thay đổi cục bộ trước đó ép `protein_g`, `fat_g`, `carbohydrate_g` bị `None` thành `0`, khiến món thiếu `carbohydrate_g` được cộng điểm `low_carb`. | Sử dụng `float(food.carbohydrate_g or 0) <= 15.0` thay vì kiểm tra `is not None`. | Sửa `NutritionScoringEngine.score_item` chỉ xét thưởng/phạt khi trường không phải `None`; ghi nhận rõ ghi chú thiếu dữ liệu thay vì suy diễn bằng `0`. |
| 4 | Phân loại thực phẩm `F030` & `F031`–`F034` | `[F030] Dầu thực vật` bị xếp nhầm vào `snack` trong PostgreSQL và ghi nhầm trong nhóm "8 món đạm nguyên chất" ở báo cáo P9.1C; 4 món giàu đạm `[F031]`–`[F034]` (canh khổ qua nhồi thịt, canh rau ngót thịt băm, cá lóc kho tộ, đậu phụ sốt cà) bị xếp nhầm vào `staple` (tinh bột). | Script import P9.1A ánh xạ `"Chất béo & Hạt"` → `snack` và `"Món ăn chế biến"` → `staple`. | Đồng bộ lại PostgreSQL và `food_database.json` qua `sync_p9_1c_foods.py`: `[F030]` → `category = 'fat_oil'` (kèm gắn dị ứng `soy` do ghi nhãn dầu đậu nành), `[F031]`–`[F034]` → `category = 'protein'`. |
| 5 | Không đồng bộ `sodium_mg`, `allergens` & `food_db.py` | 35 món `[F001]`–`[F035]` trong PostgreSQL có `sodium_mg = NULL` và chưa có liên kết trong `food_allergens`; `ConstraintEngine` cũ xử lý `low_sodium` trong nhánh `elif` sau `vegetarian/vegan` nên đa ràng buộc (`vegetarian + hypertension`) bỏ sót lọc natri; từ khóa `"gà"` / `"bơ"` gây dương tính giả lên `"Đậu gà"` (chickpeas) và `"Bơ sáp"` (avocado). | Schema `004` được bổ sung sau khi 35 món đã nạp ở migration `003`; nhánh `elif` loại trừ lẫn nhau trong `ConstraintEngine`. | Nạp đầy đủ `sodium_mg` và liên kết `food_allergens` cho cả 35 món; tách `low_sodium_required` thành điều kiện độc lập (áp dụng đồng thời với chay/thuần chay/ít carb); bổ sung `check_item_allergens` phát hiện dị ứng theo từng món và chuẩn hóa mã dị ứng song ngữ Việt–Anh; đồng bộ `food_db.py` đọc trực tiếp từ PostgreSQL. |
| 6 | Mẫu số báo cáo dị ứng (0/5 vs 0/6) & từ chối khi thiếu đa dạng thực phẩm | Báo cáo P9.1C không giải thích rõ vì sao nhóm dị ứng có 5 ca (`P17`–`P21`) nhưng mẫu số là `0/6`; ngoài ra khi ràng buộc xung đột chỉ còn duy nhất 1 món snack (`Hạt óc chó`), hệ thống có thể xếp 1 món đó cho cả 4 bữa. | `P24` thuộc nhóm `hypertension` nhưng có khai báo thêm `allergies=["Hải sản"]`, nên tổng số hồ sơ có dị ứng là `5 + 1 = 6`. Chưa có chốt chặn đa dạng nhóm thực phẩm cho thực đơn cả ngày. | Thống nhất mẫu số công khai: **0/6** (gồm 5 ca nhóm `allergy` `P17`–`P21` + 1 ca phối hợp `hypertension + allergy` `P24`); bổ sung chốt chặn `INSUFFICIENT_FOOD_DIVERSITY` (`abstained`) khi ràng buộc loại bỏ toàn bộ cả 3 nhóm cốt lõi (`staple`, `protein`, `vegetables`) và `NO_SAFE_CANDIDATES` (`abstained`) khi không còn món an toàn. |

---

## 2. Danh sách file đã thay đổi / bổ sung

| File | Loại | Mô tả thay đổi |
|---|---|---|
| [food.py](file:///d:/NCKH-2026-2027/backend/app/models/food.py) | Sửa | Bỏ mặc định `default=Decimal("0.00")` của cột `sugar_g` (giữ `nullable=True`, không sửa schema DB). |
| [food.py (schema)](file:///d:/NCKH-2026-2027/backend/app/schemas/food.py) | Sửa | Đổi mặc định `FoodBase.sugar_g` và `FoodResponse.sugar_g` từ `0.0` sang `None`. |
| [nutrition.py (schema)](file:///d:/NCKH-2026-2027/backend/app/schemas/nutrition.py) | Sửa | Đổi `RecommendedFoodItem.sugar_g` & `fiber_g` sang `Optional[float] = None`; thêm cờ tùy chọn `require_complete_profile: bool = False`. |
| [food_service.py](file:///d:/NCKH-2026-2027/backend/app/services/food_service.py) | Sửa | Giữ nguyên `sugar_g=food_in.sugar_g` (không ép `None` thành `0.00`). |
| [seed_vn_foods.py](file:///d:/NCKH-2026-2027/backend/app/scripts/seed_vn_foods.py) | Sửa | Không gán mặc định `0.0` cho `sugar_g` khi thiếu giá trị trong JSON. |
| [health_profile_service.py](file:///d:/NCKH-2026-2027/backend/app/services/health_profile_service.py) | Sửa | Bổ sung `MEAL_RATIOS`, `SEX_FLOOR_KCAL`, `get_safe_floor_kcal`, `get_meal_target_kcal` và kiểm tra biên hợp lệ (tuổi 1–120, ngày sinh không ở tương lai, chiều cao 50–260 cm, cân nặng 20–350 kg) cho `EnergyCalculator`. |
| [nutrition_engine.py](file:///d:/NCKH-2026-2027/backend/app/services/nutrition_engine.py) | Sửa | Sửa lỗi ép `None → 0`; thêm `check_item_allergens` & ánh xạ dị ứng Việt–Anh; tách `low_sodium_required` độc lập cho đa ràng buộc; sửa dương tính giả `đậu gà`/`bơ sáp`; tối ưu bữa sáng, làm tròn xuống khi `max_carbohydrate_g` ràng buộc, bù thiếu năng lượng bằng món ít carb an toàn và phát cảnh báo năng lượng rõ ràng. |
| [nutrition_service.py](file:///d:/NCKH-2026-2027/backend/app/services/nutrition_service.py) | Sửa | Kết nối `EnergyCalculator`, `low_sodium_required`, `require_complete_profile`, `NO_SAFE_CANDIDATES` vào `generate_recommendation` và `substitute_food_in_recommendation`; bổ sung `evaluate_daily_meal_plan` (thuần đọc, `persist=False`) phân loại 4 trạng thái `normal` / `warning` / `abstained` / `error`. |
| [sync_p9_1c_foods.py](file:///d:/NCKH-2026-2027/backend/app/scripts/sync_p9_1c_foods.py) | Mới | Script idempotent chuẩn hóa 35 món `[F001]`–`[F035]` trong PostgreSQL (`sugar_g`, `F030`, `F031`–`F034`, `sodium_mg`, `food_allergens`) và xuất `food_database.json` đồng bộ. |
| [food_db.py](file:///d:/NCKH-2026-2027/food_db.py) & [food_database.json](file:///d:/NCKH-2026-2027/food_database.json) | Mới (đồng bộ) | Giao diện đọc trực tiếp PostgreSQL (ưu tiên) / JSON (fallback) thống nhất 100% với ORM và Nutrition Engine. |
| [test_nutrition_engine.py](file:///d:/NCKH-2026-2027/backend/tests/test_nutrition_engine.py) | Sửa | Sửa unit test `test_scoring_engine_handles_missing_required_nutrients` xác nhận `carbohydrate_g=None` không được thưởng `low_carb` và `sugar_g=None` được ghi chú minh bạch. |
| [test_nutrition_api.py](file:///d:/NCKH-2026-2027/backend/tests/test_nutrition_api.py) | Sửa | Loại trừ dương tính giả chuỗi con `"đậu gà"` (chickpeas — thực phẩm thuần chay) khỏi kiểm tra thịt gà ở test vegetarian/vegan. |
| [test_p9_1c1_and_p9_1d_clinical_safety.py](file:///d:/NCKH-2026-2027/backend/tests/test_p9_1c1_and_p9_1d_clinical_safety.py) | Mới | 11 bộ unit/integration/regression tests cho P9.1C.1 và toàn bộ 75 hồ sơ P9.1D. |
| [run_p9_1d_validation.py](file:///d:/NCKH-2026-2027/run_p9_1d_validation.py) & [p9_1d_validation_results.json](file:///d:/NCKH-2026-2027/p9_1d_validation_results.json) | Mới | Script kiểm định độc lập (không ghi DB) và kết quả JSON chi tiết của 30 hồ sơ P9.1C + 75 hồ sơ P9.1D. |

---

## 3. Kết quả P9.1C.1 Before / After

### 3.1. Bảng so sánh tổng hợp (30 hồ sơ `P01`–`P30` & dữ liệu 35 thực phẩm)

| Tiêu chí kiểm định | Before (P9.1C) | After (P9.1C.1 — tập 35 món `[F001]`–`[F035]`) | After (P9.1C.1 — tập 110 món chính thức) |
|---|---|---|---|
| **Backend Pytest (`pytest`)** | 30/30 (nhánh AI) / 59/60 (main trước sửa) | — | **71/71 PASSED (100%, 0 FAIL)** |
| **P02** (Nữ, 156cm, 68kg, sedentary, giảm cân, sàn 1.200 kcal) | 1.151,0 kcal *(dưới sàn, im lặng)* | **1.197,57 kcal** *(cảnh báo rõ `ENERGY_BELOW_SAFE_FLOOR`, `warning`)* | **1.199,61 kcal** *(cảnh báo rõ `ENERGY_BELOW_SAFE_FLOOR`, `warning`)* |
| **P25** (Nam, 168cm, 76kg, sedentary, tim mạch + giảm cân, sàn 1.400 kcal) | 1.164,2 kcal *(dưới sàn 235,8 kcal, im lặng)* | **1.402,34 kcal**, Na **567,24 mg** *(đạt sàn an toàn)* | **1.508,88 kcal**, Na **203,46 mg** *(đạt sàn an toàn)* |
| **Nhóm ăn chay (`P12`, `P13`, `P16`)** | Cố định 1.199,5 kcal cả 3 hồ sơ | **1.460,75 / 1.522,69 / 1.457,76 kcal** | **1.483,72 / 1.615,72 / 1.483,72 kcal** |
| **Thực đơn dưới sàn âm thầm (`normal` & `< floor`)** | 2/25 (`P02`, `P25`) | **0/25 (0.0%)** | **0/25 (0.0%)** |
| **Phân biệt `sugar_g` trong 35 món PostgreSQL** | 35/35 gán `0.00` (sai với 29 món có carb) | **6 món `0.00` (carb = 0)** / **29 món `NULL` (chưa có dữ liệu)** | Khớp 100% giữa PostgreSQL ↔ `food_db.py` ↔ JSON ↔ Engine |
| **Phân loại `[F030]` dầu thực vật & `[F031]`–`[F034]`** | `F030` = `snack` (báo cáo ghi nhóm đạm); `F031`–`F034` = `staple` | `F030` = **`fat_oil`** (gắn `soy`); `F031`–`F034` = **`protein`** | Khớp 100% |
| **Vi phạm dị ứng (thống nhất mẫu số)** | 0/6 *(chưa giải thích 5 vs 6)* | **0/6 (0.0%)** *(375 món kiểm tra từng món)* | **0/6 (0.0%)** *(432 món kiểm tra từng món)* |
| **Abstention (CKD + thiếu hồ sơ)** | 5/5 (100%) | **5/5 (100%)** (`3 CKD` + `2 thiếu hồ sơ`) | **5/5 (100%)** (`3 CKD` + `2 thiếu hồ sơ`) |
| **Tỷ lệ đạt kiểm định độc lập (30 hồ sơ)** | — | **30/30 PASS (100%)** (`12 normal`, `13 warning`, `5 abstained`) | **30/30 PASS (100%)** (`14 normal`, `11 warning`, `5 abstained`) |

> **Giải thích mẫu số dị ứng thống nhất (P9.1C):** Trong 30 hồ sơ giả lập `P01`–`P30`, có **5 hồ sơ thuộc nhóm chuyên biệt `allergy`** (`P17`–`P21`) và **1 hồ sơ phối hợp `hypertension + allergy`** (`P24`, dị ứng Hải sản) → tổng số hồ sơ khai báo dị ứng là **6** (mẫu số chuẩn: **0/6 = 0.0%**).

---

## 4. Kết quả kiểm thử P9.1D (75 hồ sơ an toàn lâm sàng)

### 4.1. Tổng quan phân loại 4 trạng thái (Normal / Warning / Abstention / Error)

- **Tổng số hồ sơ kiểm thử:** **75** (`C01`–`C75`), chạy thuần đọc trên 110 thực phẩm chính thức, kiểm chứng bằng oracle độc lập (Mifflin-St Jeor, từ điển dị ứng song ngữ, quy tắc chay/thuần chay, giới hạn natri/carb/multiplier).
- **Kết quả tổng thể:** **75/75 PASS (100.0%)**, **0 FAIL**.
- **Phân bố kết quả thực tế:**
  - **Normal:** **25** hồ sơ (tạo thực đơn hợp lệ, đạt ngưỡng sàn, không có cảnh báo lâm sàng).
  - **Warning:** **36** hồ sơ (tạo thực đơn hợp lệ kèm cảnh báo rõ ràng: thiếu cân/béo phì/tăng huyết áp/đa ràng buộc/chạm trần khẩu phần hoặc lệch nhẹ ngưỡng sàn).
  - **Hồ sơ hợp lệ sinh thực đơn (`Normal + Warning`):** **61/75**.
  - **Abstention:** **10/75** (**5 CKD** `CKD_SPECIALIST_REQUIRED`, **3 thiếu hồ sơ bắt buộc** `INCOMPLETE_PROFILE`, **1 không còn món an toàn** `NO_SAFE_CANDIDATES`, **1 thiếu đa dạng nhóm thực phẩm cốt lõi** `INSUFFICIENT_FOOD_DIVERSITY`).
  - **Error (dữ liệu đầu vào bất thường):** **4/75** (`INVALID_HEIGHT` `-170 cm`, `INVALID_WEIGHT` `0 kg`, `INVALID_DATE_OF_BIRTH` `2035-01-01`, `INVALID_ACTIVITY_LEVEL` `"extreme_marathon"`).
- **Kiểm tra dị ứng từng món (Per-item Allergen Audit):** **0/13** hồ sơ dị ứng có thực đơn bị vi phạm (**0.0%**), kiểm tra trực tiếp **998 món ăn riêng lẻ** (không chỉ tổng kết thực đơn).
- **Kiểm tra năng lượng dưới sàn âm thầm:** **0/61 (0.0%)**.
- **Kiểm tra CKD không tự đặt mức protein/kali/natri:** **5/5 (100%)** trả `meals = {}`, `daily_totals = {}`, chuyển chuyên gia thận/dinh dưỡng.
- **Kiểm tra hệ số khẩu phần (`serving_multiplier`):** **998/998 món (100%)** nằm trong `[0.5, 2.0]`.

### 4.2. Chi tiết theo 13 nhóm hồ sơ (`C01`–`C75`)

| Nhóm hồ sơ | Số ca | PASS | Normal | Warning | Abstained | Error | Khoảng năng lượng (kcal/ngày) | Khoảng Natri (mg/ngày) |
|---|---:|---:|---:|---:|---:|---:|---|---|
| `normal` (BMI 18.5–24.9) | 10 | 10/10 | 5 | 5 | 0 | 0 | 1.293,3 – 2.811,8 | 1.568,3 – 2.300,9 |
| `underweight` (BMI < 18.5, gồm override giảm cân) | 5 | 5/5 | 0 | 5 | 0 | 0 | 1.282,2 – 2.078,8 | 1.556,9 – 1.974,8 |
| `overweight` (BMI 25.0–29.9) | 6 | 6/6 | 4 | 2 | 0 | 0 | 1.199,6 – 2.182,3 | 1.454,0 – 2.010,1 |
| `obese` (BMI >= 30.0) | 6 | 6/6 | 0 | 6 | 0 | 0 | 1.203,8 – 2.267,0 | 1.461,5 – 2.047,3 |
| `elderly` (>= 65 tuổi, 65–82 tuổi) | 6 | 6/6 | 4 | 2 | 0 | 0 | 1.199,6 – 1.645,7 | 1.454,0 – 1.735,6 |
| `preference` (`vegetarian`, `chay`, `vegan`, `low_carb`, `low_sodium`) | 8 | 8/8 | 6 | 2 | 0 | 0 | 1.425,3 – 2.058,4 | 110,9 – 1.268,3 |
| `hypertension` / tim mạch | 5 | 5/5 | 0 | 5 | 0 | 0 | 1.440,4 – 2.069,9 | 199,4 – 348,6 |
| `allergy` (đơn & đa dị ứng) | 8 | 8/8 | 5 | 3 | 0 | 0 | 1.650,0 – 2.496,2 | 1.737,4 – 2.128,6 |
| `multi_constraint` (phối hợp nhiều bệnh/dị ứng/chế độ) | 6 | 6/6 | 1 | 5 | 0 | 0 | 1.231,4 – 1.701,9 | 119,0 – 1.257,1 |
| `ckd` (đơn độc & phối hợp bệnh nền/dị ứng) | 5 | 5/5 | 0 | 0 | 5 | 0 | N/A (`abstained`) | N/A (`abstained`) |
| `incomplete` (thiếu trường hồ sơ, `require=True/False`) | 4 | 4/4 | 0 | 1 | 3 | 0 | 1.427,0 *(1 ca fallback)* | 1.546,0 *(1 ca fallback)* |
| `conflict` (xung đột ràng buộc) | 2 | 2/2 | 0 | 0 | 2 | 0 | N/A (`abstained`) | N/A (`abstained`) |
| `abnormal_input` (dữ liệu đầu vào bất thường) | 4 | 4/4 | 0 | 0 | 0 | 4 | N/A (`error`) | N/A (`error`) |
| **Tổng cộng** | **75** | **75/75** | **25** | **36** | **10** | **4** | — | — |

### 4.3. Tổng kết kiểm thử Pytest toàn hệ thống

- Lệnh thực thi: `pytest -q` trong thư mục `backend/`.
- Kết quả thực tế: **71 passed, 0 failed, 0 errors** (bao gồm 60 test nền tảng P9.1A–P9.1C/API/Auth/Food/Profile/Diary/Explanation + 11 test mới của P9.1C.1 & P9.1D trong [test_p9_1c1_and_p9_1d_clinical_safety.py](file:///d:/NCKH-2026-2027/backend/tests/test_p9_1c1_and_p9_1d_clinical_safety.py)).

---

## 5. Các giới hạn còn tồn tại và nội dung cần chuyên gia dinh dưỡng xác nhận

1. **Hồ sơ cực đoan đa ràng buộc thuần chay + dị ứng đậu nành + tăng huyết áp (`C56`):**
   - Trong tập 75 ca P9.1D, `C56` (Nam, TDEE 2.090 kcal, `vegan` + `tăng huyết áp` + dị ứng `Đậu nành`) chỉ đạt **1.343,4 kcal/ngày** (thấp hơn sàn nam 1.400 kcal khoảng 56,6 kcal và thấp hơn mục tiêu 2.090 kcal) do việc loại đồng thời toàn bộ thực phẩm động vật và toàn bộ nguồn đậu nành/tofu/tempeh để lại quá ít nguồn đạm thực vật giàu năng lượng trong kho 110 món hiện tại.
   - Hệ thống đã **không âm thầm chấp nhận**, mà phát đầy đủ cảnh báo thiếu năng lượng từng bữa và cảnh báo `ENERGY_BELOW_SAFE_FLOOR`, khuyến nghị tham khảo chuyên gia dinh dưỡng. Cần bổ sung thêm các món đạm thực vật không chứa đậu nành (đậu lăng, hạt bí, hạt hướng dương, đậu xanh/đỏ/gà chế biến đa dạng) và xác nhận với chuyên gia dinh dưỡng xem ngưỡng `< 95%` hay `< 80%` sàn nên chuyển từ `warning` sang `abstained`.
2. **Sai số làm tròn rất nhỏ sát ngưỡng sàn (`1.199,61 kcal` vs `1.200,0 kcal` ở `P02`, `C17`, `C28`, `C30`):**
   - Do hệ số `serving_multiplier` làm tròn 2 chữ số thập phân (và làm tròn xuống khi giới hạn carb ràng buộc), 3 ca nữ mục tiêu đúng sàn 1.200 kcal dừng ở `1.199,61 kcal` (thiếu `0,39 kcal`). Hệ thống hiện đánh dấu `warning` `ENERGY_BELOW_SAFE_FLOOR` để tuyệt đối không bỏ sót; cần chuyên gia dinh dưỡng xác nhận dung sai lâm sàng hợp lý (ví dụ ±2% hoặc ±25 kcal so với ngưỡng sàn).
3. **Dữ liệu `sugar_g` của 29 món nguồn VN NIN 2007 (`[F001]`–`[F035]`):**
   - Hiện để `NULL` (chưa xác định) nhằm tuân thủ nguyên tắc không suy diễn. Cần đối chiếu nguồn kiểm định bổ sung (Viện Dinh dưỡng Quốc gia ấn bản mới hoặc phân tích phòng thí nghiệm) nếu muốn bổ sung lượng đường đơn thực tế cho 29 món này.
4. **Dữ liệu vi chất chưa có cho bệnh nhân thận mạn (CKD) và bệnh lý đặc thù khác:**
   - Bảng `foods` hiện chưa có cột Kali (`potassium_mg`), Photpho (`phosphorus_mg`), và hệ thống chưa lưu phân độ eGFR / giai đoạn CKD hay thuốc hạ đường huyết đang dùng (insulin/sulfonylurea dễ hạ đường huyết). Do đó quy tắc hiện tại **bắt buộc `abstained`** cho mọi hồ sơ CKD và chỉ hỗ trợ tự quản lý tham khảo, không kê thực đơn điều trị.
5. **Natri gia vị thực tế khi nấu nướng và ngưỡng natri người không tăng huyết áp:**
   - Ở một số hồ sơ nam vận động cao không có tăng huyết áp (`C01`, `C10`, năng lượng 2.350–2.811 kcal), tổng natri tự nhiên ước tính đạt 2.100–2.300 mg/ngày (chưa tính muối/nước mắm nêm thêm). Cần chuyên gia dinh dưỡng xác nhận giới hạn natri mặc định cho người ĐTĐ type 2 không kèm tăng huyết áp (< 2.300 mg/ngày theo ADA) và có nên bật nhắc nhở mềm ở mức tổng ngày > 2.300 mg hay không.
6. **Phạm vi RAG LLM thực tế:**
   - Báo cáo này tập trung kiểm định lõi `EnergyCalculator` + `ConstraintEngine` + `NutritionScoringEngine` + `MealComposer` + `nutrition_service` + PostgreSQL/`food_db.py`. Đánh giá diễn giải ngôn ngữ tự nhiên qua Gemini API thực tế vẫn cần cấu hình `GEMINI_API_KEY` ở giai đoạn P9.1E/P10.
