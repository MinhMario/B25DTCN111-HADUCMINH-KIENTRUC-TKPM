-- =============================================================================
-- QR EVENT ATTENDANCE SYSTEM - SCHEMA CHỐT (bản đơn giản)
-- CSDL: MySQL 8.0.19+ / MariaDB 10.5+   (CHECK chỉ có tác dụng từ MySQL 8.0.16)
-- Căn cứ DUY NHẤT: API_QR_Event.md (bản 2.2) và PLAN_BACKEND.md
-- Quy ước: DATETIME là giờ Việt Nam (UTC+7). Khóa chính INT AUTO_INCREMENT.
--
-- 10 bảng + 2 view:
--   Users, Password_Reset_Tokens, Attendee_Profiles, Events, Event_Staff,
--   Registrations, Checkin_Logs, Checkin_Attempts, Notifications, Audit_Log,
--   System_Settings, v_event_attendance_summary, v_staff_checkin_stats
-- =============================================================================

DROP DATABASE IF EXISTS qr_event_db;
CREATE DATABASE qr_event_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE qr_event_db;

-- -----------------------------------------------------------------------------
-- 1. Users
-- Token xác thực email chỉ lưu SHA-256 (API mục 1).
-- -----------------------------------------------------------------------------
CREATE TABLE Users (
    user_id       INT PRIMARY KEY AUTO_INCREMENT,
    full_name     VARCHAR(100) NOT NULL,
    email         VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    phone         VARCHAR(15),

    role   VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'Active',

    is_verified             BOOLEAN NOT NULL DEFAULT FALSE,
    verification_token      VARCHAR(64) NULL UNIQUE,
    verification_expires_at DATETIME NULL,
    must_change_password    BOOLEAN NOT NULL DEFAULT FALSE,   -- mật khẩu tạm do Admin cấp

    last_login_at DATETIME NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    CONSTRAINT chk_users_role   CHECK (role   IN ('Admin','Organizer','Staff','Attendee')),
    CONSTRAINT chk_users_status CHECK (status IN ('Active','Locked'))
);

-- -----------------------------------------------------------------------------
-- 2. Password_Reset_Tokens (chỉ lưu SHA-256 của token)
-- -----------------------------------------------------------------------------
CREATE TABLE Password_Reset_Tokens (
    token_id    INT PRIMARY KEY AUTO_INCREMENT,
    user_id     INT NOT NULL,
    reset_token VARCHAR(64) NOT NULL UNIQUE,
    expires_at  DATETIME NOT NULL,
    used_at     DATETIME NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

-- -----------------------------------------------------------------------------
-- 3. Attendee_Profiles (1-1 với Users khi role = Attendee)
-- -----------------------------------------------------------------------------
CREATE TABLE Attendee_Profiles (
    user_id      INT PRIMARY KEY,
    student_code VARCHAR(30) NULL,
    organization VARCHAR(150) NULL,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

-- -----------------------------------------------------------------------------
-- 4. Events
-- Vòng đời: Draft -> Upcoming -> Ongoing -> Completed | Cancelled
-- -----------------------------------------------------------------------------
CREATE TABLE Events (
    event_id     INT PRIMARY KEY AUTO_INCREMENT,
    event_name   VARCHAR(200) NOT NULL,
    description  TEXT,
    banner_url   VARCHAR(255) NULL,
    location     VARCHAR(200) NOT NULL,
    organizer_id INT NOT NULL,

    start_time            DATETIME NOT NULL,
    end_time              DATETIME NOT NULL,
    registration_deadline DATETIME NULL,        -- NULL = đăng ký tới khi sự kiện bắt đầu

    max_attendees    INT NULL,                  -- NULL = không giới hạn
    require_approval BOOLEAN NOT NULL DEFAULT FALSE,

    status        VARCHAR(20) NOT NULL DEFAULT 'Draft',
    cancel_reason VARCHAR(255) NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (organizer_id) REFERENCES Users(user_id) ON DELETE RESTRICT,

    CONSTRAINT chk_events_status   CHECK (status IN ('Draft','Upcoming','Ongoing','Completed','Cancelled')),
    CONSTRAINT chk_events_time     CHECK (end_time > start_time),
    CONSTRAINT chk_events_deadline CHECK (registration_deadline IS NULL OR registration_deadline <= start_time),
    CONSTRAINT chk_events_max      CHECK (max_attendees IS NULL OR max_attendees > 0)
);

-- -----------------------------------------------------------------------------
-- 5. Event_Staff (N-N giữa Events và Staff)
-- -----------------------------------------------------------------------------
CREATE TABLE Event_Staff (
    id          INT PRIMARY KEY AUTO_INCREMENT,
    event_id    INT NOT NULL,
    staff_id    INT NOT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (event_id) REFERENCES Events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (staff_id) REFERENCES Users(user_id)   ON DELETE RESTRICT,

    CONSTRAINT unq_event_staff UNIQUE (event_id, staff_id)
);

-- -----------------------------------------------------------------------------
-- 6. Registrations
-- status: Pending (chờ duyệt) | Registered | Waitlisted | Rejected | Cancelled | Checked_in
-- Đăng ký lại sau Cancelled/Rejected: dùng lại dòng cũ (UNIQUE event_id + attendee_id).
-- QR KHÔNG lưu token: token = "QR1.<registration_id>.<HMAC(id:qr_version)>" (app/qr_token.py).
--   qr_version : tăng khi cấp lại / thu hồi -> QR cũ mất hiệu lực
--   qr_active  : QR đang dùng được; chỉ hợp lệ khi Registered / Checked_in
-- Hạn QR không lưu: so với Events.end_time + QR_VALID_MINUTES_AFTER_END khi quét.
-- -----------------------------------------------------------------------------
CREATE TABLE Registrations (
    registration_id INT PRIMARY KEY AUTO_INCREMENT,
    event_id        INT NOT NULL,
    attendee_id     INT NOT NULL,

    status VARCHAR(20) NOT NULL DEFAULT 'Pending',
    source VARCHAR(20) NOT NULL DEFAULT 'Online',

    qr_version INT NOT NULL DEFAULT 0,
    qr_active  BOOLEAN NOT NULL DEFAULT FALSE,

    rejection_reason VARCHAR(255) NULL,

    registration_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (event_id)    REFERENCES Events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (attendee_id) REFERENCES Users(user_id)   ON DELETE RESTRICT,

    CONSTRAINT unq_event_attendee UNIQUE (event_id, attendee_id),
    CONSTRAINT chk_reg_status CHECK (status IN
        ('Pending','Registered','Waitlisted','Rejected','Cancelled','Checked_in')),
    CONSTRAINT chk_reg_source CHECK (source IN ('Online','Walk_in','Import')),
    CONSTRAINT chk_reg_qr_only_valid CHECK
        (qr_active = 0 OR status IN ('Registered','Checked_in'))
);

-- -----------------------------------------------------------------------------
-- 7. Checkin_Logs - chỉ lượt điểm danh THÀNH CÔNG.
-- UNIQUE registration_id = chống điểm danh trùng.
-- Hoàn tác điểm danh = xóa dòng này (kèm Audit_Log CHECKIN_UNDO).
-- -----------------------------------------------------------------------------
CREATE TABLE Checkin_Logs (
    log_id          INT PRIMARY KEY AUTO_INCREMENT,
    registration_id INT NOT NULL UNIQUE,
    staff_id        INT NOT NULL,

    method VARCHAR(20) NOT NULL,
    gate   VARCHAR(50) NULL,
    is_late BOOLEAN NOT NULL DEFAULT FALSE,
    note   VARCHAR(255) NULL,                   -- bắt buộc khi Manual (kiểm tra ở backend)

    scanned_at   DATETIME NULL,                 -- giờ quét thực tế trên máy Staff (offline)
    checkin_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (registration_id) REFERENCES Registrations(registration_id) ON DELETE CASCADE,
    FOREIGN KEY (staff_id)        REFERENCES Users(user_id) ON DELETE RESTRICT,

    CONSTRAINT chk_checkin_method CHECK (method IN ('QR_scan','Manual'))
);

-- -----------------------------------------------------------------------------
-- 8. Checkin_Attempts - MỌI lượt quét kể cả thất bại.
-- client_scan_id (UUID do máy Staff sinh) UNIQUE -> đồng bộ offline gửi lại không ghi trùng.
-- -----------------------------------------------------------------------------
CREATE TABLE Checkin_Attempts (
    attempt_id      INT PRIMARY KEY AUTO_INCREMENT,
    event_id        INT NOT NULL,
    staff_id        INT NOT NULL,
    registration_id INT NULL,

    method         VARCHAR(20) NOT NULL,
    result         VARCHAR(30) NOT NULL,
    gate           VARCHAR(50) NULL,
    client_scan_id CHAR(36) NULL UNIQUE,

    scanned_at DATETIME NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (event_id)        REFERENCES Events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (staff_id)        REFERENCES Users(user_id)   ON DELETE RESTRICT,
    FOREIGN KEY (registration_id) REFERENCES Registrations(registration_id) ON DELETE SET NULL,

    CONSTRAINT chk_attempt_method CHECK (method IN ('QR_scan','Manual')),
    CONSTRAINT chk_attempt_result CHECK (result IN (
        'Success','Invalid_Token','Token_Expired','Wrong_Event',
        'Not_Valid_Registration','Duplicate','Event_Not_Open','Staff_Not_Assigned'))
);

-- -----------------------------------------------------------------------------
-- 9. Notifications (NOTI_BM01) - mỗi email một dòng. content KHÔNG chứa token / mật khẩu.
-- registration_id NULL với email không gắn đăng ký (xác thực tài khoản, đặt lại mật khẩu).
-- -----------------------------------------------------------------------------
CREATE TABLE Notifications (
    notification_id INT PRIMARY KEY AUTO_INCREMENT,
    recipient_email VARCHAR(100) NOT NULL,
    registration_id INT NULL,

    type    VARCHAR(30)  NOT NULL,
    title   VARCHAR(150) NOT NULL,
    content TEXT NOT NULL,
    channel VARCHAR(20)  NOT NULL DEFAULT 'Email',

    status      VARCHAR(20) NOT NULL DEFAULT 'Pending',
    retry_count TINYINT NOT NULL DEFAULT 0,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at     DATETIME NULL,

    FOREIGN KEY (registration_id) REFERENCES Registrations(registration_id) ON DELETE CASCADE,

    CONSTRAINT chk_noti_type CHECK (type IN (
        'Account_Verification','Password_Reset',
        'Registration_Confirm','Registration_Approved','Registration_Rejected',
        'Registration_Cancelled','Waitlist_Promoted',
        'QR_Confirmation','QR_Resend',
        'Event_Reminder','Event_Updated','Event_Cancelled')),
    CONSTRAINT chk_noti_channel CHECK (channel = 'Email'),
    CONSTRAINT chk_noti_status  CHECK (status IN ('Pending','Sent','Failed'))
);

-- -----------------------------------------------------------------------------
-- 10. Audit_Log - vd action: USER_CREATE, USER_LOCK, ROLE_CHANGE, SETTING_UPDATE,
--     EVENT_CANCEL, EVENT_DELETE, CHECKIN_UNDO
-- -----------------------------------------------------------------------------
CREATE TABLE Audit_Log (
    log_id       INT PRIMARY KEY AUTO_INCREMENT,
    user_id      INT NULL,
    action       VARCHAR(100) NOT NULL,
    target_table VARCHAR(50)  NOT NULL,
    target_id    VARCHAR(50)  NULL,
    detail       TEXT,
    created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- -----------------------------------------------------------------------------
-- 11. System_Settings - tham số do Admin chỉnh (API mục 2)
-- -----------------------------------------------------------------------------
CREATE TABLE System_Settings (
    setting_key   VARCHAR(50)  PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL,
    description   VARCHAR(255),
    updated_by    INT NULL,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    FOREIGN KEY (updated_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

INSERT INTO System_Settings (setting_key, setting_value, description) VALUES
('CANCEL_HOURS_BEFORE_EVENT',   '24',  'Attendee chỉ được tự hủy khi còn ít nhất X giờ trước giờ bắt đầu'),
('RESET_TOKEN_EXPIRY_MINUTES',  '30',  'Hiệu lực token đặt lại mật khẩu (phút)'),
('VERIFY_TOKEN_EXPIRY_HOURS',   '24',  'Hiệu lực token xác thực email (giờ)'),
('CHECKIN_OPEN_MINUTES_BEFORE', '30',  'Cho điểm danh sớm tối đa X phút trước giờ bắt đầu'),
('LATE_AFTER_MINUTES',          '15',  'Quá X phút sau giờ bắt đầu thì tính đi muộn'),
('QR_VALID_MINUTES_AFTER_END',  '0',   'QR còn hiệu lực thêm X phút sau khi sự kiện kết thúc'),
('OFFLINE_SYNC_HOURS_AFTER_END','12',  'Cho đồng bộ lượt quét offline tối đa X giờ sau khi sự kiện kết thúc'),
('REMINDER_HOURS_BEFORE_EVENT', '24',  'Gửi email nhắc lịch trước sự kiện X giờ'),
('MAX_LOG_RETENTION_DAYS',      '365', 'Số ngày giữ Checkin_Attempts và Audit_Log trước khi dọn');

-- =============================================================================
-- CHỈ MỤC (cột UNIQUE và FOREIGN KEY đã tự có index, không khai báo lại)
-- =============================================================================
CREATE INDEX idx_users_role_status   ON Users(role, status);
CREATE INDEX idx_events_organizer    ON Events(organizer_id, status);
CREATE INDEX idx_events_status_start ON Events(status, start_time);
CREATE INDEX idx_reg_event_status    ON Registrations(event_id, status, registration_time);
CREATE INDEX idx_attempt_event_time  ON Checkin_Attempts(event_id, scanned_at);
CREATE INDEX idx_noti_status         ON Notifications(status, created_at);
CREATE INDEX idx_audit_created       ON Audit_Log(created_at);

-- =============================================================================
-- VIEW cho dashboard / báo cáo (API mục 5, 6)
-- =============================================================================
CREATE VIEW v_event_attendance_summary AS
SELECT
    e.event_id,
    e.event_name,
    e.organizer_id,
    e.status AS event_status,
    COALESCE(SUM(r.status IN ('Registered','Checked_in')), 0) AS total_registered,
    COALESCE(SUM(r.status = 'Checked_in'), 0)                 AS total_checked_in,
    COALESCE(SUM(r.status = 'Registered'), 0)                 AS total_not_checked_in,
    COALESCE(SUM(r.status = 'Pending'), 0)                    AS total_pending,
    COALESCE(SUM(r.status = 'Waitlisted'), 0)                 AS total_waitlisted,
    ROUND(100 * SUM(r.status = 'Checked_in')
          / NULLIF(SUM(r.status IN ('Registered','Checked_in')), 0), 2) AS attendance_rate
FROM Events e
LEFT JOIN Registrations r ON r.event_id = e.event_id
GROUP BY e.event_id, e.event_name, e.organizer_id, e.status;

CREATE VIEW v_staff_checkin_stats AS
SELECT
    r.event_id,
    c.staff_id,
    COUNT(*)                  AS total_checkins,
    SUM(c.method = 'QR_scan') AS qr_checkins,
    SUM(c.method = 'Manual')  AS manual_checkins,
    SUM(c.is_late)            AS late_checkins
FROM Checkin_Logs c
JOIN Registrations r ON r.registration_id = c.registration_id
GROUP BY r.event_id, c.staff_id;
