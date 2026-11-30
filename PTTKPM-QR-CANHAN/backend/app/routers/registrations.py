"""Router Đăng ký tham dự & Vé điện tử QR (Mục 4 API_QR_Event.md)."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_roles
from app.models import Role, User
from app.schemas import (
    CancelRegistrationRequest,
    ImportResultOut,
    MessageOut,
    Page,
    QRTicketOut,
    RegistrationOut,
    RejectRegistrationRequest,
    WalkInRequest,
)
from app.services import notify
from app.services import registrations as reg_service
from app.services import reports as reports_service

router = APIRouter(tags=["Registrations & QR"])

attendee_only = require_roles(Role.ATTENDEE)
organizer_only = require_roles(Role.ORGANIZER)
attendee_or_organizer = require_roles(Role.ATTENDEE, Role.ORGANIZER)


@router.post(
    "/events/{event_id}/registrations",
    response_model=RegistrationOut,
    status_code=status.HTTP_201_CREATED,
)
def register_event(
    event_id: int,
    attendee: User = Depends(attendee_only),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.register_for_event(db, attendee, event_id)


@router.get("/me/registrations", response_model=Page[RegistrationOut])
def get_my_registrations(
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    attendee: User = Depends(attendee_only),
    db: Session = Depends(get_db),
) -> Page[RegistrationOut]:
    return reg_service.list_my_registrations(db, attendee, status=status, page=page, page_size=page_size)


@router.get("/registrations/{registration_id}", response_model=RegistrationOut)
def get_registration_detail(
    registration_id: int,
    viewer: User = Depends(attendee_or_organizer),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.get_registration_detail(db, registration_id, viewer)


@router.post("/registrations/{registration_id}/cancel", response_model=RegistrationOut)
def cancel_registration(
    registration_id: int,
    payload: CancelRegistrationRequest | None = Body(default=None),
    actor: User = Depends(attendee_or_organizer),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.cancel_registration(
        db,
        registration_id,
        actor,
        reason=payload.reason if payload else None,
    )


@router.get("/registrations/{registration_id}/qr", response_model=QRTicketOut)
def get_registration_qr(
    registration_id: int,
    format: str | None = Query(default=None),
    viewer: User = Depends(attendee_or_organizer),
    db: Session = Depends(get_db),
):
    ticket = reg_service.get_qr_ticket(db, registration_id, viewer)
    if format and format.lower() == "png":
        png_bytes = notify.build_qr_png_bytes(ticket.qr_token)
        return Response(content=png_bytes, media_type="image/png")
    return ticket


@router.get("/events/{event_id}/registrations", response_model=Page[RegistrationOut])
def list_event_registrations(
    event_id: int,
    status: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> Page[RegistrationOut]:
    return reg_service.list_event_registrations(
        db,
        organizer,
        event_id,
        status=status,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get("/events/{event_id}/registrations/export")
def export_event_registrations(
    event_id: int,
    format: str = Query(default="xlsx"),
    status: str | None = None,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> Response:
    content_bytes = reports_service.export_registrations_xlsx(db, organizer, event_id, status_filter=status, fmt=format)
    return Response(
        content=content_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="registrations_event_{event_id}.xlsx"'},
    )


@router.post("/registrations/{registration_id}/approve", response_model=RegistrationOut)
def approve_registration(
    registration_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.approve_registration(db, organizer, registration_id)


@router.post("/registrations/{registration_id}/reject", response_model=RegistrationOut)
def reject_registration(
    registration_id: int,
    payload: RejectRegistrationRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.reject_registration(db, organizer, registration_id, payload.reason)


@router.post("/registrations/{registration_id}/qr/regenerate", response_model=QRTicketOut)
def regenerate_qr(
    registration_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> QRTicketOut:
    return reg_service.regenerate_qr(db, organizer, registration_id)


@router.post("/registrations/{registration_id}/qr/resend", response_model=MessageOut)
def resend_qr(
    registration_id: int,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> MessageOut:
    reg_service.resend_qr(db, organizer, registration_id)
    return MessageOut(message="Đã xếp hàng gửi lại vé QR qua email")


@router.post("/events/{event_id}/registrations/import", response_model=ImportResultOut)
async def import_registrations(
    event_id: int,
    file: UploadFile = File(...),
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> ImportResultOut:
    return await reg_service.import_registrations(db, organizer, event_id, file)


@router.post(
    "/events/{event_id}/registrations/walk-in",
    response_model=RegistrationOut,
    status_code=status.HTTP_201_CREATED,
)
def walk_in_registration(
    event_id: int,
    payload: WalkInRequest,
    organizer: User = Depends(organizer_only),
    db: Session = Depends(get_db),
) -> RegistrationOut:
    return reg_service.walk_in_registration(db, organizer, event_id, payload)
