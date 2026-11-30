"""Router xác thực & hồ sơ cá nhân (Mục 1 API_QR_Event.md)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, get_current_user_allow_pw_change
from app.models import User
from app.rate_limit import key_email, key_ip, key_ip_and_email, limiter
from app.schemas import (
    ChangePasswordRequest,
    EmailOnlyRequest,
    LoginRequest,
    LoginResponse,
    MessageOut,
    RegisterRequest,
    ResetPasswordRequest,
    UpdateProfileRequest,
    UserOut,
    VerifyEmailRequest,
)
from app.services import auth as auth_service

router = APIRouter(tags=["Auth & Profile"])


@router.post("/auth/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/hour", key_func=key_ip)
def register(
    request: Request,
    payload: RegisterRequest,
    db: Session = Depends(get_db),
) -> UserOut:
    return auth_service.register_attendee(db, payload)


@router.post("/auth/verify-email", response_model=MessageOut)
def verify_email(
    payload: VerifyEmailRequest,
    db: Session = Depends(get_db),
) -> MessageOut:
    auth_service.verify_email(db, payload.token)
    return MessageOut(message="Xác thực email thành công")


@router.post("/auth/resend-verification", response_model=MessageOut)
@limiter.limit("3/hour", key_func=key_email)
def resend_verification(
    request: Request,
    payload: EmailOnlyRequest,
    db: Session = Depends(get_db),
) -> MessageOut:
    msg, dev_tok = auth_service.resend_verification(db, payload.email)
    return MessageOut(message=msg, dev_token=dev_tok)


@router.post("/auth/login", response_model=LoginResponse)
@limiter.limit("5/minute", key_func=key_ip_and_email)
def login(
    request: Request,
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> LoginResponse:
    return auth_service.login(db, payload)


@router.post("/auth/forgot-password", response_model=MessageOut)
@limiter.limit("3/hour", key_func=key_email)
def forgot_password(
    request: Request,
    payload: EmailOnlyRequest,
    db: Session = Depends(get_db),
) -> MessageOut:
    msg, dev_tok = auth_service.forgot_password(db, payload.email)
    return MessageOut(message=msg, dev_token=dev_tok)


@router.post("/auth/reset-password", response_model=MessageOut)
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> MessageOut:
    auth_service.reset_password(db, payload)
    return MessageOut(message="Đặt lại mật khẩu thành công")


@router.post("/auth/change-password", response_model=MessageOut)
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user_allow_pw_change),
    db: Session = Depends(get_db),
) -> MessageOut:
    auth_service.change_password(db, user, payload)
    return MessageOut(message="Đổi mật khẩu thành công")


@router.get("/users/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)) -> UserOut:
    return auth_service.user_to_out(user)


@router.put("/users/me", response_model=UserOut)
def update_me(
    payload: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    return auth_service.update_profile(db, user, payload)
