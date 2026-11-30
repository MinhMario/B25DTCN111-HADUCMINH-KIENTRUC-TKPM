"""Xếp hàng thông báo Email (Notifications) và gửi qua SMTP.

Quy tắc bắt buộc (PLAN_BACKEND.md mục 2.7 & Bước 7):
- Notifications.content KHÔNG BAO GIỜ chứa token xác thực, token reset mật khẩu, mật khẩu tạm hay token QR.
- Nội dung nhạy cảm truyền qua `secret_body` (chỉ giữ tạm trong bộ nhớ tiến trình để gửi đi, không ghi DB, không ghi log).
- Vé QR được tính lại động từ (registration_id, qr_version) và đính kèm PNG khi gửi.
"""
from __future__ import annotations

import io
import logging
import smtplib
import threading
from email.message import EmailMessage

import segno
from sqlalchemy.orm import Session

from app.config import config
from app.models import NotiStatus, NotiType, Notification
from app.time_utils import now_vn

logger = logging.getLogger("qr_event.notify")

# Bộ nhớ tạm cho nội dung nhạy cảm (token xác thực / reset / mật khẩu tạm), không lưu DB.
_transient_secret_bodies: dict[int, str] = {}


def build_qr_png_bytes(qr_token: str, scale: int = 6) -> bytes:
    """Sinh ảnh PNG của mã QR bằng thư viện segno."""
    qr = segno.make(qr_token, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=scale, border=2)
    return buf.getvalue()


def queue_email(
    db: Session,
    *,
    recipient_email: str,
    noti_type: NotiType | str,
    title: str,
    content: str,
    registration_id: int | None = None,
    secret_body: str | None = None,
) -> Notification:
    """Ghi một dòng Notifications ở trạng thái Pending."""
    type_val = noti_type.value if isinstance(noti_type, NotiType) else str(noti_type)
    noti = Notification(
        recipient_email=recipient_email,
        registration_id=registration_id,
        type=type_val,
        title=title,
        content=content,
        channel="Email",
        status=NotiStatus.PENDING.value,
        retry_count=0,
        created_at=now_vn(),
    )
    db.add(noti)
    db.flush()
    if secret_body is not None:
        _transient_secret_bodies[noti.notification_id] = secret_body
    return noti


def pop_secret_body(notification_id: int) -> str | None:
    return _transient_secret_bodies.pop(notification_id, None)


def peek_secret_body(notification_id: int) -> str | None:
    return _transient_secret_bodies.get(notification_id)


def clear_secret_bodies() -> None:
    _transient_secret_bodies.clear()


def send_smtp_message(
    *,
    recipient_email: str,
    subject: str,
    body: str,
    png_attachment: tuple[str, bytes] | None = None,
) -> None:
    """Gửi email qua SMTP; nếu chưa cấu hình SMTP_HOST thì fallback an toàn (không ghi lộ nội dung bí mật)."""
    if not config.smtp_host:
        logger.info("[SMTP-FALLBACK] Queued email simulated to=%s subject=%s", recipient_email, subject)
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.smtp_from
    msg["To"] = recipient_email
    msg.set_content(body)

    if png_attachment is not None:
        filename, png_bytes = png_attachment
        msg.add_attachment(png_bytes, maintype="image", subtype="png", filename=filename)

    if config.smtp_use_ssl:
        with smtplib.SMTP_SSL(config.smtp_host, config.smtp_port, timeout=15) as server:
            if config.smtp_user:
                server.login(config.smtp_user, config.smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=15) as server:
            if config.smtp_use_tls:
                server.starttls()
            if config.smtp_user:
                server.login(config.smtp_user, config.smtp_password)
            server.send_message(msg)


def trigger_immediate_smtp_if_configured() -> None:
    """Nếu đã cấu hình SMTP_HOST trong .env, gửi ngay hàng đợi email trên luồng nền mà không cần bật worker riêng."""
    if not config.smtp_host:
        return

    def _bg_send() -> None:
        from app import db as app_db
        from app.services import jobs

        try:
            with app_db.SessionLocal() as session:
                jobs.job_process_email_queue(session, now_vn())
        except Exception as exc:
            logger.warning("Immediate SMTP send error: %s", type(exc).__name__)

    threading.Thread(target=_bg_send, daemon=True).start()
