"""Dịch vụ xác thực & hồ sơ cá nhân (Mục 1 API_QR_Event.md)."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import config
from app.errors import AppError
from app.models import (
    AttendeeProfile,
    NotiType,
    PasswordResetToken,
    Role,
    User,
    UserStatus,
)
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    LoginResponse,
    RegisterRequest,
    ResetPasswordRequest,
    UpdateProfileRequest,
    UserOut,
)
from app.security import (
    create_access_token,
    generate_secret_token,
    hash_password,
    sha256_hex,
    verify_password,
)
from app.services import notify
from app.services.common import get_setting_int
from app.time_utils import now_vn


def user_to_out(user: User) -> UserOut:
    profile = user.profile
    return UserOut(
        user_id=user.user_id,
        full_name=user.full_name,
        email=user.email,
        phone=user.phone,
        role=user.role,
        status=user.status,
        is_verified=user.is_verified,
        must_change_password=user.must_change_password,
        student_code=profile.student_code if profile else None,
        organization=profile.organization if profile else None,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


def register_attendee(db: Session, payload: RegisterRequest) -> UserOut:
    full_name = payload.full_name.strip()
    if not full_name:
        raise AppError(400, "INVALID_FIELD", "Họ tên không được để trống")

    email = payload.email.strip().lower()
    existing = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if existing is not None:
        raise AppError(409, "EMAIL_EXISTS", "Email đã được đăng ký tài khoản")

    now = now_vn()
    expiry_hours = get_setting_int(db, "VERIFY_TOKEN_EXPIRY_HOURS")
    raw_token = generate_secret_token()

    user = User(
        full_name=full_name,
        email=email,
        password_hash=hash_password(payload.password),
        phone=payload.phone.strip() if payload.phone else None,
        role=Role.ATTENDEE.value,
        status=UserStatus.ACTIVE.value,
        is_verified=False,
        verification_token=sha256_hex(raw_token),
        verification_expires_at=now + timedelta(hours=expiry_hours),
        must_change_password=False,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    db.flush()

    profile = AttendeeProfile(
        user_id=user.user_id,
        student_code=payload.student_code.strip() if payload.student_code else None,
        organization=payload.organization.strip() if payload.organization else None,
    )
    db.add(profile)

    verify_link = "http://127.0.0.1:8000/web/pages/login.html?verify_token=" + raw_token
    notify.queue_email(
        db,
        recipient_email=user.email,
        noti_type=NotiType.ACCOUNT_VERIFICATION,
        title="Xác thực tài khoản tham dự sự kiện",
        content=f"Xin chào {user.full_name}, vui lòng xác thực email tài khoản của bạn.",
        secret_body=(
            f"Xin chào {user.full_name},\n\n"
            f"Mã xác thực tài khoản của bạn là: {raw_token}\n"
            f"Hoặc mở trực tiếp liên kết: {verify_link}\n"
            f"Mã có hiệu lực trong {expiry_hours} giờ."
        ),
    )
    db.commit()
    db.refresh(user)
    notify.trigger_immediate_smtp_if_configured()
    out = user_to_out(user)
    if not config.smtp_host:
        out.dev_token = raw_token
    return out


def verify_email(db: Session, raw_token: str) -> None:
    token_hash = sha256_hex(raw_token.strip())
    user = db.execute(select(User).where(User.verification_token == token_hash)).scalar_one_or_none()
    now = now_vn()
    if user is None or (user.verification_expires_at and user.verification_expires_at < now):
        raise AppError(400, "INVALID_OR_EXPIRED_TOKEN", "Token xác thực không hợp lệ hoặc đã hết hạn")

    user.is_verified = True
    user.verification_token = None
    user.verification_expires_at = None
    user.updated_at = now
    db.commit()


def resend_verification(db: Session, email: str) -> tuple[str, str | None]:
    norm_email = email.strip().lower()
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None or user.status == UserStatus.LOCKED.value:
        return ("Nếu tài khoản tồn tại và chưa xác thực, email đã được gửi lại", None)
    if user.is_verified:
        return ("Tài khoản này đã được xác thực email trước đó, bạn có thể đăng nhập ngay", None)

    now = now_vn()
    expiry_hours = get_setting_int(db, "VERIFY_TOKEN_EXPIRY_HOURS")
    raw_token = generate_secret_token()
    user.verification_token = sha256_hex(raw_token)
    user.verification_expires_at = now + timedelta(hours=expiry_hours)
    user.updated_at = now

    verify_link = "http://127.0.0.1:8000/web/pages/login.html?verify_token=" + raw_token
    notify.queue_email(
        db,
        recipient_email=user.email,
        noti_type=NotiType.ACCOUNT_VERIFICATION,
        title="Gửi lại mã xác thực tài khoản",
        content=f"Đã gửi lại hướng dẫn xác thực email cho {user.full_name}.",
        secret_body=(
            f"Xin chào {user.full_name},\n\n"
            f"Mã xác thực mới của bạn là: {raw_token}\n"
            f"Hoặc mở trực tiếp liên kết: {verify_link}\n"
            f"Hiệu lực trong {expiry_hours} giờ."
        ),
    )
    db.commit()
    notify.trigger_immediate_smtp_if_configured()
    dev_tok = raw_token if not config.smtp_host else None
    msg = (
        "Đã gửi email xác thực mới, vui lòng kiểm tra hộp thư"
        if config.smtp_host
        else "Chưa cấu hình SMTP gửi mail thật — đã cấp mã xác thực trực tiếp bên dưới"
    )
    return (msg, dev_tok)


def login(db: Session, payload: LoginRequest) -> LoginResponse:
    norm_email = payload.email.strip().lower()
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "Email hoặc mật khẩu không đúng")

    if user.status == UserStatus.LOCKED.value:
        raise AppError(403, "ACCOUNT_LOCKED", "Tài khoản đã bị khóa")

    if not user.is_verified:
        raise AppError(403, "EMAIL_NOT_VERIFIED", "Tài khoản chưa xác thực email")

    now = now_vn()
    user.last_login_at = now
    user.updated_at = now
    db.commit()

    token = create_access_token(user.user_id)
    return LoginResponse(
        access_token=token,
        token_type="bearer",
        role=user.role,
        must_change_password=user.must_change_password,
    )


def forgot_password(db: Session, email: str) -> tuple[str, str | None]:
    norm_email = email.strip().lower()
    user = db.execute(select(User).where(User.email == norm_email)).scalar_one_or_none()
    if user is None or user.status == UserStatus.LOCKED.value:
        return ("Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi", None)

    now = now_vn()
    expiry_minutes = get_setting_int(db, "RESET_TOKEN_EXPIRY_MINUTES")
    raw_token = generate_secret_token()

    prt = PasswordResetToken(
        user_id=user.user_id,
        reset_token=sha256_hex(raw_token),
        expires_at=now + timedelta(minutes=expiry_minutes),
        created_at=now,
    )
    db.add(prt)

    reset_link = "http://127.0.0.1:8000/web/pages/login.html?reset_token=" + raw_token
    notify.queue_email(
        db,
        recipient_email=user.email,
        noti_type=NotiType.PASSWORD_RESET,
        title="Yêu cầu đặt lại mật khẩu",
        content=f"Đã tạo yêu cầu đặt lại mật khẩu cho tài khoản {user.email}.",
        secret_body=(
            f"Xin chào {user.full_name},\n\n"
            f"Mã đặt lại mật khẩu của bạn là: {raw_token}\n"
            f"Hoặc mở trực tiếp liên kết: {reset_link}\n"
            f"Hiệu lực trong {expiry_minutes} phút."
        ),
    )
    db.commit()
    notify.trigger_immediate_smtp_if_configured()
    dev_tok = raw_token if not config.smtp_host else None
    msg = (
        "Đã gửi mã đặt lại mật khẩu qua email"
        if config.smtp_host
        else "Chưa cấu hình SMTP gửi mail thật — đã điền sẵn mã đặt lại mật khẩu bên dưới"
    )
    return (msg, dev_tok)


def reset_password(db: Session, payload: ResetPasswordRequest) -> None:
    token_hash = sha256_hex(payload.token.strip())
    prt = db.execute(
        select(PasswordResetToken).where(PasswordResetToken.reset_token == token_hash)
    ).scalar_one_or_none()
    now = now_vn()
    if prt is None or prt.used_at is not None or prt.expires_at < now:
        raise AppError(400, "INVALID_OR_EXPIRED_TOKEN", "Token đặt lại mật khẩu sai, hết hạn hoặc đã dùng")

    user = db.get(User, prt.user_id)
    if user is None or user.status == UserStatus.LOCKED.value:
        raise AppError(400, "INVALID_OR_EXPIRED_TOKEN", "Tài khoản không hợp lệ")

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.is_verified = True
    user.verification_token = None
    user.verification_expires_at = None
    user.updated_at = now
    prt.used_at = now
    db.commit()


def change_password(db: Session, user: User, payload: ChangePasswordRequest) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise AppError(400, "WRONG_PASSWORD", "Mật khẩu hiện tại không đúng")

    now = now_vn()
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.updated_at = now
    db.commit()


def update_profile(db: Session, user: User, payload: UpdateProfileRequest) -> UserOut:
    fields = payload.model_fields_set
    if "full_name" in fields:
        if payload.full_name is None or not payload.full_name.strip():
            raise AppError(400, "INVALID_FIELD", "Họ tên không được để trống")
        user.full_name = payload.full_name.strip()

    if "phone" in fields:
        user.phone = payload.phone.strip() if payload.phone else None

    if "student_code" in fields or "organization" in fields:
        profile = user.profile
        if profile is None:
            profile = AttendeeProfile(user_id=user.user_id)
            db.add(profile)
            user.profile = profile
        if "student_code" in fields:
            profile.student_code = payload.student_code.strip() if payload.student_code else None
        if "organization" in fields:
            profile.organization = payload.organization.strip() if payload.organization else None

    user.updated_at = now_vn()
    db.commit()
    db.refresh(user)
    return user_to_out(user)
