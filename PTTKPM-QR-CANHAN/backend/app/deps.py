"""Dependencies xác thực & phân quyền: luôn đọc lại Users từ DB ở mỗi request."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import Role, User, UserStatus
from app.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def _resolve_user_from_header(
    request: Request,
    creds: HTTPAuthorizationCredentials | None,
    db: Session,
    *,
    required: bool,
) -> User | None:
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        if required:
            raise AppError(401, "NOT_AUTHENTICATED", "Thiếu hoặc sai token xác thực")
        return None

    user_id = decode_access_token(creds.credentials)
    if user_id is None:
        if required:
            raise AppError(401, "NOT_AUTHENTICATED", "Token không hợp lệ hoặc đã hết hạn")
        return None

    user = db.get(User, user_id)
    if user is None:
        if required:
            raise AppError(401, "NOT_AUTHENTICATED", "Tài khoản không tồn tại")
        return None

    if user.status == UserStatus.LOCKED.value:
        raise AppError(401, "ACCOUNT_LOCKED", "Tài khoản đã bị khóa")

    request.state.user_id = user.user_id
    return user


def get_current_user_allow_pw_change(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    user = _resolve_user_from_header(request, creds, db, required=True)
    assert user is not None
    return user


def get_current_user(user: User = Depends(get_current_user_allow_pw_change)) -> User:
    if user.must_change_password:
        raise AppError(
            403,
            "PASSWORD_CHANGE_REQUIRED",
            "Tài khoản đang dùng mật khẩu tạm, vui lòng đổi mật khẩu trước",
        )
    return user


def get_optional_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    user = _resolve_user_from_header(request, creds, db, required=False)
    if user is not None and user.must_change_password:
        raise AppError(
            403,
            "PASSWORD_CHANGE_REQUIRED",
            "Tài khoản đang dùng mật khẩu tạm, vui lòng đổi mật khẩu trước",
        )
    return user


def require_roles(*allowed_roles: Role | str) -> Callable[[User], User]:
    allowed = {r.value if isinstance(r, Role) else str(r) for r in allowed_roles}

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise AppError(403, "FORBIDDEN", "Bạn không có quyền thực hiện thao tác này")
        return user

    return _checker
