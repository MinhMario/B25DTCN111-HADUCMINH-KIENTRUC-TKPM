"""Kiểm thử Bước 4 & Bước 5: Điểm danh (7 mã kết quả, song song, thủ công, hoàn tác, ẩn SĐT) & Báo cáo."""
from __future__ import annotations

import io
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import openpyxl
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import config
from app.main import app
from app.models import (
    AuditLog,
    CheckinAttempt,
    EventStaff,
    EventStatus,
    RegStatus,
    Registration,
    Role,
)
from app.qr_token import make_qr_token
from app.time_utils import now_vn
from tests.conftest import auth_headers, make_event, make_user


def test_all_checkin_scan_codes_and_latency(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    staff_assigned = make_user(db_session, email="s1@x.com", role=Role.STAFF.value)
    staff_unassigned = make_user(db_session, email="s2@x.com", role=Role.STAFF.value)
    att1 = make_user(db_session, email="a1@x.com", full_name="Người A", role=Role.ATTENDEE.value)
    att_pending = make_user(db_session, email="a2@x.com", role=Role.ATTENDEE.value)

    # Sự kiện đang mở điểm danh (start_time cách đây 5 phút, end_time còn 2 giờ)
    ev_open = make_event(
        db_session,
        org,
        name="Sự kiện Đang Mở",
        start_offset_hours=-0.1,
        end_offset_hours=2.0,
        deadline_offset_hours=-0.2,
        status=EventStatus.ONGOING.value,
    )
    ev_other = make_event(
        db_session,
        org,
        name="Sự kiện Khác",
        start_offset_hours=-0.1,
        end_offset_hours=2.0,
        deadline_offset_hours=-0.2,
        status=EventStatus.ONGOING.value,
    )
    ev_future = make_event(
        db_session,
        org,
        name="Sự kiện Tương Lai Xa",
        start_offset_hours=48.0,
        end_offset_hours=50.0,
        status=EventStatus.UPCOMING.value,
    )
    ev_expired = make_event(
        db_session,
        org,
        name="Sự kiện Đã Quá Giờ",
        start_offset_hours=-5.0,
        end_offset_hours=-1.0,
        deadline_offset_hours=-6.0,
        status=EventStatus.COMPLETED.value,
    )

    for ev in (ev_open, ev_other, ev_future, ev_expired):
        db_session.add(EventStaff(event_id=ev.event_id, staff_id=staff_assigned.user_id, assigned_at=now_vn()))

    now = now_vn()
    reg_valid = Registration(
        event_id=ev_open.event_id,
        attendee_id=att1.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    reg_pending = Registration(
        event_id=ev_open.event_id,
        attendee_id=att_pending.user_id,
        status=RegStatus.PENDING.value,
        qr_version=0,
        qr_active=False,
        registration_time=now,
        updated_at=now,
    )
    reg_future = Registration(
        event_id=ev_future.event_id,
        attendee_id=att1.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    reg_expired = Registration(
        event_id=ev_expired.event_id,
        attendee_id=att1.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    db_session.add_all([reg_valid, reg_pending, reg_future, reg_expired])
    db_session.commit()

    valid_qr = make_qr_token(config.qr_secret_key, reg_valid.registration_id, 0)
    pending_qr = make_qr_token(config.qr_secret_key, reg_pending.registration_id, 0)
    future_qr = make_qr_token(config.qr_secret_key, reg_future.registration_id, 0)
    expired_qr = make_qr_token(config.qr_secret_key, reg_expired.registration_id, 0)

    # 1. Staff_Not_Assigned -> 403
    r1 = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_unassigned),
        json={"event_id": ev_open.event_id, "qr_token": valid_qr},
    )
    assert r1.status_code == 403
    assert r1.json()["code"] == "Staff_Not_Assigned"

    # 3. Invalid_Token (sai chữ ký & QR cũ sau khi regenerate)
    r_bad = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_open.event_id, "qr_token": "QR1.999999." + "a" * 32},
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["code"] == "Invalid_Token"

    # Cấp lại QR cho reg_valid -> valid_qr cũ trở thành Invalid_Token
    regen = client.post(
        f"/api/v1/registrations/{reg_valid.registration_id}/qr/regenerate",
        headers=auth_headers(org),
    )
    assert regen.status_code == 200
    fresh_qr = regen.json()["qr_token"]

    r_old_qr = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_open.event_id, "qr_token": valid_qr},
    )
    assert r_old_qr.json()["code"] == "Invalid_Token"

    # 4. Wrong_Event
    r_wrong_ev = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_other.event_id, "qr_token": fresh_qr},
    )
    assert r_wrong_ev.json()["code"] == "Wrong_Event"

    # 5b. Not_Valid_Registration (Pending)
    r_not_valid = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_open.event_id, "qr_token": pending_qr},
    )
    assert r_not_valid.json()["code"] == "Not_Valid_Registration"

    # 6. Token_Expired
    r_exp = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_expired.event_id, "qr_token": expired_qr},
    )
    assert r_exp.json()["code"] == "Token_Expired"

    # 7. Event_Not_Open
    r_not_open = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_future.event_id, "qr_token": future_qr},
    )
    assert r_not_open.json()["code"] == "Event_Not_Open"

    # Thành công + đo thời gian < 3 giây + kiểm tra 2 (client_scan_id idempotent)
    scan_uuid = str(uuid.uuid4())
    t0 = time.perf_counter()
    r_ok = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={
            "event_id": ev_open.event_id,
            "qr_token": fresh_qr,
            "gate": "Cổng A",
            "client_scan_id": scan_uuid,
        },
    )
    elapsed = time.perf_counter() - t0
    assert elapsed < 3.0
    assert r_ok.status_code == 200
    assert r_ok.json()["valid"] is True
    assert r_ok.json()["code"] == "Success"

    attempts_before = db_session.execute(select(func.count()).select_from(CheckinAttempt)).scalar_one()
    # Gửi lại cùng client_scan_id -> trả lại Success cũ, không ghi thêm dòng Checkin_Attempts
    r_idem = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={
            "event_id": ev_open.event_id,
            "qr_token": fresh_qr,
            "gate": "Cổng A",
            "client_scan_id": scan_uuid,
        },
    )
    assert r_idem.json()["code"] == "Success"
    attempts_after = db_session.execute(select(func.count()).select_from(CheckinAttempt)).scalar_one()
    assert attempts_after == attempts_before

    # 5a. Duplicate (với client_scan_id mới)
    r_dup = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(staff_assigned),
        json={"event_id": ev_open.event_id, "qr_token": fresh_qr, "gate": "Cổng B"},
    )
    assert r_dup.json()["valid"] is False
    assert r_dup.json()["code"] == "Duplicate"
    assert r_dup.json()["attendee"]["full_name"] == "Người A"


def test_two_staff_simultaneous_scan_same_ticket(db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    s1 = make_user(db_session, email="s1@x.com", role=Role.STAFF.value)
    s2 = make_user(db_session, email="s2@x.com", role=Role.STAFF.value)
    att = make_user(db_session, email="att@x.com", role=Role.ATTENDEE.value)

    ev = make_event(
        db_session,
        org,
        start_offset_hours=-0.1,
        end_offset_hours=2.0,
        deadline_offset_hours=-0.2,
        status=EventStatus.ONGOING.value,
    )
    now = now_vn()
    db_session.add_all(
        [
            EventStaff(event_id=ev.event_id, staff_id=s1.user_id, assigned_at=now),
            EventStaff(event_id=ev.event_id, staff_id=s2.user_id, assigned_at=now),
        ]
    )
    reg = Registration(
        event_id=ev.event_id,
        attendee_id=att.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    db_session.add(reg)
    db_session.commit()

    qr_tok = make_qr_token(config.qr_secret_key, reg.registration_id, 0)
    event_id = ev.event_id
    hdrs = [auth_headers(s1), auth_headers(s2)]

    def scan_once(hdr: dict[str, str]):
        with TestClient(app) as c:
            res = c.post("/api/v1/checkin/scan", headers=hdr, json={"event_id": event_id, "qr_token": qr_tok})
            return res.status_code, res.json()["code"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(scan_once, hdrs))

    assert all(st == 200 for st, _ in outcomes)
    codes = sorted(code for _, code in outcomes)
    assert codes == ["Duplicate", "Success"]


def test_manual_checkin_undo_field_masking_and_reports(client: TestClient, db_session: Session):
    admin = make_user(db_session, email="admin@x.com", role=Role.ADMIN.value)
    org1 = make_user(db_session, email="org1@x.com", role=Role.ORGANIZER.value)
    org2 = make_user(db_session, email="org2@x.com", role=Role.ORGANIZER.value)
    staff = make_user(db_session, email="staff@x.com", full_name="Staff Một", role=Role.STAFF.value)
    att1 = make_user(
        db_session,
        email="att1@x.com",
        full_name="Sinh Viên 1",
        phone="0911222333",
        student_code="B25DTCN999",
        organization="PTIT",
        role=Role.ATTENDEE.value,
    )
    att2 = make_user(db_session, email="att2@x.com", full_name="Sinh Viên 2", role=Role.ATTENDEE.value)

    ev = make_event(
        db_session,
        org1,
        start_offset_hours=-0.5,
        end_offset_hours=2.0,
        deadline_offset_hours=-1.0,
        status=EventStatus.ONGOING.value,
    )
    now = now_vn()
    db_session.add(EventStaff(event_id=ev.event_id, staff_id=staff.user_id, assigned_at=now))
    reg1 = Registration(
        event_id=ev.event_id,
        attendee_id=att1.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    reg2 = Registration(
        event_id=ev.event_id,
        attendee_id=att2.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    db_session.add_all([reg1, reg2])
    db_session.commit()

    # Manual thiếu note -> 400 NOTE_REQUIRED
    r_no_note = client.post(
        "/api/v1/checkin/manual",
        headers=auth_headers(staff),
        json={"event_id": ev.event_id, "registration_id": reg1.registration_id},
    )
    assert r_no_note.status_code == 400
    assert r_no_note.json()["code"] == "NOTE_REQUIRED"

    # Manual hợp lệ -> Success (is_late=True vì start_time cách đây 30 phút > 15 phút)
    r_man = client.post(
        "/api/v1/checkin/manual",
        headers=auth_headers(staff),
        json={"event_id": ev.event_id, "registration_id": reg1.registration_id, "note": "Camera hỏng"},
    )
    assert r_man.status_code == 200
    assert r_man.json()["valid"] is True
    assert r_man.json()["is_late"] is True
    log_id = r_man.json()["log_id"]

    # Kiểm tra ẩn trường ở GET /events/{id}/attendees (Staff không thấy phone / student_code)
    r_att_staff = client.get(f"/api/v1/events/{ev.event_id}/attendees", headers=auth_headers(staff))
    assert r_att_staff.status_code == 200
    first_staff_item = r_att_staff.json()["items"][0]
    assert "phone" not in first_staff_item
    assert "student_code" not in first_staff_item

    r_att_org = client.get(f"/api/v1/events/{ev.event_id}/attendees", headers=auth_headers(org1))
    first_org_item = next(x for x in r_att_org.json()["items"] if x["registration_id"] == reg1.registration_id)
    assert first_org_item["phone"] == "0911222333"
    assert first_org_item["student_code"] == "B25DTCN999"

    # Dashboard B.9 & xuất báo cáo Excel/PDF
    dash = client.get(f"/api/v1/events/{ev.event_id}/dashboard", headers=auth_headers(staff)).json()
    assert set(dash.keys()) == {"event", "summary", "by_staff", "recent_checkins"}
    assert dash["summary"]["total_registered"] == 2
    assert dash["summary"]["total_checked_in"] == 1
    assert dash["summary"]["total_not_checked_in"] == 1
    assert dash["summary"]["attendance_rate"] == 50.0
    assert dash["by_staff"][0]["manual_checkins"] == 1

    # Organizer khác không xuất được báo cáo -> 403
    assert (
        client.get(f"/api/v1/events/{ev.event_id}/report/export?format=xlsx", headers=auth_headers(org2)).status_code
        == 403
    )

    # Xuất XLSX và đối chiếu số liệu khớp Dashboard
    r_xlsx = client.get(f"/api/v1/events/{ev.event_id}/report/export?format=xlsx", headers=auth_headers(org1))
    assert r_xlsx.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content), data_only=True)
    ws_sum = wb["Summary"]
    kv = {row[0]: row[1] for row in ws_sum.iter_rows(values_only=True)}
    assert kv["Total Registered"] == dash["summary"]["total_registered"]
    assert kv["Total Checked In"] == dash["summary"]["total_checked_in"]
    assert kv["Attendance Rate (%)"] == dash["summary"]["attendance_rate"]

    # Xuất PDF & Xuất danh sách đăng ký & Lịch sử tham dự & Báo cáo Admin
    r_pdf = client.get(f"/api/v1/events/{ev.event_id}/report/export?format=pdf", headers=auth_headers(org1))
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF-")

    r_reg_exp = client.get(f"/api/v1/events/{ev.event_id}/registrations/export?format=xlsx", headers=auth_headers(org1))
    assert r_reg_exp.status_code == 200

    r_my_att = client.get("/api/v1/me/attendance", headers=auth_headers(att1))
    assert r_my_att.status_code == 200
    assert r_my_att.json()["total"] == 1

    r_admin_ov = client.get("/api/v1/admin/reports/overview", headers=auth_headers(admin))
    assert r_admin_ov.status_code == 200
    assert r_admin_ov.json()["total_checked_in"] == 1

    # Hoàn tác điểm danh -> đưa về Registered & ghi Audit CHECKIN_UNDO
    r_undo = client.request(
        "DELETE",
        f"/api/v1/checkin/{log_id}",
        headers=auth_headers(org1),
        json={"reason": "Bấm nhầm người"},
    )
    assert r_undo.status_code == 200
    assert r_undo.json()["status"] == "Registered"

    db_session.expire_all()
    assert db_session.get(Registration, reg1.registration_id).status == "Registered"
    undo_audit = db_session.execute(
        select(AuditLog).where(AuditLog.action == "CHECKIN_UNDO")
    ).scalar_one_or_none()
    assert undo_audit is not None
