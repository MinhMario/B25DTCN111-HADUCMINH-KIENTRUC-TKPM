"""Router Dashboard ca trực, Báo cáo sự kiện & Lịch sử tham dự cá nhân (Mục 5 & 6)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_roles
from app.models import Role, User
from app.schemas import (
    DashboardOut,
    EventReportOut,
    MyAttendanceItemOut,
    Page,
)
from app.services import reports as reports_service

router = APIRouter(tags=["Dashboard & Reports"])

staff_or_organizer = require_roles(Role.STAFF, Role.ORGANIZER)
organizer_only = require_roles(Role.ORGANIZER)
attendee_only = require_roles(Role.ATTENDEE)


@router.get("/events/{event_id}/dashboard", response_model=DashboardOut)
def get_dashboard(
    event_id: int,
    viewer: User = Depends(staff_or_organizer),
    db: Session = Depends(get_db),
) -> DashboardOut:
    return reports_service.get_event_dashboard(db, viewer, event_id)


@router.get("/events/{event_id}/report", response_model=EventReportOut)
def get_event_report(
    event_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> EventReportOut:
    return reports_service.get_event_report(db, organizer, event_id)


@router.get("/events/{event_id}/report/export")
def export_event_report(
    event_id: int,
    format: str = Query(default="xlsx"),
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> Response:
    content_bytes, media_type, filename = reports_service.export_event_report(db, organizer, event_id, format)
    return Response(
        content=content_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/me/attendance", response_model=Page[MyAttendanceItemOut])
def get_my_attendance(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    attendee: User = Depends(attendee_only),
    db: Session = Depends(get_db),
) -> Page[MyAttendanceItemOut]:
    return reports_service.list_my_attendance(db, attendee, page=page, page_size=page_size)
