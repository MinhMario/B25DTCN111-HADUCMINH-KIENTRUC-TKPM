"""Pydantic schemas cho toàn bộ request / response của API_QR_Event.md (bản 2.2)."""
from __future__ import annotations

from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_serializer

T = TypeVar("T")


class VNBaseModel(BaseModel):
    """Base model chuẩn hóa xuất JSON datetime theo YYYY-MM-DDTHH:MM:SS (giờ Việt Nam)."""

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*", when_used="json")
    def _serialize_dt(self, value):
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%dT%H:%M:%S")
        return value


class Page(VNBaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class MessageOut(VNBaseModel):
    message: str
    dev_token: str | None = None


# =============================================================================
# 1. Auth & Users/me
# =============================================================================
class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    phone: str | None = Field(default=None, max_length=15)
    student_code: str | None = Field(default=None, max_length=30)
    organization: str | None = Field(default=None, max_length=150)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=1)


class EmailOnlyRequest(BaseModel):
    email: EmailStr


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class LoginResponse(VNBaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    must_change_password: bool


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)


class UpdateProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=15)
    student_code: str | None = Field(default=None, max_length=30)
    organization: str | None = Field(default=None, max_length=150)


class UserOut(VNBaseModel):
    user_id: int
    full_name: str
    email: str
    phone: str | None = None
    role: str
    status: str
    is_verified: bool
    must_change_password: bool
    student_code: str | None = None
    organization: str | None = None
    last_login_at: datetime | None = None
    created_at: datetime
    dev_token: str | None = None


# =============================================================================
# 2. Admin
# =============================================================================
class AdminCreateUserRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=15)
    role: str = Field(..., min_length=1, max_length=20)


class AdminStatusUpdateRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=20)


class AdminRoleUpdateRequest(BaseModel):
    role: str = Field(..., min_length=1, max_length=20)


class SettingOut(VNBaseModel):
    setting_key: str
    setting_value: str
    description: str | None = None
    updated_by: int | None = None
    updated_at: datetime


class SettingUpdateRequest(BaseModel):
    setting_value: str = Field(..., min_length=1, max_length=255)


class AuditLogOut(VNBaseModel):
    log_id: int
    user_id: int | None = None
    action: str
    target_table: str
    target_id: str | None = None
    detail: str | None = None
    created_at: datetime


class CancelEventRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class AdminOverviewOut(VNBaseModel):
    total_events: int
    events_by_status: dict[str, int]
    total_registrations: int
    total_checked_in: int
    attendance_rate: float
    total_users: int


# =============================================================================
# 3. Events
# =============================================================================
class MyRegistrationBrief(VNBaseModel):
    registration_id: int
    status: str


class EventCreateRequest(BaseModel):
    event_name: str = Field(..., max_length=200)
    description: str | None = None
    banner_url: str | None = Field(default=None, max_length=255)
    location: str = Field(..., max_length=200)
    start_time: datetime
    end_time: datetime
    registration_deadline: datetime | None = None
    max_attendees: int | None = None
    require_approval: bool = False


class EventUpdateRequest(BaseModel):
    event_name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    banner_url: str | None = Field(default=None, max_length=255)
    location: str | None = Field(default=None, max_length=200)
    start_time: datetime | None = None
    end_time: datetime | None = None
    registration_deadline: datetime | None = None
    max_attendees: int | None = None
    require_approval: bool | None = None


class EventOut(VNBaseModel):
    event_id: int
    event_name: str
    description: str | None = None
    banner_url: str | None = None
    location: str
    organizer_id: int
    organizer_name: str | None = None
    start_time: datetime
    end_time: datetime
    registration_deadline: datetime | None = None
    max_attendees: int | None = None
    remaining_slots: int | None = None
    require_approval: bool
    status: str
    cancel_reason: str | None = None
    my_registration: MyRegistrationBrief | None = None
    created_at: datetime
    updated_at: datetime


class BannerUploadOut(VNBaseModel):
    banner_url: str


class StaffAssignRequest(BaseModel):
    staff_id: int


class StaffMemberOut(VNBaseModel):
    staff_id: int
    full_name: str
    email: str
    phone: str | None = None
    assigned_at: datetime | None = None


# =============================================================================
# 4. Registrations & QR
# =============================================================================
class RegistrationOut(VNBaseModel):
    registration_id: int
    event_id: int
    event_name: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    location: str | None = None
    event_status: str | None = None
    attendee_id: int
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    student_code: str | None = None
    organization: str | None = None
    status: str
    source: str
    qr_active: bool
    rejection_reason: str | None = None
    registration_time: datetime
    checkin_time: datetime | None = None


class RejectRegistrationRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class CancelRegistrationRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class QRTicketEventInfo(VNBaseModel):
    event_id: int
    event_name: str
    start_time: datetime
    location: str


class QRTicketAttendeeInfo(VNBaseModel):
    full_name: str


class QRTicketOut(VNBaseModel):
    registration_id: int
    event: QRTicketEventInfo
    attendee: QRTicketAttendeeInfo
    qr_token: str


class ImportRowError(VNBaseModel):
    row: int
    reason: str


class ImportResultOut(VNBaseModel):
    created: int
    skipped_existing: int
    errors: list[ImportRowError]


class WalkInRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=15)
    student_code: str | None = Field(default=None, max_length=30)
    organization: str | None = Field(default=None, max_length=150)


# =============================================================================
# 5. Checkin, Dashboard & Reports
# =============================================================================
class CheckinScanRequest(BaseModel):
    event_id: int
    qr_token: str
    gate: str | None = Field(default=None, max_length=50)
    client_scan_id: str | None = Field(default=None, max_length=36)


class CheckinManualRequest(BaseModel):
    event_id: int
    registration_id: int
    gate: str | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=255)


class CheckinAttendeeBrief(VNBaseModel):
    full_name: str
    email: str


class CheckinResponseOut(VNBaseModel):
    valid: bool
    code: str
    message: str
    attendee: CheckinAttendeeBrief | None = None
    is_late: bool | None = None
    log_id: int | None = None


class OfflineScanItem(BaseModel):
    event_id: int
    qr_token: str
    gate: str | None = Field(default=None, max_length=50)
    scanned_at: datetime
    client_scan_id: str = Field(..., min_length=1, max_length=36)


class OfflineSyncRequest(BaseModel):
    scans: list[OfflineScanItem]


class OfflineSyncResultItem(VNBaseModel):
    client_scan_id: str
    valid: bool
    code: str
    message: str | None = None
    is_late: bool | None = None


class OfflineSyncOut(VNBaseModel):
    results: list[OfflineSyncResultItem]


class UndoCheckinRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


class UndoCheckinOut(VNBaseModel):
    registration_id: int
    status: str
    message: str


class CheckinLogItemOut(VNBaseModel):
    log_id: int
    registration_id: int
    full_name: str
    email: str
    staff_id: int
    staff_name: str
    method: str
    gate: str | None = None
    is_late: bool
    note: str | None = None
    scanned_at: datetime | None = None
    checkin_time: datetime


class DashboardEventBrief(VNBaseModel):
    event_id: int
    event_name: str
    status: str


class DashboardSummaryOut(VNBaseModel):
    total_registered: int
    total_checked_in: int
    total_not_checked_in: int
    total_pending: int
    total_waitlisted: int
    attendance_rate: float


class StaffCheckinStatOut(VNBaseModel):
    staff_id: int
    full_name: str
    total_checkins: int
    qr_checkins: int
    manual_checkins: int
    late_checkins: int


class RecentCheckinOut(VNBaseModel):
    full_name: str
    checkin_time: datetime
    method: str
    gate: str | None = None
    is_late: bool


class DashboardOut(VNBaseModel):
    event: DashboardEventBrief
    summary: DashboardSummaryOut
    by_staff: list[StaffCheckinStatOut]
    recent_checkins: list[RecentCheckinOut]


class EventReportSummaryOut(DashboardSummaryOut):
    late_checkins: int


class EventReportAttendeeItem(VNBaseModel):
    registration_id: int
    full_name: str
    email: str
    phone: str | None = None
    student_code: str | None = None
    organization: str | None = None
    status: str
    source: str
    checkin_time: datetime | None = None
    method: str | None = None
    gate: str | None = None
    is_late: bool | None = None


class EventReportOut(VNBaseModel):
    event: DashboardEventBrief
    summary: EventReportSummaryOut
    by_staff: list[StaffCheckinStatOut]
    items: list[EventReportAttendeeItem]


class MyAttendanceItemOut(VNBaseModel):
    registration_id: int
    event_id: int
    event_name: str
    location: str
    start_time: datetime
    end_time: datetime
    checkin_time: datetime
    method: str
    gate: str | None = None
    is_late: bool
