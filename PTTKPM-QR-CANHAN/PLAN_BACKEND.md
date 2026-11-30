# Kế hoạch xây dựng backend – QR Event Attendance (dành cho AI lập trình)

Mục tiêu: hoàn thiện backend FastAPI theo `API_QR_Event.md` (bản 2.2). Làm **lần lượt từng bước**; xong và kiểm tra đạt một bước mới sang bước sau.

## 0. Đọc trước khi làm

| File | Dùng để |
|---|---|
| `API_QR_Event.md` (bản 2.2) | Nguồn sự thật cho endpoint, quy tắc nghiệp vụ, mã lỗi (Phụ lục A), ví dụ (Phụ lục B). Bản nằm trong `qr_event_backend/` là **bản cũ**, hãy thay bằng bản 2.2 trước khi bắt đầu |
| `schema.sql` | Cấu trúc database. Nếu mâu thuẫn với tài liệu khác, `schema.sql` thắng |
| `app/models.py` | Model SQLAlchemy, phải luôn khớp `schema.sql` |
| `app/qr_token.py` | Tạo / kiểm tra token QR ký HMAC |
| `README.md` | Cách chạy, cấu trúc thư mục |

Nếu phải đổi thiết kế (thêm bảng, cột, endpoint): sửa **đồng thời** `schema.sql`, `models.py`, `API_QR_Event.md`, và nói rõ trong báo cáo cuối bước.

## 1. Hiện trạng

**Đã có và có test (10 test đạt):** Auth (đăng ký, xác thực email, đăng nhập, quên / đặt lại / đổi mật khẩu, `users/me`), Admin (người dùng, tham số, nhật ký, hủy sự kiện), Events (tạo, sửa, công bố, hủy, tìm kiếm công khai, phân công Staff).

**Chưa có:** banner / xóa nháp / bộ lọc `/organizer/events` / `GET /admin/users/{id}`; toàn bộ đăng ký tham dự và QR; điểm danh; dashboard và báo cáo; đồng bộ offline; import; gửi email thật; job nền; rate limit; Docker.

`promote_waitlist` trong `app/services/events.py` đang là hàm trống.

## 2. Quy ước bắt buộc (theo đúng code hiện có)

1. **Phân tầng:** router mỏng, logic nghiệp vụ nằm trong `app/services/`. Lỗi nghiệp vụ ném `AppError(status, code, message)`, `code` lấy từ Phụ lục A của tài liệu API (cần thêm mã mới thì ghi vào Phụ lục A).
2. **Phân quyền:** dùng `require_roles(...)`. Ngoài vai trò còn phải kiểm tra **phạm vi**: Organizer chỉ với sự kiện của mình, Staff chỉ với sự kiện được phân công, Attendee chỉ với đăng ký của mình. Sai phạm vi trả `403`.
3. **Thời gian:** dùng `now_vn()` (giờ Việt Nam, naive datetime), không dùng `datetime.now()` / `utcnow()`.
4. **Transaction:** mỗi request commit một lần. Khi đổi `Registrations.status` sang trạng thái không hợp lệ (`Cancelled`, `Rejected`, `Pending`, `Waitlisted`) thì phải đặt `qr_active = False` **trong cùng lần cập nhật** (ràng buộc `chk_reg_qr_only_valid`).
5. **Chống tranh chấp:** thao tác làm thay đổi số chỗ (đăng ký, hủy, duyệt, tăng sức chứa) khóa dòng `Events` bằng `with_for_update()` trước khi đếm.
6. **QR:** chỉ dùng `qr_token.py`. **Không** lưu token QR vào DB; chỉ lưu `qr_version` và `qr_active`. Cấp lại hoặc thu hồi QR = tăng `qr_version`.
7. **Bí mật:** token xác thực / đặt lại mật khẩu chỉ lưu SHA-256. `Notifications.content` không chứa token hay mật khẩu; nội dung thật truyền qua `secret_body` của `notify.queue_email`.
8. **Schema Pydantic** đặt trong `app/schemas.py`, danh sách phân trang dùng `Page[...]`.
9. **Test:** mỗi bước phải thêm test vào `tests/` (pytest, cần `TEST_DATABASE_URL`). Chạy **toàn bộ** test sau mỗi bước, không sửa test cũ để cho qua.
10. **Chạy trên MySQL/MariaDB thật** (không dùng SQLite), vì có ràng buộc CHECK và khóa dòng.

## 3. Các bước

Mỗi bước gồm: việc làm → quy tắc chính → test bắt buộc → điều kiện xong.

### Bước 1. Bổ sung phần còn thiếu của khung
- **Việc làm:** `POST /events/{id}/banner` (multipart, trường `file`), `DELETE /events/{id}` (xóa nháp), thêm `q`, `from`, `to` cho `GET /organizer/events`, `GET /admin/users/{id}`. Phục vụ file tĩnh `/uploads`.
- **Quy tắc:** banner chỉ nhận jpg/png/webp tối đa 2 MB, kiểm tra nội dung thật (magic bytes), lưu tên ngẫu nhiên; xóa nháp chỉ khi `Draft` và chưa có đăng ký (`EVENT_NOT_DRAFT`, `EVENT_HAS_REGISTRATIONS`), ghi Audit `EVENT_DELETE`.
- **Thêm thư viện:** `python-multipart`.
- **Test:** file sai định dạng, quá lớn, sai chủ sự kiện, xóa nháp có đăng ký, các bộ lọc.
- **Xong khi:** mọi endpoint mục 2 và mục 3 của tài liệu API đều có trong code.

### Bước 2. Đăng ký tham dự (lõi)
- **Việc làm:** tạo `app/services/registrations.py` và `app/routers/registrations.py`. Làm các endpoint: đăng ký, `GET /me/registrations`, `GET /registrations/{id}`, hủy, duyệt, từ chối, danh sách đăng ký của sự kiện (Organizer).
- **Quy tắc:** làm đúng luồng 4.1 (kiểm tra → đếm → quyết định `Registered` / `Pending` / `Waitlisted`), quy tắc hủy ở bảng 4.4, đăng ký lại thì **dùng lại dòng cũ**. Hiện thực `promote_waitlist` (mục 4.3) thay hàm trống và gọi từ: hủy đăng ký, từ chối, hủy bởi Organizer, tăng `max_attendees`. Cấp QR bằng cách đặt `qr_active = True` khi trạng thái thành `Registered`.
- **Test bắt buộc:**
  - 20 yêu cầu đăng ký chạy song song (nhiều thread) vào sự kiện 10 chỗ → đúng 10 `Registered`/`Pending`, 10 `Waitlisted`.
  - Hủy một người → người chờ sớm nhất được đẩy vào.
  - Từng dòng trong bảng 4.4 (kể cả `Checked_in` không hủy được, quy tắc 24 giờ).
  - Đăng ký lại sau khi hủy dùng lại cùng `registration_id`.
  - Tăng sức chứa → người chờ được đẩy vào.
- **Xong khi:** các test trên đạt và không có đăng ký nào ở trạng thái vi phạm `chk_reg_qr_only_valid`.

### Bước 3. Vé QR
- **Việc làm:** `GET /registrations/{id}/qr` (JSON; `?format=png` trả ảnh), `POST /registrations/{id}/qr/regenerate`, `POST /registrations/{id}/qr/resend`. Gửi email `QR_Confirmation` / `QR_Resend` kèm vé.
- **Quy tắc:** token luôn được **tính lại** bằng `make_qr_token(config.qr_secret_key, registration_id, qr_version)`. Chỉ trả QR cho đăng ký đang `Registered`/`Checked_in` và `qr_active = True`. Cấp lại: `qr_version += 1`.
- **Thêm thư viện:** `segno`.
- **Test:** token cũ không còn hợp lệ sau khi cấp lại; không lấy được QR của đăng ký đã hủy; Attendee không xem được QR của người khác.
- **Xong khi:** quét thử bằng `verify_qr_token` cho kết quả đúng ở cả ba trường hợp.

### Bước 4. Điểm danh (lõi)
- **Việc làm:** `app/services/checkin.py` và `app/routers/checkin.py`: `POST /checkin/scan`, `POST /checkin/manual`, `GET /events/{id}/attendees`, `GET /events/{id}/checkins`, `DELETE /checkin/{log_id}` (hoàn tác).
- **Quy tắc:** thực hiện **đúng thứ tự 7 kiểm tra** ở mục 5.1 và dừng ở lỗi đầu tiên; luôn ghi một dòng `Checkin_Attempts`; thành công thì ghi `Checkin_Logs` và đổi `Registrations.status = 'Checked_in'` trong **một transaction**; bắt lỗi UNIQUE khi hai lượt quét cùng lúc và trả `Duplicate`. Quét trực tuyến dùng giờ server. Kết quả quét trả HTTP 200 với `valid` và `code` (riêng `Staff_Not_Assigned` trả 403). Thủ công bắt buộc `note`. Hoàn tác theo mục 5.4. Staff không thấy số điện thoại / mã SV (mục 5.5).
- **Test bắt buộc:**
  - Mỗi mã kết quả trong bảng 5.1 có một test.
  - Hai Staff quét cùng một vé đồng thời → đúng một `Success`, một `Duplicate`.
  - QR cũ sau khi cấp lại → `Invalid_Token`.
  - Đo thời gian một lượt quét, phải dưới 3 giây.
  - Hoàn tác đưa đăng ký về `Registered` và ghi Audit `CHECKIN_UNDO`.
- **Xong khi:** các test trên đạt.

### Bước 5. Dashboard và báo cáo
- **Việc làm:** `GET /events/{id}/dashboard`, `GET /events/{id}/report`, `GET /events/{id}/report/export?format=xlsx|pdf`, `GET /events/{id}/registrations/export`, `GET /admin/reports/overview`, `GET /me/attendance`.
- **Quy tắc:** số liệu lấy từ hai view `v_event_attendance_summary` và `v_staff_checkin_stats`. Các view nằm trong `schema.sql`; nếu test dùng `create_all` thì tạo view trong fixture của test.
- **Thêm thư viện:** `openpyxl`, `reportlab`.
- **Test:** số trong file xuất khớp với dashboard; Organizer chỉ xuất được sự kiện của mình.
- **Xong khi:** hình dạng dữ liệu khớp ví dụ B.9 trong tài liệu API.

### Bước 6. Đồng bộ offline và import
- **Việc làm:** `POST /checkin/sync`, `POST /events/{id}/registrations/import` (xlsx/csv). `walk-in` là tùy chọn, chỉ làm khi người dùng yêu cầu.
- **Quy tắc:** sync tối đa 200 lượt, dùng `scanned_at` của máy Staff, từ chối `scanned_at` ở tương lai hoặc lệch quá 5 phút (`INVALID_SCAN_TIME`), chỉ nhận trong `OFFLINE_SYNC_HOURS_AFTER_END` giờ sau khi sự kiện kết thúc, gửi lại cùng `client_scan_id` an toàn. Import theo mục 4.5: tạo tài khoản chưa xác thực, vào thẳng `Registered`, vượt chỗ thì báo `EVENT_FULL` theo từng dòng.
- **Test:** gửi lại cùng `client_scan_id` không ghi hai lần; import có dòng lỗi; import khi hết chỗ.
- **Xong khi:** khớp ví dụ B.6 và B.8.

### Bước 7. Email thật và job nền
- **Việc làm:** `notify.queue_email` chuyển sang ghi `Pending`; tiến trình riêng `python -m app.worker` gửi SMTP, thử lại tối đa 3 lần (`retry_count`, `Failed`). Các job: chuyển trạng thái sự kiện, nhắc lịch (`Event_Reminder`), dọn token hết hạn, dọn `Checkin_Attempts` / `Audit_Log` quá `MAX_LOG_RETENTION_DAYS`.
- **Quy tắc:** mỗi job là một hàm nhận `(db, now)` để test gọi trực tiếp, không chờ thời gian thật. Worker chạy ở **một tiến trình riêng**, không đặt trong app (tránh job chạy nhiều lần khi có nhiều worker). Cấu hình SMTP qua biến môi trường.
- **Thêm thư viện:** `apscheduler`.
- **Test:** từng job với `now` giả lập; gửi lỗi thì tăng `retry_count`.
- **Xong khi:** thay `now` cho job chuyển trạng thái thì `Upcoming → Ongoing → Completed` đúng, và email lỗi được thử lại.

### Bước 8. Giới hạn tần suất và rà soát phân quyền
- **Việc làm:** `slowapi` theo bảng ở mục 0 của tài liệu API; trả `429 RATE_LIMITED`. Viết bộ test phân quyền: với **mỗi endpoint**, thử đúng vai trò, sai vai trò, sai phạm vi.
- **Quy tắc:** CORS chỉ cho phép `FRONTEND_URL`; không ghi token / mật khẩu vào log.
- **Xong khi:** không có endpoint nào truy cập được bằng sai vai trò hoặc sai phạm vi.

### Bước 9. Đóng gói
- **Việc làm:** `Dockerfile`, `docker-compose.yml` (app, MySQL, worker), cập nhật `.env.example`, script tạo dữ liệu mẫu, cập nhật `README.md` (bảng "đã làm / chưa làm"), một test chạy trọn luồng: tạo Organizer + Staff → tạo và công bố sự kiện → phân công → Attendee đăng ký → duyệt → quét QR → xem dashboard và báo cáo.
- **Xong khi:** `docker compose up` chạy được và test trọn luồng đạt.

## 4. Điều kiện xong chung của mọi bước

- [ ] Toàn bộ test (cũ và mới) đạt.
- [ ] `API_QR_Event.md` khớp code: endpoint, mã lỗi, ví dụ.
- [ ] `schema.sql` và `models.py` khớp nhau.
- [ ] Không còn `TODO` liên quan tới bước vừa làm.
- [ ] `README.md` cập nhật trạng thái.
- [ ] Báo cáo ngắn: đã làm gì, thay đổi nào so với thiết kế, điều gì chưa chắc chắn.

## 5. Không được làm

- Lưu token QR (dạng thô hay hash) vào database.
- Bỏ hoặc nới các ràng buộc `UNIQUE` / `CHECK` trong database để cho test qua.
- Tự thêm đăng nhập Google hay đăng nhập mạng xã hội (báo cáo không có).
- Cho Organizer quét QR (theo ma trận phân quyền của báo cáo, chỉ Staff quét).
- Ghi cứng khóa bí mật hay mật khẩu vào code.
- Sửa schema mà không cập nhật các tài liệu liên quan.
- Làm nhiều bước cùng lúc.

## 6. Điểm cần người dùng quyết định (hỏi trước khi làm bước liên quan)

| Bước | Câu hỏi |
|---|---|
| 1 | Lưu banner trên ổ đĩa của server hay dùng dịch vụ lưu trữ ngoài? |
| 6 | Có làm đăng ký tại chỗ (walk-in) không? |
| 7 | Dùng nhà cung cấp SMTP nào (Gmail App Password, Brevo, ...)? |
| 9 | Triển khai ở đâu (máy trường, VPS, dịch vụ cloud)? Cần có HTTPS để camera quét QR hoạt động |
