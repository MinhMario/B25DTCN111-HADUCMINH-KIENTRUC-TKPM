"""Router Điểm danh ca trực (Mục 5 API_QR_Event.md)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_roles
from app.models import Role, User
from app.rate_limit import key_staff_user, limiter
from app.schemas import (
    CheckinLogItemOut,
    CheckinManualRequest,
    CheckinResponseOut,
    CheckinScanRequest,
    OfflineSyncOut,
    OfflineSyncRequest,
    Page,
    UndoCheckinOut,
    UndoCheckinRequest,
)
from app.services import checkin as checkin_service

router = APIRouter(tags=["Check-in"])

staff_only = require_roles(Role.STAFF)
organizer_or_admin = require_roles(Role.ORGANIZER, Role.ADMIN)
staff_or_organizer = require_roles(Role.STAFF, Role.ORGANIZER)
staff_organizer_admin = require_roles(Role.STAFF, Role.ORGANIZER, Role.ADMIN)


@router.post("/checkin/scan", response_model=CheckinResponseOut)
@limiter.limit("120/minute", key_func=key_staff_user)
def scan_qr(
    request: Request,
    payload: CheckinScanRequest,
    staff: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> CheckinResponseOut:
    return checkin_service.scan_qr_online(db, staff, payload)


@router.post("/checkin/manual", response_model=CheckinResponseOut)
def manual_checkin(
    payload: CheckinManualRequest,
    staff: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> CheckinResponseOut:
    return checkin_service.manual_checkin(db, staff, payload)


@router.post("/checkin/sync", response_model=OfflineSyncOut)
def sync_offline(
    payload: OfflineSyncRequest,
    staff: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> OfflineSyncOut:
    return checkin_service.sync_offline_scans(db, staff, payload)


@router.delete("/checkin/{log_id}", response_model=UndoCheckinOut)
def undo_checkin(
    log_id: int,
    payload: UndoCheckinRequest | None = Body(default=None),
    actor: User = Depends(organizer_or_admin),
    db: Session = Depends(get_db),
) -> UndoCheckinOut:
    return checkin_service.undo_checkin(db, actor, log_id, payload.reason if payload else None)


@router.get("/events/{event_id}/attendees")
def get_event_attendees(
    event_id: int,
    q: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    viewer: User = Depends(staff_or_organizer),
    db: Session = Depends(get_db),
) -> dict:
    return checkin_service.list_event_attendees(
        db,
        viewer,
        event_id,
        q=q,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.get("/events/{event_id}/checkins", response_model=Page[CheckinLogItemOut])
def get_event_checkins(
    event_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    viewer: User = Depends(staff_organizer_admin),
    db: Session = Depends(get_db),
) -> Page[CheckinLogItemOut]:
    return checkin_service.list_event_checkins(db, viewer, event_id, page=page, page_size=page_size)
