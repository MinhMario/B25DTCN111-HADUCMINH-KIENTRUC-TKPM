"""Tiện ích dùng chung cho tầng services: đọc System_Settings, ghi Audit_Log, phân trang."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, SystemSetting
from app.time_utils import now_vn

DEFAULT_SETTINGS: dict[str, int] = {
    "CANCEL_HOURS_BEFORE_EVENT": 24,
    "RESET_TOKEN_EXPIRY_MINUTES": 30,
    "VERIFY_TOKEN_EXPIRY_HOURS": 24,
    "CHECKIN_OPEN_MINUTES_BEFORE": 30,
    "LATE_AFTER_MINUTES": 15,
    "QR_VALID_MINUTES_AFTER_END": 0,
    "OFFLINE_SYNC_HOURS_AFTER_END": 12,
    "REMINDER_HOURS_BEFORE_EVENT": 24,
    "MAX_LOG_RETENTION_DAYS": 365,
}


def ensure_default_settings(db: Session) -> None:
    """Đảm bảo 9 tham số mặc định có mặt trong System_Settings."""
    descriptions = {
        "CANCEL_HOURS_BEFORE_EVENT": "Attendee chỉ được tự hủy khi còn ít nhất X giờ trước giờ bắt đầu",
        "RESET_TOKEN_EXPIRY_MINUTES": "Hiệu lực token đặt lại mật khẩu (phút)",
        "VERIFY_TOKEN_EXPIRY_HOURS": "Hiệu lực token xác thực email (giờ)",
        "CHECKIN_OPEN_MINUTES_BEFORE": "Cho điểm danh sớm tối đa X phút trước giờ bắt đầu",
        "LATE_AFTER_MINUTES": "Quá X phút sau giờ bắt đầu thì tính đi muộn",
        "QR_VALID_MINUTES_AFTER_END": "QR còn hiệu lực thêm X phút sau khi sự kiện kết thúc",
        "OFFLINE_SYNC_HOURS_AFTER_END": "Cho đồng bộ lượt quét offline tối đa X giờ sau khi sự kiện kết thúc",
        "REMINDER_HOURS_BEFORE_EVENT": "Gửi email nhắc lịch trước sự kiện X giờ",
        "MAX_LOG_RETENTION_DAYS": "Số ngày giữ Checkin_Attempts và Audit_Log trước khi dọn",
    }
    existing = {row[0] for row in db.execute(select(SystemSetting.setting_key)).all()}
    added = False
    for key, val in DEFAULT_SETTINGS.items():
        if key not in existing:
            db.add(
                SystemSetting(
                    setting_key=key,
                    setting_value=str(val),
                    description=descriptions.get(key),
                    updated_at=now_vn(),
                )
            )
            added = True
    if added:
        db.commit()


def get_setting_int(db: Session, key: str) -> int:
    row = db.get(SystemSetting, key)
    if row is not None:
        try:
            return int(row.setting_value)
        except ValueError:
            pass
    return DEFAULT_SETTINGS[key]


def record_audit(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    target_table: str,
    target_id: str | int | None = None,
    detail: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user_id,
        action=action,
        target_table=target_table,
        target_id=str(target_id) if target_id is not None else None,
        detail=detail,
        created_at=now_vn(),
    )
    db.add(entry)
    return entry


def paginate_stmt(db: Session, stmt, page: int = 1, page_size: int = 20):
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int(db.execute(count_stmt).scalar_one())
    rows = list(db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars().all())
    return rows, total, page, page_size
