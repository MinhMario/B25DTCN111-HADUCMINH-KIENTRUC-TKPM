"""Dịch vụ Dashboard ca trực, Báo cáo sự kiện, Xuất Excel/PDF & Báo cáo Admin (Mục 5 & 6)."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    CheckinLog,
    Event,
    RegStatus,
    Registration,
    Role,
    User,
)
from app.schemas import (
    AdminOverviewOut,
    DashboardEventBrief,
    DashboardOut,
    DashboardSummaryOut,
    EventReportAttendeeItem,
    EventReportOut,
    EventReportSummaryOut,
    MyAttendanceItemOut,
    Page,
    RecentCheckinOut,
    StaffCheckinStatOut,
)
from app.services.checkin import is_staff_assigned
from app.services.common import paginate_stmt
from app.time_utils import normalize_vn_dt

_PDF_FONT_NAME: str | None = None


def _get_pdf_font() -> str:
    """Đăng ký font Unicode hỗ trợ tiếng Việt nếu hệ điều hành có sẵn (Windows / Linux DejaVu)."""
    global _PDF_FONT_NAME
    if _PDF_FONT_NAME is not None:
        return _PDF_FONT_NAME

    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/tahoma.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
    ]
    for path in candidates:
        if path.exists():
            try:
                pdfmetrics.registerFont(TTFont("VNFont", str(path)))
                _PDF_FONT_NAME = "VNFont"
                return _PDF_FONT_NAME
            except Exception:
                continue

    _PDF_FONT_NAME = "Helvetica"
    return _PDF_FONT_NAME


def _fetch_summary_from_view(db: Session, event_id: int) -> DashboardSummaryOut:
    row = db.execute(
        text(
            """
            SELECT total_registered, total_checked_in, total_not_checked_in,
                   total_pending, total_waitlisted, COALESCE(attendance_rate, 0) AS attendance_rate
            FROM v_event_attendance_summary
            WHERE event_id = :eid
            """
        ),
        {"eid": event_id},
    ).mappings().one_or_none()

    if row is None:
        return DashboardSummaryOut(
            total_registered=0,
            total_checked_in=0,
            total_not_checked_in=0,
            total_pending=0,
            total_waitlisted=0,
            attendance_rate=0.0,
        )

    return DashboardSummaryOut(
        total_registered=int(row["total_registered"] or 0),
        total_checked_in=int(row["total_checked_in"] or 0),
        total_not_checked_in=int(row["total_not_checked_in"] or 0),
        total_pending=int(row["total_pending"] or 0),
        total_waitlisted=int(row["total_waitlisted"] or 0),
        attendance_rate=float(row["attendance_rate"] or 0.0),
    )


def _fetch_staff_stats_from_view(db: Session, event_id: int) -> list[StaffCheckinStatOut]:
    rows = db.execute(
        text(
            """
            SELECT s.staff_id, u.full_name, s.total_checkins,
                   s.qr_checkins, s.manual_checkins, s.late_checkins
            FROM v_staff_checkin_stats s
            JOIN Users u ON u.user_id = s.staff_id
            WHERE s.event_id = :eid
            ORDER BY s.total_checkins DESC, s.staff_id ASC
            """
        ),
        {"eid": event_id},
    ).mappings().all()

    return [
        StaffCheckinStatOut(
            staff_id=int(r["staff_id"]),
            full_name=str(r["full_name"]),
            total_checkins=int(r["total_checkins"] or 0),
            qr_checkins=int(r["qr_checkins"] or 0),
            manual_checkins=int(r["manual_checkins"] or 0),
            late_checkins=int(r["late_checkins"] or 0),
        )
        for r in rows
    ]


def get_event_dashboard(db: Session, viewer: User, event_id: int) -> DashboardOut:
    event = db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")

    if viewer.role == Role.ORGANIZER.value:
        if event.organizer_id != viewer.user_id:
            raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    elif viewer.role == Role.STAFF.value:
        if not is_staff_assigned(db, event_id, viewer.user_id):
            raise AppError(403, "Staff_Not_Assigned", "Bạn không được phân công vào sự kiện này")
    else:
        raise AppError(403, "FORBIDDEN", "Bạn không có quyền xem dashboard sự kiện này")

    summary = _fetch_summary_from_view(db, event_id)
    by_staff = _fetch_staff_stats_from_view(db, event_id)

    recent_rows = db.execute(
        select(CheckinLog, User)
        .join(Registration, Registration.registration_id == CheckinLog.registration_id)
        .join(User, User.user_id == Registration.attendee_id)
        .where(Registration.event_id == event_id)
        .order_by(CheckinLog.checkin_time.desc(), CheckinLog.log_id.desc())
        .limit(10)
    ).all()

    recent = [
        RecentCheckinOut(
            full_name=u.full_name,
            checkin_time=log.checkin_time,
            method=log.method,
            gate=log.gate,
            is_late=log.is_late,
        )
        for log, u in recent_rows
    ]

    return DashboardOut(
        event=DashboardEventBrief(
            event_id=event.event_id,
            event_name=event.event_name,
            status=event.status,
        ),
        summary=summary,
        by_staff=by_staff,
        recent_checkins=recent,
    )


def _require_owned_event_for_report(db: Session, organizer: User, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Không tìm thấy sự kiện")
    if event.organizer_id != organizer.user_id:
        raise AppError(403, "NOT_EVENT_OWNER", "Bạn không phải người tổ chức của sự kiện này")
    return event


def get_event_report(db: Session, organizer: User, event_id: int) -> EventReportOut:
    event = _require_owned_event_for_report(db, organizer, event_id)
    base_summary = _fetch_summary_from_view(db, event_id)
    by_staff = _fetch_staff_stats_from_view(db, event_id)

    late_count = int(
        db.execute(
            select(func.count())
            .select_from(CheckinLog)
            .join(Registration, Registration.registration_id == CheckinLog.registration_id)
            .where(Registration.event_id == event_id, CheckinLog.is_late.is_(True))
        ).scalar_one()
    )

    regs = db.execute(
        select(Registration)
        .where(
            Registration.event_id == event_id,
            Registration.status.in_((RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value)),
        )
        .order_by(Registration.registration_id.asc())
    ).scalars().all()

    items: list[EventReportAttendeeItem] = []
    for reg in regs:
        user = reg.attendee or db.get(User, reg.attendee_id)
        profile = user.profile if user else None
        log = reg.checkin or db.execute(
            select(CheckinLog).where(CheckinLog.registration_id == reg.registration_id)
        ).scalar_one_or_none()
        items.append(
            EventReportAttendeeItem(
                registration_id=reg.registration_id,
                full_name=user.full_name if user else "",
                email=user.email if user else "",
                phone=user.phone if user else None,
                student_code=profile.student_code if profile else None,
                organization=profile.organization if profile else None,
                status=reg.status,
                source=reg.source,
                checkin_time=log.checkin_time if log else None,
                method=log.method if log else None,
                gate=log.gate if log else None,
                is_late=log.is_late if log else None,
            )
        )

    summary = EventReportSummaryOut(
        **base_summary.model_dump(),
        late_checkins=late_count,
    )
    return EventReportOut(
        event=DashboardEventBrief(
            event_id=event.event_id,
            event_name=event.event_name,
            status=event.status,
        ),
        summary=summary,
        by_staff=by_staff,
        items=items,
    )


def export_event_report(
    db: Session,
    organizer: User,
    event_id: int,
    fmt: str,
) -> tuple[bytes, str, str]:
    report = get_event_report(db, organizer, event_id)
    fmt_norm = (fmt or "xlsx").strip().lower()

    if fmt_norm == "xlsx":
        wb = openpyxl.Workbook()
        ws_sum = wb.active
        assert ws_sum is not None
        ws_sum.title = "Summary"
        ws_sum.append(["Event ID", report.event.event_id])
        ws_sum.append(["Event Name", report.event.event_name])
        ws_sum.append(["Status", report.event.status])
        ws_sum.append(["Total Registered", report.summary.total_registered])
        ws_sum.append(["Total Checked In", report.summary.total_checked_in])
        ws_sum.append(["Total Not Checked In", report.summary.total_not_checked_in])
        ws_sum.append(["Total Pending", report.summary.total_pending])
        ws_sum.append(["Total Waitlisted", report.summary.total_waitlisted])
        ws_sum.append(["Late Checkins", report.summary.late_checkins])
        ws_sum.append(["Attendance Rate (%)", report.summary.attendance_rate])

        ws_att = wb.create_sheet("Attendees")
        ws_att.append(
            [
                "Registration ID",
                "Họ tên",
                "Email",
                "Số điện thoại",
                "Mã SV",
                "Đơn vị",
                "Trạng thái",
                "Nguồn",
                "Giờ check-in",
                "Phương thức",
                "Cổng",
                "Đi muộn",
            ]
        )
        for item in report.items:
            ws_att.append(
                [
                    item.registration_id,
                    item.full_name,
                    item.email,
                    item.phone or "",
                    item.student_code or "",
                    item.organization or "",
                    item.status,
                    item.source,
                    item.checkin_time.strftime("%Y-%m-%d %H:%M:%S") if item.checkin_time else "",
                    item.method or "",
                    item.gate or "",
                    "Có" if item.is_late else ("Không" if item.is_late is False else ""),
                ]
            )

        buf = io.BytesIO()
        wb.save(buf)
        return (
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            f"report_event_{event_id}.xlsx",
        )

    if fmt_norm == "pdf":
        font_name = _get_pdf_font()
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4))
        styles = getSampleStyleSheet()
        title_style = styles["Title"]
        title_style.fontName = font_name
        normal_style = styles["Normal"]
        normal_style.fontName = font_name

        elements = [
            Paragraph(f"BÁO CÁO ĐIỂM DANH SỰ KIỆN: {report.event.event_name}", title_style),
            Spacer(1, 10),
            Paragraph(
                f"Tổng đăng ký hợp lệ: {report.summary.total_registered} | "
                f"Đã check-in: {report.summary.total_checked_in} | "
                f"Chưa check-in: {report.summary.total_not_checked_in} | "
                f"Đi muộn: {report.summary.late_checkins} | "
                f"Tỷ lệ tham dự: {report.summary.attendance_rate}%",
                normal_style,
            ),
            Spacer(1, 12),
        ]

        table_data = [
            ["ID", "Họ tên", "Email", "Mã SV", "Trạng thái", "Giờ check-in", "Phương thức", "Đi muộn"]
        ]
        for it in report.items:
            table_data.append(
                [
                    str(it.registration_id),
                    it.full_name,
                    it.email,
                    it.student_code or "",
                    it.status,
                    it.checkin_time.strftime("%Y-%m-%d %H:%M:%S") if it.checkin_time else "-",
                    it.method or "-",
                    "Có" if it.is_late else "-",
                ]
            )

        tbl = Table(table_data, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), font_name),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5E7EB")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        elements.append(tbl)
        doc.build(elements)
        return buf.getvalue(), "application/pdf", f"report_event_{event_id}.pdf"

    raise AppError(400, "INVALID_VALUE", "Định dạng báo cáo chỉ hỗ trợ xlsx hoặc pdf")


def export_registrations_xlsx(
    db: Session,
    organizer: User,
    event_id: int,
    *,
    status_filter: str | None = None,
    fmt: str = "xlsx",
) -> bytes:
    _require_owned_event_for_report(db, organizer, event_id)
    if fmt.strip().lower() != "xlsx":
        raise AppError(400, "INVALID_VALUE", "Xuất danh sách đăng ký chỉ hỗ trợ định dạng xlsx")

    stmt = (
        select(Registration)
        .where(Registration.event_id == event_id)
        .order_by(Registration.registration_time.asc(), Registration.registration_id.asc())
    )
    if status_filter:
        stmt = stmt.where(Registration.status == status_filter)

    regs = db.execute(stmt).scalars().all()

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Registrations"
    ws.append(["Họ tên", "Email", "Mã SV", "Trạng thái", "Nguồn", "Thời gian đăng ký"])

    for reg in regs:
        user = reg.attendee or db.get(User, reg.attendee_id)
        profile = user.profile if user else None
        ws.append(
            [
                user.full_name if user else "",
                user.email if user else "",
                profile.student_code if profile and profile.student_code else "",
                reg.status,
                reg.source,
                reg.registration_time.strftime("%Y-%m-%d %H:%M:%S"),
            ]
        )

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def get_admin_overview(
    db: Session,
    *,
    dt_from: datetime | None = None,
    dt_to: datetime | None = None,
) -> AdminOverviewOut:
    ev_stmt = select(Event)
    if dt_from is not None:
        ev_stmt = ev_stmt.where(Event.start_time >= normalize_vn_dt(dt_from))
    if dt_to is not None:
        ev_stmt = ev_stmt.where(Event.start_time <= normalize_vn_dt(dt_to))

    events = db.execute(ev_stmt).scalars().all()
    event_ids = [e.event_id for e in events]
    events_by_status: dict[str, int] = {}
    for ev in events:
        events_by_status[ev.status] = events_by_status.get(ev.status, 0) + 1

    total_users = int(db.execute(select(func.count()).select_from(User)).scalar_one())

    if not event_ids:
        return AdminOverviewOut(
            total_events=0,
            events_by_status=events_by_status,
            total_registrations=0,
            total_checked_in=0,
            attendance_rate=0.0,
            total_users=total_users,
        )

    valid_reg_count = int(
        db.execute(
            select(func.count())
            .select_from(Registration)
            .where(
                Registration.event_id.in_(event_ids),
                Registration.status.in_((RegStatus.REGISTERED.value, RegStatus.CHECKED_IN.value)),
            )
        ).scalar_one()
    )
    checked_in_count = int(
        db.execute(
            select(func.count())
            .select_from(CheckinLog)
            .join(Registration, Registration.registration_id == CheckinLog.registration_id)
            .where(Registration.event_id.in_(event_ids))
        ).scalar_one()
    )
    rate = round(100.0 * checked_in_count / valid_reg_count, 2) if valid_reg_count > 0 else 0.0

    return AdminOverviewOut(
        total_events=len(events),
        events_by_status=events_by_status,
        total_registrations=valid_reg_count,
        total_checked_in=checked_in_count,
        attendance_rate=rate,
        total_users=total_users,
    )


def list_my_attendance(
    db: Session,
    attendee: User,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[MyAttendanceItemOut]:
    stmt = (
        select(CheckinLog)
        .join(Registration, Registration.registration_id == CheckinLog.registration_id)
        .where(Registration.attendee_id == attendee.user_id)
        .order_by(CheckinLog.checkin_time.desc(), CheckinLog.log_id.desc())
    )
    rows, total, page, page_size = paginate_stmt(db, stmt, page, page_size)
    items: list[MyAttendanceItemOut] = []
    for log in rows:
        reg = log.registration or db.get(Registration, log.registration_id)
        assert reg is not None
        ev = reg.event or db.get(Event, reg.event_id)
        assert ev is not None
        items.append(
            MyAttendanceItemOut(
                registration_id=reg.registration_id,
                event_id=ev.event_id,
                event_name=ev.event_name,
                location=ev.location,
                start_time=ev.start_time,
                end_time=ev.end_time,
                checkin_time=log.checkin_time,
                method=log.method,
                gate=log.gate,
                is_late=log.is_late,
            )
        )
    return Page(items=items, total=total, page=page, page_size=page_size)
