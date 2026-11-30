"""Router Sự kiện & Phân công Staff (Mục 3 API_QR_Event.md)."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_optional_user, require_roles
from app.models import Role, User
from app.schemas import (
    BannerUploadOut,
    CancelEventRequest,
    EventCreateRequest,
    EventOut,
    EventUpdateRequest,
    MessageOut,
    Page,
    StaffAssignRequest,
    StaffMemberOut,
)
from app.services import events as events_service

router = APIRouter(tags=["Events"])
organizer_only = require_roles(Role.ORGANIZER)
staff_only = require_roles(Role.STAFF)


@router.get("/events", response_model=Page[EventOut])
def list_public_events(
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = Query(default=None, alias="from"),
    dt_to: datetime | None = Query(default=None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    viewer: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    return events_service.list_public_events(
        db,
        q=q,
        status=status,
        dt_from=dt_from,
        dt_to=dt_to,
        page=page,
        page_size=page_size,
        viewer=viewer,
    )


@router.get("/events/{event_id}", response_model=EventOut)
def get_event_detail(
    event_id: int,
    viewer: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.get_event_detail(db, event_id, viewer=viewer)


@router.get("/organizer/events", response_model=Page[EventOut])
def list_my_organized_events(
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = Query(default=None, alias="from"),
    dt_to: datetime | None = Query(default=None, alias="to"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    return events_service.list_organizer_events(
        db,
        organizer,
        q=q,
        status=status,
        dt_from=dt_from,
        dt_to=dt_to,
        page=page,
        page_size=page_size,
    )


@router.post("/events", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreateRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.create_event(db, organizer, payload)


@router.put("/events/{event_id}", response_model=EventOut)
def update_event(
    event_id: int,
    payload: EventUpdateRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.update_event(db, organizer, event_id, payload)


@router.post("/events/{event_id}/banner", response_model=BannerUploadOut)
async def upload_banner(
    event_id: int,
    file: UploadFile = File(...),
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> BannerUploadOut:
    return await events_service.upload_event_banner(db, organizer, event_id, file)


@router.delete("/events/{event_id}", response_model=MessageOut)
def delete_draft_event(
    event_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> MessageOut:
    events_service.delete_draft_event(db, organizer, event_id)
    return MessageOut(message="Đã xóa sự kiện nháp")


@router.post("/events/{event_id}/publish", response_model=EventOut)
def publish_event(
    event_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.publish_event(db, organizer, event_id)


@router.post("/events/{event_id}/cancel", response_model=EventOut)
def cancel_event(
    event_id: int,
    payload: CancelEventRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> EventOut:
    return events_service.organizer_cancel_event(db, organizer, event_id, payload.reason)


@router.get("/organizer/staff-candidates", response_model=list[StaffMemberOut])
def get_staff_candidates(
    q: str | None = None,
    _: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> list[StaffMemberOut]:
    return events_service.list_staff_candidates(db, q=q)


@router.get("/events/{event_id}/staff", response_model=list[StaffMemberOut])
def get_event_staff(
    event_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> list[StaffMemberOut]:
    return events_service.list_event_staff(db, organizer, event_id)


@router.post("/events/{event_id}/staff", response_model=StaffMemberOut, status_code=status.HTTP_201_CREATED)
def assign_staff(
    event_id: int,
    payload: StaffAssignRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> StaffMemberOut:
    return events_service.assign_staff_to_event(db, organizer, event_id, payload.staff_id)


@router.delete("/events/{event_id}/staff/{staff_id}", response_model=MessageOut)
def unassign_staff(
    event_id: int,
    staff_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> MessageOut:
    events_service.remove_staff_from_event(db, organizer, event_id, staff_id)
    return MessageOut(message="Đã gỡ phân công Staff")


@router.get("/staff/events", response_model=Page[EventOut])
def list_staff_events(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    staff: User = Depends(staff_only),
    db: Session = Depends(get_db),
) -> Page[EventOut]:
    return events_service.list_assigned_events_for_staff(db, staff, page=page, page_size=page_size)
