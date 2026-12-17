# Computer Vision — Exercise Monitoring (P9.2)

Phân hệ giám sát tư thế tập luyện cho người mắc đái tháo đường type 2 sử dụng **MediaPipe Pose (33 landmarks)**.

## Kiến trúc triển khai
- **Thời gian thực trên trình duyệt (`frontend/src/utils/poseEngine.ts` + `mediapipePose.ts`):**
  Sử dụng `@mediapipe/tasks-vision` (WASM cục bộ tại `frontend/public/mediapipe/wasm/`) cho cả **Webcam trực tiếp** và **Tải video từ máy tính**, bảo đảm độ trễ thấp và không gửi video cá nhân lên máy chủ.
- **Module xác minh Python (`computer-vision/pose_analyzer.py`):**
  Phản chiếu chính xác công thức góc khớp, bộ lọc `visibility`, máy trạng thái đếm nhịp (`ready -> active -> completed`) và phát hiện lỗi tư thế cho 4 bài tập an toàn:
  1. `mini_squat` — Squat nông (Mini Squat)
  2. `calf_raise` — Nâng gót chân (Calf Raise)
  3. `arm_raise` — Dang & Vươn tay (Arm Raise)
  4. `marching_in_place` — Đi bộ nâng gối tại chỗ (Marching in Place)
- **Lưu trữ & An toàn y khoa (`backend/app/api/v1/exercise.py`):**
  PostgreSQL (`008_exercise_monitoring`: `exercise_types`, `exercise_sessions`, `exercise_feedback`) kết hợp kiểm tra an toàn trước tập và hướng dẫn dừng khẩn cấp theo nguồn ADA 2024 / WHO 2020 / QĐ 5481/QĐ-BYT (`K006–K008`, `K028–K029`).
