"""Kiểm thử Bước 8 & Bước 9: Rate Limit (slowapi), Ma trận Phân quyền / Phạm vi & Trọn luồng E2E."""
from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EventStaff, EventStatus, Notification, RegStatus, Registration, Role
from app.services import notify
from app.time_utils import now_vn
from tests.conftest import auth_headers, make_event, make_user


def test_rate_limit_login_endpoint(client: TestClient, db_session: Session):
    make_user(db_session, email="limit@x.com", password="CorrectPassword1", role=Role.ATTENDEE.value)

    # 5 lần đầu trả 401 INVALID_CREDENTIALS, lần thứ 6 trong 1 phút trả 429 RATE_LIMITED
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": "limit@x.com", "password": "WrongPassword"})
        assert r.status_code == 401

    r6 = client.post("/api/v1/auth/login", json={"email": "limit@x.com", "password": "WrongPassword"})
    assert r6.status_code == 429
    assert r6.json()["code"] == "RATE_LIMITED"


def test_rbac_and_scope_matrix(client: TestClient, db_session: Session):
    admin = make_user(db_session, email="admin@x.com", role=Role.ADMIN.value)
    org1 = make_user(db_session, email="org1@x.com", role=Role.ORGANIZER.value)
    org2 = make_user(db_session, email="org2@x.com", role=Role.ORGANIZER.value)
    staff1 = make_user(db_session, email="staff1@x.com", role=Role.STAFF.value)
    staff2 = make_user(db_session, email="staff2@x.com", role=Role.STAFF.value)
    att1 = make_user(db_session, email="att1@x.com", role=Role.ATTENDEE.value)
    att2 = make_user(db_session, email="att2@x.com", role=Role.ATTENDEE.value)

    ev1 = make_event(db_session, org1, status=EventStatus.ONGOING.value)
    now = now_vn()
    db_session.add(EventStaff(event_id=ev1.event_id, staff_id=staff1.user_id, assigned_at=now))
    reg1 = Registration(
        event_id=ev1.event_id,
        attendee_id=att1.user_id,
        status=RegStatus.REGISTERED.value,
        qr_version=0,
        qr_active=True,
        registration_time=now,
        updated_at=now,
    )
    db_session.add(reg1)
    db_session.commit()

    # 1. Admin endpoints bị từ chối với Organizer / Staff / Attendee
    for u in (org1, staff1, att1):
        assert client.get("/api/v1/admin/users", headers=auth_headers(u)).status_code == 403
        assert client.get("/api/v1/admin/settings", headers=auth_headers(u)).status_code == 403
        assert client.get("/api/v1/admin/audit-logs", headers=auth_headers(u)).status_code == 403
        assert client.get("/api/v1/admin/reports/overview", headers=auth_headers(u)).status_code == 403

    # 2. Organizer KHÔNG được quét QR (chỉ Staff được quét theo ma trận phân quyền)
    r_org_scan = client.post(
        "/api/v1/checkin/scan",
        headers=auth_headers(org1),
        json={"event_id": ev1.event_id, "qr_token": "QR1.1." + "0" * 32},
    )
    assert r_org_scan.status_code == 403

    # 3. Sai phạm vi Organizer (org2 thao tác sự kiện của org1 -> 403)
    assert client.put(f"/api/v1/events/{ev1.event_id}", headers=auth_headers(org2), json={"location": "X"}).status_code == 403
    assert client.get(f"/api/v1/events/{ev1.event_id}/registrations", headers=auth_headers(org2)).status_code == 403
    assert client.get(f"/api/v1/events/{ev1.event_id}/dashboard", headers=auth_headers(org2)).status_code == 403
    assert client.get(f"/api/v1/events/{ev1.event_id}/report", headers=auth_headers(org2)).status_code == 403
    assert client.get(f"/api/v1/registrations/{reg1.registration_id}", headers=auth_headers(org2)).status_code == 403

    # 4. Sai phạm vi Staff (staff2 chưa được phân công vào ev1 -> 403)
    assert client.get(f"/api/v1/events/{ev1.event_id}/dashboard", headers=auth_headers(staff2)).status_code == 403
    assert client.get(f"/api/v1/events/{ev1.event_id}/attendees", headers=auth_headers(staff2)).status_code == 403
    assert client.get(f"/api/v1/events/{ev1.event_id}/checkins", headers=auth_headers(staff2)).status_code == 403

    # 5. Sai phạm vi Attendee (att2 xem đăng ký / QR của att1 -> 403)
    assert client.get(f"/api/v1/registrations/{reg1.registration_id}", headers=auth_headers(att2)).status_code == 403
    assert client.get(f"/api/v1/registrations/{reg1.registration_id}/qr", headers=auth_headers(att2)).status_code == 403

    # 6. Admin xem được checkins mọi sự kiện
    assert client.get(f"/api/v1/events/{ev1.event_id}/checkins", headers=auth_headers(admin)).status_code == 200


def test_full_end_to_end_lifecycle(client: TestClient, db_session: Session):
    """Test trọn luồng Bước 9:
    Admin tạo Organizer + Staff -> đổi mật khẩu tạm -> tạo & công bố sự kiện -> phân công Staff
    -> Attendee đăng ký -> Organizer duyệt -> Attendee lấy vé QR -> Staff quét QR -> xem Dashboard & Báo cáo.
    """
    admin = make_user(db_session, email="admin@e2e.com", role=Role.ADMIN.value)

    def create_and_activate_staff_account(email: str, role: str, new_pw: str) -> dict[str, str]:
        r = client.post(
            "/api/v1/admin/users",
            headers=auth_headers(admin),
            json={"full_name": f"{role} E2E", "email": email, "role": role},
        )
        assert r.status_code == 201
        uid = r.json()["user_id"]
        noti = db_session.execute(
            select(Notification).where(Notification.recipient_email == email)
        ).scalar_one()
        temp_pw = re.search(r"Mật khẩu tạm thời:\s*(\S+)", notify.peek_secret_body(noti.notification_id)).group(1)
        tok = client.post("/api/v1/auth/login", json={"email": email, "password": temp_pw}).json()["access_token"]
        hdr = {"Authorization": f"Bearer {tok}"}
        assert (
            client.post(
                "/api/v1/auth/change-password",
                headers=hdr,
                json={"current_password": temp_pw, "new_password": new_pw},
            ).status_code
            == 200
        )
        return {"headers": hdr, "user_id": uid}

    org_ctx = create_and_activate_staff_account("org@e2e.com", "Organizer", "OrgPass@2026")
    staff_ctx = create_and_activate_staff_account("staff@e2e.com", "Staff", "StaffPass@2026")

    # Organizer tạo sự kiện (bắt đầu sau 10 phút -> nằm trong cửa sổ CHECKIN_OPEN_MINUTES_BEFORE = 30 phút)
    now = now_vn()
    from datetime import timedelta

    start_dt = (now + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
    end_dt = (now + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S")
    deadline_dt = (now + timedelta(minutes=8)).strftime("%Y-%m-%dT%H:%M:%S")

    ev_resp = client.post(
        "/api/v1/events",
        headers=org_ctx["headers"],
        json={
            "event_name": "Ngày hội Công nghệ E2E",
            "location": "Hội trường Lớn",
            "start_time": start_dt,
            "end_time": end_dt,
            "registration_deadline": deadline_dt,
            "max_attendees": 100,
            "require_approval": True,
        },
    )
    assert ev_resp.status_code == 201
    event_id = ev_resp.json()["event_id"]

    # Công bố sự kiện & phân công Staff
    assert client.post(f"/api/v1/events/{event_id}/publish", headers=org_ctx["headers"]).status_code == 200
    assert (
        client.post(
            f"/api/v1/events/{event_id}/staff",
            headers=org_ctx["headers"],
            json={"staff_id": staff_ctx["user_id"]},
        ).status_code
        == 201
    )

    # Attendee tự đăng ký tài khoản, xác thực email và đăng ký sự kiện
    client.post(
        "/api/v1/auth/register",
        json={"full_name": "Attendee E2E", "email": "att@e2e.com", "password": "AttPass@2026"},
    )
    att_noti = db_session.execute(
        select(Notification).where(Notification.recipient_email == "att@e2e.com")
    ).scalar_one()
    ver_tok = re.search(r"là:\s*(\S+)", notify.peek_secret_body(att_noti.notification_id)).group(1)
    assert client.post("/api/v1/auth/verify-email", json={"token": ver_tok}).status_code == 200
    att_jwt = client.post(
        "/api/v1/auth/login", json={"email": "att@e2e.com", "password": "AttPass@2026"}
    ).json()["access_token"]
    att_hdr = {"Authorization": f"Bearer {att_jwt}"}

    reg_resp = client.post(f"/api/v1/events/{event_id}/registrations", headers=att_hdr)
    assert reg_resp.status_code == 201
    reg_id = reg_resp.json()["registration_id"]
    assert reg_resp.json()["status"] == "Pending"

    # Organizer phê duyệt -> Attendee nhận vé QR
    app_resp = client.post(f"/api/v1/registrations/{reg_id}/approve", headers=org_ctx["headers"])
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "Registered"

    qr_resp = client.get(f"/api/v1/registrations/{reg_id}/qr", headers=att_hdr)
    assert qr_resp.status_code == 200
    qr_token = qr_resp.json()["qr_token"]

    # Staff quét QR điểm danh
    scan_resp = client.post(
        "/api/v1/checkin/scan",
        headers=staff_ctx["headers"],
        json={"event_id": event_id, "qr_token": qr_token, "gate": "Cổng Chính"},
    )
    assert scan_resp.status_code == 200
    assert scan_resp.json()["valid"] is True
    assert scan_resp.json()["code"] == "Success"
    assert scan_resp.json()["is_late"] is False

    # Kiểm tra Dashboard & Báo cáo
    dash = client.get(f"/api/v1/events/{event_id}/dashboard", headers=org_ctx["headers"]).json()
    assert dash["summary"]["total_registered"] == 1
    assert dash["summary"]["total_checked_in"] == 1
    assert dash["summary"]["attendance_rate"] == 100.0

    rep = client.get(f"/api/v1/events/{event_id}/report", headers=org_ctx["headers"]).json()
    assert rep["summary"]["total_checked_in"] == 1
    assert len(rep["items"]) == 1
    assert rep["items"][0]["status"] == "Checked_in"
