"""Kiểm thử Khung nền tảng & Bước 1: Auth, Admin, Events, Banner, Xóa nháp, Bộ lọc."""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, EventStatus, Notification, Role
from app.services import notify
from app.time_utils import now_vn
from tests.conftest import auth_headers, make_event, make_user


def test_register_verify_login_and_secret_not_in_db(client: TestClient, db_session: Session):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Nguyễn Văn A",
            "email": "vana@example.com",
            "password": "Password123",
            "phone": "0988111222",
            "student_code": "B25DTCN001",
            "organization": "PTIT",
        },
    )
    assert r.status_code == 201, r.text

    # Chưa xác thực email -> đăng nhập bị từ chối 403 EMAIL_NOT_VERIFIED
    r_login = client.post("/api/v1/auth/login", json={"email": "vana@example.com", "password": "Password123"})
    assert r_login.status_code == 403
    assert r_login.json()["code"] == "EMAIL_NOT_VERIFIED"

    noti = db_session.execute(select(Notification)).scalar_one()
    secret = notify.peek_secret_body(noti.notification_id)
    assert secret is not None
    m = re.search(r"là:\s*(\S+)", secret)
    assert m is not None
    raw_token = m.group(1)

    # Đảm bảo Notifications.content không chứa raw_token
    assert raw_token not in noti.content

    # Xác thực email
    r_ver = client.post("/api/v1/auth/verify-email", json={"token": raw_token})
    assert r_ver.status_code == 200

    # Đăng nhập thành công
    r_ok = client.post("/api/v1/auth/login", json={"email": "vana@example.com", "password": "Password123"})
    assert r_ok.status_code == 200
    token = r_ok.json()["access_token"]

    r_me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert r_me.status_code == 200
    assert r_me.json()["student_code"] == "B25DTCN001"


def test_forgot_reset_and_must_change_password_and_immediate_lock(client: TestClient, db_session: Session):
    admin = make_user(db_session, email="admin@x.com", role=Role.ADMIN.value)

    # Admin tạo tài khoản Organizer (sinh mật khẩu tạm, must_change_password = true)
    r_create = client.post(
        "/api/v1/admin/users",
        headers=auth_headers(admin),
        json={"full_name": "Org 1", "email": "org1@x.com", "role": "Organizer"},
    )
    assert r_create.status_code == 201
    org_id = r_create.json()["user_id"]

    noti = db_session.execute(
        select(Notification).where(Notification.recipient_email == "org1@x.com")
    ).scalar_one()
    secret = notify.peek_secret_body(noti.notification_id)
    assert secret is not None
    temp_pw = re.search(r"Mật khẩu tạm thời:\s*(\S+)", secret).group(1)
    assert temp_pw not in noti.content

    r_login = client.post("/api/v1/auth/login", json={"email": "org1@x.com", "password": temp_pw})
    assert r_login.status_code == 200
    assert r_login.json()["must_change_password"] is True
    org_token = r_login.json()["access_token"]
    org_hdr = {"Authorization": f"Bearer {org_token}"}

    # Bị chặn mọi API khác cho tới khi đổi mật khẩu
    r_blocked = client.get("/api/v1/users/me", headers=org_hdr)
    assert r_blocked.status_code == 403
    assert r_blocked.json()["code"] == "PASSWORD_CHANGE_REQUIRED"

    # Đổi mật khẩu thành công
    r_chg = client.post(
        "/api/v1/auth/change-password",
        headers=org_hdr,
        json={"current_password": temp_pw, "new_password": "NewStrongPassword1"},
    )
    assert r_chg.status_code == 200
    assert client.get("/api/v1/users/me", headers=org_hdr).status_code == 200

    # Admin khóa tài khoản -> token đang cầm lập tức trả 401 ACCOUNT_LOCKED
    r_lock = client.patch(
        f"/api/v1/admin/users/{org_id}/status",
        headers=auth_headers(admin),
        json={"status": "Locked"},
    )
    assert r_lock.status_code == 200
    r_after_lock = client.get("/api/v1/users/me", headers=org_hdr)
    assert r_after_lock.status_code == 401
    assert r_after_lock.json()["code"] == "ACCOUNT_LOCKED"

    # Admin xem chi tiết tài khoản GET /admin/users/{id}
    r_detail = client.get(f"/api/v1/admin/users/{org_id}", headers=auth_headers(admin))
    assert r_detail.status_code == 200
    assert r_detail.json()["status"] == "Locked"


def test_admin_guards_and_role_change_conflicts(client: TestClient, db_session: Session):
    admin = make_user(db_session, email="admin@x.com", role=Role.ADMIN.value)
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    make_event(db_session, org, status=EventStatus.UPCOMING.value)

    # Admin không tự khóa chính mình
    r_self = client.patch(
        f"/api/v1/admin/users/{admin.user_id}/status",
        headers=auth_headers(admin),
        json={"status": "Locked"},
    )
    assert r_self.status_code == 400
    assert r_self.json()["code"] == "CANNOT_MODIFY_SELF"

    # Organizer còn sự kiện Upcoming -> đổi vai trò trả 409 HAS_ACTIVE_EVENTS
    r_role = client.patch(
        f"/api/v1/admin/users/{org.user_id}/role",
        headers=auth_headers(admin),
        json={"role": "Attendee"},
    )
    assert r_role.status_code == 409
    assert r_role.json()["code"] == "HAS_ACTIVE_EVENTS"


def test_banner_upload_validation_and_serving(client: TestClient, db_session: Session):
    org1 = make_user(db_session, email="org1@x.com", role=Role.ORGANIZER.value)
    org2 = make_user(db_session, email="org2@x.com", role=Role.ORGANIZER.value)
    ev = make_event(db_session, org1, status=EventStatus.DRAFT.value)

    # Sai chủ sự kiện -> 403 NOT_EVENT_OWNER
    png_magic = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    r_wrong_owner = client.post(
        f"/api/v1/events/{ev.event_id}/banner",
        headers=auth_headers(org2),
        files={"file": ("banner.png", png_magic, "image/png")},
    )
    assert r_wrong_owner.status_code == 403
    assert r_wrong_owner.json()["code"] == "NOT_EVENT_OWNER"

    # Đuôi .jpg nhưng nội dung text -> 400 INVALID_FILE
    r_fake = client.post(
        f"/api/v1/events/{ev.event_id}/banner",
        headers=auth_headers(org1),
        files={"file": ("fake.jpg", b"not an image at all", "image/jpeg")},
    )
    assert r_fake.status_code == 400
    assert r_fake.json()["code"] == "INVALID_FILE"

    # Quá 2 MB -> 413 FILE_TOO_LARGE
    huge_png = b"\x89PNG\r\n\x1a\n" + b"x" * (2 * 1024 * 1024 + 10)
    r_huge = client.post(
        f"/api/v1/events/{ev.event_id}/banner",
        headers=auth_headers(org1),
        files={"file": ("huge.png", huge_png, "image/png")},
    )
    assert r_huge.status_code == 413
    assert r_huge.json()["code"] == "FILE_TOO_LARGE"

    # Hợp lệ -> lưu tên ngẫu nhiên và tải lại được từ /uploads/...
    r_ok = client.post(
        f"/api/v1/events/{ev.event_id}/banner",
        headers=auth_headers(org1),
        files={"file": ("real.png", png_magic, "image/png")},
    )
    assert r_ok.status_code == 200
    banner_url = r_ok.json()["banner_url"]
    assert banner_url.startswith("/uploads/banner_")
    r_static = client.get(banner_url)
    assert r_static.status_code == 200
    assert r_static.content == png_magic


def test_delete_draft_and_organizer_event_filters(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    att = make_user(db_session, email="att@x.com", role=Role.ATTENDEE.value)

    now = now_vn()
    ev_draft = make_event(
        db_session,
        org,
        name="Workshop Python Cơ Bản",
        location="Phòng 301",
        start_offset_hours=24,
        end_offset_hours=27,
        status=EventStatus.DRAFT.value,
    )
    ev_pub = make_event(
        db_session,
        org,
        name="Hội thảo Cloud",
        location="Hội trường B",
        start_offset_hours=120,
        end_offset_hours=124,
        status=EventStatus.UPCOMING.value,
    )

    # Bộ lọc q, from, to cho GET /organizer/events
    r_q = client.get("/api/v1/organizer/events", params={"q": "Python"}, headers=auth_headers(org))
    assert r_q.status_code == 200
    assert r_q.json()["total"] == 1
    assert r_q.json()["items"][0]["event_id"] == ev_draft.event_id

    from_str = (now + timedelta(hours=100)).strftime("%Y-%m-%dT%H:%M:%S")
    r_from = client.get("/api/v1/organizer/events", params={"from": from_str}, headers=auth_headers(org))
    assert r_from.status_code == 200
    assert r_from.json()["total"] == 1
    assert r_from.json()["items"][0]["event_id"] == ev_pub.event_id

    # Không xóa được sự kiện không phải Draft -> 409 EVENT_NOT_DRAFT
    r_del_pub = client.delete(f"/api/v1/events/{ev_pub.event_id}", headers=auth_headers(org))
    assert r_del_pub.status_code == 409
    assert r_del_pub.json()["code"] == "EVENT_NOT_DRAFT"

    # Xóa nháp chưa có đăng ký -> 200 + ghi Audit EVENT_DELETE
    r_del_ok = client.delete(f"/api/v1/events/{ev_draft.event_id}", headers=auth_headers(org))
    assert r_del_ok.status_code == 200

    audit_row = db_session.execute(
        select(AuditLog).where(AuditLog.action == "EVENT_DELETE")
    ).scalar_one_or_none()
    assert audit_row is not None

    # Nháp đã có đăng ký (vd từ import) -> 409 EVENT_HAS_REGISTRATIONS
    ev_draft_with_reg = make_event(db_session, org, name="Nháp Có Người", status=EventStatus.DRAFT.value)
    csv_bytes = f"full_name,email\nTest,{att.email}\n".encode("utf-8")
    r_imp = client.post(
        f"/api/v1/events/{ev_draft_with_reg.event_id}/registrations/import",
        headers=auth_headers(org),
        files={"file": ("list.csv", csv_bytes, "text/csv")},
    )
    assert r_imp.status_code == 200
    r_del_has_reg = client.delete(f"/api/v1/events/{ev_draft_with_reg.event_id}", headers=auth_headers(org))
    assert r_del_has_reg.status_code == 409
    assert r_del_has_reg.json()["code"] == "EVENT_HAS_REGISTRATIONS"
