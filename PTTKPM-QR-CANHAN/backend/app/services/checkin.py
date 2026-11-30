"""Dịch vụ Điểm danh QR, Điểm danh thủ công, Đồng bộ Offline & Hoàn tác (Mục 5 API_QR_Event.md)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import config
from app.db import row_lock_guard
from app.errors import AppError
from app.models import (
    AttemptResult,
    AttendeeProfile,
    CheckinAttempt,
    CheckinLog,
    CheckinMethod,
    Event,
    EventStaff,
    EventStatus,
    RegStatus,
    Registration,
    Role,
    User,
)
from app.qr_token import parse_qr_registration_id, verify_qr_token
from app.schemas import (
    CheckinAttendeeBrief,
    CheckinLogItemOut,
    CheckinManualRequest,
    CheckinResponseOut,
    CheckinScanRequest,
    OfflineSyncOut,
    OfflineSyncRequest,
    OfflineSyncResultItem,
    Page,
    UndoCheckinOut,
)
from app.services.common import get_setting_int, paginate_stmt, record_audit
from app.time_utils import normalize_vn_dt, now_vn


def _require_qr_secret() -> str:
    if not config.qr_secret_key:
        raise RuntimeError("Thiếu biến môi trường QR_SECRET_KEY / SECRET_KEY")
    return config.qr_secret_key


def is_staff_assigned(db: Session, event_id: int, staff_id: int) -> bool:
    row = db.execute(
        select(EventStaff.id).where(EventStaff.event_id == event_id, EventStaff.staff_id == staff_id)
    ).scalar_one_or_none()
    return row is not None


def _record_attempt(
    db: Session,
    *,
    event_id: int,
    staff_id: int,
    registration_id: int | None,
    method: str,
    result: str,
    gate: str | None,
    client_scan_id: str | None,
    scanned_at: datetime,
) -> CheckinAttempt:
    attempt = CheckinAttempt(
        event_id=event_id,
        staff_id=staff_id,
        registration_id=registration_id,
        method=method,
        result=result,
        gate=gate,
        client_scan_id=client_scan_id,
        scanned_at=scanned_at,
        created_at=now_vn(),
    )
    db.add(attempt)
    return attempt


def _duplicate_message(db: Session, registration_id: int) -> tuple[str, CheckinLog | None]:
    existing_log = db.execute(
        select(CheckinLog).where(CheckinLog.registration_id == registration_id)
    ).scalar_one_or_none()
    if existing_log is not None:
        hhmm = existing_log.checkin_time.strftime("%H:%M")
        gate_part = f" tại {existing_log.gate}" if existing_log.gate else ""
        return f"Đã điểm danh lúc {hhmm}{gate_part}", existing_log
    return "Vé này đã được điểm danh trước đó", None


def _attendee_brief(db: Session, attendee_id: int) -> CheckinAttendeeBrief | None:
    user = db.get(User, attendee_id)
    if user is None:
        return None
    return CheckinAttendeeBrief(full_name=user.full_name, email=user.email)


def _rebuild_from_existing_attempt(db: Session, attempt: CheckinAttempt) -> CheckinResponseOut:
    code = attempt.result
    valid = code == AttemptResult.SUCCESS.value
    attendee: CheckinAttendeeBrief | None = None
    is_late: bool | None = None
    log_id: int | None = None
    msg = f"Kết quả đã xử lý: {code}"

    if attempt.registration_id is not None:
        reg = db.get(Registration, attempt.registration_id)
        if reg is not None and code in (AttemptResult.SUCCESS.value, AttemptResult.DUPLICATE.value):
            attendee = _attendee_brief(db, reg.attendee_id)
        if code == AttemptResult.SUCCESS.value:
            log = db.execute(
                select(CheckinLog).where(CheckinLog.registration_id == attempt.registration_id)
            ).scalar_one_or_none()
            if log is not None:
                is_late = log.is_late
                log_id = log.log_id
            msg = "Check-in thành công"
        elif code == AttemptResult.DUPLICATE.value:
            msg, _ = _duplicate_message(db, attempt.registration_id)

    return CheckinResponseOut(
        valid=valid,
        code=code,
        message=msg,
        attendee=attendee,
        is_late=is_late,
        log_id=log_id,
    )


def _execute_qr_scan_core(
    db: Session,
    *,
    staff: User,
    event: Event,
    qr_token: str,
    gate: str | None,
    client_scan_id: str | None,
    scanned_at: datetime,
    checkin_time: datetime,
) -> CheckinResponseOut:
    """Thực thi đúng thứ tự 7 kiểm tra ở mục 5.1 API_QR_Event.md."""
    clean_scan_id = client_scan_id.strip() if client_scan_id and client_scan_id.strip() else None

    # Kiểm tra 1: Staff có trong Event_Staff của event_id
    if not is_staff_assigned(db, event.event_id, staff.user_id):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=None,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.STAFF_NOT_ASSIGNED.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=scanned_at,
        )
        db.commit()
        raise AppError(403, "Staff_Not_Assigned", "Bạn không được phân công điểm danh sự kiện này")

    # Kiểm tra 2: client_scan_id đã xử lý rồi -> trả lại kết quả cũ, không ghi thêm
    if clean_scan_id is not None:
        prev = db.execute(
            select(CheckinAttempt).where(CheckinAttempt.client_scan_id == clean_scan_id)
        ).scalar_one_or_none()
        if prev is not None:
            return _rebuild_from_existing_attempt(db, prev)

    # Kiểm tra 3: Tách registration_id, tìm theo khóa chính, kiểm tra chữ ký HMAC với qr_version hiện tại
    parsed_reg_id = parse_qr_registration_id(qr_token)
    reg: Registration | None = db.get(Registration, parsed_reg_id) if parsed_reg_id is not None else None
    secret = _require_qr_secret()
    if reg is None or not verify_qr_token(secret, qr_token, reg.registration_id, reg.qr_version):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id if reg is not None else None,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.INVALID_TOKEN.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.INVALID_TOKEN.value,
            message="Mã QR không hợp lệ hoặc đã bị thu hồi",
        )

    # Kiểm tra 4: Registration thuộc đúng event_id
    if reg.event_id != event.event_id:
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.WRONG_EVENT.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.WRONG_EVENT.value,
            message="Vé QR này thuộc về một sự kiện khác",
        )

    # Kiểm tra 5: status = Checked_in -> Duplicate; không phải Registered hoặc qr_active = 0 -> Not_Valid_Registration
    if reg.status == RegStatus.CHECKED_IN.value:
        dup_msg, _ = _duplicate_message(db, reg.registration_id)
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.DUPLICATE.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.DUPLICATE.value,
            message=dup_msg,
            attendee=_attendee_brief(db, reg.attendee_id),
        )

    if reg.status != RegStatus.REGISTERED.value or not reg.qr_active:
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.NOT_VALID_REGISTRATION.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.NOT_VALID_REGISTRATION.value,
            message="Đăng ký không ở trạng thái hợp lệ để điểm danh",
        )

    # Kiểm tra 6: scanned_at chưa quá end_time + QR_VALID_MINUTES_AFTER_END
    qr_valid_after = get_setting_int(db, "QR_VALID_MINUTES_AFTER_END")
    if scanned_at > event.end_time + timedelta(minutes=qr_valid_after):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.TOKEN_EXPIRED.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.TOKEN_EXPIRED.value,
            message="Mã QR đã hết hạn sau khi sự kiện kết thúc",
        )

    # Kiểm tra 7: Sự kiện không phải Draft/Cancelled, và scanned_at >= start_time - CHECKIN_OPEN_MINUTES_BEFORE
    open_before = get_setting_int(db, "CHECKIN_OPEN_MINUTES_BEFORE")
    if (
        event.status in (EventStatus.DRAFT.value, EventStatus.CANCELLED.value)
        or scanned_at < event.start_time - timedelta(minutes=open_before)
    ):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.EVENT_NOT_OPEN.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.EVENT_NOT_OPEN.value,
            message="Chưa tới giờ mở cổng điểm danh hoặc sự kiện không hoạt động",
        )

    # Đạt cả 7 kiểm tra -> ghi Checkin_Logs + đổi status = Checked_in trong 1 transaction, bắt UNIQUE
    late_after = get_setting_int(db, "LATE_AFTER_MINUTES")
    is_late = scanned_at > event.start_time + timedelta(minutes=late_after)

    try:
        with db.begin_nested():
            locked_reg = db.execute(
                select(Registration)
                .where(Registration.registration_id == reg.registration_id)
                .with_for_update()
            ).scalar_one()
            if locked_reg.status == RegStatus.CHECKED_IN.value:
                raise IntegrityError("duplicate checkin", params=None, orig=Exception("duplicate"))

            log = CheckinLog(
                registration_id=locked_reg.registration_id,
                staff_id=staff.user_id,
                method=CheckinMethod.QR_SCAN.value,
                gate=gate,
                is_late=is_late,
                note=None,
                scanned_at=scanned_at,
                checkin_time=checkin_time,
            )
            db.add(log)
            locked_reg.status = RegStatus.CHECKED_IN.value
            locked_reg.updated_at = checkin_time
            db.flush()
    except IntegrityError:
        dup_msg, _ = _duplicate_message(db, reg.registration_id)
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.QR_SCAN.value,
            result=AttemptResult.DUPLICATE.value,
            gate=gate,
            client_scan_id=clean_scan_id,
            scanned_at=scanned_at,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.DUPLICATE.value,
            message=dup_msg,
            attendee=_attendee_brief(db, reg.attendee_id),
        )

    _record_attempt(
        db,
        event_id=event.event_id,
        staff_id=staff.user_id,
        registration_id=reg.registration_id,
        method=CheckinMethod.QR_SCAN.value,
        result=AttemptResult.SUCCESS.value,
        gate=gate,
        client_scan_id=clean_scan_id,
        scanned_at=scanned_at,
    )
    db.commit()
    return CheckinResponseOut(
        valid=True,
        code=AttemptResult.SUCCESS.value,
        message="Check-in thành công",
        attendee=_attendee_brief(db, reg.attendee_id),
        is_late=is_late,
        log_id=log.log_id,
    )


def scan_qr_online(db: Session, staff: User, payload: CheckinScanRequest) -> CheckinResponseOut:
    with row_lock_guard(db):
        event = db.get(Event, payload.event_id)
        if event is None:
            raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

        now = now_vn()
        gate = payload.gate.strip() if payload.gate else None
        return _execute_qr_scan_core(
            db,
            staff=staff,
            event=event,
            qr_token=payload.qr_token,
            gate=gate,
            client_scan_id=payload.client_scan_id,
            scanned_at=now,
            checkin_time=now,
        )


def manual_checkin(db: Session, staff: User, payload: CheckinManualRequest) -> CheckinResponseOut:
    clean_note = payload.note.strip() if payload.note else ""
    if not clean_note:
        raise AppError(400, "NOTE_REQUIRED", "Điểm danh thủ công bắt buộc phải nhập lý do (note)")

    event = db.get(Event, payload.event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    now = now_vn()
    gate = payload.gate.strip() if payload.gate else None

    # Kiểm tra 1
    if not is_staff_assigned(db, event.event_id, staff.user_id):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=None,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.STAFF_NOT_ASSIGNED.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        raise AppError(403, "Staff_Not_Assigned", "Bạn không được phân công điểm danh sự kiện này")

    reg = db.get(Registration, payload.registration_id)
    if reg is None:
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=None,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.NOT_VALID_REGISTRATION.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.NOT_VALID_REGISTRATION.value,
            message="Không tìm thấy đăng ký tham dự",
        )

    # Kiểm tra 4
    if reg.event_id != event.event_id:
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.WRONG_EVENT.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.WRONG_EVENT.value,
            message="Đăng ký này thuộc sự kiện khác",
        )

    # Kiểm tra 5
    if reg.status == RegStatus.CHECKED_IN.value:
        dup_msg, _ = _duplicate_message(db, reg.registration_id)
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.DUPLICATE.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.DUPLICATE.value,
            message=dup_msg,
            attendee=_attendee_brief(db, reg.attendee_id),
        )

    if reg.status != RegStatus.REGISTERED.value:
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.NOT_VALID_REGISTRATION.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.NOT_VALID_REGISTRATION.value,
            message="Chỉ điểm danh thủ công cho người tham dự ở trạng thái Registered",
        )

    # Kiểm tra 6
    qr_valid_after = get_setting_int(db, "QR_VALID_MINUTES_AFTER_END")
    if now > event.end_time + timedelta(minutes=qr_valid_after):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.TOKEN_EXPIRED.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.TOKEN_EXPIRED.value,
            message="Sự kiện đã quá thời gian điểm danh",
        )

    # Kiểm tra 7
    open_before = get_setting_int(db, "CHECKIN_OPEN_MINUTES_BEFORE")
    if (
        event.status in (EventStatus.DRAFT.value, EventStatus.CANCELLED.value)
        or now < event.start_time - timedelta(minutes=open_before)
    ):
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.EVENT_NOT_OPEN.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.EVENT_NOT_OPEN.value,
            message="Chưa tới giờ mở cổng điểm danh hoặc sự kiện không hoạt động",
        )

    late_after = get_setting_int(db, "LATE_AFTER_MINUTES")
    is_late = now > event.start_time + timedelta(minutes=late_after)

    try:
        with db.begin_nested():
            locked_reg = db.execute(
                select(Registration)
                .where(Registration.registration_id == reg.registration_id)
                .with_for_update()
            ).scalar_one()
            if locked_reg.status == RegStatus.CHECKED_IN.value:
                raise IntegrityError("duplicate manual checkin", params=None, orig=Exception("duplicate"))

            log = CheckinLog(
                registration_id=locked_reg.registration_id,
                staff_id=staff.user_id,
                method=CheckinMethod.MANUAL.value,
                gate=gate,
                is_late=is_late,
                note=clean_note,
                scanned_at=now,
                checkin_time=now,
            )
            db.add(log)
            locked_reg.status = RegStatus.CHECKED_IN.value
            locked_reg.updated_at = now
            db.flush()
    except IntegrityError:
        dup_msg, _ = _duplicate_message(db, reg.registration_id)
        _record_attempt(
            db,
            event_id=event.event_id,
            staff_id=staff.user_id,
            registration_id=reg.registration_id,
            method=CheckinMethod.MANUAL.value,
            result=AttemptResult.DUPLICATE.value,
            gate=gate,
            client_scan_id=None,
            scanned_at=now,
        )
        db.commit()
        return CheckinResponseOut(
            valid=False,
            code=AttemptResult.DUPLICATE.value,
            message=dup_msg,
            attendee=_attendee_brief(db, reg.attendee_id),
        )

    _record_attempt(
        db,
        event_id=event.event_id,
        staff_id=staff.user_id,
        registration_id=reg.registration_id,
        method=CheckinMethod.MANUAL.value,
        result=AttemptResult.SUCCESS.value,
        gate=gate,
        client_scan_id=None,
        scanned_at=now,
    )
    db.commit()
    return CheckinResponseOut(
        valid=True,
        code=AttemptResult.SUCCESS.value,
        message="Check-in thành công",
        attendee=_attendee_brief(db, reg.attendee_id),
        is_late=is_late,
        log_id=log.log_id,
    )


def sync_offline_scans(db: Session, staff: User, payload: OfflineSyncRequest) -> OfflineSyncOut:
    if len(payload.scans) > 200:
        raise AppError(400, "INVALID_VALUE", "Mỗi lần đồng bộ tối đa 200 lượt quét")

    now = now_vn()
    offline_hours = get_setting_int(db, "OFFLINE_SYNC_HOURS_AFTER_END")

    # Kiểm tra trước thời gian quét & phân công để bắt lỗi đầu vào đồng nhất
    for item in payload.scans:
        scan_dt = normalize_vn_dt(item.scanned_at)
        assert scan_dt is not None
        if scan_dt > now:
            raise AppError(
                400,
                "INVALID_SCAN_TIME",
                "Thời điểm quét (scanned_at) không được nằm ở tương lai so với đồng hồ máy chủ",
            )

    results: list[OfflineSyncResultItem] = []
    for item in payload.scans:
        scan_id = item.client_scan_id.strip()
        scan_dt = normalize_vn_dt(item.scanned_at)
        assert scan_dt is not None
        gate = item.gate.strip() if item.gate else None

        event = db.get(Event, item.event_id)
        if event is None:
            raise AppError(404, "EVENT_NOT_FOUND", f"Không tìm thấy sự kiện {item.event_id}")

        if not is_staff_assigned(db, event.event_id, staff.user_id):
            raise AppError(403, "Staff_Not_Assigned", "Bạn không được phân công điểm danh sự kiện này")

        # Kiểm tra idempotency theo client_scan_id trước tiên
        prev = db.execute(
            select(CheckinAttempt).where(CheckinAttempt.client_scan_id == scan_id)
        ).scalar_one_or_none()
        if prev is not None:
            rebuilt = _rebuild_from_existing_attempt(db, prev)
            results.append(
                OfflineSyncResultItem(
                    client_scan_id=scan_id,
                    valid=rebuilt.valid,
                    code=rebuilt.code,
                    message=rebuilt.message,
                    is_late=rebuilt.is_late,
                )
            )
            continue

        # Quá hạn cho phép đồng bộ sau khi kết thúc sự kiện
        if now > event.end_time + timedelta(hours=offline_hours):
            parsed_id = parse_qr_registration_id(item.qr_token)
            reg_obj = db.get(Registration, parsed_id) if parsed_id is not None else None
            _record_attempt(
                db,
                event_id=event.event_id,
                staff_id=staff.user_id,
                registration_id=reg_obj.registration_id if reg_obj else None,
                method=CheckinMethod.QR_SCAN.value,
                result=AttemptResult.TOKEN_EXPIRED.value,
                gate=gate,
                client_scan_id=scan_id,
                scanned_at=scan_dt,
            )
            db.commit()
            results.append(
                OfflineSyncResultItem(
                    client_scan_id=scan_id,
                    valid=False,
                    code=AttemptResult.TOKEN_EXPIRED.value,
                    message="Quá thời hạn đồng bộ offline, vui lòng liên hệ Organizer",
                )
            )
            continue

        res = _execute_qr_scan_core(
            db,
            staff=staff,
            event=event,
            qr_token=item.qr_token,
            gate=gate,
            client_scan_id=scan_id,
            scanned_at=scan_dt,
            checkin_time=now,
        )
        results.append(
            OfflineSyncResultItem(
                client_scan_id=scan_id,
                valid=res.valid,
                code=res.code,
                message=res.message,
                is_late=res.is_late,
            )
        )

    return OfflineSyncOut(results=results)


def undo_checkin(db: Session, actor: User, log_id: int, reason: str | None) -> UndoCheckinOut:
    clean_reason = reason.strip() if reason else ""
    if not clean_reason:
        raise AppError(400, "INVALID_FIELD", "Bắt buộc nhập lý do hoàn tác điểm danh")

    log = db.get(CheckinLog, log_id)
    if log is None:
        raise AppError(404, "CHECKIN_NOT_FOUND", "Không tìm thấy lượt điểm danh cần hoàn tác")

    reg = db.execute(
        select(Registration).where(Registration.registration_id == log.registration_id).with_for_update()
    ).scalar_one_or_none()
    if reg is None:
        raise AppError(404, "REGISTRATION_NOT_FOUND", "Không tìm thấy đăng ký liên quan")

    event = db.get(Event, reg.event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    if actor.role == Role.ORGANIZER.value:
        if event.organizer_id != actor.user_id:
            raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
        if event.status != EventStatus.ONGOING.value:
            raise AppError(409, "UNDO_NOT_ALLOWED", "Organizer chỉ được hoàn tác khi sự kiện đang diễn ra (Ongoing)")
    elif actor.role != Role.ADMIN.value:
        raise AppError(403, "FORBIDDEN", "Bạn không có quyền hoàn tác điểm danh")

    detail_payload = json.dumps(
        {
            "registration_id": reg.registration_id,
            "original_staff_id": log.staff_id,
            "original_checkin_time": log.checkin_time.strftime("%Y-%m-%dT%H:%M:%S"),
            "reason": clean_reason,
        },
        ensure_ascii=False,
    )

    db.delete(log)
    reg.status = RegStatus.REGISTERED.value
    reg.qr_active = True
    reg.updated_at = now_vn()

    record_audit(
        db,
        user_id=actor.user_id,
        action="CHECKIN_UNDO",
        target_table="Checkin_Logs",
        target_id=log_id,
        detail=detail_payload,
    )
    db.commit()
    return UndoCheckinOut(
        registration_id=reg.registration_id,
        status=RegStatus.REGISTERED.value,
        message="Đã hoàn tác điểm danh",
    )


def _check_event_staff_or_organizer_or_admin(
    db: Session,
    event_id: int,
    viewer: User,
    *,
    allow_admin: bool = False,
) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    if viewer.role == Role.ORGANIZER.value:
        if event.organizer_id != viewer.user_id:
            raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    elif viewer.role == Role.STAFF.value:
        if not is_staff_assigned(db, event_id, viewer.user_id):
            raise AppError(403, "Staff_Not_Assigned", "Bạn không được phân công vào sự kiện này")
    elif allow_admin and viewer.role == Role.ADMIN.value:
        pass
    else:
        raise AppError(403, "FORBIDDEN", "Bạn không có quyền truy cập sự kiện này")
    return event


def list_event_attendees(
    db: Session,
    viewer: User,
    event_id: int,
    *,
    q: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    _check_event_staff_or_organizer_or_admin(db, event_id, viewer, allow_admin=False)

    valid_statuses = (RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value)
    stmt = (
        select(Registration)
        .join(User, User.user_id == Registration.attendee_id)
        .outerjoin(AttendeeProfile, AttendeeProfile.user_id == User.user_id)
        .where(Registration.event_id == event_id, Registration.status.in_(valid_statuses))
        .order_by(User.full_name.asc(), Registration.registration_id.asc())
    )
    if status:
        stmt = stmt.where(Registration.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        if viewer.role == Role.ORGANIZER.value:
            stmt = stmt.where(
                or_(
                    User.full_name.ilike(kw),
                    User.email.ilike(kw),
                    AttendeeProfile.student_code.ilike(kw),
                )
            )
        else:
            stmt = stmt.where(or_(User.full_name.ilike(kw), User.email.ilike(kw)))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    items: list[dict] = []
    is_organizer = viewer.role == Role.ORGANIZER.value
    for reg in rows:
        user = reg.attendee or db.get(User, reg.attendee_id)
        checkin = reg.checkin or db.execute(
            select(CheckinLog).where(CheckinLog.registration_id == reg.registration_id)
        ).scalar_one_or_none()
        entry: dict = {
            "registration_id": reg.registration_id,
            "full_name": user.full_name if user else "",
            "email": user.email if user else "",
            "status": reg.status,
            "checkin_time": checkin.checkin_time.strftime("%Y-%m-%dT%H:%M:%S") if checkin else None,
        }
        if is_organizer:
            profile = user.profile if user else None
            entry.update(
                {
                    "phone": user.phone if user else None,
                    "student_code": profile.student_code if profile else None,
                    "organization": profile.organization if profile else None,
                    "source": reg.source,
                }
            )
        items.append(entry)

    return {"items": items, "total": total, "page": page, "page_size": page_size}


def list_event_checkins(
    db: Session,
    viewer: User,
    event_id: int,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[CheckinLogItemOut]:
    _check_event_staff_or_organizer_or_admin(db, event_id, viewer, allow_admin=True)

    stmt = (
        select(CheckinLog)
        .join(Registration, Registration.registration_id == CheckinLog.registration_id)
        .where(Registration.event_id == event_id)
        .order_by(CheckinLog.checkin_time.desc(), CheckinLog.log_id.desc())
    )
    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    out_items: list[CheckinLogItemOut] = []
    for log in rows:
        reg = log.registration or db.get(Registration, log.registration_id)
        attendee = db.get(User, reg.attendee_id) if reg else None
        staff_user = log.staff or db.get(User, log.staff_id)
        out_items.append(
            CheckinLogItemOut(
                log_id=log.log_id,
                registration_id=log.registration_id,
                full_name=attendee.full_name if attendee else "",
                email=attendee.email if attendee else "",
                staff_id=log.staff_id,
                staff_name=staff_user.full_name if staff_user else "",
                method=log.method,
                gate=log.gate,
                is_late=log.is_late,
                note=log.note,
                scanned_at=log.scanned_at,
                checkin_time=log.checkin_time,
            )
        )
    return Page(items=out_items, total=total, page=page, page_size=page_size)
