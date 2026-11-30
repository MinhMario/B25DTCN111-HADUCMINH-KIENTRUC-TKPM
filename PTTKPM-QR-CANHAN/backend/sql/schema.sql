-- =============================================================================
-- QR EVENT ATTENDANCE SYSTEM - SCHEMA SQLITE 3 (bản 2.2)
-- CSDL: SQLite 3.35+ (Bật PRAGMA foreign_keys = ON)
-- Căn cứ: API_QR_Event.md (bản 2.2) và PLAN_BACKEND.md
-- Quy ước: DATETIME lưu chuỗi ISO giờ Việt Nam (UTC+7).
--
-- 11 bảng + 7 index + 2 view:
--   Users, Password_Reset_Tokens, Attendee_Profiles, Events, Event_Staff,
--   Registrations, Checkin_Logs, Checkin_Attempts, Notifications, Audit_Log,
--   System_Settings, v_event_attendance_summary, v_staff_checkin_stats
-- =============================================================================

PRAGMA foreign_keys = ON;

-- 1. Users
CREATE TABLE IF NOT EXISTS Users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     VARCHAR(100) NOT NULL,
    email         VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    phone         VARCHAR(15),

    role   VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'Active',

    is_verified             BOOLEAN NOT NULL DEFAULT 0,
    verification_token      VARCHAR(64) NULL UNIQUE,
    verification_expires_at DATETIME NULL,
    must_change_password    BOOLEAN NOT NULL DEFAULT 0,

    last_login_at DATETIME NULL,
    created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_users_role   CHECK (role   IN ('Admin','Organizer','Staff','Attendee')),
    CONSTRAINT chk_users_status CHECK (status IN ('Active','Locked'))
);

-- 2. Password_Reset_Tokens
CREATE TABLE IF NOT EXISTS Password_Reset_Tokens (
    token_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    reset_token VARCHAR(64) NOT NULL UNIQUE,
    expires_at  DATETIME NOT NULL,
    used_at     DATETIME NULL,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

-- 3. Attendee_Profiles
CREATE TABLE IF NOT EXISTS Attendee_Profiles (
    user_id      INTEGER PRIMARY KEY,
    student_code VARCHAR(30) NULL,
    organization VARCHAR(150) NULL,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

-- 4. Events
CREATE TABLE IF NOT EXISTS Events (
    event_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    event_name   VARCHAR(200) NOT NULL,
    description  TEXT,
    banner_url   VARCHAR(255) NULL,
    location     VARCHAR(200) NOT NULL,
    organizer_id INTEGER NOT NULL,

    start_time            DATETIME NOT NULL,
    end_time              DATETIME NOT NULL,
    registration_deadline DATETIME NULL,

    max_attendees    INTEGER NULL,
    require_approval BOOLEAN NOT NULL DEFAULT 0,

    status        VARCHAR(20) NOT NULL DEFAULT 'Draft',
    cancel_reason VARCHAR(255) NULL,

    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (organizer_id) REFERENCES Users(user_id) ON DELETE RESTRICT,

    CONSTRAINT chk_events_status   CHECK (status IN ('Draft','Upcoming','Ongoing','Completed','Cancelled')),
    CONSTRAINT chk_events_time     CHECK (end_time > start_time),
    CONSTRAINT chk_events_deadline CHECK (registration_deadline IS NULL OR registration_deadline <= start_time),
    CONSTRAINT chk_events_max      CHECK (max_attendees IS NULL OR max_attendees > 0)
);

-- 5. Event_Staff
CREATE TABLE IF NOT EXISTS Event_Staff (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id    INTEGER NOT NULL,
    staff_id    INTEGER NOT NULL,
    assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (event_id) REFERENCES Events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (staff_id) REFERENCES Users(user_id)   ON DELETE RESTRICT,

    CONSTRAINT unq_event_staff UNIQUE (event_id, staff_id)
);

-- 6. Registrations
CREATE TABLE IF NOT EXISTS Registrations (
    registration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        INTEGER NOT NULL,
    attendee_id     INTEGER NOT NULL,

    status VARCHAR(20) NOT NULL DEFAULT 'Pending',
    source VARCHAR(20) NOT NULL DEFAULT 'Online',

    qr_version INTEGER NOT NULL DEFAULT 0,
    qr_active  BOOLEAN NOT NULL DEFAULT 0,

    rejection_reason VARCHAR(255) NULL,

    registration_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (event_id)    REFERENCES Events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (attendee_id) REFERENCES Users(user_id)   ON DELETE RESTRICT,

    CONSTRAINT unq_event_attendee UNIQUE (event_id, attendee_id),
    CONSTRAINT chk_reg_status CHECK (status IN
        ('Pending','Registered','Waitlisted','Rejected','Cancelled','Checked_in')),
    CONSTRAINT chk_reg_source CHECK (source IN ('Online','Walk_in','Import')),
    CONSTRAINT chk_reg_qr_only_valid CHECK
        (qr_active = 0 OR status IN ('Registered','Checked_in'))
);

-- 7. Checkin_Logs
CREATE TABLE IF NOT EXISTS Checkin_Logs (
    log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    registration_id INTEGER NOT NULL UNIQUE,
    staff_id        INTEGER NOT NULL,

    method  VARCHAR(20) NOT NULL,
    gate    VARCHAR(50) NULL,
    is_late BOOLEAN NOT NULL DEFAULT 0,
    note    VARCHAR(255) NULL,

    scanned_at   DATETIME NULL,
    checkin_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (registration_id) REFERENCES Registrations(registration_id) ON DELETE CASCADE,
    FOREIGN KEY (staff_id)        REFERENCES Users(user_id) ON DELETE RESTRICT,

    CONSTRAINT chk_checkin_method CHECK (method IN ('QR_scan','Manual'))
);

-- 8. Checkin_Attempts
CREATE TABLE IF NOT EXISTS Checkin_Attempts (
    attempt_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        INTEGER NOT NULL,
    staff_id        INTEGER NOT NULL,
    registration_id INTEGER NULL,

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

-- 9. Notifications
CREATE TABLE IF NOT EXISTS Notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipient_email VARCHAR(100) NOT NULL,
    registration_id INTEGER NULL,

    type    VARCHAR(30)  NOT NULL,
    title   VARCHAR(150) NOT NULL,
    content TEXT NOT NULL,
    channel VARCHAR(20)  NOT NULL DEFAULT 'Email',

    status      VARCHAR(20) NOT NULL DEFAULT 'Pending',
    retry_count SMALLINT NOT NULL DEFAULT 0,
    created_at  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    sent_at     DATETIME NULL,

    FOREIGN KEY (registration_id) REFERENCES Registrations(registration_id) ON DELETE CASCADE,

    CONSTRAINT chk_noti_type CHECK (type IN (
        'Account_Verification','Password_Reset',
        'Registration_Confirm','Registration_Approved','Registration_Rejected',
        'Registration_Cancelled','Waitlist_Promoted',
        'QR_Confirmation','QR_Resend',
        'Event_Reminder','Event_Updated','Event_Cancelled')),
    CONSTRAINT chk_noti_channel CHECK (channel IN ('Email')),
    CONSTRAINT chk_noti_status  CHECK (status IN ('Pending','Sent','Failed'))
);

-- 10. Audit_Log
CREATE TABLE IF NOT EXISTS Audit_Log (
    log_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NULL,
    action       VARCHAR(100) NOT NULL,
    target_table VARCHAR(50)  NOT NULL,
    target_id    VARCHAR(50)  NULL,
    detail       TEXT,
    created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE SET NULL
);

-- 11. System_Settings
CREATE TABLE IF NOT EXISTS System_Settings (
    setting_key   VARCHAR(50)  PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL,
    description   VARCHAR(255),
    updated_by    INTEGER NULL,
    updated_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (updated_by) REFERENCES Users(user_id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO System_Settings (setting_key, setting_value, description) VALUES
('CANCEL_HOURS_BEFORE_EVENT',   '24',  'Attendee chỉ được tự hủy khi còn ít nhất X giờ trước giờ bắt đầu'),
('RESET_TOKEN_EXPIRY_MINUTES',  '30',  'Hiệu lực token đặt lại mật khẩu (phút)'),
('VERIFY_TOKEN_EXPIRY_HOURS',   '24',  'Hiệu lực token xác thực email (giờ)'),
('CHECKIN_OPEN_MINUTES_BEFORE', '30',  'Cho điểm danh sớm tối đa X phút trước giờ bắt đầu'),
('LATE_AFTER_MINUTES',          '15',  'Quá X phút sau giờ bắt đầu thì tính đi muộn'),
('QR_VALID_MINUTES_AFTER_END',  '0',   'QR còn hiệu lực thêm X phút sau khi sự kiện kết thúc'),
('OFFLINE_SYNC_HOURS_AFTER_END','12',  'Cho đồng bộ lượt quét offline tối đa X giờ sau khi sự kiện kết thúc'),
('REMINDER_HOURS_BEFORE_EVENT', '24',  'Gửi email nhắc lịch trước sự kiện X giờ'),
('MAX_LOG_RETENTION_DAYS',      '365', 'Số ngày giữ Checkin_Attempts và Audit_Log trước khi dọn');

-- CHỈ MỤC
CREATE INDEX IF NOT EXISTS idx_users_role_status   ON Users(role, status);
CREATE INDEX IF NOT EXISTS idx_events_organizer    ON Events(organizer_id, status);
CREATE INDEX IF NOT EXISTS idx_events_status_start ON Events(status, start_time);
CREATE INDEX IF NOT EXISTS idx_reg_event_status    ON Registrations(event_id, status, registration_time);
CREATE INDEX IF NOT EXISTS idx_attempt_event_time  ON Checkin_Attempts(event_id, scanned_at);
CREATE INDEX IF NOT EXISTS idx_noti_status         ON Notifications(status, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_created       ON Audit_Log(created_at);

-- VIEW cho dashboard / báo cáo
DROP VIEW IF EXISTS v_event_attendance_summary;
CREATE VIEW v_event_attendance_summary AS
SELECT
    e.event_id,
    e.event_name,
    e.organizer_id,
    e.status AS event_status,
    COALESCE(SUM(CASE WHEN r.status IN ('Registered','Checked_in') THEN 1 ELSE 0 END), 0) AS total_registered,
    COALESCE(SUM(CASE WHEN r.status = 'Checked_in' THEN 1 ELSE 0 END), 0)                 AS total_checked_in,
    COALESCE(SUM(CASE WHEN r.status = 'Registered' THEN 1 ELSE 0 END), 0)                 AS total_not_checked_in,
    COALESCE(SUM(CASE WHEN r.status = 'Pending' THEN 1 ELSE 0 END), 0)                    AS total_pending,
    COALESCE(SUM(CASE WHEN r.status = 'Waitlisted' THEN 1 ELSE 0 END), 0)                 AS total_waitlisted,
    ROUND(
        100.0 * SUM(CASE WHEN r.status = 'Checked_in' THEN 1 ELSE 0 END)
        / NULLIF(SUM(CASE WHEN r.status IN ('Registered','Checked_in') THEN 1 ELSE 0 END), 0),
        2
    ) AS attendance_rate
FROM Events e
LEFT JOIN Registrations r ON r.event_id = e.event_id
GROUP BY e.event_id, e.event_name, e.organizer_id, e.status;

DROP VIEW IF EXISTS v_staff_checkin_stats;
CREATE VIEW v_staff_checkin_stats AS
SELECT
    r.event_id,
    c.staff_id,
    COUNT(*) AS total_checkins,
    COALESCE(SUM(CASE WHEN c.method = 'QR_scan' THEN 1 ELSE 0 END), 0) AS qr_checkins,
    COALESCE(SUM(CASE WHEN c.method = 'Manual' THEN 1 ELSE 0 END), 0)  AS manual_checkins,
    COALESCE(SUM(CASE WHEN c.is_late = 1 THEN 1 ELSE 0 END), 0)        AS late_checkins
FROM Checkin_Logs c
JOIN Registrations r ON r.registration_id = c.registration_id
GROUP BY r.event_id, c.staff_id;
