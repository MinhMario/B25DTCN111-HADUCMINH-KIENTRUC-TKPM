"""
SQLAlchemy 2.0 models cho hệ thống điểm danh sự kiện bằng QR (Nhóm 4).
Khớp với schema.sql (bản chốt, MySQL / MariaDB).

Cài đặt:  pip install sqlalchemy pymysql
Quy ước:  mọi DATETIME là giờ Việt Nam (naive datetime).
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, SmallInteger,
    String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.mysql import CHAR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# =============================================================================
# Enum (lưu dưới dạng chuỗi trong DB, khớp với các CHECK trong SQL)
# =============================================================================
class Role(str, enum.Enum):
    ADMIN = "Admin"
    ORGANIZER = "Organizer"
    STAFF = "Staff"
    ATTENDEE = "Attendee"


class UserStatus(str, enum.Enum):
    ACTIVE = "Active"
    LOCKED = "Locked"


class EventStatus(str, enum.Enum):
    DRAFT = "Draft"
    UPCOMING = "Upcoming"
    ONGOING = "Ongoing"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class RegStatus(str, enum.Enum):
    PENDING = "Pending"
    REGISTERED = "Registered"
    WAITLISTED = "Waitlisted"
    REJECTED = "Rejected"
    CANCELLED = "Cancelled"
    CHECKED_IN = "Checked_in"


class RegSource(str, enum.Enum):
    ONLINE = "Online"
    WALK_IN = "Walk_in"
    IMPORT = "Import"


class CheckinMethod(str, enum.Enum):
    QR_SCAN = "QR_scan"
    MANUAL = "Manual"


class AttemptResult(str, enum.Enum):
    SUCCESS = "Success"
    INVALID_TOKEN = "Invalid_Token"
    TOKEN_EXPIRED = "Token_Expired"
    WRONG_EVENT = "Wrong_Event"
    NOT_VALID_REGISTRATION = "Not_Valid_Registration"
    DUPLICATE = "Duplicate"
    EVENT_NOT_OPEN = "Event_Not_Open"
    STAFF_NOT_ASSIGNED = "Staff_Not_Assigned"


class NotiType(str, enum.Enum):
    ACCOUNT_VERIFICATION = "Account_Verification"
    PASSWORD_RESET = "Password_Reset"
    REGISTRATION_CONFIRM = "Registration_Confirm"
    REGISTRATION_APPROVED = "Registration_Approved"
    REGISTRATION_REJECTED = "Registration_Rejected"
    REGISTRATION_CANCELLED = "Registration_Cancelled"
    WAITLIST_PROMOTED = "Waitlist_Promoted"
    QR_CONFIRMATION = "QR_Confirmation"
    QR_RESEND = "QR_Resend"
    EVENT_REMINDER = "Event_Reminder"
    EVENT_UPDATED = "Event_Updated"
    EVENT_CANCELLED = "Event_Cancelled"


class NotiStatus(str, enum.Enum):
    PENDING = "Pending"
    SENT = "Sent"
    FAILED = "Failed"


def _in(column: str, enum_cls: type[enum.Enum]) -> str:
    """Sinh biểu thức CHECK: column IN ('a','b',...)."""
    values = ", ".join(f"'{e.value}'" for e in enum_cls)
    return f"{column} IN ({values})"


class Base(DeclarativeBase):
    pass


# =============================================================================
# 1. System_Settings
# =============================================================================
class SystemSetting(Base):
    __tablename__ = "System_Settings"

    setting_key: Mapped[str] = mapped_column(String(50), primary_key=True)
    setting_value: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(String(255))
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("Users.user_id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now())


# =============================================================================
# 2. Users
# =============================================================================
class User(Base):
    __tablename__ = "Users"
    __table_args__ = (
        CheckConstraint(_in("role", Role), name="chk_users_role"),
        CheckConstraint(_in("status", UserStatus), name="chk_users_status"),
        Index("idx_users_role_status", "role", "status"),
    )

    user_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    full_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(15))

    role: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default=UserStatus.ACTIVE.value,
                                        server_default=UserStatus.ACTIVE.value)

    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    verification_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    verification_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False,
                                                       server_default="0")

    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now())

    profile: Mapped["AttendeeProfile | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan")
    organized_events: Mapped[list["Event"]] = relationship(
        back_populates="organizer", foreign_keys="Event.organizer_id")
    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="attendee", foreign_keys="Registration.attendee_id")


# =============================================================================
# 3. Password_Reset_Tokens
# =============================================================================
class PasswordResetToken(Base):
    __tablename__ = "Password_Reset_Tokens"

    token_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("Users.user_id", ondelete="CASCADE"))
    reset_token: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hex
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# =============================================================================
# 4. Attendee_Profiles
# =============================================================================
class AttendeeProfile(Base):
    __tablename__ = "Attendee_Profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("Users.user_id", ondelete="CASCADE"), primary_key=True)
    student_code: Mapped[str | None] = mapped_column(String(30))
    organization: Mapped[str | None] = mapped_column(String(150))

    user: Mapped[User] = relationship(back_populates="profile")


# =============================================================================
# 5. Events
# =============================================================================
class Event(Base):
    __tablename__ = "Events"
    __table_args__ = (
        CheckConstraint(_in("status", EventStatus), name="chk_events_status"),
        CheckConstraint("end_time > start_time", name="chk_events_time"),
        CheckConstraint(
            "registration_deadline IS NULL OR registration_deadline <= start_time",
            name="chk_events_deadline"),
        CheckConstraint("max_attendees IS NULL OR max_attendees > 0",
                        name="chk_events_max"),
        Index("idx_events_organizer", "organizer_id", "status"),
        Index("idx_events_status_start", "status", "start_time"),
    )

    event_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    banner_url: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str] = mapped_column(String(200))

    organizer_id: Mapped[int] = mapped_column(
        ForeignKey("Users.user_id", ondelete="RESTRICT"))

    start_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime] = mapped_column(DateTime)
    registration_deadline: Mapped[datetime | None] = mapped_column(DateTime)

    max_attendees: Mapped[int | None] = mapped_column(Integer)
    require_approval: Mapped[bool] = mapped_column(Boolean, default=False,
                                                   server_default="0")

    status: Mapped[str] = mapped_column(String(20), default=EventStatus.DRAFT.value,
                                        server_default=EventStatus.DRAFT.value)
    cancel_reason: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now())

    organizer: Mapped[User] = relationship(back_populates="organized_events",
                                           foreign_keys=[organizer_id])
    staff_assignments: Mapped[list["EventStaff"]] = relationship(
        back_populates="event", cascade="all, delete-orphan")
    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="event", cascade="all, delete-orphan")


# =============================================================================
# 6. Event_Staff
# =============================================================================
class EventStaff(Base):
    __tablename__ = "Event_Staff"
    __table_args__ = (UniqueConstraint("event_id", "staff_id", name="unq_event_staff"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("Events.event_id", ondelete="CASCADE"))
    staff_id: Mapped[int] = mapped_column(ForeignKey("Users.user_id", ondelete="RESTRICT"))
    assigned_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    event: Mapped[Event] = relationship(back_populates="staff_assignments")
    staff: Mapped[User] = relationship(foreign_keys=[staff_id])


# =============================================================================
# 7. Registrations
# =============================================================================
class Registration(Base):
    __tablename__ = "Registrations"
    __table_args__ = (
        UniqueConstraint("event_id", "attendee_id", name="unq_event_attendee"),
        CheckConstraint(_in("status", RegStatus), name="chk_reg_status"),
        CheckConstraint(_in("source", RegSource), name="chk_reg_source"),
        CheckConstraint(
            "qr_active = 0 OR status IN ('Registered','Checked_in')",
            name="chk_reg_qr_only_valid"),
        Index("idx_reg_event_status", "event_id", "status", "registration_time"),
    )

    registration_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("Events.event_id", ondelete="CASCADE"))
    attendee_id: Mapped[int] = mapped_column(ForeignKey("Users.user_id", ondelete="RESTRICT"))

    status: Mapped[str] = mapped_column(String(20), default=RegStatus.PENDING.value,
                                        server_default=RegStatus.PENDING.value)
    source: Mapped[str] = mapped_column(String(20), default=RegSource.ONLINE.value,
                                        server_default=RegSource.ONLINE.value)

    # QR không lưu token. Token = "QR1.<registration_id>.<HMAC(id:qr_version)>"
    # (xem qr_token.py). Thu hồi / cấp lại: tăng qr_version.
    qr_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    qr_active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    rejection_reason: Mapped[str | None] = mapped_column(String(255))

    registration_time: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now())

    event: Mapped[Event] = relationship(back_populates="registrations")
    attendee: Mapped[User] = relationship(back_populates="registrations",
                                          foreign_keys=[attendee_id])
    checkin: Mapped["CheckinLog | None"] = relationship(
        back_populates="registration", uselist=False, cascade="all, delete-orphan")


# =============================================================================
# 8. Checkin_Logs  (chỉ lượt thành công; UNIQUE registration_id = chống trùng vé)
# =============================================================================
class CheckinLog(Base):
    __tablename__ = "Checkin_Logs"
    __table_args__ = (
        CheckConstraint(_in("method", CheckinMethod), name="chk_checkin_method"),
    )

    log_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    registration_id: Mapped[int] = mapped_column(
        ForeignKey("Registrations.registration_id", ondelete="CASCADE"), unique=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("Users.user_id", ondelete="RESTRICT"))

    method: Mapped[str] = mapped_column(String(20))
    gate: Mapped[str | None] = mapped_column(String(50))
    is_late: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    note: Mapped[str | None] = mapped_column(String(255))

    scanned_at: Mapped[datetime | None] = mapped_column(DateTime)
    checkin_time: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    registration: Mapped[Registration] = relationship(back_populates="checkin")
    staff: Mapped[User] = relationship(foreign_keys=[staff_id])


# =============================================================================
# 9. Checkin_Attempts  (mọi lượt quét, kể cả thất bại)
# =============================================================================
class CheckinAttempt(Base):
    __tablename__ = "Checkin_Attempts"
    __table_args__ = (
        CheckConstraint(_in("method", CheckinMethod), name="chk_attempt_method"),
        CheckConstraint(_in("result", AttemptResult), name="chk_attempt_result"),
        Index("idx_attempt_event_time", "event_id", "scanned_at"),
    )

    attempt_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("Events.event_id", ondelete="CASCADE"))
    staff_id: Mapped[int] = mapped_column(ForeignKey("Users.user_id", ondelete="RESTRICT"))
    registration_id: Mapped[int | None] = mapped_column(
        ForeignKey("Registrations.registration_id", ondelete="SET NULL"))

    method: Mapped[str] = mapped_column(String(20))
    result: Mapped[str] = mapped_column(String(30))
    gate: Mapped[str | None] = mapped_column(String(50))
    client_scan_id: Mapped[str | None] = mapped_column(CHAR(36), unique=True)

    scanned_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# =============================================================================
# 10. Notifications
# =============================================================================
class Notification(Base):
    __tablename__ = "Notifications"
    __table_args__ = (
        CheckConstraint(_in("type", NotiType), name="chk_noti_type"),
        CheckConstraint("channel IN ('Email')", name="chk_noti_channel"),
        CheckConstraint(_in("status", NotiStatus), name="chk_noti_status"),
        Index("idx_noti_status", "status", "created_at"),
    )

    notification_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    recipient_email: Mapped[str] = mapped_column(String(100))
    registration_id: Mapped[int | None] = mapped_column(
        ForeignKey("Registrations.registration_id", ondelete="CASCADE"))

    type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(150))
    content: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(20), default="Email", server_default="Email")

    status: Mapped[str] = mapped_column(String(20), default=NotiStatus.PENDING.value,
                                        server_default=NotiStatus.PENDING.value)
    retry_count: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)


# =============================================================================
# 11. Audit_Log
# =============================================================================
class AuditLog(Base):
    __tablename__ = "Audit_Log"
    __table_args__ = (
        Index("idx_audit_created", "created_at"),
    )

    log_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("Users.user_id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(100))
    target_table: Mapped[str] = mapped_column(String(50))
    target_id: Mapped[str | None] = mapped_column(String(50))
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
