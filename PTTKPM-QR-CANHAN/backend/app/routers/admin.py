"""Router quản trị Admin (Mục 2 API_QR_Event.md)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_roles
from app.models import Role, User
from app.schemas import (
    AdminCreateUserRequest,
    AdminOverviewOut,
    AdminRoleUpdateRequest,
    AdminStatusUpdateRequest,
    AuditLogOut,
    CancelEventRequest,
    EventOut,
    Page,
    SettingOut,
    SettingUpdateRequest,
    UserOut,
)
from app.services import admin as admin_service
from app.services import events as events_service
from app.services import reports as reports_service

router = APIRouter(prefix="/admin", tags=["Admin"])
admin_only = require_roles(Role.ADMIN)


@router.get("/users", response_model=Page[UserOut])
def list_users(
    role: str | None = None,
    status: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> Page[UserOut]:
    return admin_service.list_users(db, role=role, status=status, q=q, page=page, page_size=page_size)


@router.get("/users/{user_id}", response_model=UserOut)
def get_user_detail(
    user_id: int,
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.get_user_by_id(db, user_id)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: AdminCreateUserRequest,
    admin_user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.create_staff_or_organizer(db, admin_user, payload)


@router.patch("/users/{user_id}/status", response_model=UserOut)
def update_user_status(
    user_id: int,
    payload: AdminStatusUpdateRequest,
    admin_user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.change_user_status(db, admin_user, user_id, payload.status)


@router.patch("/users/{user_id}/role", response_model=UserOut)
def update_user_role(
    user_id: int,
    payload: AdminRoleUpdateRequest,
    admin_user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserOut:
    return admin_service.change_user_role(db, admin_user, user_id, payload.role)


@router.get("/settings", response_model=list[SettingOut])
def get_settings(
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[SettingOut]:
    return admin_service.list_settings(db)


@router.put("/settings/{key}", response_model=SettingOut)
def put_setting(
    key: str,
    payload: SettingUpdateRequest,
    admin_user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> SettingOut:
    return admin_service.update_setting(db, admin_user, key, payload.setting_value)


@router.get("/audit-logs", response_model=Page[AuditLogOut])
def get_audit_logs(
    action: str | None = None,
    user_id: int | None = None,
    dt_from: datetime | None = Query(default=None, alias="from"),
    dt_to: datetime | None = Query(default=None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> Page[AuditLogOut]:
    return admin_service.list_audit_logs(
        db,
        action=action,
        user_id=user_id,
        dt_from=dt_from,
        dt_to=dt_to,
        page=page,
        page_size=page_size,
    )


@router.get("/events", response_model=Page[EventOut])
def get_all_events(
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = Query(default=None, alias="from"),
    dt_to: datetime | None = Query(default=None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    return events_service.list_admin_events(
        db,
        q=q,
        status=status,
        dt_from=dt_from,
        dt_to=dt_to,
        page=page,
        page_size=page_size,
    )


@router.post("/events/{event_id}/cancel", response_model=EventOut)
def cancel_event_as_admin(
    event_id: int,
    payload: CancelEventRequest,
    admin_user: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.admin_cancel_event(db, admin_user, event_id, payload.reason)


@router.get("/reports/overview", response_model=AdminOverviewOut)
def get_overview_report(
    dt_from: datetime | None = Query(default=None, alias="from"),
    dt_to: datetime | None = Query(default=None, alias="to"),
    _: User = Depends(admin_only),
    db: Session = Depends(get_db),
) -> AdminOverviewOut:
    return reports_service.get_admin_overview(db, dt_from=dt_from, dt_to=dt_to)
