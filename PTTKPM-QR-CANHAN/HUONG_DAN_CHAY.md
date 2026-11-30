# Hướng Dẫn Chạy Dự Án – Hệ Thống Điểm Danh Sự Kiện Bằng QR

Tài liệu hướng dẫn cài đặt và khởi chạy trọn bộ **Backend (FastAPI + SQLite 3)** và **Frontend (HTML/CSS/JS + Axios)** trong thư mục `PTTKPM-QR-CANHAN`.

---

## 1. Yêu cầu môi trường

- **Python 3.10 trở lên** (đã có sẵn môi trường ảo `venv` ở thư mục cha `API\venv`).
- **Không cần cài đặt MySQL** (hệ thống mặc định dùng **SQLite 3**; file `backend/qr_event.db` và dữ liệu mẫu sẽ tự động được tạo ngay lần đầu khởi động server).
- Trình duyệt web hiện đại (Chrome / Edge / Firefox).

---

## 2. Cấu trúc thư mục

```text
PTTKPM-QR-CANHAN/
├── backend/            # API FastAPI, SQLite (qr_event.db), Worker nền, Pytest, Docker
├── frontend/           # Giao diện Web (index.html, pages/*.html, css/, js/)
├── HUONG_DAN_CHAY.md   # File hướng dẫn này
├── API_QR_Event (1).md # Đặc tả API bản 2.2
├── PLAN_BACKEND.md     # Kế hoạch xây dựng backend
├── models (1).py       # Tham chiếu ORM models
└── schema (1).sql      # Tham chiếu schema gốc
```

---

## 3. Khởi chạy nhanh trên máy hiện tại (Windows PowerShell)

### Bước 1: Mở terminal tại thư mục `backend`
```powershell
cd "F:\New folder\.vscode\API\PTTKPM-QR-CANHAN\backend"
```

### Bước 2: Kiểm tra file `.env`
File `backend\.env` đã được cấu hình sẵn để chạy ngay với SQLite (`DB_ENGINE=sqlite`, `SQLITE_PATH=qr_event.db`).  
Nếu mang sang máy khác chưa có `.env`, sao chép từ file mẫu:
```powershell
copy .env.example .env
```

### Bước 3: Khởi động Backend (kèm phục vụ Frontend)
```powershell
..\..\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
Khi terminal hiện:
`Uvicorn running on http://127.0.0.1:8000`
là server đã sẵn sàng.

> **Lưu ý nếu chạy trên máy mới (chưa có thư mục `..\..\venv`):**
> ```powershell
> python -m venv .venv
> .venv\Scripts\Activate.ps1
> pip install -r requirements.txt
> python -m uvicorn app.main:app --reload --port 8000
> ```

---

## 4. Truy cập Web & Tài liệu API

Sau khi Backend đang chạy tại cổng `8000`, mở trình duyệt vào:

| Thành phần | Địa chỉ truy cập |
|---|---|
| **Giao diện Web (Frontend)** | http://127.0.0.1:8000/web/ |
| **Swagger UI (Thử API trực tiếp)** | http://127.0.0.1:8000/docs |
| **Kiểm tra sức khỏe API + SQLite** | http://127.0.0.1:8000/api/v1/health |

*Ngoài ra, bạn cũng có thể mở `frontend/index.html` bằng extension **Live Server** trong VS Code (`http://127.0.0.1:5500/index.html`) — Backend đã bật sẵn CORS cho cổng `5500`.*

---

## 5. Tài khoản mẫu để đăng nhập thử

Khi khởi động lần đầu, hệ thống tự động nạp 4 tài khoản mẫu (trên trang Đăng nhập `http://127.0.0.1:8000/web/pages/login.html` có sẵn nút điền nhanh):

| Vai trò | Email | Mật khẩu | Chức năng chính |
|---|---|---|---|
| **Admin** | `admin@qrevent.vn` | `QrEvent@2026` | Quản lý người dùng, phân quyền, tham số hệ thống, Audit Log, báo cáo tổng quan |
| **Organizer** | `organizer@qrevent.vn` | `QrEvent@2026` | Tạo/công bố sự kiện, upload banner, duyệt ĐK, Import CSV/XLSX, Walk-in, phân công Staff, báo cáo XLSX/PDF |
| **Staff** | `staff@qrevent.vn` | `QrEvent@2026` | Quét QR bằng camera/ảnh/mã token, hàng đợi Offline + đồng bộ, điểm danh thủ công, dashboard ca trực |
| **Attendee** | `attendee@qrevent.vn` | `QrEvent@2026` | Tìm kiếm & đăng ký sự kiện, nhận vé QR (JSON/PNG), hủy đăng ký, xem lịch sử tham dự |

Nếu muốn chạy nạp lại dữ liệu mẫu thủ công:
```powershell
cd "F:\New folder\.vscode\API\PTTKPM-QR-CANHAN\backend"
..\..\venv\Scripts\python.exe seed.py
```

---

## 6. Chạy Worker nền & Gửi Email (tùy chọn)

Worker nền xử lý chuyển trạng thái sự kiện (`Upcoming -> Ongoing -> Completed`), gửi email nhắc lịch, dọn token/log cũ và gửi hàng đợi email SMTP. Mở **một cửa sổ PowerShell thứ 2**:
```powershell
cd "F:\New folder\.vscode\API\PTTKPM-QR-CANHAN\backend"
..\..\venv\Scripts\python.exe -m app.worker
```
- Mặc định `SMTP_HOST` để trống nên email chỉ giả lập an toàn trên local.
- Để gửi email thật (vd: Gmail App Password), điền `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER`, `SMTP_PASSWORD` vào `backend\.env` rồi khởi động lại server và worker.

---

## 7. Chạy kiểm thử tự động (Pytest)

```powershell
cd "F:\New folder\.vscode\API\PTTKPM-QR-CANHAN\backend"
..\..\venv\Scripts\python.exe -m pytest -v
```
Bộ test chạy trên file `test_qr_event.db` riêng, không ảnh hưởng dữ liệu chính trong `qr_event.db`.

---

## 8. Chạy bằng Docker Compose (tùy chọn)

```powershell
cd "F:\New folder\.vscode\API\PTTKPM-QR-CANHAN\backend"
docker compose up --build -d
```
Lệnh trên sẽ khởi chạy đồng thời container `app` (cổng `8000`) và `worker`, lưu dữ liệu SQLite vào volume `qrevent_sqlite_data`.

---

## 9. Khắc phục sự cố thường gặp

| Hiện tượng | Nguyên nhân & Cách xử lý |
|---|---|
| `Could not import module "app.main"` | Đứng sai thư mục. Cần `cd` vào đúng `PTTKPM-QR-CANHAN\backend` trước khi chạy `uvicorn`. |
| Cổng `8000` đang bị sử dụng | Đổi cổng chạy: `... -m uvicorn app.main:app --reload --port 8001` (nhớ cập nhật cổng tương ứng nếu dùng Live Server trong `frontend/js/config.js`). |
| Trình duyệt báo lỗi không mở được Camera quét QR | Trình duyệt chỉ cấp quyền Camera trên `http://127.0.0.1`, `http://localhost` hoặc `https://`. Có thể dùng tính năng **chọn file ảnh QR** hoặc **dán mã token** ngay bên dưới khung camera để kiểm tra. |
| Sửa file `.env` nhưng chưa thấy tác dụng | Tắt Uvicorn (`Ctrl + C`) và chạy lại. |
