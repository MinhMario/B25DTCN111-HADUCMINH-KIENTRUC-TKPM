"""Dịch vụ quản lý Sự kiện & phân công Staff (Mục 3 API_QR_Event.md)."""
from __future__ import annotations

import secrets
from datetime import datetime

from fastapi import UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import config
from app.errors import AppError
from app.models import (
    Event,
    EventStaff,
    EventStatus,
    NotiType,
    RegStatus,
    Registration,
    Role,
    User,
    UserStatus,
)
from app.schemas import (
    BannerUploadOut,
    EventCreateRequest,
    EventOut,
    EventUpdateRequest,
    MyRegistrationBrief,
    Page,
    StaffMemberOut,
)
from app.services import notify
from app.services.common import paginate_stmt, record_audit
from app.time_utils import normalize_vn_dt, now_vn

OCCUPIED_STATUSES = (
    RegStatus.PENDING.value,
    RegStatus.REGISTERED.value,
    RegStatus.CHECKED_IN.value,
)


def count_occupied_slots(db: Session, event_id: int) -> int:
    return int(
        db.execute(
            select(func.count())
            .select_from(Registration)
            .where(
                Registration.event_id == event_id,
                Registration.status.in_(OCCUPIED_STATUSES),
            )
        ).scalar_one()
    )


def promote_waitlist(db: Session, event: Event) -> list[Registration]:
    """Đẩy người từ danh sách chờ (Waitlisted) có registration_time sớm nhất vào khi còn chỗ."""
    promoted: list[Registration] = []
    while True:
        if event.max_attendees is not None:
            occupied = count_occupied_slots(db, event.event_id)
            if occupied >= event.max_attendees:
                break

        next_waitlisted = db.execute(
            select(Registration)
            .where(
                Registration.event_id == event.event_id,
                Registration.status == RegStatus.WAITLISTED.value,
            )
            .order_by(Registration.registration_time.asc(), Registration.registration_id.asc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()

        if next_waitlisted is None:
            break

        now = now_vn()
        attendee = db.get(User, next_waitlisted.attendee_id)
        if event.require_approval:
            next_waitlisted.status = RegStatus.PENDING.value
            next_waitlisted.qr_active = False
            next_waitlisted.updated_at = now
            db.flush()
            if attendee:
                notify.queue_email(
                    db,
                    recipient_email=attendee.email,
                    registration_id=next_waitlisted.registration_id,
                    noti_type=NotiType.WAITLIST_PROMOTED,
                    title=f"[{event.event_name}] Bạn đã được chuyển khỏi danh sách chờ",
                    content=(
                        f"Xin chào {attendee.full_name}, đăng ký tham dự sự kiện '{event.event_name}' "
                        "của bạn đã được chuyển sang trạng thái chờ Ban tổ chức phê duyệt (Pending)."
                    ),
                )
        else:
            next_waitlisted.status = RegStatus.REGISTERED.value
            next_waitlisted.qr_active = True
            next_waitlisted.updated_at = now
            db.flush()
            if attendee:
                notify.queue_email(
                    db,
                    recipient_email=attendee.email,
                    registration_id=next_waitlisted.registration_id,
                    noti_type=NotiType.WAITLIST_PROMOTED,
                    title=f"[{event.event_name}] Đã có chỗ trống – Đăng ký thành công",
                    content=(
                        f"Xin chào {attendee.full_name}, bạn đã được đẩy từ danh sách chờ vào danh sách "
                        f"chính thức của sự kiện '{event.event_name}'."
                    ),
                )
                notify.queue_email(
                    db,
                    recipient_email=attendee.email,
                    registration_id=next_waitlisted.registration_id,
                    noti_type=NotiType.QR_CONFIRMATION,
                    title=f"[{event.event_name}] Vé điện tử QR của bạn",
                    content=(
                        f"Xin chào {attendee.full_name}, vé điện tử QR cho sự kiện '{event.event_name}' "
                        "được đính kèm trong email này."
                    ),
                )

        promoted.append(next_waitlisted)

    return promoted


def event_to_out(db: Session, event: Event, viewer: User | None = None) -> EventOut:
    occupied = count_occupied_slots(db, event.event_id)
    remaining = None if event.max_attendees is None else max(0, event.max_attendees - occupied)

    my_reg: MyRegistrationBrief | None = None
    if viewer is not None:
        reg = db.execute(
            select(Registration).where(
                Registration.event_id == event.event_id,
                Registration.attendee_id == viewer.user_id,
            )
        ).scalar_one_or_none()
        if reg is not None:
            my_reg = MyRegistrationBrief(registration_id=reg.registration_id, status=reg.status)

    organizer = event.organizer or db.get(User, event.organizer_id)
    return EventOut(
        event_id=event.event_id,
        event_name=event.event_name,
        description=event.description,
        banner_url=event.banner_url,
        location=event.location,
        organizer_id=event.organizer_id,
        organizer_name=organizer.full_name if organizer else None,
        start_time=event.start_time,
        end_time=event.end_time,
        registration_deadline=event.registration_deadline,
        max_attendees=event.max_attendees,
        remaining_slots=remaining,
        require_approval=event.require_approval,
        status=event.status,
        cancel_reason=event.cancel_reason,
        my_registration=my_reg,
        created_at=event.created_at,
        updated_at=event.updated_at,
    )


def _validate_event_times_and_capacity(
    start_time: datetime,
    end_time: datetime,
    registration_deadline: datetime | None,
    max_attendees: int | None,
) -> None:
    if end_time <= start_time:
        raise AppError(400, "INVALID_EVENT_TIME", "end_time phải sau start_time")
    if registration_deadline is not None and registration_deadline > start_time:
        raise AppError(400, "INVALID_EVENT_TIME", "Hạn đăng ký không được sau giờ bắt đầu sự kiện")
    if max_attendees is not None and max_attendees <= 0:
        raise AppError(400, "INVALID_VALUE", "Số lượng tối đa phải lớn hơn 0")


def _require_owned_event(db: Session, event_id: int, organizer: User, *, lock: bool = False) -> Event:
    stmt = select(Event).where(Event.event_id == event_id)
    if lock:
        stmt = stmt.with_for_update()
    event = db.execute(stmt).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    return event


def list_public_events(
    db: Session,
    *,
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
    viewer: User | None = None,
) -> Page[EventOut]:
    public_statuses = {EventStatus.UPCOMING.value, EventStatus.ONGOING.value}
    stmt = select(Event).where(Event.status.in_(public_statuses)).order_by(Event.start_time.asc())
    if status:
        if status not in public_statuses:
            return Page(items=[], total=0, page=max(1, page), page_size=max(1, min(page_size, 100)))
        stmt = stmt.where(Event.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(Event.event_name.ilike(kw), Event.location.ilike(kw)))
    if dt_from is not None:
        stmt = stmt.where(Event.start_time >= normalize_vn_dt(dt_from))
    if dt_to is not None:
        stmt = stmt.where(Event.start_time <= normalize_vn_dt(dt_to))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[event_to_out(db, ev, viewer) for ev in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def get_event_detail(db: Session, event_id: int, viewer: User | None = None) -> EventOut:
    event = db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.status == EventStatus.DRAFT.value:
        if viewer is None or (
            viewer.role != Role.ADMIN.value and event.organizer_id != viewer.user_id
        ):
            raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    return event_to_out(db, event, viewer)


def list_organizer_events(
    db: Session,
    organizer: User,
    *,
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[EventOut]:
    stmt = select(Event).where(Event.organizer_id == organizer.user_id).order_by(Event.created_at.desc(), Event.event_id.desc())
    if status:
        stmt = stmt.where(Event.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(Event.event_name.ilike(kw), Event.location.ilike(kw)))
    if dt_from is not None:
        stmt = stmt.where(Event.start_time >= normalize_vn_dt(dt_from))
    if dt_to is not None:
        stmt = stmt.where(Event.start_time <= normalize_vn_dt(dt_to))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[event_to_out(db, ev, organizer) for ev in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def list_admin_events(
    db: Session,
    *,
    q: str | None = None,
    status: str | None = None,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[EventOut]:
    stmt = select(Event).order_by(Event.created_at.desc(), Event.event_id.desc())
    if status:
        stmt = stmt.where(Event.status == status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(Event.event_name.ilike(kw), Event.location.ilike(kw)))
    if dt_from is not None:
        stmt = stmt.where(Event.start_time >= normalize_vn_dt(dt_from))
    if dt_to is not None:
        stmt = stmt.where(Event.start_time <= normalize_vn_dt(dt_to))

    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[event_to_out(db, ev) for ev in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


def create_event(db: Session, organizer: User, payload: EventCreateRequest) -> EventOut:
    name = payload.event_name.strip()
    loc = payload.location.strip()
    if not name or not loc:
        raise AppError(400, "INVALID_FIELD", "Tên sự kiện và địa điểm không được để trống")

    start_dt = normalize_vn_dt(payload.start_time)
    end_dt = normalize_vn_dt(payload.end_time)
    deadline_dt = normalize_vn_dt(payload.registration_deadline)
    assert start_dt is not None and end_dt is not None

    _validate_event_times_and_capacity(start_dt, end_dt, deadline_dt, payload.max_attendees)

    now = now_vn()
    event = Event(
        event_name=name,
        description=payload.description,
        banner_url=payload.banner_url.strip() if payload.banner_url else None,
        location=loc,
        organizer_id=organizer.user_id,
        start_time=start_dt,
        end_time=end_dt,
        registration_deadline=deadline_dt,
        max_attendees=payload.max_attendees,
        require_approval=payload.require_approval,
        status=EventStatus.DRAFT.value,
        created_at=now,
        updated_at=now,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event_to_out(db, event, organizer)


def update_event(db: Session, organizer: User, event_id: int, payload: EventUpdateRequest) -> EventOut:
    event = _require_owned_event(db, event_id, organizer, lock=True)
    if event.status in (EventStatus.COMPLETED.value, EventStatus.CANCELLED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Không thể chỉnh sửa sự kiện đã kết thúc hoặc đã hủy")

    fields = payload.model_fields_set
    old_name = event.event_name
    old_loc = event.location
    old_start = event.start_time
    old_end = event.end_time
    old_max = event.max_attendees

    new_name = event.event_name
    if "event_name" in fields:
        if payload.event_name is None or not payload.event_name.strip():
            raise AppError(400, "INVALID_FIELD", "Tên sự kiện không được để trống")
        new_name = payload.event_name.strip()

    new_loc = event.location
    if "location" in fields:
        if payload.location is None or not payload.location.strip():
            raise AppError(400, "INVALID_FIELD", "Địa điểm không được để trống")
        new_loc = payload.location.strip()

    new_start = normalize_vn_dt(payload.start_time) if "start_time" in fields and payload.start_time else event.start_time
    new_end = normalize_vn_dt(payload.end_time) if "end_time" in fields and payload.end_time else event.end_time
    if "start_time" in fields and payload.start_time is None:
        raise AppError(400, "INVALID_FIELD", "start_time không được để rỗng")
    if "end_time" in fields and payload.end_time is None:
        raise AppError(400, "INVALID_FIELD", "end_time không được để rỗng")

    new_deadline = (
        normalize_vn_dt(payload.registration_deadline)
        if "registration_deadline" in fields
        else event.registration_deadline
    )
    new_max = payload.max_attendees if "max_attendees" in fields else event.max_attendees

    assert new_start is not None and new_end is not None
    _validate_event_times_and_capacity(new_start, new_end, new_deadline, new_max)

    occupied = count_occupied_slots(db, event.event_id)
    if new_max is not None and new_max < occupied:
        raise AppError(
            409,
            "CAPACITY_BELOW_REGISTERED",
            "Sức chứa mới nhỏ hơn số người đã đăng ký chiếm chỗ",
        )

    event.event_name = new_name
    event.location = new_loc
    event.start_time = new_start
    event.end_time = new_end
    event.registration_deadline = new_deadline
    event.max_attendees = new_max

    if "description" in fields:
        event.description = payload.description
    if "banner_url" in fields:
        event.banner_url = payload.banner_url.strip() if payload.banner_url else None
    if "require_approval" in fields and payload.require_approval is not None:
        event.require_approval = payload.require_approval

    event.updated_at = now_vn()
    db.flush()

    capacity_increased = old_max is not None and (new_max is None or new_max > old_max)
    if capacity_increased:
        promote_waitlist(db, event)

    info_changed = (
        new_name != old_name
        or new_loc != old_loc
        or new_start != old_start
        or new_end != old_end
    )
    if info_changed:
        active_regs = db.execute(
            select(Registration).where(
                Registration.event_id == event.event_id,
                Registration.status.in_(
                    (
                        RegStatus.PENDING.value,
                        RegStatus.REGISTERED.value,
                        RegStatus.WAITLISTED.value,
                    )
                ),
            )
        ).scalars().all()
        for reg in active_regs:
            attendee = db.get(User, reg.attendee_id)
            if attendee:
                notify.queue_email(
                    db,
                    recipient_email=attendee.email,
                    registration_id=reg.registration_id,
                    noti_type=NotiType.EVENT_UPDATED,
                    title=f"[{event.event_name}] Thông tin sự kiện đã thay đổi",
                    content=(
                        f"Sự kiện '{event.event_name}' đã được cập nhật: "
                        f"Thời gian {event.start_time.strftime('%Y-%m-%d %H:%M')} - "
                        f"{event.end_time.strftime('%Y-%m-%d %H:%M')}, Địa điểm: {event.location}."
                    ),
                )

    db.commit()
    db.refresh(event)
    return event_to_out(db, event, organizer)


def _detect_image_ext(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


async def upload_event_banner(
    db: Session,
    organizer: User,
    event_id: int,
    upload: UploadFile,
) -> BannerUploadOut:
    event = _require_owned_event(db, event_id, organizer)
    if event.status in (EventStatus.COMPLETED.value, EventStatus.CANCELLED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Không thể tải banner cho sự kiện đã kết thúc hoặc đã hủy")

    data = await upload.read(config.max_banner_bytes + 1)
    if not data:
        raise AppError(400, "INVALID_FILE", "File tải lên rỗng")
    if len(data) > config.max_banner_bytes:
        raise AppError(413, "FILE_TOO_LARGE", "Ảnh banner vượt quá kích thước tối đa 2 MB")

    ext = _detect_image_ext(data)
    if ext is None:
        raise AppError(400, "INVALID_FILE", "Chỉ chấp nhận định dạng ảnh thật JPG, PNG hoặc WEBP")

    config.upload_dir.mkdir(parents=True, exist_ok=True)
    filename = f"banner_{event_id}_{secrets.token_hex(12)}{ext}"
    file_path = config.upload_dir / filename
    file_path.write_bytes(data)

    event.banner_url = f"/uploads/{filename}"
    event.updated_at = now_vn()
    db.commit()
    return BannerUploadOut(banner_url=event.banner_url)


def delete_draft_event(db: Session, organizer: User, event_id: int) -> None:
    event = _require_owned_event(db, event_id, organizer, lock=True)
    if event.status != EventStatus.DRAFT.value:
        raise AppError(409, "EVENT_NOT_DRAFT", "Chỉ được xóa sự kiện đang ở trạng thái bản nháp (Draft)")

    reg_count = db.execute(
        select(func.count()).select_from(Registration).where(Registration.event_id == event.event_id)
    ).scalar_one()
    if reg_count > 0:
        raise AppError(409, "EVENT_HAS_REGISTRATIONS", "Sự kiện đã có người đăng ký, vui lòng dùng chức năng hủy")

    ev_name = event.event_name
    db.delete(event)
    record_audit(
        db,
        user_id=organizer.user_id,
        action="EVENT_DELETE",
        target_table="Events",
        target_id=event_id,
        detail=f"Xóa sự kiện nháp: {ev_name}",
    )
    db.commit()


def publish_event(db: Session, organizer: User, event_id: int) -> EventOut:
    event = _require_owned_event(db, event_id, organizer, lock=True)
    if event.status != EventStatus.DRAFT.value:
        raise AppError(409, "EVENT_NOT_DRAFT", "Chỉ công bố được sự kiện đang ở trạng thái Draft")

    if event.end_time <= now_vn():
        raise AppError(400, "EVENT_ALREADY_ENDED", "Không thể công bố sự kiện có thời gian kết thúc đã qua")

    event.status = EventStatus.UPCOMING.value
    event.updated_at = now_vn()
    db.commit()
    db.refresh(event)
    return event_to_out(db, event, organizer)


def _perform_cancel_event(db: Session, event: Event, actor: User, reason: str) -> EventOut:
    if event.status in (EventStatus.COMPLETED.value, EventStatus.CANCELLED.value):
        raise AppError(409, "EVENT_NOT_CANCELLABLE", "Không thể hủy sự kiện đã kết thúc hoặc đã bị hủy")

    clean_reason = reason.strip() if reason else ""
    if not clean_reason:
        raise AppError(400, "INVALID_FIELD", "Vui lòng nhập lý do hủy sự kiện")

    now = now_vn()
    event.status = EventStatus.CANCELLED.value
    event.cancel_reason = clean_reason
    event.updated_at = now

    regs = db.execute(select(Registration).where(Registration.event_id == event.event_id)).scalars().all()
    notify_statuses = {
        RegStatus.PENDING.value,
        RegStatus.REGISTERED.value,
        RegStatus.WAITLISTED.value,
        RegStatus.CHECKED_IN.value,
    }
    for reg in regs:
        was_active = reg.status in notify_statuses
        reg.qr_active = False
        reg.qr_version += 1
        reg.updated_at = now
        if was_active:
            attendee = db.get(User, reg.attendee_id)
            if attendee:
                notify.queue_email(
                    db,
                    recipient_email=attendee.email,
                    registration_id=reg.registration_id,
                    noti_type=NotiType.EVENT_CANCELLED,
                    title=f"[{event.event_name}] Sự kiện đã bị hủy",
                    content=(
                        f"Sự kiện '{event.event_name}' đã bị hủy. Lý do: {clean_reason}."
                    ),
                )

    record_audit(
        db,
        user_id=actor.user_id,
        action="EVENT_CANCEL",
        target_table="Events",
        target_id=event.event_id,
        detail=f"Hủy sự kiện ({actor.role}): {clean_reason}",
    )
    db.commit()
    db.refresh(event)
    return event_to_out(db, event, actor)


def organizer_cancel_event(db: Session, organizer: User, event_id: int, reason: str | None) -> EventOut:
    event = _require_owned_event(db, event_id, organizer, lock=True)
    return _perform_cancel_event(db, event, organizer, reason or "")


def admin_cancel_event(db: Session, admin_user: User, event_id: int, reason: str | None) -> EventOut:
    event = db.execute(select(Event).where(Event.event_id == event_id).with_for_update()).scalar_one_or_none()
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    return _perform_cancel_event(db, event, admin_user, reason or "")


def list_staff_candidates(db: Session, q: str | None = None) -> list[StaffMemberOut]:
    stmt = (
        select(User)
        .where(User.role == Role.STAFF.value, User.status == UserStatus.ACTIVE.value)
        .order_by(User.full_name.asc())
    )
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(kw), User.email.ilike(kw)))
    users = db.execute(stmt.limit(50)).scalars().all()
    return [
        StaffMemberOut(
            staff_id=u.user_id,
            full_name=u.full_name,
            email=u.email,
            phone=u.phone,
            assigned_at=None,
        )
        for u in users
    ]


def list_event_staff(db: Session, organizer: User, event_id: int) -> list[StaffMemberOut]:
    _require_owned_event(db, event_id, organizer)
    rows = db.execute(
        select(EventStaff, User)
        .join(User, User.user_id == EventStaff.staff_id)
        .where(EventStaff.event_id == event_id)
        .order_by(EventStaff.assigned_at.asc())
    ).all()
    return [
        StaffMemberOut(
            staff_id=u.user_id,
            full_name=u.full_name,
            email=u.email,
            phone=u.phone,
            assigned_at=es.assigned_at,
        )
        for es, u in rows
    ]


def assign_staff_to_event(db: Session, organizer: User, event_id: int, staff_id: int) -> StaffMemberOut:
    event = _require_owned_event(db, event_id, organizer)
    if event.status in (EventStatus.CANCELLED.value, EventStatus.COMPLETED.value):
        raise AppError(409, "EVENT_NOT_EDITABLE", "Không thể phân công Staff cho sự kiện đã hủy hoặc đã kết thúc")

    staff_user = db.get(User, staff_id)
    if (
        staff_user is None
        or staff_user.role != Role.STAFF.value
        or staff_user.status != UserStatus.ACTIVE.value
    ):
        raise AppError(400, "INVALID_STAFF", "Tài khoản không phải là Staff đang hoạt động")

    existing = db.execute(
        select(EventStaff).where(EventStaff.event_id == event_id, EventStaff.staff_id == staff_id)
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(409, "STAFF_ALREADY_ASSIGNED", "Staff này đã được phân công vào sự kiện")

    now = now_vn()
    assignment = EventStaff(event_id=event_id, staff_id=staff_id, assigned_at=now)
    db.add(assignment)
    db.commit()
    return StaffMemberOut(
        staff_id=staff_user.user_id,
        full_name=staff_user.full_name,
        email=staff_user.email,
        phone=staff_user.phone,
        assigned_at=assignment.assigned_at,
    )


def remove_staff_from_event(db: Session, organizer: User, event_id: int, staff_id: int) -> None:
    _require_owned_event(db, event_id, organizer)
    assignment = db.execute(
        select(EventStaff).where(EventStaff.event_id == event_id, EventStaff.staff_id == staff_id)
    ).scalar_one_or_none()
    if assignment is None:
        raise AppError(404, "ASSIGNMENT_NOT_FOUND", "Staff chưa được phân công vào sự kiện này")
    db.delete(assignment)
    db.commit()


def list_assigned_events_for_staff(
    db: Session,
    staff: User,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[EventOut]:
    stmt = (
        select(Event)
        .join(EventStaff, EventStaff.event_id == Event.event_id)
        .where(EventStaff.staff_id == staff.user_id)
        .order_by(Event.start_time.desc())
    )
    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    return Page(
        items=[event_to_out(db, ev, staff) for ev in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
