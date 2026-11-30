"""Mã hóa mật khẩu, JWT (chỉ chứa sub = user_id) và băm SHA-256 token bí mật."""
from __future__ import annotations

import hashlib
import secrets
import string
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import config


def _require_jwt_secret() -> str:
    if not config.jwt_secret_key:
        raise RuntimeError("Thiếu biến môi trường JWT_SECRET_KEY / SECRET_KEY")
    return config.jwt_secret_key


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    if not password_hash or not password_hash.startswith("$2"):
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def make_unusable_password_hash() -> str:
    """Sinh chuỗi đánh dấu mật khẩu chưa kích hoạt (dành cho tài khoản tạo qua Import)."""
    return f"!unusable!{secrets.token_hex(24)}"


def generate_temp_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_secret_token() -> str:
    """Sinh token ngẫu nhiên an toàn gửi qua email."""
    return secrets.token_urlsafe(32)


def sha256_hex(raw_token: str) -> str:
    """Chỉ lưu bản băm SHA-256 hex (64 ký tự) của token vào DB."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_access_token(user_id: int, expires_minutes: int | None = None) -> str:
    """Tạo JWT chỉ chứa sub (user_id) và exp theo đúng mục 0 API_QR_Event.md."""
    exp_minutes = expires_minutes if expires_minutes is not None else config.access_token_expire_minutes
    payload = {
        "sub": str(user_id),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=exp_minutes),
    }
    return jwt.encode(payload, _require_jwt_secret(), algorithm=config.jwt_algorithm)


def decode_access_token(token: str) -> int | None:
    """Giải mã JWT và trả về user_id; trả None nếu hết hạn hoặc không hợp lệ."""
    try:
        payload = jwt.decode(token, _require_jwt_secret(), algorithms=[config.jwt_algorithm])
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    if sub is None or not str(sub).isdigit():
        return None
    return int(sub)
