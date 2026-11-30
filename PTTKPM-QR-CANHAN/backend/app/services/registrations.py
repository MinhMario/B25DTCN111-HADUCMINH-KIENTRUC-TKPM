"""Dịch vụ Đăng ký tham dự, Danh sách chờ, Vé QR, Import & Walk-in (Mục 4 API_QR_Event.md)."""
from __future__ import annotations

import csv
import io
import re
from datetime import timedelta

import openpyxl
from fastapi import UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import config
from app.db import row_lock_guard
from app.errors import AppError
from app.models import (
    AttendeeProfile,
    CheckinLog,
    Event,
    EventStatus,
    NotiType,
    PasswordResetToken,
    RegSource,
    RegStatus,
    Registration,
    Role,
    User,
    UserStatus,
)
from app.qr_token import make_qr_token
from app.schemas import (
    ImportResultOut,
    ImportRowError,
    Page,
    QRTicketAttendeeInfo,
    QRTicketEventInfo,
    QRTicketOut,
    RegistrationOut,
    WalkInRequest,
)
from app.security import generate_secret_token, make_unusable_password_hash, sha256_hex
from app.services import notify
from app.services.common import get_setting_int, paginate_stmt
from app.services.events import count_occupied_slots, promote_waitlist
from app.time_utils import now_vn

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

ACTIVE_REG_STATUSES = {
    RegStatus.PENDING.value,
    RegStatus.REGISTERED.value,
    RegStatus.WAITLISTED.value,
    RegStatus.CHECKED_IN.value,
}


def _require_qr_secret() -> str:
    if not config.qr_secret_key:
        raise RuntimeError("Thiếu biến môi trường QR_SECRET_KEY / SECRET_KEY")
    return config.qr_secret_key


def registration_to_out(db: Session, reg: Registration) -> RegistrationOut:
    event = reg.event or db.get(Event, reg.event_id)
    attendee = reg.attendee or db.get(User, reg.attendee_id)
    profile = attendee.profile if attendee else None
    checkin = reg.checkin or db.execute(
        select(CheckinLog).where(CheckinLog.registration_id == reg.registration_id)
    ).scalar_one_or_none()

    return RegistrationOut(
        registration_id=reg.registration_id,
        event_id=reg.event_id,
        event_name=event.event_name if event else None,
        start_time=event.start_time if event else None,
        end_time=event.end_time if event else None,
        location=event.location if event else None,
        event_status=event.status if event else None,
        attendee_id=reg.attendee_id,
        full_name=attendee.full_name if attendee else None,
        email=attendee.email if attendee else None,
        phone=attendee.phone if attendee else None,
        student_code=profile.student_code if profile else None,
        organization=profile.organization if profile else None,
        status=reg.status,
        source=reg.source,
        qr_active=reg.qr_active,
        rejection_reason=reg.rejection_reason,
        registration_time=reg.registration_time,
        checkin_time=checkin.checkin_time if checkin else None,
    )


def _check_registration_access(db: Session, reg: Registration, viewer: User) -> Event:
    event = db.get(Event, reg.event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if viewer.role == Role.ATTENDEE.value:
        if reg.attendee_id != viewer.user_id:
            raise AppError(403, "FORBIDDEN", "Bạn chỉ được truy cập đăng ký của chính mình")
    elif viewer.role == Role.ORGANIZER.value:
        if event.organizer_id != viewer.user_id:
            raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    elif viewer.role != Role.ADMIN.value:
        raise AppError(403, "FORBIDDEN", "Bạn không có quyền truy cập đăng ký này")
    return event


def register_for_event(db: Session, attendee: User, event_id: int) -> RegistrationOut:
    if not attendee.is_verified:
        raise AppError(403, "EMAIL_NOT_VERIFIED", "Tài khoản chưa xác thực email")

    with row_lock_guard(db):
        return _register_for_event_locked(db, attendee, event_id)


def _register_for_event_locked(db: Session, attendee: User, event_id: int) -> RegistrationOut:
    event = db.execute(select(Event).where(Event.event_id == event_id).with_for_update()).scalar_one_or_none()
    if event is None or event.status == EventStatus.DRAFT.value:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    now = now_vn()
    if event.status not in (EventStatus.UPCOMING.value, EventStatus.ONGOING.value):
        raise AppError(409, "REGISTRATION_CLOSED", "Sự kiện không còn mở đăng ký")
    if now >= event.end_time:
        raise AppError(409, "REGISTRATION_CLOSED", "Sự kiện đã kết thúc")
    if event.registration_deadline is not None and now > event.registration_deadline:
        raise AppError(409, "REGISTRATION_CLOSED", "Đã quá hạn đăng ký tham dự sự kiện")

    existing = db.execute(
        select(Registration)
        .where(Registration.event_id == event_id, Registration.attendee_id == attendee.user_id)
        .with_for_update()
    ).scalar_one_or_none()

    if existing is not None and existing.status in ACTIVE_REG_STATUSES:
        raise AppError(409, "ALREADY_REGISTERED", "Bạn đã đăng ký sự kiện này")

    occupied = count_occupied_slots(db, event_id)
    has_slot = event.max_attendees is None or occupied < event.max_attendees

    if has_slot:
        if event.require_approval:
            target_status = RegStatus.PENDING.value
            qr_active = False
        else:
            target_status = RegStatus.REGISTERED.value
            qr_active = True
    else:
        target_status = RegStatus.WAITLISTED.value
        qr_active = False

    if existing is not None:
        # Dùng lại dòng cũ đã Cancelled / Rejected
        existing.status = target_status
        existing.source = RegSource.ONLINE.value
        existing.qr_active = qr_active
        existing.rejection_reason = None
        existing.registration_time = now
        existing.updated_at = now
        reg = existing
    else:
        reg = Registration(
            event_id=event_id,
            attendee_id=attendee.user_id,
            status=target_status,
            source=RegSource.ONLINE.value,
            qr_version=0,
            qr_active=qr_active,
            rejection_reason=None,
            registration_time=now,
            updated_at=now,
        )
        db.add(reg)

    db.flush()

    notify.queue_email(
        db,
        recipient_email=attendee.email,
        registration_id=reg.registration_id,
        noti_type=NotiType.REGISTRATION_CONFIRM,
        title=f"[{event.event_name}] Xác nhận tiếp nhận đăng ký ({target_status})",
        content=(
            f"Xin chào {attendee.full_name}, đăng ký tham dự sự kiện '{event.event_name}' "
            f"của bạn đang ở trạng thái: {target_status}."
        ),
    )
    if target_status == RegStatus.REGISTERED.value:
        notify.queue_email(
            db,
            recipient_email=attendee.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.QR_CONFIRMATION,
            title=f"[{event.event_name}] Vé điện tử QR của bạn",
            content=(
                f"Xin chào {attendee.full_name}, vé điện tử QR tham dự sự kiện '{event.event_name}' "
                "đã sẵn sàng."
            ),
        )

    db.commit()
    db.refresh(reg)
    return registration_to_out(db, reg)


def get_registration_detail(db: Session, registration_id: int, viewer: User) -> RegistrationOut:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")
    _check_registration_access(db, reg, viewer)
    return registration_to_out(db, reg)


def list_my_registrations(
    db: Session,
    attendee: User,
    *,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[RegistrationOut]:
    stmt = (
        select(Registration)
        .where(Registration.attendee_id == attendee.user_id)
        .order_by(Registration.registration_time.desc(), Registration.registration_id.desc())
    )
    if status:
        stmt = stmt.where(Registration.status == status)
    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[registration_to_out(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def list_event_registrations(
    db: Session,
    organizer: User,
    event_id: int,
    *,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[RegistrationOut]:
    event = db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")

    stmt = (
        select(Registration)
        .join(User, User.user_id == Registration.attendee_id)
        .outerjoin(AttendeeProfile, AttendeeProfile.user_id == User.user_id)
        .where(Registration.event_id == event_id)
        .order_by(Registration.registration_time.asc(), Registration.registration_id.asc())
    )
    if status:
        stmt = stmt.where(Registration.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                User.full_name.ilike(kw),
                User.email.ilike(kw),
                AttendeeProfile.student_code.ilike(kw),
            )
        )
    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[registration_to_out(db, r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def cancel_registration(
    db: Session,
    registration_id: int,
    actor: User,
    reason: str | None = None,
) -> RegistrationOut:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = db.execute(select(Event).where(Event.event_id == reg.event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    if actor.role == Role.ATTENDEE.value:
        if reg.attendee_id != actor.user_id:
            raise AppError(403, "FORBIDDEN", "Bạn chỉ được hủy đăng ký của chính mình")
    elif actor.role == Role.ORGANIZER.value:
        if event.organizer_id != actor.user_id:
            raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    else:
        raise AppError(403, "FORBIDDEN", "Bạn không có quyền hủy đăng ký")

    reg = db.execute(
        select(Registration).where(Registration.registration_id == registration_id).with_for_update()
    ).scalar_one()

    if reg.status == RegStatus.CHECKED_IN.value:
        raise AppError(409, "CANCEL_NOT_ALLOWED", "Không thể hủy đăng ký đã điểm danh (Checked_in)")
    if reg.status in (RegStatus.CANCELLED.value, RegStatus.REJECTED.value):
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Đăng ký đã bị hủy hoặc đã bị từ chối")

    now = now_vn()
    if actor.role == Role.ATTENDEE.value and reg.status == RegStatus.REGISTERED.value:
        cancel_hours = get_setting_int(db, "CANCEL_HOURS_BEFORE_EVENT")
        if event.start_time - now < timedelta(hours=cancel_hours):
            raise AppError(
                409,
                "CANCEL_TOO_LATE",
                f"Chỉ được tự hủy trước khi sự kiện bắt đầu ít nhất {cancel_hours} giờ",
            )

    was_occupying = reg.status in (RegStatus.PENDING.value, RegStatus.REGISTERED.value)

    # Cập nhật đồng thời qr_active = False trước/cùng status = Cancelled để thỏa chk_reg_qr_only_valid
    reg.qr_active = False
    reg.qr_version += 1
    reg.status = RegStatus.CANCELLED.value
    if reason and reason.strip():
        reg.rejection_reason = reason.strip()
    reg.updated_at = now
    db.flush()

    attendee = db.get(User, reg.attendee_id)
    if attendee:
        notify.queue_email(
            db,
            recipient_email=attendee.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.REGISTRATION_CANCELLED,
            title=f"[{event.event_name}] Đăng ký tham dự đã bị hủy",
            content=(
                f"Xin chào {attendee.full_name}, đăng ký sự kiện '{event.event_name}' của bạn đã bị hủy."
            ),
        )

    if was_occupying and event.status in (EventStatus.UPCOMING.value, EventStatus.ONGOING.value):
        promote_waitlist(db, event)

    db.commit()
    db.refresh(reg)
    return registration_to_out(db, reg)


def approve_registration(db: Session, organizer: User, registration_id: int) -> RegistrationOut:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = db.execute(select(Event).where(Event.event_id == reg.event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Không thể duyệt đăng ký cho sự kiện đã kết thúc hoặc đã hủy")

    reg = db.execute(
        select(Registration).where(Registration.registration_id == registration_id).with_for_update()
    ).scalar_one()
    if reg.status != RegStatus.PENDING.value:
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Chỉ duyệt được đăng ký đang ở trạng thái Pending")

    now = now_vn()
    reg.status = RegStatus.REGISTERED.value
    reg.qr_active = True
    reg.rejection_reason = None
    reg.updated_at = now
    db.flush()

    attendee = db.get(User, reg.attendee_id)
    if attendee:
        notify.queue_email(
            db,
            recipient_email=attendee.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.REGISTRATION_APPROVED,
            title=f"[{event.event_name}] Đăng ký tham dự đã được phê duyệt",
            content=f"Xin chào {attendee.full_name}, đăng ký sự kiện '{event.event_name}' đã được phê duyệt.",
        )
        notify.queue_email(
            db,
            recipient_email=attendee.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.QR_CONFIRMATION,
            title=f"[{event.event_name}] Vé điện tử QR của bạn",
            content=f"Xin chào {attendee.full_name}, vé QR tham dự '{event.event_name}' đã được cấp.",
        )

    db.commit()
    db.refresh(reg)
    return registration_to_out(db, reg)


def reject_registration(
    db: Session,
    organizer: User,
    registration_id: int,
    reason: str | None,
) -> RegistrationOut:
    clean_reason = reason.strip() if reason else ""
    if not clean_reason:
        raise AppError(400, "INVALID_FIELD", "Vui lòng nhập lý do từ chối đăng ký")

    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = db.execute(select(Event).where(Event.event_id == reg.event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Sự kiện đã kết thúc hoặc đã hủy")

    reg = db.execute(
        select(Registration).where(Registration.registration_id == registration_id).with_for_update()
    ).scalar_one()
    if reg.status != RegStatus.PENDING.value:
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Chỉ từ chối được đăng ký đang ở trạng thái Pending")

    now = now_vn()
    reg.qr_active = False
    reg.qr_version += 1
    reg.status = RegStatus.REJECTED.value
    reg.rejection_reason = clean_reason
    reg.updated_at = now
    db.flush()

    attendee = db.get(User, reg.attendee_id)
    if attendee:
        notify.queue_email(
            db,
            recipient_email=attendee.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.REGISTRATION_REJECTED,
            title=f"[{event.event_name}] Đăng ký tham dự bị từ chối",
            content=(
                f"Xin chào {attendee.full_name}, đăng ký tham dự '{event.event_name}' "
                f"không được duyệt. Lý do: {clean_reason}."
            ),
        )

    if event.status in (EventStatus.UPCOMING.value, EventStatus.ONGOING.value):
        promote_waitlist(db, event)

    db.commit()
    db.refresh(reg)
    return registration_to_out(db, reg)


# =============================================================================
# Vé điện tử QR (Bước 3)
# =============================================================================
def get_qr_ticket(db: Session, registration_id: int, viewer: User) -> QRTicketOut:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = _check_registration_access(db, reg, viewer)
    if reg.status not in (RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value) or not reg.qr_active:
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Đăng ký này hiện không có vé QR hợp lệ")

    attendee = db.get(User, reg.attendee_id)
    assert attendee is not None
    token = make_qr_token(_require_qr_secret(), reg.registration_id, reg.qr_version)
    return QRTicketOut(
        registration_id=reg.registration_id,
        event=QRTicketEventInfo(
            event_id=event.event_id,
            event_name=event.event_name,
            start_time=event.start_time,
            location=event.location,
        ),
        attendee=QRTicketAttendeeInfo(full_name=attendee.full_name),
        qr_token=token,
    )


def regenerate_qr(db: Session, organizer: User, registration_id: int) -> QRTicketOut:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = db.get(Event, reg.event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Sự kiện đã kết thúc hoặc đã hủy")

    if reg.status not in (RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value) or not reg.qr_active:
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Chỉ cấp lại QR cho đăng ký đang hợp lệ")

    reg.qr_version += 1
    reg.qr_active = True
    reg.updated_at = now_vn()
    db.flush()

    attendee = db.get(User, reg.attendee_id)
    assert attendee is not None
    notify.queue_email(
        db,
        recipient_email=attendee.email,
        registration_id=reg.registration_id,
        noti_type=NotiType.QR_RESEND,
        title=f"[{event.event_name}] Mã QR mới của bạn (mã cũ đã thu hồi)",
        content=(
            f"Xin chào {attendee.full_name}, Ban tổ chức đã cấp lại mã QR mới cho sự kiện "
            f"'{event.event_name}'. Mã QR trước đây không còn hiệu lực."
        ),
    )
    db.commit()
    db.refresh(reg)
    return get_qr_ticket(db, reg.registration_id, organizer)


def resend_qr(db: Session, organizer: User, registration_id: int) -> None:
    reg = db.get(Registration, registration_id)
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký")

    event = db.get(Event, reg.event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")

    if reg.status not in (RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value) or not reg.qr_active:
        raise AppError(409, "INVALID_REGISTRATION_STATUS", "Đăng ký không có vé QR hợp lệ để gửi lại")

    attendee = db.get(User, reg.attendee_id)
    assert attendee is not None
    notify.queue_email(
        db,
        recipient_email=attendee.email,
        registration_id=reg.registration_id,
        noti_type=NotiType.QR_RESEND,
        title=f"[{event.event_name}] Gửi lại vé điện tử QR",
        content=f"Xin chào {attendee.full_name}, đây là vé điện tử QR hiện tại cho sự kiện '{event.event_name}'.",
    )
    db.commit()


# =============================================================================
# Import Excel/CSV & Walk-in (Mục 4.5)
# =============================================================================
def _get_or_create_attendee_account(
    db: Session,
    *,
    full_name: str,
    email: str,
    phone: str | None = None,
    student_code: str | None = None,
    organization: str | None = None,
) -> User:
    norm_email = email.strip().lower()
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is not None:
        if student_code or organization:
            profile = user.profile
            if profile is None:
                profile = AttendeeProfile(
                    user_id=user.user_id,
                    student_code=student_code,
                    organization=organization,
                )
                db.add(profile)
            else:
                if student_code and not profile.student_code:
                    profile.student_code = student_code
                if organization and not profile.organization:
                    profile.organization = organization
        return user

    now = now_vn()
    user = User(
        full_name=full_name,
        email=norm_email,
        password_hash=make_unusable_password_hash(),
        phone=phone,
        role=Role.ATTENDEE.value,
        status=UserStatus.ACTIVE.value,
        is_verified=False,
        must_change_password=False,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    db.flush()

    db.add(
        AttendeeProfile(
            user_id=user.user_id,
            student_code=student_code,
            organization=organization,
        )
    )

    reset_minutes = get_setting_int(db, "RESET_TOKEN_EXPIRY_MINUTES")
    raw_reset = generate_secret_token()
    db.add(
        PasswordResetToken(
            user_id=user.user_id,
            reset_token=sha256_hex(raw_reset),
            expires_at=now + timedelta(minutes=reset_minutes),
            created_at=now,
        )
    )
    notify.queue_email(
        db,
        recipient_email=user.email,
        noti_type=NotiType.PASSWORD_RESET,
        title="Thiết lập mật khẩu tài khoản tham dự sự kiện",
        content=f"Tài khoản tham dự sự kiện cho {user.full_name} đã được khởi tạo.",
        secret_body=(
            f"Xin chào {user.full_name},\n\n"
            f"Ban tổ chức đã thêm bạn vào danh sách tham dự sự kiện.\n"
            f"Nếu muốn đăng nhập hệ thống, vui lòng dùng mã đặt mật khẩu: {raw_reset}\n"
            "Lưu ý: Bạn vẫn nhận được vé QR trong email riêng mà không cần đăng nhập."
        ),
    )
    return user


def _normalize_header(h: object) -> str:
    if h is None:
        return ""
    s = str(h).strip().lower()
    s = re.sub(r"[\s_-]+", "_", s)
    return s


def _parse_tabular_upload(filename: str, raw_bytes: bytes) -> list[tuple[int, dict[str, str]]]:
    lower_name = (filename or "").lower()
    rows_raw: list[list[object]] = []

    if lower_name.endswith(".csv"):
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AppError(400, "INVALID_FILE", "File CSV phải dùng bảng mã UTF-8") from exc
        reader = csv.reader(io.StringIO(text))
        rows_raw = [list(r) for r in reader]
    elif lower_name.endswith(".xlsx"):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            assert ws is not None
            rows_raw = [list(r) for r in ws.iter_rows(values_only=True)]
            wb.close()
        except Exception as exc:
            raise AppError(400, "INVALID_FILE", "File Excel không hợp lệ") from exc
    else:
        raise AppError(400, "INVALID_FILE", "Chỉ hỗ trợ định dạng .xlsx hoặc .csv")

    if not rows_raw:
        raise AppError(400, "INVALID_FILE", "File danh sách trống")

    headers = [_normalize_header(c) for c in rows_raw[0]]
    name_aliases = {"full_name", "fullname", "ho_ten", "họ_tên", "hoten", "ten", "name"}
    email_aliases = {"email", "e_mail", "mail"}
    code_aliases = {"student_code", "studentcode", "ma_sv", "mã_sv", "masv", "mssv"}

    name_idx = next((i for i, h in enumerate(headers) if h in name_aliases), None)
    email_idx = next((i for i, h in enumerate(headers) if h in email_aliases), None)
    code_idx = next((i for i, h in enumerate(headers) if h in code_aliases), None)

    if name_idx is None or email_idx is None:
        raise AppError(400, "INVALID_FILE", "File phải có cột bắt buộc: họ tên (full_name) và email")

    parsed: list[tuple[int, dict[str, str]]] = []
    for row_num, values in enumerate(rows_raw[1:], start=2):
        if not values or all(v is None or str(v).strip() == "" for v in values):
            continue
        get_cell = lambda idx: str(values[idx]).strip() if idx is not None and idx < len(values) and values[idx] is not None else ""
        parsed.append(
            (
                row_num,
                {
                    "full_name": get_cell(name_idx),
                    "email": get_cell(email_idx),
                    "student_code": get_cell(code_idx),
                },
            )
        )
    return parsed


async def import_registrations(
    db: Session,
    organizer: User,
    event_id: int,
    upload: UploadFile,
) -> ImportResultOut:
    event = db.execute(select(Event).where(Event.event_id == event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Không thể import vào sự kiện đã kết thúc hoặc đã hủy")

    raw_bytes = await upload.read(5 * 1024 * 1024 + 1)
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise AppError(413, "FILE_TOO_LARGE", "File import vượt quá giới hạn 5 MB")

    rows = _parse_tabular_upload(upload.filename or "", raw_bytes)
    occupied = count_occupied_slots(db, event.event_id)
    created = 0
    skipped_existing = 0
    errors: list[ImportRowError] = []
    seen_emails_in_file: set[str] = set()
    now = now_vn()

    for row_num, item in rows:
        full_name = item["full_name"]
        email = item["email"].lower()
        student_code = item["student_code"] or None

        if not full_name:
            errors.append(ImportRowError(row=row_num, reason="Thiếu họ tên"))
            continue
        if not email or not EMAIL_RE.match(email):
            errors.append(ImportRowError(row=row_num, reason="Email không hợp lệ"))
            continue
        if email in seen_emails_in_file:
            skipped_existing += 1
            continue
        seen_emails_in_file.add(email)

        existing_user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        existing_reg: Registration | None = None
        if existing_user is not None:
            existing_reg = db.execute(
                select(Registration).where(
                    Registration.event_id == event.event_id,
                    Registration.attendee_id == existing_user.user_id,
                )
            ).scalar_one_or_none()
            if existing_reg is not None and existing_reg.status in ACTIVE_REG_STATUSES:
                skipped_existing += 1
                continue

        if event.max_attendees is not None and occupied >= event.max_attendees:
            errors.append(ImportRowError(row=row_num, reason="EVENT_FULL"))
            continue

        user = _get_or_create_attendee_account(
            db,
            full_name=full_name,
            email=email,
            student_code=student_code,
        )

        if existing_reg is not None:
            existing_reg.status = RegStatus.REGISTERED.value
            existing_reg.source = RegSource.IMPORT.value
            existing_reg.qr_active = True
            existing_reg.rejection_reason = None
            existing_reg.registration_time = now
            existing_reg.updated_at = now
            reg = existing_reg
        else:
            reg = Registration(
                event_id=event.event_id,
                attendee_id=user.user_id,
                status=RegStatus.REGISTERED.value,
                source=RegSource.IMPORT.value,
                qr_version=0,
                qr_active=True,
                registration_time=now,
                updated_at=now,
            )
            db.add(reg)
        db.flush()

        notify.queue_email(
            db,
            recipient_email=user.email,
            registration_id=reg.registration_id,
            noti_type=NotiType.QR_CONFIRMATION,
            title=f"[{event.event_name}] Vé điện tử QR tham dự sự kiện",
            content=(
                f"Xin chào {user.full_name}, bạn đã được Ban tổ chức thêm vào danh sách tham dự "
                f"sự kiện '{event.event_name}'."
            ),
        )
        occupied += 1
        created += 1

    db.commit()
    return ImportResultOut(created=created, skipped_existing=skipped_existing, errors=errors)


def walk_in_registration(
    db: Session,
    organizer: User,
    event_id: int,
    payload: WalkInRequest,
) -> RegistrationOut:
    event = db.execute(select(Event).where(Event.event_id == event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value, EventStatus.DRAFT.value):
        raise AppError(409, "REGISTRATION_CLOSED", "Sự kiện hiện không cho phép đăng ký tại chỗ")

    full_name = payload.full_name.strip()
    if not full_name:
        raise AppError(400, "INVALID_FIELD", "Họ tên không được để trống")

    occupied = count_occupied_slots(db, event.event_id)
    if event.max_attendees is not None and occupied >= event.max_attendees:
        raise AppError(409, "EVENT_FULL", "Sự kiện đã hết chỗ")

    user = _get_or_create_attendee_account(
        db,
        full_name=full_name,
        email=payload.email,
        phone=payload.phone.strip() if payload.phone else None,
        student_code=payload.student_code.strip() if payload.student_code else None,
        organization=payload.organization.strip() if payload.organization else None,
    )

    existing = db.execute(
        select(Registration)
        .where(Registration.event_id == event.event_id, Registration.attendee_id == user.user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if existing is not None and existing.status in ACTIVE_REG_STATUSES:
        raise AppError(409, "ALREADY_REGISTERED", "Người tham dự này đã có đăng ký còn hiệu lực")

    now = now_vn()
    if existing is not None:
        existing.status = RegStatus.REGISTERED.value
        existing.source = RegSource.WALK_IN.value
        existing.qr_active = True
        existing.rejection_reason = None
        existing.registration_time = now
        existing.updated_at = now
        reg = existing
    else:
        reg = Registration(
            event_id=event.event_id,
            attendee_id=user.user_id,
            status=RegStatus.REGISTERED.value,
            source=RegSource.WALK_IN.value,
            qr_version=0,
            qr_active=True,
            registration_time=now,
            updated_at=now,
        )
        db.add(reg)
    db.flush()

    notify.queue_email(
        db,
        recipient_email=user.email,
        registration_id=reg.registration_id,
        noti_type=NotiType.QR_CONFIRMATION,
        title=f"[{event.event_name}] Vé điện tử QR (Đăng ký tại chỗ)",
        content=f"Xin chào {user.full_name}, đăng ký tại chỗ cho sự kiện '{event.event_name}' đã hoàn tất.",
    )
    db.commit()
    db.refresh(reg)
    return registration_to_out(db, reg)
