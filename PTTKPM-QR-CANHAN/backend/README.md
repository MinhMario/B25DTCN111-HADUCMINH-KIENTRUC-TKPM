# QR Event Attendance System – Backend (FastAPI + SQLAlchemy 2.0 + SQLite 3)

Backend chính thức theo đặc tả **`API_QR_Event.md` (bản 2.2)** và lộ trình **`PLAN_BACKEND.md`** cho **Nhóm 4**, sử dụng **SQLite 3** (`qr_event.db` tự động tạo và nạp dữ liệu mẫu ngay lần chạy đầu tiên, không cần cài đặt máy chủ CSDL ngoài).

## 1. Cấu trúc thư mục

```text
backend/
├── app/
│   ├── main.py              # Khởi chạy FastAPI, CORS, /uploads, /api/v1/*
│   ├── config.py            # Đọc cấu hình từ .env
│   ├── db.py                # Engine SQLite (WAL) + SessionLocal + get_db()
│   ├── models.py            # SQLAlchemy 2.0 ORM khớp 100% schema.sql
│   ├── qr_token.py          # Sinh & xác thực vé QR ký HMAC-SHA256 (không lưu token vào DB)
│   ├── security.py          # Bcrypt, JWT (chỉ chứa sub=user_id), SHA-256 token
│   ├── deps.py              # Đọc lại Users từ DB mỗi request, require_roles(...)
│   ├── errors.py            # AppError -> { "code": "...", "message": "..." }
│   ├── rate_limit.py        # Giới hạn tần suất bằng slowapi
│   ├── time_utils.py        # now_vn() chuẩn giờ Việt Nam (UTC+7, naive datetime)
│   ├── schemas.py           # Pydantic v2 schemas + Page[T]
│   ├── worker.py            # Tiến trình nền riêng (APScheduler + gửi SMTP)
│   ├── services/            # Toàn bộ logic nghiệp vụ (auth, admin, events, registrations, checkin, reports, jobs, notify)
│   └── routers/             # Thin HTTP routers (/api/v1/*)
├── sql/
│   └── schema.sql           # 11 bảng + 7 chỉ mục + 2 View thống kê
├── tests/                   # Bộ kiểm thử Pytest chạy trên SQLite riêng (test_qr_event.db)
├── seed.py                  # Khởi tạo dữ liệu mẫu để thử trên Swagger UI
├── Dockerfile               # Đóng gói container API & Worker
├── docker-compose.yml       # Khởi chạy API + Worker (SQLite lưu trong volume)
├── .env.example             # Mẫu cấu hình môi trường
└── requirements.txt         # Danh sách thư viện Python
```

## 2. Trạng thái hoàn thành (`PLAN_BACKEND.md`)

| Hạng mục / Bước | Trạng thái | Ghi chú |
|---|---|---|
| Khung nền tảng Auth / Admin / Events | ✅ Đã xong | JWT `sub` đọc lại DB mỗi request, khóa tài khoản có hiệu lực tức thì |
| Bước 1: Banner, xóa nháp, bộ lọc Organizer, chi tiết User Admin | ✅ Đã xong | Kiểm tra magic bytes JPG/PNG/WEBP ≤ 2 MB, phục vụ tĩnh `/uploads` |
| Bước 2: Đăng ký tham dự & Danh sách chờ (`Waitlisted`) | ✅ Đã xong | Khóa dòng `with_for_update()`, tái sử dụng dòng cũ, tự đẩy waitlist |
| Bước 3: Vé điện tử QR (`JSON` / `PNG`, cấp lại, gửi lại) | ✅ Đã xong | Ký HMAC bằng `qr_token.py`, sinh PNG qua `segno` |
| Bước 4: Điểm danh QR (7 bước), Thủ công, Hoàn tác, Tra cứu | ✅ Đã xong | Chống trùng vé đồng thời, ẩn SĐT/Mã SV đối với Staff |
| Bước 5: Dashboard ca trực & Báo cáo Excel/PDF | ✅ Đã xong | Truy vấn trực tiếp `v_event_attendance_summary` & `v_staff_checkin_stats` |
| Bước 6: Đồng bộ Offline (`sync`), Import Excel/CSV & Walk-in | ✅ Đã xong | Idempotent theo `client_scan_id`, kiểm tra lệch giờ & cửa sổ đồng bộ |
| Bước 7: Gửi Email SMTP & Worker nền (`python -m app.worker`) | ✅ Đã xong | `Notifications.content` không lưu bí mật; thử lại tối đa 3 lần |
| Bước 8: Rate limit (`slowapi`) & Phân quyền theo phạm vi | ✅ Đã xong | Đúng giới hạn mục 0 tài liệu API, CORS theo `FRONTEND_URL` |
| Bước 9: Docker, dữ liệu mẫu (`seed.py`) & E2E Test | ✅ Đã xong | Trọn luồng từ tạo sự kiện tới xuất báo cáo |

## 3. Hướng dẫn chạy Local

Xem hướng dẫn đầy đủ (Windows / Linux / macOS) tại `../HUONG_DAN_CHAY.md`. Tóm tắt:

1. **Tạo file `.env`** từ `.env.example` (mặc định `DB_ENGINE=sqlite`, `SQLITE_PATH=qr_event.db`).
2. **Tạo dữ liệu mẫu (tùy chọn – server cũng tự khởi tạo nếu `qr_event.db` chưa có):**
   ```powershell
   cd PTTKPM-QR-CANHAN/backend   # đã tạo venv + pip install -r requirements.txt
   python seed.py
   ```
   Tài khoản mẫu (mật khẩu mặc định `QrEvent@2026`):
   - Admin: `admin@qrevent.vn`
   - Organizer: `organizer@qrevent.vn`
   - Staff: `staff@qrevent.vn`
   - Attendee: `attendee@qrevent.vn`
3. **Chạy API Server:**
   ```powershell
   python -m uvicorn app.main:app --reload --port 8000
   ```
   - Giao diện Web: `http://127.0.0.1:8000/web/`
   - Swagger UI: `http://127.0.0.1:8000/docs`
   - Health check: `http://127.0.0.1:8000/api/v1/health`
4. **Chạy Worker nền (cửa sổ terminal riêng):**
   ```powershell
   python -m app.worker
   ```
5. **Chạy toàn bộ kiểm thử tự động (Pytest trên SQLite thật):**
   ```powershell
   python -m pytest -v
   ```

## 4. Chạy bằng Docker Compose

```bash
docker compose up --build -d
```
