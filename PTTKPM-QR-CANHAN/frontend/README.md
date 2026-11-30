# QR Event Attendance System – Frontend (HTML · CSS · JavaScript thuần + Axios)

Giao diện người dùng hoàn chỉnh cho **Hệ thống điểm danh sự kiện bằng mã QR (Nhóm 4)**, bám sát khung dự án chuẩn của lớp (`config.js` · `api.js` · `utils.js` · `layout.js` · `pages/*.html`) và kết nối đầy đủ tới toàn bộ 59 API của Backend v2.2.

## 1. Cấu trúc thư mục

```text
frontend/
├── index.html                  # Khám phá sự kiện công khai (Tìm kiếm, lọc ngày/trạng thái)
├── pages/
│   ├── login.html              # Đăng nhập, Đăng ký, Xác thực Email, Quên/Đặt lại mật khẩu
│   ├── event-detail.html       # Chi tiết sự kiện, Đăng ký/Hủy & Xem Vé điện tử QR trực tiếp
│   ├── my-tickets.html         # (Attendee) Quản lý đăng ký, Tải ảnh QR PNG & Lịch sử điểm danh
│   ├── organizer.html          # (Organizer) Tạo/Sửa sự kiện, Tải Banner, Công bố, Xóa nháp, Hủy
│   ├── organizer-event.html    # (Organizer) Duyệt ĐK, Cấp lại/Gửi lại QR, Import CSV/XLSX, Walk-in, Staff, Undo, Xuất XLSX/PDF
│   ├── staff-checkin.html      # (Staff) Quét Camera QR / Ảnh QR / Token, Chế độ Offline + Sync, Thủ công, Dashboard ca trực
│   ├── admin.html              # (Admin) Tổng quan, Tài khoản & Phân quyền, Giám sát sự kiện, System_Settings, Audit_Log
│   └── profile.html            # (Mọi vai trò) Hồ sơ cá nhân & Đổi mật khẩu (hỗ trợ ép đổi mật khẩu tạm)
├── css/
│   └── style.css               # Hệ thống Design Tokens (WCAG AA, responsive 320px → 1440px)
└── js/
    ├── config.js               # Cấu hình API_BASE_URL (http://127.0.0.1:8000/api/v1)
    ├── api.js                  # Axios client, Bearer JWT, xử lý lỗi {code, message}, upload & blob
    ├── utils.js                # escapeHtml, formatDateTime, statusBadge, modal, toast, phân trang
    ├── layout.js               # Header + Sidebar động theo vai trò + Kiểm tra kết nối API/SQLite
    └── pages/                  # Logic riêng cho từng màn hình
```

## 2. Cách khởi chạy (2 cách)

### Bước 1: Bật Backend FastAPI (bắt buộc)
Xem hướng dẫn đầy đủ ở `../HUONG_DAN_CHAY.md`. Tóm tắt (đã tạo venv, cài thư viện và có `.env`):
```bash
cd PTTKPM-QR-CANHAN/backend
python -m uvicorn app.main:app --reload --port 8000
```

### Bước 2: Mở Frontend
- **Cách 1 (Không cần cài thêm tiện ích):** mở trực tiếp trên trình duyệt tại `http://127.0.0.1:8000/web/`
- **Cách 2 (Dùng VS Code Live Server):** chuột phải vào `frontend/index.html` → **Open with Live Server** (`http://127.0.0.1:5500/index.html`). Backend đã bật sẵn CORS cho cả `127.0.0.1:5500` và `localhost:5500`.

> Frontend tải `axios` và `html5-qrcode` từ CDN nên máy cần có Internet.

## 3. Tài khoản mẫu để đăng nhập thử ngay

Trên trang Đăng nhập (`pages/login.html`) có sẵn các nút điền nhanh tài khoản mẫu (mật khẩu chung `QrEvent@2026`):
- **Admin:** `admin@qrevent.vn`
- **Organizer:** `organizer@qrevent.vn`
- **Staff:** `staff@qrevent.vn`
- **Attendee:** `attendee@qrevent.vn`
