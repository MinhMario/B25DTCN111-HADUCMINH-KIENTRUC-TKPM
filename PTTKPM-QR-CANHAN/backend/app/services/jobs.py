"""Các job chạy nền nhận tham số (db, now) để kiểm thử độc lập thời gian (Mục 8 API_QR_Event.md)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.config import config
from app.models import (
    AuditLog,
    CheckinAttempt,
    Event,
    EventStatus,
    NotiStatus,
    NotiType,
    Notification,
    PasswordResetToken,
    RegStatus,
    Registration,
    User,
)
from app.qr_token import make_qr_token
from app.services import notify
from app.services.common import get_setting_int


def job_transition_event_statuses(db: Session, now: datetime) -> dict[str, int]:
    """Chuyển trạng thái tự động: Upcoming -> Ongoing -> Completed."""
    to_completed = db.execute(
        update(Event)
        .where(
            Event.status.in_((EventStatus.UPCOMING.value, EventStatus.ONGOING.value)),
            Event.end_time <= now,
        )
        .values(status=EventStatus.COMPLETED.value, updated_at=now)
    ).rowcount

    to_ongoing = db.execute(
        update(Event)
        .where(
            Event.status == EventStatus.UPCOMING.value,
            Event.start_time <= now,
            Event.end_time > now,
        )
        .values(status=EventStatus.ONGOING.value, updated_at=now)
    ).rowcount

    db.commit()
    return {"to_ongoing": int(to_ongoing or 0), "to_completed": int(to_completed or 0)}


def job_process_email_queue(
    db: Session,
    now: datetime,
    *,
    send_fn: Callable[..., None] | None = None,
    batch_size: int = 50,
) -> dict[str, int]:
    """Gửi email Pending hoặc Failed (retry_count < 3) qua SMTP, tối đa 3 lần thử."""
    sender = send_fn or notify.send_smtp_message
    rows = db.execute(
        select(Notification)
        .where(
            or_(
                Notification.status == NotiStatus.PENDING.value,
                (Notification.status == NotiStatus.FAILED.value) & (Notification.retry_count < 3),
            )
        )
        .order_by(Notification.created_at.asc(), Notification.notification_id.asc())
        .limit(batch_size)
    ).scalars().all()

    sent_count = 0
    failed_count = 0

    for noti in rows:
        secret_body = notify.peek_secret_body(noti.notification_id)
        body_to_send = secret_body if secret_body is not None else noti.content
        attachment: tuple[str, bytes] | None = None

        if noti.type in (NotiType.QR_CONFIRMATION.value, NotiType.QR_RESEND.value) and noti.registration_id:
            reg = db.get(Registration, noti.registration_id)
            if reg is not None and reg.qr_active and config.qr_secret_key:
                qr_tok = make_qr_token(config.qr_secret_key, reg.registration_id, reg.qr_version)
                png_bytes = notify.build_qr_png_bytes(qr_tok)
                attachment = (f"qr_ticket_{reg.registration_id}.png", png_bytes)
                body_to_send = f"{body_to_send}\n\nMã vé QR: {qr_tok}"

        try:
            sender(
                recipient_email=noti.recipient_email,
                subject=noti.title,
                body=body_to_send,
                png_attachment=attachment,
            )
            noti.status = NotiStatus.SENT.value
            noti.sent_at = now
            notify.pop_secret_body(noti.notification_id)
            sent_count += 1
        except Exception:
            noti.retry_count = int(noti.retry_count or 0) + 1
            noti.status = NotiStatus.FAILED.value
            if noti.retry_count >= 3:
                notify.pop_secret_body(noti.notification_id)
            failed_count += 1

    db.commit()
    return {"sent": sent_count, "failed": failed_count}


def job_send_event_reminders(db: Session, now: datetime) -> int:
    """Gửi Event_Reminder trước sự kiện REMINDER_HOURS_BEFORE_EVENT giờ cho người Registered."""
    reminder_hours = get_setting_int(db, "REMINDER_HOURS_BEFORE_EVENT")
    window_end = now + timedelta(hours=reminder_hours)

    events = db.execute(
        select(Event).where(
            Event.status == EventStatus.UPCOMING.value,
            Event.start_time > now,
            Event.start_time <= window_end,
        )
    ).scalars().all()

    queued = 0
    for ev in events:
        regs = db.execute(
            select(Registration).where(
                Registration.event_id == ev.event_id,
                Registration.status == RegStatus.REGISTERED.value,
            )
        ).scalars().all()
        for reg in regs:
            already_reminded = db.execute(
                select(Notification.notification_id).where(
                    Notification.registration_id == reg.registration_id,
                    Notification.type == NotiType.EVENT_REMINDER.value,
                ).limit(1)
            ).scalar_one_or_none()
            if already_reminded is not None:
                continue

            attendee = db.get(User, reg.attendee_id)
            if attendee is None:
                continue
            notify.queue_email(
                db,
                recipient_email=attendee.email,
                registration_id=reg.registration_id,
                noti_type=NotiType.EVENT_REMINDER,
                title=f"[Nhắc lịch] Sự kiện '{ev.event_name}' sắp diễn ra",
                content=(
                    f"Xin chào {attendee.full_name}, sự kiện '{ev.event_name}' sẽ bắt đầu lúc "
                    f"{ev.start_time.strftime('%Y-%m-%d %H:%M')} tại {ev.location}."
                ),
            )
            queued += 1

    db.commit()
    return queued


def job_cleanup_expired_tokens(db: Session, now: datetime) -> dict[str, int]:
    """Dọn token đặt lại mật khẩu và token xác thực email đã hết hạn."""
    deleted_reset = db.execute(
        delete(PasswordResetToken).where(PasswordResetToken.expires_at < now)
    ).rowcount

    cleared_verify = db.execute(
        update(User)
        .where(
            User.verification_expires_at.is_not(None),
            User.verification_expires_at < now,
        )
        .values(verification_token=None, verification_expires_at=None, updated_at=now)
    ).rowcount

    db.commit()
    return {"deleted_reset_tokens": int(deleted_reset or 0), "cleared_verify_tokens": int(cleared_verify or 0)}


def job_cleanup_old_logs(db: Session, now: datetime) -> dict[str, int]:
    """Dọn Checkin_Attempts và Audit_Log cũ quá MAX_LOG_RETENTION_DAYS ngày."""
    retention_days = get_setting_int(db, "MAX_LOG_RETENTION_DAYS")
    cutoff = now - timedelta(days=retention_days)

    deleted_attempts = db.execute(
        delete(CheckinAttempt).where(CheckinAttempt.scanned_at < cutoff)
    ).rowcount
    deleted_audits = db.execute(
        delete(AuditLog).where(AuditLog.created_at < cutoff)
    ).rowcount

    db.commit()
    return {"deleted_attempts": int(deleted_attempts or 0), "deleted_audits": int(deleted_audits or 0)}
