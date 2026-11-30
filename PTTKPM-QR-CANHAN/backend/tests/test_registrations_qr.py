"""Kiểm thử Bước 2 & Bước 3: Đăng ký song song, Waitlist, Quy tắc hủy 4.4, Vé QR."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import config
from app.main import app
from app.models import CheckinLog, CheckinMethod, EventStatus, RegStatus, Registration, Role
from app.qr_token import verify_qr_token
from app.time_utils import now_vn
from tests.conftest import auth_headers, make_event, make_user


def test_20_concurrent_registrations_for_10_slots(db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    ev = make_event(db_session, org, max_attendees=10, require_approval=False, status=EventStatus.UPCOMING.value)

    attendees = [
        make_user(db_session, email=f"att{i}@x.com", full_name=f"Att {i}", role=Role.ATTENDEE.value)
        for i in range(20)
    ]
    headers_list = [auth_headers(u) for u in attendees]
    event_id = ev.event_id

    def worker(hdr: dict[str, str]):
        with TestClient(app) as local_client:
            resp = local_client.post(f"/api/v1/events/{event_id}/registrations", headers=hdr)
            return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(worker, headers_list))

    assert all(code == 201 for code, _ in results), results
    statuses = [body["status"] for _, body in results]
    assert statuses.count("Registered") == 10
    assert statuses.count("Waitlisted") == 10

    # Không dòng nào vi phạm chk_reg_qr_only_valid
    db_session.expire_all()
    all_regs = db_session.execute(select(Registration).where(Registration.event_id == event_id)).scalars().all()
    for r in all_regs:
        if r.status == RegStatus.REGISTERED.value:
            assert r.qr_active is True
        else:
            assert r.qr_active is False


def test_waitlist_promotion_on_cancel_reject_and_capacity_increase(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    ev = make_event(db_session, org, max_attendees=1, require_approval=True, status=EventStatus.UPCOMING.value)

    u1 = make_user(db_session, email="u1@x.com", role=Role.ATTENDEE.value)
    u2 = make_user(db_session, email="u2@x.com", role=Role.ATTENDEE.value)
    u3 = make_user(db_session, email="u3@x.com", role=Role.ATTENDEE.value)

    r1 = client.post(f"/api/v1/events/{ev.event_id}/registrations", headers=auth_headers(u1)).json()
    r2 = client.post(f"/api/v1/events/{ev.event_id}/registrations", headers=auth_headers(u2)).json()
    r3 = client.post(f"/api/v1/events/{ev.event_id}/registrations", headers=auth_headers(u3)).json()

    assert r1["status"] == "Pending"
    assert r2["status"] == "Waitlisted"
    assert r3["status"] == "Waitlisted"

    # Từ chối u1 -> u2 được đẩy lên Pending
    rej = client.post(
        f"/api/v1/registrations/{r1['registration_id']}/reject",
        headers=auth_headers(org),
        json={"reason": "Không đủ điều kiện"},
    )
    assert rej.status_code == 200
    assert client.get(f"/api/v1/registrations/{r2['registration_id']}", headers=auth_headers(u2)).json()["status"] == "Pending"

    # Duyệt u2 -> Registered + qr_active=True
    app_r2 = client.post(
        f"/api/v1/registrations/{r2['registration_id']}/approve",
        headers=auth_headers(org),
    )
    assert app_r2.status_code == 200
    assert app_r2.json()["status"] == "Registered"
    assert app_r2.json()["qr_active"] is True

    # Tăng sức chứa lên 2 -> u3 tự động được đẩy khỏi Waitlisted
    upd = client.put(
        f"/api/v1/events/{ev.event_id}",
        headers=auth_headers(org),
        json={"max_attendees": 2},
    )
    assert upd.status_code == 200
    assert client.get(f"/api/v1/registrations/{r3['registration_id']}", headers=auth_headers(u3)).json()["status"] == "Pending"


def test_cancel_rules_table_4_4_and_reuse_registration_row(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    staff = make_user(db_session, email="staff@x.com", role=Role.STAFF.value)
    u_ok = make_user(db_session, email="u_ok@x.com", role=Role.ATTENDEE.value)
    u_late = make_user(db_session, email="u_late@x.com", role=Role.ATTENDEE.value)
    u_checked = make_user(db_session, email="u_checked@x.com", role=Role.ATTENDEE.value)

    # Sự kiện còn > 24h -> Attendee tự hủy được và đăng ký lại dùng cùng registration_id
    ev_far = make_event(db_session, org, start_offset_hours=48, end_offset_hours=52)
    reg_ok = client.post(f"/api/v1/events/{ev_far.event_id}/registrations", headers=auth_headers(u_ok)).json()
    orig_id = reg_ok["registration_id"]

    c1 = client.post(f"/api/v1/registrations/{orig_id}/cancel", headers=auth_headers(u_ok))
    assert c1.status_code == 200
    assert c1.json()["status"] == "Cancelled"
    assert c1.json()["qr_active"] is False

    # Hủy lần 2 trên Cancelled -> 409 INVALID_REGISTRATION_STATUS
    c_again = client.post(f"/api/v1/registrations/{orig_id}/cancel", headers=auth_headers(u_ok))
    assert c_again.status_code == 409
    assert c_again.json()["code"] == "INVALID_REGISTRATION_STATUS"

    # Đăng ký lại -> dùng lại đúng orig_id
    re_reg = client.post(f"/api/v1/events/{ev_far.event_id}/registrations", headers=auth_headers(u_ok)).json()
    assert re_reg["registration_id"] == orig_id
    assert re_reg["status"] == "Registered"

    # Sự kiện còn < 24h (10h) -> Attendee Registered không tự hủy được (CANCEL_TOO_LATE), nhưng Organizer hủy được!
    ev_near = make_event(
        db_session,
        org,
        start_offset_hours=10,
        end_offset_hours=14,
        deadline_offset_hours=8,
    )
    reg_near = client.post(f"/api/v1/events/{ev_near.event_id}/registrations", headers=auth_headers(u_late)).json()
    c_too_late = client.post(
        f"/api/v1/registrations/{reg_near['registration_id']}/cancel",
        headers=auth_headers(u_late),
    )
    assert c_too_late.status_code == 409
    assert c_too_late.json()["code"] == "CANCEL_TOO_LATE"

    c_by_org = client.post(
        f"/api/v1/registrations/{reg_near['registration_id']}/cancel",
        headers=auth_headers(org),
    )
    assert c_by_org.status_code == 200

    # Đã Checked_in -> cả Attendee lẫn Organizer đều không hủy được (CANCEL_NOT_ALLOWED)
    reg_chk = client.post(f"/api/v1/events/{ev_near.event_id}/registrations", headers=auth_headers(u_checked)).json()
    db_reg = db_session.get(Registration, reg_chk["registration_id"])
    db_reg.status = RegStatus.CHECKED_IN.value
    db_session.add(
        CheckinLog(
            registration_id=db_reg.registration_id,
            staff_id=staff.user_id,
            method=CheckinMethod.QR_SCAN.value,
            checkin_time=now_vn(),
        )
    )
    db_session.commit()

    assert client.post(
        f"/api/v1/registrations/{db_reg.registration_id}/cancel", headers=auth_headers(u_checked)
    ).json()["code"] == "CANCEL_NOT_ALLOWED"
    assert client.post(
        f"/api/v1/registrations/{db_reg.registration_id}/cancel", headers=auth_headers(org)
    ).json()["code"] == "CANCEL_NOT_ALLOWED"


def test_qr_ticket_json_png_regenerate_and_scope(client: TestClient, db_session: Session):
    org = make_user(db_session, email="org@x.com", role=Role.ORGANIZER.value)
    u1 = make_user(db_session, email="u1@x.com", role=Role.ATTENDEE.value)
    u2 = make_user(db_session, email="u2@x.com", role=Role.ATTENDEE.value)
    ev = make_event(db_session, org)

    reg = client.post(f"/api/v1/events/{ev.event_id}/registrations", headers=auth_headers(u1)).json()
    reg_id = reg["registration_id"]

    # Attendee khác không xem được QR -> 403
    r_other = client.get(f"/api/v1/registrations/{reg_id}/qr", headers=auth_headers(u2))
    assert r_other.status_code == 403

    # Lấy JSON QR & PNG QR
    r_qr = client.get(f"/api/v1/registrations/{reg_id}/qr", headers=auth_headers(u1))
    assert r_qr.status_code == 200
    old_token = r_qr.json()["qr_token"]
    assert verify_qr_token(config.qr_secret_key, old_token, reg_id, 0) is True

    r_png = client.get(f"/api/v1/registrations/{reg_id}/qr?format=png", headers=auth_headers(u1))
    assert r_png.status_code == 200
    assert r_png.headers["content-type"] == "image/png"
    assert r_png.content.startswith(b"\x89PNG\r\n\x1a\n")

    # Cấp lại QR -> token cũ mất hiệu lực, token mới hợp lệ ở qr_version=1
    r_regen = client.post(f"/api/v1/registrations/{reg_id}/qr/regenerate", headers=auth_headers(org))
    assert r_regen.status_code == 200
    new_token = r_regen.json()["qr_token"]
    assert new_token != old_token
    assert verify_qr_token(config.qr_secret_key, old_token, reg_id, 1) is False
    assert verify_qr_token(config.qr_secret_key, new_token, reg_id, 1) is True

    # Gửi lại QR giữ nguyên token hiện tại
    r_resend = client.post(f"/api/v1/registrations/{reg_id}/qr/resend", headers=auth_headers(org))
    assert r_resend.status_code == 200
    assert client.get(f"/api/v1/registrations/{reg_id}/qr", headers=auth_headers(u1)).json()["qr_token"] == new_token

    # Hủy đăng ký -> không lấy được QR nữa
    client.post(f"/api/v1/registrations/{reg_id}/cancel", headers=auth_headers(org))
    r_cancelled_qr = client.get(f"/api/v1/registrations/{reg_id}/qr", headers=auth_headers(u1))
    assert r_cancelled_qr.status_code == 409
