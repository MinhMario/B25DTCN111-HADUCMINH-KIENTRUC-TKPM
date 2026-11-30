# Hướng Dẫn Chạy Dự Án – Hệ Thống Điểm Danh Sự Kiện Bằng QR

Tài liệu hướng dẫn cài đặt và khởi chạy trọn bộ **Backend (FastAPI + SQLite 3)** và **Frontend (HTML/CSS/JS + Axios)** trong thư mục `PTTKPM-QR-CANHAN`. Các lệnh bên dưới dùng được trên mọi máy (Windows / Linux / macOS), không phụ thuộc đường dẫn riêng của ai.

---

## 1. Yêu cầu môi trường

- **Python 3.10 trở lên** (đã kiểm tra chạy tốt trên Python 3.12).
- **Không cần cài MySQL**: hệ thống mặc định dùng **SQLite 3**. File `backend/qr_event.db` và dữ liệu mẫu được tạo tự động ở lần khởi động đầu tiên.
- Trình duyệt hiện đại (Chrome / Edge / Firefox).
- **Cần có Internet** khi mở giao diện, vì frontend tải `axios` (jsdelivr) và `html5-qrcode` (unpkg) từ CDN. Không có mạng thì web và chức năng quét QR bằng camera sẽ không hoạt động.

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

## 3. Cài đặt và chạy nhanh

Mở terminal tại thư mục gốc của repo, rồi:

**Windows (PowerShell)**
```powershell
cd PTTKPM-QR-CANHAN\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python -m uvicorn app.main:app --reload --port 8000
```

**Linux / macOS**
```bash
cd PTTKPM-QR-CANHAN/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m uvicorn app.main:app --reload --port 8000
```

Khi terminal hiện `Uvicorn running on http://127.0.0.1:8000` là server đã sẵn sàng.

> **Bắt buộc tạo file `.env`.** File `.env` bị `.gitignore` chặn nên **không có sẵn** khi clone từ GitHub, phải copy từ `.env.example`.
> Nếu thiếu `.env`, server vẫn chạy nhưng sinh khóa JWT/QR **ngẫu nhiên mỗi lần khởi động**, khiến mọi token đăng nhập và **vé QR đã phát hành mất hiệu lực sau khi restart**.
> Trước khi dùng thật, hãy đổi `JWT_SECRET_KEY` và `QR_SECRET_KEY` trong `.env` thành hai chuỗi ngẫu nhiên khác nhau, dài từ 32 ký tự. Tạo nhanh bằng:
> ```bash
> python -c "import secrets; print(secrets.token_hex(32))"
> ```

Nếu cần bản thư viện đúng phiên bản đã kiểm thử, dùng `pip install -r requirements-lock.txt` thay cho `requirements.txt`.

---

## 4. Truy cập Web & Tài liệu API

Sau khi Backend đang chạy tại cổng `8000`, mở trình duyệt vào:

| Thành phần | Địa chỉ truy cập |
|---|---|
| **Giao diện Web (Frontend)** | http://127.0.0.1:8000/web/ |
| **Swagger UI (Thử API trực tiếp)** | http://127.0.0.1:8000/docs |
| **Kiểm tra sức khỏe API + SQLite** | http://127.0.0.1:8000/api/v1/health |

*Ngoài ra có thể mở `frontend/index.html` bằng extension **Live Server** của VS Code (`http://127.0.0.1:5500/index.html`). Backend đã bật sẵn CORS cho cổng `5500`.*

---

## 5. Tài khoản mẫu để đăng nhập thử

Khi khởi động lần đầu, hệ thống tự nạp 4 tài khoản mẫu (trang Đăng nhập `http://127.0.0.1:8000/web/pages/login.html` có sẵn nút điền nhanh):

| Vai trò | Email | Mật khẩu | Chức năng chính |
|---|---|---|---|
| **Admin** | `admin@qrevent.vn` | `QrEvent@2026` | Quản lý người dùng, phân quyền, tham số hệ thống, Audit Log, báo cáo tổng quan |
| **Organizer** | `organizer@qrevent.vn` | `QrEvent@2026` | Tạo/công bố sự kiện, upload banner, duyệt ĐK, Import CSV/XLSX, Walk-in, phân công Staff, báo cáo XLSX/PDF |
| **Staff** | `staff@qrevent.vn` | `QrEvent@2026` | Quét QR bằng camera/ảnh/mã token, hàng đợi Offline + đồng bộ, điểm danh thủ công, dashboard ca trực |
| **Attendee** | `attendee@qrevent.vn` | `QrEvent@2026` | Tìm kiếm & đăng ký sự kiện, nhận vé QR (JSON/PNG), hủy đăng ký, xem lịch sử tham dự |

Nạp lại dữ liệu mẫu thủ công (khi cần):
```bash
cd PTTKPM-QR-CANHAN/backend
python seed.py
```

---

## 6. Chạy Worker nền & Gửi Email (tùy chọn)

Worker nền xử lý chuyển trạng thái sự kiện (`Upcoming -> Ongoing -> Completed`), gửi email nhắc lịch, dọn token/log cũ và gửi hàng đợi email SMTP. Mở **một cửa sổ terminal thứ 2** (đã kích hoạt venv như bước 3):
```bash
cd PTTKPM-QR-CANHAN/backend
python -m app.worker
```
- Mặc định `SMTP_HOST` để trống nên email chỉ được giả lập an toàn trên local.
- Để gửi email thật (vd: Gmail App Password), điền `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER`, `SMTP_PASSWORD` vào `backend/.env` rồi khởi động lại server và worker.

---

## 7. Chạy kiểm thử tự động (Pytest)

```bash
cd PTTKPM-QR-CANHAN/backend
python -m pytest -v
```
Bộ test chạy trên file `test_qr_event.db` riêng, không ảnh hưởng dữ liệu chính trong `qr_event.db`. Lần kiểm tra gần nhất: 18/18 test đạt (khoảng 30 giây).

---

## 8. Chạy bằng Docker Compose (tùy chọn)

```bash
cd PTTKPM-QR-CANHAN/backend
docker compose up --build -d
```
Lệnh trên khởi chạy đồng thời container `app` (cổng `8000`) và `worker`, lưu dữ liệu SQLite vào volume `qrevent_sqlite_data`. Có thể đặt `JWT_SECRET_KEY` và `QR_SECRET_KEY` bằng biến môi trường hoặc file `.env` cạnh `docker-compose.yml`; nếu không đặt, compose dùng giá trị mặc định (chỉ phù hợp để thử).

---

## 9. Khắc phục sự cố thường gặp

| Hiện tượng | Nguyên nhân & Cách xử lý |
|---|---|
| `Could not import module "app.main"` | Đứng sai thư mục. Cần `cd` vào đúng `PTTKPM-QR-CANHAN/backend` trước khi chạy `uvicorn`. |
| `ModuleNotFoundError` khi chạy | Chưa kích hoạt venv hoặc chưa `pip install -r requirements.txt`. |
| Cổng `8000` đang bị sử dụng | Đổi cổng: `python -m uvicorn app.main:app --reload --port 8001` (nếu dùng Live Server, cập nhật cổng tương ứng trong `frontend/js/config.js`). |
| Sau khi restart, đăng nhập/vé QR cũ báo không hợp lệ | Chưa có file `.env` nên khóa bí mật bị sinh ngẫu nhiên mỗi lần chạy. Tạo `.env` từ `.env.example` (xem bước 3). |
| Trình duyệt không mở được Camera quét QR | Camera chỉ được cấp trên `http://127.0.0.1`, `http://localhost` hoặc `https://`, và cần Internet để tải thư viện quét. Có thể dùng **chọn file ảnh QR** hoặc **dán mã token** bên dưới khung camera. |
| Sửa `.env` nhưng chưa thấy tác dụng | Tắt Uvicorn (`Ctrl + C`) và chạy lại. |
| Server báo chạy nhưng API lỗi liên quan DB | Xem log ở terminal: lỗi khởi tạo cơ sở dữ liệu giờ được ghi lại. Có thể xóa `backend/qr_event.db*` để tạo lại từ đầu (mất dữ liệu cũ). |
