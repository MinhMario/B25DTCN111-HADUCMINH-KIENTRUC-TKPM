# Thiết kế API – Hệ thống điểm danh sự kiện bằng QR (Nhóm 4) – bản 2.2

Đi kèm `qr_attendance_system_v2.sql`, `models.py`, `qr_token.py`. Gợi ý công nghệ: **FastAPI + SQLAlchemy + MySQL**.

**Thay đổi bản 2.2:** gắn đủ nhãn mã quy định / biểu mẫu của báo cáo · thêm upload banner (OG_BM01), bộ lọc cho `/organizer/events`, xóa sự kiện nháp, xuất danh sách đăng ký, xem chi tiết đăng ký / tài khoản · bảng thông báo email (NOTI_BM01) · **Phụ lục A: bảng mã lỗi** · **Phụ lục B: ví dụ request/response**.
**Bản 2.1:** QR ký HMAC · khóa tài khoản có hiệu lực ngay · hạn QR lấy từ `Events.end_time` · hoàn tác điểm danh · quy tắc hủy / sửa sự kiện / import / đồng bộ offline · giới hạn tần suất.

> **Về nhãn mã:** nhãn `AD_QĐxx`... trong file này theo **định nghĩa ở Phần 2 của báo cáo** (ví dụ AD_QĐ01 = tạo tài khoản, AD_QĐ02 = khóa/mở khóa). Bảng công việc ở Phần 3 của báo cáo đang gán số lệch đi một chút (AD_QĐ01 = khóa/mở khóa; AT_QĐ01 / AT_QĐ02 cũng lệch), nhóm nên sửa cho thống nhất trong báo cáo.

## 0. Quy ước chung

| Mục | Quy ước |
|---|---|
| Base URL | `/api/v1` |
| Xác thực | `Authorization: Bearer <JWT>`, hết hạn sau 60 phút. JWT **chỉ chứa `sub` (user_id)** |
| Kiểm tra mỗi request | Backend đọc lại `Users` trong DB: `status = Locked` → `401`; vai trò lấy từ DB, không lấy từ token. Nhờ vậy khóa tài khoản / đổi vai trò có hiệu lực ngay (AD_QĐ02, 03) |
| Đăng xuất | Client xóa token |
| Định dạng | JSON, giờ `YYYY-MM-DDTHH:MM:SS` (giờ Việt Nam) |
| Phân trang | `?page=1&page_size=20` → `{ "items": [...], "total": 135, "page": 1, "page_size": 20 }` |
| Lỗi | `{ "code": "EVENT_FULL", "message": "Sự kiện đã đủ số lượng" }` |

Mã HTTP: `200/201` thành công · `400` dữ liệu sai · `401` chưa đăng nhập / tài khoản bị khóa · `403` sai vai trò hoặc sai phạm vi · `404` không tìm thấy · `409` xung đột trạng thái (trùng, đầy, sai trạng thái) · `429` quá giới hạn tần suất.

Ký hiệu vai trò: **P** = công khai, **AT** Attendee, **OG** Organizer, **ST** Staff, **AD** Admin.

### Giới hạn tần suất (rate limit)

| Endpoint | Giới hạn |
|---|---|
| `POST /auth/login` | 5 lần / phút cho mỗi cặp IP + email |
| `POST /auth/forgot-password`, `/auth/resend-verification` | 3 lần / giờ cho mỗi email |
| `POST /auth/register` | 10 lần / giờ cho mỗi IP |
| `POST /checkin/scan` | 120 lần / phút cho mỗi Staff (chống dò token) |

Dùng thư viện `slowapi` (hoặc Redis nếu sau này chạy nhiều server).

---

## 1. Xác thực & tài khoản (dùng chung)

| Method | Endpoint | Vai trò | Mô tả | Quy định |
|---|---|---|---|---|
| POST | `/auth/register` | P | Attendee tự đăng ký, gửi email xác thực | AT_QĐ01 |
| POST | `/auth/verify-email` | P | Body `{token}`, kích hoạt `is_verified` | |
| POST | `/auth/resend-verification` | P | Gửi lại email xác thực | |
| POST | `/auth/login` | P | Trả `access_token`, `role`, `must_change_password`; từ chối tài khoản Locked hoặc chưa xác thực | AD_QĐ02 |
| POST | `/auth/forgot-password` | P | Gửi token đặt lại qua email (Attendee, Organizer, Staff) | |
| POST | `/auth/reset-password` | P | Body `{token, new_password}` | |
| POST | `/auth/change-password` | Tất cả | Đổi mật khẩu; xóa cờ `must_change_password` | AD_QĐ01 |
| GET | `/users/me` | Tất cả | Xem hồ sơ cá nhân | |
| PUT | `/users/me` | Tất cả | Cập nhật hồ sơ (chỉ của mình) | |

- **Đăng xuất** (có trong công việc của cả 4 vai trò): thực hiện phía client bằng cách xóa token; không có endpoint riêng vì JWT không lưu phía server. Token tự hết hạn sau 60 phút.
- Khi `must_change_password = true`, backend chỉ cho gọi `/auth/change-password` cho tới khi đổi xong.
- Token xác thực email và token đặt lại mật khẩu: **gửi bản gốc qua email, DB chỉ lưu SHA-256**. Hai loại này không cần hiển thị lại nên hash là phù hợp (khác với token QR).

---

## 2. Admin

| Method | Endpoint | Mô tả | Quy định |
|---|---|---|---|
| GET | `/admin/users?role=&status=&q=` | Danh sách, tìm kiếm tài khoản | |
| GET | `/admin/users/{id}` | Xem chi tiết một tài khoản (hồ sơ, vai trò, trạng thái, lần đăng nhập cuối) | AD_QĐ02 |
| POST | `/admin/users` | Tạo Organizer/Staff, sinh mật khẩu tạm, gửi email, đặt `must_change_password` | AD_QĐ01 |
| PATCH | `/admin/users/{id}/status` | Body `{status: Active\|Locked}` – ghi Audit `USER_LOCK` / `USER_UNLOCK` | AD_QĐ02, 05 |
| PATCH | `/admin/users/{id}/role` | Đổi vai trò – ghi Audit `ROLE_CHANGE` | AD_QĐ03, 05 |
| GET | `/admin/settings` | Xem toàn bộ `System_Settings` | AD_QĐ04 |
| PUT | `/admin/settings/{key}` | Sửa giá trị tham số, ghi `updated_by` | AD_QĐ04 |
| GET | `/admin/audit-logs?action=&user_id=&from=&to=` | Giám sát nhật ký | AD_QĐ05 |
| GET | `/admin/events` | Xem mọi sự kiện | |
| POST | `/admin/events/{id}/cancel` | Hủy sự kiện, **bắt buộc `reason`** – ghi Audit `EVENT_CANCEL` | AD_QĐ07 |
| GET | `/admin/reports/overview?from=&to=` | Tổng sự kiện, đăng ký, lượt check-in | AD_QĐ06, AD_BM01 |

Không cho Admin tự khóa hoặc tự hạ quyền chính mình. Đổi vai trò khỏi `Organizer` khi người đó còn sự kiện `Upcoming/Ongoing` → `409`.

---

## 3. Sự kiện

| Method | Endpoint | Vai trò | Mô tả | Quy định |
|---|---|---|---|---|
| GET | `/events?q=&status=&from=&to=` | P / AT | Danh sách công khai (chỉ `Upcoming`, `Ongoing`) | |
| GET | `/events/{id}` | P / AT | Chi tiết, số chỗ còn lại; nếu đã đăng nhập kèm `my_registration` `{registration_id, status}` | |
| GET | `/organizer/events?q=&status=&from=&to=` | OG | Sự kiện của mình (mọi trạng thái); `q` tìm theo tên / địa điểm, `from`/`to` lọc theo `start_time` | |
| POST | `/events` | OG | Tạo sự kiện, mặc định `Draft` | OG_QĐ01, OG_BM01 |
| PUT | `/events/{id}` | OG | Sửa sự kiện (quy tắc bên dưới) | OG_QĐ02, OG_BM01 |
| POST | `/events/{id}/banner` | OG | Tải ảnh banner (`multipart/form-data`, trường `file`); trả `{banner_url}` và gán vào sự kiện | OG_BM01 |
| DELETE | `/events/{id}` | OG | Xóa sự kiện **nháp**: chỉ khi `Draft` và chưa có đăng ký nào | OG_QĐ02 |
| POST | `/events/{id}/publish` | OG | `Draft → Upcoming` | OG_QĐ02 |
| POST | `/events/{id}/cancel` | OG | Hủy, kèm `reason`; đặt `qr_active = 0` cho mọi đăng ký, gửi `Event_Cancelled` | OG_QĐ02, AD_QĐ05 |
| GET | `/organizer/staff-candidates?q=` | OG | Tài khoản Staff để chọn phân công | |
| GET | `/events/{id}/staff` | OG | Staff của sự kiện | |
| POST | `/events/{id}/staff` | OG | Body `{staff_id}`; không phân công cho sự kiện Cancelled | OG_QĐ04 |
| DELETE | `/events/{id}/staff/{staff_id}` | OG | Gỡ phân công | OG_QĐ04 |
| GET | `/staff/events` | ST | Sự kiện được phân công | |

**Quy tắc `PUT /events/{id}`:**
- Không sửa khi `Completed` hoặc `Cancelled` (`409`).
- Không đặt `max_attendees` nhỏ hơn số đăng ký đang chiếm chỗ (`Pending + Registered + Checked_in`) → `409 CAPACITY_BELOW_REGISTERED`.
- Tăng `max_attendees` (hoặc bỏ giới hạn) → tự đẩy người từ danh sách chờ vào (xem 4.3).
- Đổi giờ, địa điểm hoặc tên khi đã có người đăng ký → gửi `Event_Updated`. Hạn QR lấy từ `end_time` lúc quét nên không phải cập nhật từng vé.

**Quy tắc banner:** chỉ nhận `jpg/png/webp`, tối đa 2 MB; kiểm tra nội dung thật của file (không chỉ đuôi file); lưu với tên ngẫu nhiên; không cho tải khi sự kiện `Completed`/`Cancelled`. Cũng cho phép nhập thẳng `banner_url` bên ngoài khi tạo/sửa sự kiện.

**Quy tắc xóa nháp:** `409 EVENT_NOT_DRAFT` nếu không phải `Draft`; `409 EVENT_HAS_REGISTRATIONS` nếu đã có đăng ký (khi đó dùng hủy sự kiện). Ghi Audit `EVENT_DELETE`.

`Upcoming → Ongoing → Completed` **không có API**: job nền tự chuyển (OG_QĐ02).

---

## 4. Đăng ký tham dự & QR

| Method | Endpoint | Vai trò | Mô tả | Quy định |
|---|---|---|---|---|
| POST | `/events/{id}/registrations` | AT | Đăng ký (luồng 4.1) | AT_QĐ01, AT_QĐ02, AT_BM02 |
| GET | `/registrations/{id}` | AT (của mình), OG (sự kiện của mình) | Chi tiết một đăng ký: trạng thái, nguồn, lý do từ chối / hủy, thời gian check-in | AT_QĐ05 |
| GET | `/me/registrations` | AT | Các sự kiện đã đăng ký + trạng thái | AT_QĐ05 |
| POST | `/registrations/{id}/cancel` | AT, OG | Hủy đăng ký (quy tắc 4.4) | AT_QĐ03 |
| GET | `/registrations/{id}/qr` | AT (của mình), OG | Vé điện tử: `{event, attendee, qr_token}`; thêm `?format=png` để lấy ảnh QR. Server tính lại token từ `qr_version` | AT_QĐ04, AT_BM01 |
| GET | `/events/{id}/registrations?status=&q=` | OG | Danh sách đăng ký đầy đủ | OG_QĐ03, OG_BM02 |
| GET | `/events/{id}/registrations/export?format=xlsx&status=` | OG | Xuất danh sách đăng ký (cột: họ tên, email, mã SV, trạng thái, nguồn, thời gian đăng ký) | OG_BM02 |
| POST | `/registrations/{id}/approve` | OG | `Pending → Registered`, cấp QR, gửi email | OG_QĐ03, 05 |
| POST | `/registrations/{id}/reject` | OG | Body `{reason}` | OG_QĐ03 |
| POST | `/registrations/{id}/qr/regenerate` | OG | Tăng `qr_version` (QR cũ hết hiệu lực), gửi QR mới qua email | OG_QĐ05 |
| POST | `/registrations/{id}/qr/resend` | OG | Gửi lại **cùng** QR hiện tại qua email | OG_QĐ05 |
| POST | `/events/{id}/registrations/import` | OG | Import `.xlsx/.csv` (luồng 4.5) | Phi chức năng #3 |
| POST | `/events/{id}/registrations/walk-in` | OG | Đăng ký tại chỗ `{full_name, email}`, `source = Walk_in` *(giai đoạn sau)* | |

### 4.1 Luồng `POST /events/{id}/registrations`

Trong **một transaction**, khóa dòng sự kiện (`SELECT ... FOR UPDATE`) để hai người đăng ký cùng lúc không vượt giới hạn:

1. Tài khoản `is_verified = true`; sự kiện `Upcoming`/`Ongoing`, chưa quá `registration_deadline`.
2. Chưa có dòng `Registered/Pending/Waitlisted/Checked_in` cho cặp (event, attendee). Nếu có dòng `Cancelled/Rejected` thì **dùng lại dòng đó**.
3. Đếm số `Registered + Checked_in + Pending`:
   - còn chỗ, `require_approval = false` → `Registered`, cấp QR
   - còn chỗ, `require_approval = true` → `Pending`
   - hết chỗ → `Waitlisted`
4. Tạo thông báo email tương ứng.

### 4.2 QR ký HMAC (`qr_token.py`)

- Token: `QR1.<registration_id>.<chữ ký>`, trong đó chữ ký = `HMAC-SHA256(SECRET_KEY, "<registration_id>:<qr_version>")` cắt 32 ký tự.
- **DB không lưu token**, chỉ lưu `qr_version` và `qr_active`. Vì vậy server luôn tính lại được token để hiển thị (`GET .../qr`) và gửi lại email (`/qr/resend`).
- **Cấp QR:** đặt `qr_active = 1` (khi `Registered`). **Cấp lại:** `qr_version += 1`, `qr_active = 1`; QR cũ có chữ ký sai nên bị từ chối.
- **Thu hồi** (hủy, từ chối, sự kiện bị hủy): đặt `qr_active = 0` **trong cùng câu UPDATE** đổi `status` (DB có ràng buộc `chk_reg_qr_only_valid`). Nên tăng luôn `qr_version`.
- Không đưa họ tên, email vào QR. `SECRET_KEY` đặt trong biến môi trường, không commit lên Git.
- **Hạn QR** không lưu trong DB: khi quét, so `scanned_at` với `Events.end_time + QR_VALID_MINUTES_AFTER_END`. Sửa giờ sự kiện thì hạn tự đúng.

### 4.3 Danh sách chờ (waitlist)

Chạy trong cùng transaction với thao tác làm trống chỗ: khi có người hủy, khi Organizer từ chối / hủy, hoặc khi tăng `max_attendees`. Lấy người `Waitlisted` có `registration_time` sớm nhất: chuyển thành `Registered` (cấp QR) hoặc `Pending` nếu cần duyệt, rồi gửi `Waitlist_Promoted`. Lặp lại đến khi hết chỗ hoặc hết người chờ.

### 4.4 Quy tắc hủy đăng ký

| Trạng thái hiện tại | Attendee tự hủy | Organizer hủy |
|---|---|---|
| `Pending`, `Waitlisted` | Được, bất kỳ lúc nào | Được |
| `Registered` | Chỉ khi còn ≥ `CANCEL_HOURS_BEFORE_EVENT` giờ trước `start_time` (AT_QĐ03) | Được, bất kỳ lúc nào |
| `Checked_in` | **Không** | Không (muốn sửa nhầm thì hoàn tác điểm danh, mục 5.4) |
| `Rejected`, `Cancelled` | `409` | `409` |

### 4.5 Import danh sách (Excel/CSV)

- Cột bắt buộc: họ tên, email. Tùy chọn: mã SV.
- Email chưa có tài khoản → tạo Attendee `is_verified = false` với mật khẩu ngẫu nhiên không dùng được, rồi gửi email để người đó tự đặt mật khẩu (tái sử dụng cơ chế đặt lại mật khẩu).
- Đăng ký tạo ra có `source = Import`, vào thẳng `Registered` (Organizer đã chủ động đưa vào nên **bỏ qua bước duyệt**, nhưng vẫn tuân thủ giới hạn chỗ: vượt thì trả về danh sách dòng lỗi `EVENT_FULL`).
- Email xác nhận kèm QR gửi ngay, nên người tham dự **không cần đăng nhập vẫn có vé**.
- Trả về `{created, skipped_existing, errors: [{row, reason}]}`.

### 4.6 Thông báo email (NOTI_BM01)

Mỗi email là một dòng `Notifications` (loại, tiêu đề, nội dung, kênh `Email`, giờ gửi, trạng thái `Sent`/`Failed`). Không lưu token hay mật khẩu tạm trong `content`.

| `type` | Gửi khi nào | Người nhận |
|---|---|---|
| `Account_Verification` | Đăng ký tài khoản; Admin tạo tài khoản (kèm mật khẩu tạm) | Chủ tài khoản |
| `Password_Reset` | Yêu cầu quên mật khẩu | Chủ tài khoản |
| `Registration_Confirm` | Vừa đăng ký (`Registered`, `Pending` hoặc `Waitlisted`) | Attendee |
| `Registration_Approved` / `Registration_Rejected` | Organizer duyệt / từ chối (kèm lý do) | Attendee |
| `QR_Confirmation` | Đăng ký trở thành `Registered`, kèm vé QR | Attendee |
| `QR_Resend` | Organizer gửi lại hoặc cấp lại QR | Attendee |
| `Registration_Cancelled` | Đăng ký bị hủy (tự hủy hoặc Organizer hủy) | Attendee |
| `Waitlist_Promoted` | Được đẩy từ danh sách chờ vào | Attendee |
| `Event_Reminder` | Trước sự kiện `REMINDER_HOURS_BEFORE_EVENT` giờ | Attendee `Registered` |
| `Event_Updated` | Đổi tên, giờ hoặc địa điểm | Attendee `Pending`/`Registered`/`Waitlisted` |
| `Event_Cancelled` | Sự kiện bị hủy | Mọi đăng ký còn hiệu lực |

Gửi lỗi: ghi `Failed`, tăng `retry_count`, job nền thử lại tối đa 3 lần (mục 8).

---

## 5. Điểm danh (Staff)

| Method | Endpoint | Vai trò | Mô tả | Quy định |
|---|---|---|---|---|
| POST | `/checkin/scan` | ST | Quét QR (5.1) | ST_QĐ01, ST_QĐ02 |
| POST | `/checkin/manual` | ST | Điểm danh thủ công (5.2) | ST_QĐ03 |
| POST | `/checkin/sync` | ST | Đồng bộ lượt quét lưu khi mất mạng (5.3) | |
| DELETE | `/checkin/{log_id}` | OG, AD | Hoàn tác điểm danh (5.4) | |
| GET | `/events/{id}/attendees?q=&status=` | ST, OG | Tra cứu người tham dự (5.5) | ST_QĐ03 |
| GET | `/events/{id}/checkins?page=` | ST, OG, AD | Lịch sử điểm danh (ST chỉ xem sự kiện được giao) | |
| GET | `/events/{id}/dashboard` | ST, OG | Dashboard ca trực: tổng đăng ký, đã vào, chưa vào, tỷ lệ, theo từng Staff (view `v_event_attendance_summary`, `v_staff_checkin_stats`) | ST_QĐ04, ST_BM01 |
| GET | `/me/attendance` | AT | Lịch sử tham dự của chính mình | AT_QĐ05 |

### 5.1 `POST /checkin/scan`

Request:
```json
{
  "event_id": 12,
  "qr_token": "QR1.4821.q3Zk...",
  "gate": "Cổng A",
  "client_scan_id": "0b6c3f1e-8c4f-4d7a-9d0a-2f2b0f1d6a11"
}
```
Quét trực tuyến dùng **giờ server** làm `scanned_at` (không tin giờ máy khách).

Backend kiểm tra **theo thứ tự** (kiểm tra hợp lệ + chống trùng vé theo **ST_QĐ02**), dừng ở lỗi đầu tiên, và luôn ghi một dòng `Checkin_Attempts`:

| # | Kiểm tra | `code` nếu sai |
|---|---|---|
| 1 | Staff có trong `Event_Staff` của `event_id` | `Staff_Not_Assigned` (HTTP 403) |
| 2 | `client_scan_id` đã xử lý rồi → trả lại kết quả cũ, không ghi thêm | |
| 3 | Tách `registration_id` từ token, tìm theo **khóa chính**, kiểm tra chữ ký bằng `verify_qr_token` với `qr_version` hiện tại | `Invalid_Token` (gồm cả QR cũ đã bị cấp lại) |
| 4 | Registration thuộc đúng `event_id` | `Wrong_Event` |
| 5 | `status = Checked_in` → `Duplicate`; không phải `Registered` hoặc `qr_active = 0` → `Not_Valid_Registration` | `Duplicate` / `Not_Valid_Registration` |
| 6 | `scanned_at` chưa quá `end_time + QR_VALID_MINUTES_AFTER_END` | `Token_Expired` |
| 7 | Sự kiện không phải `Draft/Cancelled`, và `scanned_at ≥ start_time − CHECKIN_OPEN_MINUTES_BEFORE` | `Event_Not_Open` |

Kiểm tra 6 và 7 dùng **thời gian trong dữ liệu sự kiện**, không phụ thuộc trạng thái `Ongoing` do job nền cập nhật (có thể chậm tới 1 phút).

Nếu đạt hết, trong một transaction: `INSERT Checkin_Logs` (`is_late = scanned_at > start_time + LATE_AFTER_MINUTES`) và `UPDATE Registrations SET status = 'Checked_in'`. Nếu `INSERT` vướng UNIQUE (hai Staff quét cùng lúc) thì trả `Duplicate`.

Quét xong vẫn trả **HTTP 200** để giao diện hiển thị màu xanh/đỏ; thông tin người tham dự chỉ trả khi `Success` hoặc `Duplicate`:
```json
{ "valid": true,  "code": "Success",   "message": "Check-in thành công",
  "attendee": {"full_name": "Nguyễn Văn A", "email": "a@x.com"}, "is_late": false }
{ "valid": false, "code": "Duplicate", "message": "Đã điểm danh lúc 08:41 tại Cổng B" }
```
Mục tiêu hiệu năng: dưới **3 giây** (tra theo khóa chính nên nhanh).

### 5.2 `POST /checkin/manual`

Body `{event_id, registration_id, note}`. `note` bắt buộc (ví dụ "Camera lỗi"). Cùng các kiểm tra 1, 4, 5 (mục `Registered`), 6, 7; `method = Manual`; không cần chữ ký QR.

### 5.3 `POST /checkin/sync` (offline)

- Body `{ "scans": [ {event_id, qr_token, gate, scanned_at, client_scan_id}, ... ] }`, tối đa 200 lượt. Trả mảng kết quả từng lượt theo `client_scan_id`.
- Dùng `scanned_at` do máy Staff ghi (không dùng giờ server) cho kiểm tra 6, 7 và `is_late`.
- Chỉ nhận khi giờ server ≤ `end_time + OFFLINE_SYNC_HOURS_AFTER_END` (mặc định 12 giờ); quá thì mọi lượt trả `Token_Expired` kèm gợi ý "liên hệ Organizer".
- Gửi lại cùng `client_scan_id` an toàn: trả kết quả đã lưu (kiểm tra 2).
- Máy Staff cần **đồng hồ đúng**; backend từ chối `scanned_at` ở tương lai hoặc lệch quá 5 phút so với giờ gửi.

### 5.4 `DELETE /checkin/{log_id}` (hoàn tác)

Body `{reason}` (bắt buộc). Dành cho điểm danh nhầm.
- **Organizer:** chỉ với sự kiện của mình và khi sự kiện đang `Ongoing`. **Admin:** mọi lúc.
- Trong một transaction: xóa dòng `Checkin_Logs`, đặt `Registrations.status = 'Registered'` (QR vẫn dùng được), ghi `Audit_Log` (`CHECKIN_UNDO`, chứa Staff, giờ check-in gốc, lý do).
- Lịch sử vẫn còn trong `Checkin_Attempts` (dòng `Success` ban đầu).

### 5.5 Dữ liệu `GET /events/{id}/attendees`

| Vai trò | Trường trả về |
|---|---|
| Staff | `registration_id`, `full_name`, `email`, `status`, `checkin_time` (**không** có số điện thoại, mã SV) |
| Organizer | Thêm `phone`, `student_code`, `organization`, `source` |

> **Ghi chú vai trò:** theo ma trận phân quyền của báo cáo, Organizer **không** quét QR. Sự kiện nhỏ muốn Organizer tự điểm danh thì cần Admin tạo thêm một tài khoản Staff và phân công. Nếu nhóm muốn cho Organizer quét trên sự kiện của mình, phải sửa ma trận trong báo cáo trước.

---

## 6. Báo cáo

| Method | Endpoint | Vai trò | Mô tả | Quy định |
|---|---|---|---|---|
| GET | `/events/{id}/report` | OG | JSON: tổng đăng ký, check-in, chưa check-in, đi muộn, tỷ lệ, danh sách + giờ check-in | OG_QĐ06, OG_BM03 |
| GET | `/events/{id}/report/export?format=xlsx\|pdf` | OG | Tải file báo cáo | OG_QĐ06 |
| GET | `/admin/reports/overview` | AD | Xem mục 2 | AD_BM01 |

Dashboard ca trực nằm ở mục 5.

---

## 7. Phân quyền theo phạm vi (kiểm tra ở backend)

| Vai trò | Chỉ được thao tác trên |
|---|---|
| Organizer | Sự kiện có `organizer_id = mình` |
| Staff | Sự kiện có dòng trong `Event_Staff` với `staff_id = mình` |
| Attendee | Registration có `attendee_id = mình` |
| Admin | Toàn hệ thống, nhưng can thiệp sự kiện phải có lý do và ghi Audit |

Vi phạm phạm vi → `403`. Các việc DB không tự kiểm tra: `Event_Staff.staff_id` phải có `role = Staff`; `Events.organizer_id` phải có `role = Organizer`.

---

## 8. Job chạy nền

| Job | Chu kỳ | Việc làm |
|---|---|---|
| Chuyển trạng thái sự kiện | 1 phút | `Upcoming → Ongoing` khi tới `start_time`; `Ongoing → Completed` khi quá `end_time` |
| Gửi email | 30 giây | Lấy `Notifications` `Pending` (hoặc `Failed` có `retry_count < 3`) và gửi |
| Nhắc lịch | 1 giờ | Gửi `Event_Reminder` cho `Registered` trước `REMINDER_HOURS_BEFORE_EVENT` giờ |
| Dọn token | Hằng ngày | Xóa token reset / verify hết hạn |
| Dọn log | Hằng ngày | Xóa `Checkin_Attempts`, `Audit_Log` quá `MAX_LOG_RETENTION_DAYS` |

---

## 9. Thứ tự code gợi ý (khớp kế hoạch 8 tuần)

1. Tuần 2 ✅ *(đã có trong khung backend)*: `auth/*`, `users/me`, `admin/users`, `admin/settings`, `admin/audit-logs`, dependency đọc `Users` mỗi request
2. Tuần 3 ✅ *(đã có)*: `events` (tạo, sửa, công bố, hủy, tìm kiếm), `events/{id}/staff`. **Chưa có trong code:** banner, xóa nháp, bộ lọc `q/from/to` của `/organizer/events`, `GET /admin/users/{id}`
3. Tuần 4: `registrations`, `qr_token.py`, email, waitlist
4. Tuần 5: `checkin/scan`, `checkin/manual`, `attendees`, hoàn tác
5. Tuần 6: `dashboard`, `report`, `admin/audit-logs`, `admin/settings`
6. Tuần 7: `checkin/sync`, `registrations/import`, job nền, rate limit

---

## Phụ lục A. Bảng mã lỗi

Mọi lỗi trả dạng `{ "code": "...", "message": "..." }`. Lỗi kiểm tra dữ liệu đầu vào (sai kiểu, thiếu trường) trả `422` theo định dạng mặc định của FastAPI.

**Chung / Xác thực**

| `code` | HTTP | Khi nào |
|---|---|---|
| `NOT_AUTHENTICATED` | 401 | Thiếu hoặc sai token |
| `ACCOUNT_LOCKED` | 401 / 403 | Tài khoản bị khóa (401 khi đang dùng token, 403 khi đăng nhập) |
| `INVALID_CREDENTIALS` | 401 | Sai email hoặc mật khẩu |
| `EMAIL_NOT_VERIFIED` | 403 | Chưa xác thực email |
| `PASSWORD_CHANGE_REQUIRED` | 403 | Đang dùng mật khẩu tạm, phải đổi trước |
| `FORBIDDEN` | 403 | Sai vai trò |
| `EMAIL_EXISTS` | 409 | Email đã có tài khoản |
| `INVALID_OR_EXPIRED_TOKEN` | 400 | Token xác thực / đặt lại mật khẩu sai, hết hạn hoặc đã dùng |
| `WRONG_PASSWORD` | 400 | Mật khẩu hiện tại không đúng khi đổi mật khẩu |
| `RATE_LIMITED` | 429 | Vượt giới hạn tần suất (mục 0) |

**Admin**

| `code` | HTTP | Khi nào |
|---|---|---|
| `USER_NOT_FOUND` | 404 | Không có tài khoản |
| `CANNOT_MODIFY_SELF` | 400 | Admin tự khóa / đổi vai trò chính mình |
| `HAS_ACTIVE_EVENTS` | 409 | Organizer còn sự kiện `Upcoming/Ongoing` |
| `HAS_ACTIVE_ASSIGNMENTS` | 409 | Staff còn được phân công sự kiện `Upcoming/Ongoing` |
| `SETTING_NOT_FOUND` | 404 | Không có tham số này |
| `INVALID_VALUE` | 400 | Giá trị tham số không hợp lệ |

**Sự kiện**

| `code` | HTTP | Khi nào |
|---|---|---|
| `EVENT_NOT_FOUND` | 404 | Không có sự kiện (hoặc là bản nháp của người khác) |
| `NOT_EVENT_OWNER` | 403 | Organizer thao tác sự kiện không phải của mình |
| `EVENT_NOT_EDITABLE` | 409 | Sự kiện `Completed` / `Cancelled` |
| `INVALID_EVENT_TIME` | 400 | `end_time` không sau `start_time`, hoặc hạn đăng ký sau giờ bắt đầu |
| `INVALID_FIELD` | 400 | Trường bắt buộc bị đặt thành rỗng |
| `CAPACITY_BELOW_REGISTERED` | 409 | Sức chứa nhỏ hơn số đăng ký đang chiếm chỗ |
| `EVENT_NOT_DRAFT` | 409 | Công bố / xóa sự kiện không ở trạng thái `Draft` |
| `EVENT_ALREADY_ENDED` | 400 | Công bố sự kiện có `end_time` đã qua |
| `EVENT_HAS_REGISTRATIONS` | 409 | Xóa nháp khi đã có đăng ký |
| `EVENT_NOT_CANCELLABLE` | 409 | Hủy sự kiện đã kết thúc hoặc đã hủy |
| `INVALID_STAFF` | 400 | Tài khoản không phải Staff đang hoạt động |
| `STAFF_ALREADY_ASSIGNED` | 409 | Đã phân công Staff này |
| `ASSIGNMENT_NOT_FOUND` | 404 | Staff chưa được phân công |
| `INVALID_FILE` / `FILE_TOO_LARGE` | 400 / 413 | Banner sai định dạng / quá 2 MB |

**Đăng ký tham dự** *(chưa có trong code)*

| `code` | HTTP | Khi nào |
|---|---|---|
| `REGISTRATION_NOT_FOUND` | 404 | Không có đăng ký (hoặc không thuộc về bạn) |
| `REGISTRATION_CLOSED` | 409 | Sự kiện không còn mở đăng ký (quá hạn, đã `Completed`/`Cancelled`) |
| `ALREADY_REGISTERED` | 409 | Đã có đăng ký còn hiệu lực cho sự kiện này |
| `INVALID_REGISTRATION_STATUS` | 409 | Duyệt / từ chối / hủy khi trạng thái không cho phép |
| `CANCEL_TOO_LATE` | 409 | Attendee hủy khi còn ít hơn `CANCEL_HOURS_BEFORE_EVENT` giờ |
| `CANCEL_NOT_ALLOWED` | 409 | Hủy đăng ký đã `Checked_in` |
| `EVENT_FULL` | 409 | Chỉ dùng cho dòng lỗi của import khi hết chỗ (đăng ký online hết chỗ thì vào `Waitlisted`, không báo lỗi) |

**Điểm danh** *(chưa có trong code)*

Kết quả quét trả `200` với `valid` và `code` ∈ `Success`, `Invalid_Token`, `Token_Expired`, `Wrong_Event`, `Not_Valid_Registration`, `Duplicate`, `Event_Not_Open` (bảng ở mục 5.1). Riêng `Staff_Not_Assigned` trả `403`. Các lỗi khác:

| `code` | HTTP | Khi nào |
|---|---|---|
| `NOTE_REQUIRED` | 400 | Điểm danh thủ công thiếu lý do |
| `CHECKIN_NOT_FOUND` | 404 | Hoàn tác một lượt không tồn tại |
| `UNDO_NOT_ALLOWED` | 409 | Organizer hoàn tác khi sự kiện không còn `Ongoing` |
| `INVALID_SCAN_TIME` | 400 | `scanned_at` ở tương lai hoặc lệch quá 5 phút (đồng bộ offline) |

---

## Phụ lục B. Ví dụ request / response

Tất cả endpoint (trừ `P`) cần header `Authorization: Bearer <token>`.

### B.1 Đăng nhập — `POST /auth/login`
```json
// request
{ "email": "organizer@example.com", "password": "MatKhau123" }
// 200
{ "access_token": "eyJhbGciOi...", "token_type": "bearer",
  "role": "Organizer", "must_change_password": false }
// 401
{ "code": "INVALID_CREDENTIALS", "message": "Email hoặc mật khẩu không đúng" }
```

### B.2 Tạo sự kiện — `POST /events` (OG)
```json
// request
{ "event_name": "Hội thảo AI 2026", "description": "Giới thiệu xu hướng AI",
  "location": "Hội trường A, PTIT", "start_time": "2026-12-20T08:00:00",
  "end_time": "2026-12-20T11:30:00", "registration_deadline": "2026-12-19T17:00:00",
  "max_attendees": 200, "require_approval": true }
// 201
{ "event_id": 12, "event_name": "Hội thảo AI 2026", "status": "Draft",
  "organizer_id": 3, "max_attendees": 200, "remaining_slots": 200,
  "require_approval": true, "banner_url": null, "my_registration": null, "...": "..." }
```

### B.3 Đăng ký tham dự — `POST /events/12/registrations` (AT)
```json
// 201 (sự kiện cần duyệt)
{ "registration_id": 4821, "event_id": 12, "status": "Pending",
  "source": "Online", "qr_active": false, "registration_time": "2026-12-01T09:15:30" }
// 201 (không cần duyệt, còn chỗ)
{ "registration_id": 4822, "event_id": 12, "status": "Registered", "qr_active": true, "...": "..." }
// 201 (hết chỗ)
{ "registration_id": 4823, "event_id": 12, "status": "Waitlisted", "qr_active": false, "...": "..." }
// 409
{ "code": "ALREADY_REGISTERED", "message": "Bạn đã đăng ký sự kiện này" }
```

### B.4 Vé điện tử — `GET /registrations/4822/qr` (AT)
```json
{ "registration_id": 4822,
  "event": { "event_id": 12, "event_name": "Hội thảo AI 2026",
             "start_time": "2026-12-20T08:00:00", "location": "Hội trường A, PTIT" },
  "attendee": { "full_name": "Nguyễn Văn A" },
  "qr_token": "QR1.4822.q3ZkT7...kP9s" }
```
Thêm `?format=png` để nhận ảnh QR (`Content-Type: image/png`).

### B.5 Từ chối đăng ký — `POST /registrations/4821/reject` (OG)
```json
// request
{ "reason": "Không thuộc đối tượng tham dự" }
// 200
{ "registration_id": 4821, "status": "Rejected", "qr_active": false,
  "rejection_reason": "Không thuộc đối tượng tham dự" }
```

### B.6 Import danh sách — `POST /events/12/registrations/import` (OG)
`multipart/form-data`, trường `file` là `.xlsx` / `.csv`.
```json
// 200
{ "created": 48, "skipped_existing": 3,
  "errors": [ { "row": 7, "reason": "Email không hợp lệ" },
              { "row": 52, "reason": "EVENT_FULL" } ] }
```

### B.7 Điểm danh thủ công — `POST /checkin/manual` (ST)
```json
// request
{ "event_id": 12, "registration_id": 4822, "note": "Camera điện thoại bị lỗi" }
// 200
{ "valid": true, "code": "Success", "message": "Check-in thành công",
  "attendee": { "full_name": "Nguyễn Văn A", "email": "a@example.com" }, "is_late": false }
```

### B.8 Đồng bộ offline — `POST /checkin/sync` (ST)
```json
// request
{ "scans": [
  { "event_id": 12, "qr_token": "QR1.4822.q3Zk...", "gate": "Cổng A",
    "scanned_at": "2026-12-20T08:05:12", "client_scan_id": "0b6c3f1e-8c4f-4d7a-9d0a-2f2b0f1d6a11" },
  { "event_id": 12, "qr_token": "QR1.4999.xxxx...", "gate": "Cổng A",
    "scanned_at": "2026-12-20T08:05:40", "client_scan_id": "7a1d9c52-3b0e-4f6a-8a77-5e9d1c2b3f04" } ] }
// 200
{ "results": [
  { "client_scan_id": "0b6c3f1e-8c4f-4d7a-9d0a-2f2b0f1d6a11", "valid": true, "code": "Success", "is_late": false },
  { "client_scan_id": "7a1d9c52-3b0e-4f6a-8a77-5e9d1c2b3f04", "valid": false, "code": "Invalid_Token" } ] }
```

### B.9 Dashboard ca trực — `GET /events/12/dashboard` (ST, OG)
```json
{ "event": { "event_id": 12, "event_name": "Hội thảo AI 2026", "status": "Ongoing" },
  "summary": { "total_registered": 180, "total_checked_in": 132, "total_not_checked_in": 48,
               "total_pending": 5, "total_waitlisted": 12, "attendance_rate": 73.33 },
  "by_staff": [ { "staff_id": 7, "full_name": "Staff Một", "total_checkins": 80,
                  "qr_checkins": 78, "manual_checkins": 2, "late_checkins": 9 } ],
  "recent_checkins": [ { "full_name": "Nguyễn Văn A", "checkin_time": "2026-12-20T08:05:12",
                         "method": "QR_scan", "gate": "Cổng A", "is_late": false } ] }
```

### B.10 Hoàn tác điểm danh — `DELETE /checkin/{log_id}` (OG, AD)
```json
// request body
{ "reason": "Staff bấm nhầm người" }
// 200
{ "registration_id": 4822, "status": "Registered", "message": "Đã hoàn tác điểm danh" }
```
