"""Dịch vụ quản trị hệ thống Admin (Mục 2 API_QR_Event.md)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    AuditLog,
    Event,
    EventStaff,
    EventStatus,
    NotiType,
    Role,
    SystemSetting,
    User,
    UserStatus,
)
from app.schemas import (
    AdminCreateUserRequest,
    AuditLogOut,
    Page,
    SettingOut,
    UserOut,
)
from app.security import generate_temp_password, hash_password
from app.services import notify
from app.services.auth import user_to_out
from app.services.common import paginate_stmt, record_audit
from app.time_utils import normalize_vn_dt, now_vn


def list_users(
    db: Session,
    *,
    role: str | None = None,
    status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[UserOut]:
    stmt = select(User).order_by(User.user_id.desc())
    if role:
        stmt = stmt.where(User.role == role)
    if status:
        stmt = stmt.where(User.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(kw), User.email.ilike(kw)))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(items=[user_to_out(u) for u in rows], total=total, page=page, page_size=page_size)


def get_user_by_id(db: Session, user_id: int) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(404, "USER_NOT_FOUND", "Không tìm thấy tài khoản")
    return user_to_out(user)


def create_staff_or_organizer(db: Session, admin_user: User, payload: AdminCreateUserRequest) -> UserOut:
    allowed_roles = {Role.ORGANIZER.value, Role.STAFF.value, Role.ADMIN.value}
    if payload.role not in allowed_roles:
        raise AppError(400, "INVALID_VALUE", "Vai trò tạo mới phải là Organizer, Staff hoặc Admin")

    full_name = payload.full_name.strip()
    if not full_name:
        raise AppError(400, "INVALID_FIELD", "Họ tên không được để trống")

    email = payload.email.strip().lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none() is not None:
        raise AppError(409, "EMAIL_EXISTS", "Email đã có tài khoản")

    temp_password = generate_temp_password()
    now = now_vn()
    new_user = User(
        full_name=full_name,
        email=email,
        password_hash=hash_password(temp_password),
        phone=payload.phone.strip() if payload.phone else None,
        role=payload.role,
        status=UserStatus.ACTIVE.value,
        is_verified=True,
        must_change_password=True,
        created_at=now,
        updated_at=now,
    )
    db.add(new_user)
    db.flush()

    record_audit(
        db,
        user_id=admin_user.user_id,
        action="USER_CREATE",
        target_table="Users",
        target_id=new_user.user_id,
        detail=f"Tạo tài khoản {new_user.email} với vai trò {new_user.role}",
    )

    notify.queue_email(
        db,
        recipient_email=new_user.email,
        noti_type=NotiType.ACCOUNT_VERIFICATION,
        title="Tài khoản hệ thống QR Event đã được cấp",
        content=f"Tài khoản {new_user.role} đã được khởi tạo cho {new_user.full_name}.",
        secret_body=(
            f"Xin chào {new_user.full_name},\n\n"
            f"Tài khoản {new_user.role} của bạn đã được tạo.\n"
            f"Email đăng nhập: {new_user.email}\n"
            f"Mật khẩu tạm thời: {temp_password}\n"
            "Vui lòng đổi mật khẩu ngay trong lần đăng nhập đầu tiên."
        ),
    )
    db.commit()
    db.refresh(new_user)
    notify.trigger_immediate_smtp_if_configured()
    out = user_to_out(new_user)
    from app.config import config

    if not config.smtp_host:
        out.dev_token = temp_password
    return out


def change_user_status(db: Session, admin_user: User, target_user_id: int, new_status: str) -> UserOut:
    if admin_user.user_id == target_user_id:
        raise AppError(400, "CANNOT_MODIFY_SELF", "Admin không thể tự khóa hoặc mở khóa chính mình")

    valid_statuses = {UserStatus.ACTIVE.value, UserStatus.LOCKED.value}
    if new_status not in valid_statuses:
        raise AppError(400, "INVALID_VALUE", "Trạng thái tài khoản không hợp lệ")

    target = db.get(User, target_user_id)
    if target is None:
        raise AppError(404, "USER_NOT_FOUND", "Không tìm thấy tài khoản")

    target.status = new_status
    target.updated_at = now_vn()

    audit_action = "USER_LOCK" if new_status == UserStatus.LOCKED.value else "USER_UNLOCK"
    record_audit(
        db,
        user_id=admin_user.user_id,
        action=audit_action,
        target_table="Users",
        target_id=target.user_id,
        detail=f"Đổi trạng thái tài khoản {target.email} sang {new_status}",
    )
    db.commit()
    db.refresh(target)
    return user_to_out(target)


def change_user_role(db: Session, admin_user: User, target_user_id: int, new_role: str) -> UserOut:
    if admin_user.user_id == target_user_id:
        raise AppError(400, "CANNOT_MODIFY_SELF", "Admin không thể tự đổi vai trò của chính mình")

    valid_roles = {r.value for r in Role}
    if new_role not in valid_roles:
        raise AppError(400, "INVALID_VALUE", "Vai trò không hợp lệ")

    target = db.get(User, target_user_id)
    if target is None:
        raise AppError(404, "USER_NOT_FOUND", "Không tìm thấy tài khoản")

    old_role = target.role
    if old_role == new_role:
        return user_to_out(target)

    active_statuses = (EventStatus.UPCOMING.value, EventStatus.ONGOING.value)
    if old_role == Role.ORGANIZER.value and new_role != Role.ORGANIZER.value:
        active_ev_count = db.execute(
            select(func.count())
            .select_from(Event)
            .where(Event.organizer_id == target.user_id, Event.status.in_(active_statuses))
        ).scalar_one()
        if active_ev_count > 0:
            raise AppError(
                409,
                "HAS_ACTIVE_EVENTS",
                "Organizer đang có sự kiện Upcoming hoặc Ongoing, không thể đổi vai trò",
            )

    if old_role == Role.STAFF.value and new_role != Role.STAFF.value:
        active_assign_count = db.execute(
            select(func.count())
            .select_from(EventStaff)
            .join(Event, Event.event_id == EventStaff.event_id)
            .where(EventStaff.staff_id == target.user_id, Event.status.in_(active_statuses))
        ).scalar_one()
        if active_assign_count > 0:
            raise AppError(
                409,
                "HAS_ACTIVE_ASSIGNMENTS",
                "Staff đang được phân công sự kiện Upcoming hoặc Ongoing, không thể đổi vai trò",
            )

    target.role = new_role
    target.updated_at = now_vn()
    record_audit(
        db,
        user_id=admin_user.user_id,
        action="ROLE_CHANGE",
        target_table="Users",
        target_id=target.user_id,
        detail=f"Đổi vai trò từ {old_role} sang {new_role}",
    )
    db.commit()
    db.refresh(target)
    return user_to_out(target)


def list_settings(db: Session) -> list[SettingOut]:
    rows = db.execute(select(SystemSetting).order_by(SystemSetting.setting_key.asc())).scalars().all()
    return [SettingOut.model_validate(r) for r in rows]


def update_setting(db: Session, admin_user: User, key: str, raw_value: str) -> SettingOut:
    setting = db.get(SystemSetting, key)
    if setting is None:
        raise AppError(404, "SETTING_NOT_FOUND", "Không tồn tại tham số hệ thống này")

    val_str = raw_value.strip()
    try:
        int_val = int(val_str)
    except ValueError as exc:
        raise AppError(400, "INVALID_VALUE", "Giá trị tham số phải là số nguyên không âm") from exc

    if int_val < 0 or (key in ("RESET_TOKEN_EXPIRY_MINUTES", "VERIFY_TOKEN_EXPIRY_HOURS", "MAX_LOG_RETENTION_DAYS") and int_val <= 0):
        raise AppError(400, "INVALID_VALUE", "Giá trị tham số ngoài miền hợp lệ")

    old_val = setting.setting_value
    setting.setting_value = str(int_val)
    setting.updated_by = admin_user.user_id
    setting.updated_at = now_vn()

    record_audit(
        db,
        user_id=admin_user.user_id,
        action="SETTING_UPDATE",
        target_table="System_Settings",
        target_id=key,
        detail=f"{old_val} -> {setting.setting_value}",
    )
    db.commit()
    db.refresh(setting)
    return SettingOut.model_validate(setting)


def list_audit_logs(
    db: Session,
    *,
    action: str | None = None,
    user_id: int | None = None,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[AuditLogOut]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.log_id.desc())
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if user_id is not None:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if dt_from is not None:
        stmt = stmt.where(AuditLog.created_at >= normalize_vn_dt(dt_from))
    if dt_to is not None:
        stmt = stmt.where(AuditLog.created_at <= normalize_vn_dt(dt_to))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[AuditLogOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
